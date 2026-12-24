// ============================================================================
// mock/main_launcher.cpp  -  启动器的启动动画界面
//
// 和 main_mock.cpp（桌面透明叠层）的关系：
//   两个 exe 共用同一套场景、同一套软件光栅器，区别只在"壳"：
//     main_mock      透明穿透窗口，叠在桌面上，可交互（转视角/射线/HUD）
//     main_launcher  不透明全屏窗口，铺极光天空，无人值守播放完自动退出
//
// 启动动画的时间轴：
//   0.0s            黑场起步，相机在很远处（R=2750）
//   0.0 ~ 2.4s      淡入 + 相机推近（ease-out cubic），仰角略降
//   2.4 ~ N-1.4s    缓慢环绕，极光持续漂移
//   N-1.4s ~ N      淡出
//   ESC / 空格 / 点击 立即进入 0.35s 快速淡出
//
// 为什么用 UpdateLayeredWindow 而不是普通窗口 + BitBlt：
//   普通窗口每帧 BitBlt 会闪（先清背景再画），全屏尤其明显。
//   分层窗口把整张位图连同 alpha 一次性交给 DWM 合成，不闪，
//   而且 SourceConstantAlpha 正好可以拿来做全局淡入淡出。
// ============================================================================

#include <windows.h>
#include <mmsystem.h>

#include "mock/DMALibrary/Memory/Memory.h"
#include "mock/MockScene.h"
#include "mock/SceneLoader.h"
#include "mock/MockRender.h"
#include "mock/HoloOverlay.h"
#include "mock/Aurora.h"

#include "util/Data.h"
#include "util/VectorHelper.h"
#include "util/VisibleScene.h"
#include "util/LineTrace.h"
#include "util/Logger.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <set>
#include <string>
#include <unordered_map>
#include <vector>

// Data.h 里是 extern，这里给定义
FGameData GameData{};

using namespace physx;

namespace
{
    using Clock = std::chrono::high_resolution_clock;

    bool ParseSize(const char* s, int& w, int& h)
    {
        int a = 0, b = 0;
        if (sscanf_s(s, "%dx%d", &a, &b) != 2) return false;
        if (a < 64 || b < 64) return false;
        w = a; h = b;
        return true;
    }

    // ------------------------------------------------------------------
    // 相机
    // ------------------------------------------------------------------
    struct CamRig
    {
        Vector3 eye;
        Vector3 target;

        float   fovX = 74.0f;
    };

    // 关键帧：{ 时间秒, 相对房间中心的相机位置偏移, 相对房间中心的注视点偏移, 水平 fov }。
    // Catmull-Rom 在相邻关键帧之间插值；房间中心取自 scene.ini 配置，不在此写死。
    struct CamKey
    {
        float t;
        Vector3 eyeOff;
        Vector3 targetOff;
        float fovX;
    };

    static const CamKey kIntroKeys[4] = {
        { 0.00f, Vector3(-2130.0f, -2130.0f, 1000.0f), Vector3(0.0f, 0.0f, 155.0f), 68.0f },
        { 1.10f, Vector3(-1450.0f, -1450.0f,  760.0f), Vector3(0.0f, 0.0f, 155.0f), 68.0f },
        { 1.90f, Vector3(-1080.0f, -1080.0f,  620.0f), Vector3(0.0f, 0.0f, 155.0f), 68.0f },
        { 2.40f, Vector3(-1080.0f, -1080.0f,  580.0f), Vector3(0.0f, 0.0f, 155.0f), 68.0f },
    };

    // Catmull-Rom 段间插值；端点外推时钳到首/末关键帧。
    // center 为场景房间中心（来自 scene.ini），偏移量叠加到中心得到世界坐标。
    CamRig MakeIntroCamera(float t, const Vector3& center)
    {
        constexpr int K = sizeof(kIntroKeys) / sizeof(kIntroKeys[0]);
        if (t <= kIntroKeys[0].t)
            return { center + kIntroKeys[0].eyeOff, center + kIntroKeys[0].targetOff, kIntroKeys[0].fovX };
        if (t >= kIntroKeys[K - 1].t)
            return { center + kIntroKeys[K - 1].eyeOff, center + kIntroKeys[K - 1].targetOff, kIntroKeys[K - 1].fovX };

        int i = 0;
        while (i < K - 2 && kIntroKeys[i + 1].t <= t) ++i;

        const CamKey& p0 = kIntroKeys[std::max(0, i - 1)];
        const CamKey& p1 = kIntroKeys[i];
        const CamKey& p2 = kIntroKeys[i + 1];
        const CamKey& p3 = kIntroKeys[std::min(K - 1, i + 2)];

        const float span = p2.t - p1.t;
        const float u = span > 1.0e-5f ? (t - p1.t) / span : 0.0f;
        const float u2 = u * u, u3 = u2 * u;

        auto cr = [&](float a, float b, float c, float d)
        {
            return 0.5f * ((2.0f * b) + (-a + c) * u
                         + (2.0f * a - 5.0f * b + 4.0f * c - d) * u2
                         + (-a + 3.0f * b - 3.0f * c + d) * u3);
        };

        CamRig r;
        r.eye = Vector3(
            center.x + cr(p0.eyeOff.x, p1.eyeOff.x, p2.eyeOff.x, p3.eyeOff.x),
            center.y + cr(p0.eyeOff.y, p1.eyeOff.y, p2.eyeOff.y, p3.eyeOff.y),
            center.z + cr(p0.eyeOff.z, p1.eyeOff.z, p2.eyeOff.z, p3.eyeOff.z));
        r.target = Vector3(
            center.x + cr(p0.targetOff.x, p1.targetOff.x, p2.targetOff.x, p3.targetOff.x),
            center.y + cr(p0.targetOff.y, p1.targetOff.y, p2.targetOff.y, p3.targetOff.y),
            center.z + cr(p0.targetOff.z, p1.targetOff.z, p2.targetOff.z, p3.targetOff.z));
        r.fovX = cr(p0.fovX, p1.fovX, p2.fovX, p3.fovX);
        return r;
    }

    // ------------------------------------------------------------------
    // 启动器外壳配置（launcher.ini，缺省与默认行为一致）
    // ------------------------------------------------------------------
    struct LauncherConfig
    {
        float seconds       = 9.0f;   // 动画总时长（秒）
        int   fps           = 30;     // 渲染帧率；加载阶段把余量让给初始化
        bool  skipable       = true;  // 是否允许 ESC/空格/点击跳过
        char  sky[32]        = "aurora";
        char  skipKey[16]   = "esc";  // esc / space / click
    };

    namespace cfgdetail
    {
        inline void Strip(char* s)
        {
            char* e = s;
            while (*e && *e != '\r' && *e != '\n' && *e != '#') ++e;
            *e = '\0';
            while (*s == ' ' || *s == '\t') ++s;
            while (e > s && *(e - 1) == ' ' || *(e - 1) == '\t') { *(e - 1) = '\0'; --e; }
        }
    }

    inline LauncherConfig LoadLauncherConfig(const char* iniPath)
    {
        LauncherConfig c;
        if (!iniPath || !*iniPath) return c;

        FILE* f = nullptr;
        if (fopen_s(&f, iniPath, "r") != 0 || !f) return c;

        char line[256];
        while (fgets(line, sizeof(line), f))
        {
            char* l = line;
            while (*l == ' ' || *l == '\t') ++l;
            if (*l == '#' || *l == '\n' || *l == '\r' || *l == '\0') continue;

            char* eq = strchr(l, '=');
            if (!eq) continue;
            *eq = '\0';
            char* k = l;
            char* v = eq + 1;
            while (eq > l && *(eq - 1) == ' ') { *(eq - 1) = '\0'; --eq; }

            cfgdetail::Strip(v);

            if (strcmp(k, "seconds") == 0) c.seconds = (float)strtod(v, nullptr);
            else if (strcmp(k, "fps") == 0) c.fps = (int)strtol(v, nullptr, 10);
            else if (strcmp(k, "skipable") == 0)
            {
                c.skipable = !(v[0] == '0' || v[0] == 'n' || v[0] == 'N');
            }
            else if (strcmp(k, "sky") == 0)
            {
                strncpy_s(c.sky, v, sizeof(c.sky) - 1);
            }
            else if (strcmp(k, "skipKey") == 0)
            {
                strncpy_s(c.skipKey, v, sizeof(c.skipKey) - 1);
            }
        }
        fclose(f);
        if (c.seconds < 1.0f) c.seconds = 1.0f;
        if (c.fps < 10) c.fps = 10;
        if (c.fps > 60) c.fps = 60;
        return c;
    }
    // ------------------------------------------------------------------
    // 启动动画窗口：不透明全屏分层窗口
    // ------------------------------------------------------------------
    class AnimWindow
    {
    public:
        bool Create(const wchar_t* title, int w, int h, bool fullscreen)
        {
            WNDCLASSEXW wc{};
            wc.cbSize = sizeof(wc);
            wc.style = CS_OWNDC;
            wc.lpfnWndProc = DefWindowProcW;
            wc.hInstance = GetModuleHandleW(nullptr);
            wc.lpszClassName = L"AuroraLauncherWindow";
            wc.hCursor = LoadCursorW(nullptr, MAKEINTRESOURCEW(32512));  // IDC_ARROW
            if (!RegisterClassExW(&wc)) return false;

            int x = 0, y = 0;
            if (fullscreen)
            {
                // 多屏：铺到光标所在显示器，而不是主屏
                POINT pt{ 0, 0 };
                GetCursorPos(&pt);
                HMONITOR mon = MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST);
                if (mon)
                {
                    MONITORINFO mi{};
                    mi.cbSize = sizeof(mi);
                    if (GetMonitorInfoW(mon, &mi))
                    {
                        w = mi.rcMonitor.right - mi.rcMonitor.left;
                        h = mi.rcMonitor.bottom - mi.rcMonitor.top;
                        x = mi.rcMonitor.left;
                        y = mi.rcMonitor.top;
                    }
                }
                if (w <= 0) w = GetSystemMetrics(SM_CXSCREEN);
                if (h <= 0) h = GetSystemMetrics(SM_CYSCREEN);
            }
            else
            {
                x = (GetSystemMetrics(SM_CXSCREEN) - w) / 2;
                y = (GetSystemMetrics(SM_CYSCREEN) - h) / 2;
            }

            // 不带 WS_EX_TRANSPARENT：启动动画要能接住 ESC / 点击
            hwnd = CreateWindowExW(
                WS_EX_LAYERED | WS_EX_TOPMOST,
                wc.lpszClassName, title,
                WS_POPUP,
                x, y, w, h,
                nullptr, nullptr, wc.hInstance, nullptr);

            if (!hwnd) return false;

            fullscreen_ = fullscreen;
            ShowWindow(hwnd, SW_SHOWNORMAL);
            UpdateWindow(hwnd);
            SetForegroundWindow(hwnd);
            return true;
        }

        // alpha: 0..255 全局透明度，用来做淡入淡出
        // tw/th:  目标窗口尺寸。比画布大时由系统拉伸 —— 软件光栅器按
        //         1600x900 渲染再拉到 1920x1080，帧时间直接省三分之一，
        //         而启动画面本来就是柔和的光，拉伸的软化反而是加分项。
        void Present(mockrender::Canvas& canvas, int alpha, int tw, int th)
        {
            if (!hwnd) return;
            if (alpha < 0) alpha = 0;
            if (alpha > 255) alpha = 255;

            HDC screen = GetDC(nullptr);
            POINT src{ 0, 0 };
            SIZE  size{ tw, th };

            // 全屏固定贴 (0,0)；窗口化传 nullptr，位置保持不变 ——
            // 否则每帧都被拽回屏幕左上角，拖不动。
            POINT pt{ 0, 0 };
            POINT* dst = fullscreen_ ? &pt : nullptr;

            BLENDFUNCTION blend{};
            blend.BlendOp = AC_SRC_OVER;
            blend.SourceConstantAlpha = (BYTE)alpha;
            blend.AlphaFormat = AC_SRC_ALPHA;

            UpdateLayeredWindow(hwnd, screen, dst, &size,
                                canvas.Dc(), &src, 0, &blend, ULW_ALPHA);
            ReleaseDC(nullptr, screen);
        }

        bool Pump()
        {
            MSG msg;
            while (PeekMessageW(&msg, nullptr, 0, 0, PM_REMOVE))
            {
                if (msg.message == WM_QUIT) return false;
                if (msg.message == WM_KEYDOWN && msg.wParam == VK_ESCAPE) return false;
                TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
            return IsWindow(hwnd) != 0;
        }

    private:
        HWND hwnd = nullptr;
        bool fullscreen_ = true;
    };

} // namespace

int main(int argc, char** argv)
{
    SetConsoleOutputCP(CP_UTF8);
    SetProcessDPIAware();
    applog::Init("AuroraLauncher");

    float seconds     = 9.0f;
    bool  fullscreen  = true;
    int   headlessFrames = -1;
    const char* outBmp = nullptr;
    int   forcedW = 0, forcedH = 0;

    // --dump-frames N dir：一次跑完 N 帧，逐张存到 dir 下 frame_0000.bmp，
    // 供外部 ffmpeg `-framerate 60` 合成 mp4/gif；替代原来每帧从头跑的 O(N²)。
    int   dumpFrames = -1;
    const char* dumpDir = nullptr;

    // launcher.ini：时长 / 帧率 / 可跳过 / 天空预设 / 跳过键
    LauncherConfig cfg = LoadLauncherConfig("launcher.ini");
    if (seconds == 9.0f) seconds = cfg.seconds;
    int fpsLimit = cfg.fps;

    float renderScale = 0.833f;   // 画布相对屏幕的比例
    float auroraGain  = 0.88f;
    float auroraSpeed = 1.00f;
    bool  noStars     = false;
    const char* skyName = "aurora";
    if (!*skyName) skyName = cfg.sky;

    holo::DrawOptions opt = holo::DefaultOptions();

    // 严格整数/浮点解析：非法输入回退默认值，避免 atoi/atof 静默归 0
    auto ParseInt = [](const char* s, int def) -> int {
        if (!s || !*s) return def;
        char* end = nullptr; long v = strtol(s, &end, 10);
        return (end == s || *end != '\0') ? def : (int)v;
    };
    auto ParseFloat = [](const char* s, float def) -> float {
        if (!s || !*s) return def;
        char* end = nullptr; double v = strtod(s, &end);
        return (end == s || *end != '\0') ? def : (float)v;
    };

    // 启动动画的背景是满屏极光，比桌面亮得多。默认的 hardAlpha=0.80 /
    // glowAlpha=0.16 是给深色桌面调的，套在极光上房子的线会被背景吃掉，
    // 看起来像"半透明的玻璃盒"。这里单独提亮一档。
    opt.hardAlpha = 0.95f;
    opt.glowAlpha = 0.26f;
    opt.fillAlpha = 0.075f;

    for (int i = 1; i < argc; i++)
    {
        if (strcmp(argv[i], "--headless") == 0 && i + 2 < argc)
        {
            headlessFrames = ParseInt(argv[++i], -1);
            outBmp = argv[++i];
        }
        else if (strcmp(argv[i], "--dump-frames") == 0 && i + 2 < argc)
        {
            dumpFrames = ParseInt(argv[++i], -1);
            dumpDir = argv[++i];
        }
        else if (strcmp(argv[i], "--size") == 0 && i + 1 < argc)
        {
            if (!ParseSize(argv[++i], forcedW, forcedH))
                applog::Warn("[!] --size 格式应为 1600x900，忽略");
        }
        else if (strcmp(argv[i], "--seconds") == 0 && i + 1 < argc)
        {
            seconds = ParseFloat(argv[++i], 9.0f);
            if (seconds < 1.0f) seconds = 1.0f;
        }
        else if (strcmp(argv[i], "--windowed") == 0)
        {
            fullscreen = false;
        }
        else if (strcmp(argv[i], "--aurora") == 0 && i + 1 < argc)
        {
            auroraGain = ParseFloat(argv[++i], 0.88f);
        }
        else if (strcmp(argv[i], "--aurora-speed") == 0 && i + 1 < argc)
        {
            auroraSpeed = ParseFloat(argv[++i], 1.00f);
        }
        else if (strcmp(argv[i], "--scale") == 0 && i + 1 < argc)
        {
            renderScale = ParseFloat(argv[++i], 0.833f);
            if (renderScale < 0.4f) renderScale = 0.4f;
            if (renderScale > 1.0f) renderScale = 1.0f;
        }
        else if (strcmp(argv[i], "--no-stars") == 0)
        {
            noStars = true;
        }
        else if (strcmp(argv[i], "--sky") == 0 && i + 1 < argc)
        {
            skyName = argv[++i];
        }
        else if (strcmp(argv[i], "--style") == 0 && i + 1 < argc)
        {
            const char* s = argv[++i];
            if (strcmp(s, "wire") == 0)
            {
                opt.fill = false;
                opt.softAlpha = 0.13f;
                opt.glowAlpha = 0.10f;
            }
        }
        else if (strcmp(argv[i], "--help") == 0)
        {
            applog::Info("用法:\n"
                "  AuroraLauncher.exe                        全屏启动动画（默认 9 秒）\n"
                "  AuroraLauncher.exe --seconds 6            指定时长（秒）\n"
                "  AuroraLauncher.exe --windowed --size 1280x720   窗口模式\n"
                "  AuroraLauncher.exe --aurora 0.6           极光亮度 0..1\n"
                "  AuroraLauncher.exe --aurora-speed 2       极光漂移速度\n"
                "  AuroraLauncher.exe --sky <name>           天空预设: aurora / aurora-red / dusk / starfield / overcast\n"
                "  AuroraLauncher.exe --no-stars             关掉星点\n"
                "  AuroraLauncher.exe --style wire           纯线框\n"
                "  AuroraLauncher.exe --headless 120 out.bmp 无窗口渲染并落盘\n"
                "  AuroraLauncher.exe --dump-frames 180 frames 一次跑完存 180 张帧图");
            return 0;
        }
    }

    applog::Info("=== Aurora Launcher · 启动动画 ===");
    applog::Info("构建合成 PhysX 场景...");

    // 场景中心与 BuildDemo 同源读取 scene.ini，相机轨道据此定位，避免写死房间坐标。
    const mockscene::SceneConfig sceneCfg = mockscene::LoadConfigNearExe();
    const Vector3 roomCenter(sceneCfg.roomX, sceneCfg.roomY, 0.0f);

    auto demo = mockscene::BuildDemo();
    sceneloader::AttachDemo(demo);

    // ---- 地形：一次性加载 ----
    {
        auto hfMeshes = sceneloader::LoadHeightField(demo);
        applog::Info("  地形网格 %zu 个", hfMeshes.size());
    }

    // ---- 画布 / 目标 ----
    // screenW/H 是窗口尺寸，W/H 是实际渲染尺寸（可能更小，靠系统拉伸）。
    // 多屏：默认取光标所在显示器的分辨率，而不是 SM_CXSCREEN 那个主屏；
    // 光标不在任何显示器上时回退主屏。
    int screenW = GetSystemMetrics(SM_CXSCREEN);
    int screenH = GetSystemMetrics(SM_CYSCREEN);
    {
        POINT pt{ 0, 0 };
        GetCursorPos(&pt);
        HMONITOR mon = MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST);
        if (mon)
        {
            MONITORINFO mi{};
            mi.cbSize = sizeof(mi);
            if (GetMonitorInfoW(mon, &mi))
            {
                screenW = mi.rcMonitor.right - mi.rcMonitor.left;
                screenH = mi.rcMonitor.bottom - mi.rcMonitor.top;
            }
        }
    }

    int W = forcedW, H = forcedH;
    if (W <= 0 || H <= 0)
    {
        W = (int)((float)screenW * renderScale);
        H = (int)((float)screenH * renderScale);
        if (W < 640) W = 640;
        if (H < 360) H = 360;
    }

    const bool headlessMode = (headlessFrames > 0) || (dumpFrames > 0);

    mockrender::Canvas canvas;
    if (!canvas.Create(W, H))
    {
        applog::Error("创建 %dx%d 画布失败", W, H);
        return 1;
    }

    holo::Target target;
    target.Attach(canvas.Pixels(), W, H);

    soft3d::Camera cam;
    soft3d::Shading shading;

    AnimWindow window;
    bool windowed = !headlessMode;
    if (windowed)
    {
        if (!window.Create(L"Aurora Launcher", W, H, fullscreen))
        {
            applog::Warn("[!] 创建窗口失败，转入无窗口模式");
            windowed = false;
            headlessFrames = 60;
        }
        else
        {
            applog::Info("  窗口 %dx%d %s", W, H, fullscreen ? "全屏" : "窗口化");
        }
    }

    // dump-frames 模式：保证输出目录存在，逐帧存 BMP
    if (dumpFrames > 0 && dumpDir)
    {
        CreateDirectoryW(L"", nullptr);  // no-op，目录在帧循环里按需建
        applog::Info("  帧序列导出 %d 张 -> %s", dumpFrames, dumpDir);
    }

    applog::Info("  画布 %dx%d  时长 %.1fs  极光 %.2f", W, H, seconds, auroraGain);

    // ---- 逐帧状态（原版加载器的差值缓存）----
    sceneloader::SceneState state;

    std::vector<TriangleMeshData*> terrainMeshes;
    std::vector<TriangleMeshData*> staticMeshes;
    std::vector<TriangleMeshData*> dynamicMeshes;

    aurora::Params ap;
    ap.intensity  = auroraGain;
    ap.speed      = auroraSpeed;
    ap.background = true;
    ap.stars      = !noStars;
    aurora::ApplyPreset(aurora::ParseSky(skyName), ap);

    // 提高 Sleep 精度，否则帧率会被 15.6ms 的时钟粒度锁死在 30~60 之间跳
    timeBeginPeriod(1);

    const auto t0 = Clock::now();
    float endTime = seconds;
    bool  skipLatched = false;

    int frame = 0;
    for (;;)
    {
        const auto frameStart = Clock::now();

        // 窗口模式用真实时间（掉帧也不会跳）；headless 用帧号换算成虚拟时间，
        // 否则机器一快，60 帧只跑到 0.8 秒，截图全是淡入中的黑场。
        const float t = windowed
            ? std::chrono::duration<float>(Clock::now() - t0).count()
            : (float)frame / 60.0f;

        // 初始化超时兜底：窗口模式下首帧若超过 2.5s 还没出画面，判定加载卡死，
        // 跳过开场动画直接进主界面（不无限转圈）。headless/dump 不启用。
        if (windowed && frame == 0 && t > 2.5f)
        {
            skipLatched = true;
            endTime = std::min(endTime, 0.05f);
        }

        if (windowed)
        {
            if (!window.Pump()) break;

            // 跳过：受 launcher.ini skipable 控制；skipKey 决定响应哪些输入
            if (cfg.skipable && !skipLatched)
            {
                bool wantEsc = (strcmp(cfg.skipKey, "space") != 0 &&
                                strcmp(cfg.skipKey, "click") != 0);
                bool wantSpace = (strcmp(cfg.skipKey, "esc") != 0 &&
                                  strcmp(cfg.skipKey, "click") != 0);
                bool wantClick = (strcmp(cfg.skipKey, "esc") != 0 &&
                                  strcmp(cfg.skipKey, "space") != 0);
                const bool keyEsc   = wantEsc   && (GetAsyncKeyState(VK_ESCAPE) & 0x8000);
                const bool keySpace = wantSpace && (GetAsyncKeyState(VK_SPACE) & 0x8000);
                const bool keyClick = wantClick && (GetAsyncKeyState(VK_LBUTTON) & 0x8000);
                if (keyEsc || keySpace || keyClick)
                {
                    skipLatched = true;
                    endTime = std::min(endTime, t + 0.40f);
                }
            }
        }

        if (t >= endTime) break;

        demo.Tick(t);

        const CamRig rig = MakeIntroCamera(t, roomCenter);

    const bool portrait = ((float)W / (float)H) < 1.0f;
    CamRig rigPortrait = rig;
    if (portrait)
    {
        // 竖屏构图：窄画幅里把机位抬高、拉近、注视点下移，让房间占据
        // 画面中部偏下；不是单纯收窄水平 fov（那样上下会空出一圈）。
        const float k = 1.0f - t / kIntroKeys[3].t;  // 开场 k 大（远景），结尾 k 小
        Vector3 d = rig.eye - rig.target;
        const float dl = std::sqrt(d.dot(d));
        if (dl > 1e-4f) d = d * (1.0f / dl);

        const float pull = 1.0f + 0.25f * k;          // 远景再退一点
        rigPortrait.eye = rig.target + d * (dl * pull);
        rigPortrait.eye.z += 180.0f + 60.0f * k;      // 抬高俯角
        rigPortrait.target = rig.target;
        rigPortrait.target.z -= 60.0f;                // 注视点下沉，主体压到画面下半
        rigPortrait.fovX = 58.0f;
    }

        // ---- 加载 ----
        {
            auto meshes = physx::LoadShapeByRange(
                state.lastTimestamp, state.staticCache, state.staticInScene,
                state.staticRemove, state.alwaysCheckShape,
                rigPortrait.eye, GameData.LoadRadius, 0);
            if (!meshes.empty() || !state.staticRemove.empty())
                GameData.DynamicLoadScene->UpdateMesh(meshes, state.staticRemove);
            state.staticRemove.clear();
        }
        {
            auto meshes = physx::LoadDynamicRigidShape(
                state.dynamicInScene, state.dynamicCache, state.ptrCache,
                state.dynamicRemove, rigPortrait.eye, GameData.LoadRadius);
            if (!meshes.empty() || !state.dynamicRemove.empty())
                GameData.DynamicRigidScene->UpdateMesh(meshes, state.dynamicRemove);
            state.dynamicRemove.clear();
        }

        {
            const FVector eyePos(rigPortrait.eye.x, rigPortrait.eye.y, rigPortrait.eye.z);
            terrainMeshes = GameData.HeightFieldScene->GetNearMesh(eyePos, 1e12);
            staticMeshes  = GameData.DynamicLoadScene->GetNearMesh(eyePos, 1e12);
            dynamicMeshes = GameData.DynamicRigidScene->GetNearMesh(eyePos, 1e12);
        }

        opt.terrainEdgeRange = std::min(2400.0f, std::max(760.0f, rigPortrait.eye.z * 1.55f));

        const float aspect = (float)W / (float)H;
        // 竖屏（aspect < 1）时保持垂直 fov，水平 fov 按 aspect 反算收窄；
        // 横屏维持原口径：以水平 fovX 为准反算 fovY。
        float fovY;
        if (aspect < 1.0f)
        {
            fovY = rigPortrait.fovX;
        }
        else
        {
            fovY = 2.0f * std::atan(std::tan(rigPortrait.fovX * 3.14159265f / 360.0f) / aspect) * 57.2957795f;
        }
        cam.eye = rigPortrait.eye;
        cam.target = rigPortrait.target;
        cam.fovY = std::min(120.0f, std::max(20.0f, fovY));
        cam.zNear = 10.0f;
        cam.LookAt(W, H);

        // ---- 渲染 ----
        canvas.Clear();
        target.Begin();

        // 1) 极光天空（铺满画面，作为不透明底）
        aurora::Draw(target, t, ap);

        // 2) 深度预通道：三批网格分块并行写深度
        {
            std::vector<TriangleMeshData*> batch;
            batch.reserve(terrainMeshes.size() + staticMeshes.size() + dynamicMeshes.size());
            for (auto* m : terrainMeshes) if (m) batch.push_back(m);
            for (auto* m : staticMeshes)  if (m) batch.push_back(m);
            for (auto* m : dynamicMeshes) if (m) batch.push_back(m);
            holo::DrawMeshDepthBatch(target, cam, batch);
        }

        // 3) 面
        if (opt.fill)
        {
            if (opt.fillTerrain)
                for (auto* m : terrainMeshes) if (m) holo::DrawMeshFill(target, cam, *m, holo::Layer::Terrain, opt, false, shading);
            for (auto* m : staticMeshes)  if (m) holo::DrawMeshFill(target, cam, *m, holo::LayerFromTag(m->Tag, holo::Layer::Static), opt, false, shading);
            for (auto* m : dynamicMeshes) if (m) holo::DrawMeshFill(target, cam, *m, holo::Layer::Dynamic, opt, false, shading);
        }

        // 4) 线
        for (auto* m : terrainMeshes) if (m) holo::DrawMeshEdges(target, cam, *m, holo::Layer::Terrain, opt, false);
        for (auto* m : staticMeshes)  if (m) holo::DrawMeshEdges(target, cam, *m, holo::LayerFromTag(m->Tag, holo::Layer::Static), opt, false);
        for (auto* m : dynamicMeshes) if (m) holo::DrawMeshEdges(target, cam, *m, holo::Layer::Dynamic, opt, false);

        // 5) 启动器外壳 HUD：底部细进度线 + 阶段文案
        {
            static holo::TextAA hudText;
            const float prog = std::min(1.0f, t / endTime);
            const int barY = H - 14;
            holo::ui::Line2D(target, 24.0f, (float)barY, (float)(W - 24), (float)barY,
                         0x3A5066, 0.35f, 1.0f);
            holo::ui::Line2D(target, 24.0f, (float)barY,
                         24.0f + (float)(W - 48) * prog, (float)barY,
                         0x9AD8A6, 0.9f, 2.0f);

            const wchar_t* stage =
                t < 0.9f ? L"正在载入场景…" :
                t < endTime - 1.4f ? L"扫描地形与刚体" :
                                     L"即将进入…";
            hudText.Draw(target, 24, H - 40, stage, 15, 0xD7E6F2, 0.85f, false);
        }

        // ---- 全局淡入淡出 ----
        float ga = 1.0f;
        const float fadeIn = 0.9f;
        const float fadeOut = skipLatched ? 0.40f : 1.4f;

        if (t < fadeIn) ga = t / fadeIn;
        if (t > endTime - fadeOut) ga = std::min(ga, (endTime - t) / fadeOut);
        if (ga < 0.0f) ga = 0.0f;
        if (ga > 1.0f) ga = 1.0f;

        if (windowed)
        {
            // 全屏：把 1600x900 的画布拉伸铺满屏幕
            // 窗口化：目标和画布一样大，否则 UpdateLayeredWindow 会把窗口
            //         直接拉到全屏（它的 psize 参数会改窗口尺寸）
            window.Present(canvas, (int)(ga * 255.0f),
                           fullscreen ? screenW : W,
                           fullscreen ? screenH : H);
        }
        else if (dumpFrames > 0)
        {
            // 一次跑完存 N 张帧图：frame_%04d.bmp，供 ffmpeg 合成视频
            wchar_t wdir[512], wpath[640];
            MultiByteToWideChar(CP_UTF8, 0, dumpDir, -1, wdir, 512);
            CreateDirectoryW(wdir, nullptr);
            swprintf_s(wpath, L"%s\\frame_%04d.bmp", wdir, frame);
            canvas.SaveBMP(wpath);
        }
        else if (outBmp && (frame == headlessFrames - 1 || frame == headlessFrames / 2))
        {
            wchar_t wpath[512];
            MultiByteToWideChar(CP_UTF8, 0, outBmp, -1, wpath, 512);

            if (frame != headlessFrames - 1)
            {
                std::wstring mid = wpath;
                if (mid.size() > 4) mid.insert(mid.size() - 4, L"_mid");
                canvas.SaveBMP(mid.c_str());
            }
            else
            {
                canvas.SaveBMP(wpath);
                applog::Info("已保存: %s", outBmp);
            }
        }

        frame++;
        if (!windowed)
        {
            if (dumpFrames > 0 && frame >= dumpFrames) break;
            if (headlessFrames > 0 && frame >= headlessFrames) break;
        }

        // 帧率控制：默认按 launcher.ini 的 fpsLimit（加载阶段降帧让出余量）
        if (windowed)
        {
            const double spentMs = std::chrono::duration<double, std::milli>(
                Clock::now() - frameStart).count();
            const double target = 1000.0 / (double)fpsLimit;
            if (spentMs < target) Sleep((DWORD)(target - spentMs));
        }
    }

    timeEndPeriod(1);
    applog::Info("启动动画结束（%d 帧）", frame);
    return 0;
}
