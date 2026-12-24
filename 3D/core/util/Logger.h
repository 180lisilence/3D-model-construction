#pragma once
// ============================================================================
// util/Logger.h
//
// 轻量分级日志（纯 CPU、零第三方依赖）。
//
// 设计目标：
//   - 桌面端编译为 Windows 子系统后没有控制台，调试/运行信息不再打到黑窗，
//     统一落到 exe 同目录 logs\<exe基名>.log。
//   - 分级 DEBUG / INFO / WARN / ERROR；可用环境变量 MODEL3D_LOG 控制阈值：
//         0 / off   关闭日志
//         debug     输出 DEBUG 及以上
//         info      输出 INFO 及以上（默认）
//         warn      输出 WARN 及以上
//         error     输出 ERROR 及以上
//   - 单文件超过 256 KB 自动轮转（主文件 -> .1，覆盖旧 .1）。
//   - 同时写入 OutputDebugStringW，调试器（VS / DebugView）可见。
//
// 线程安全：内部带一把临界区，渲染线程与后台线程混用也安全。
// ============================================================================

#include <cstdio>
#include <cstdarg>
#include <cstdlib>
#include <cstring>
#include <string>
#include <mutex>
#include <sys/stat.h>
#include <windows.h>

namespace applog {

// 成员名加前缀：ERROR / DEBUG 等可能被 Windows 头（wingdi.h / crtdbg）宏化。
// LV_OFF 高于任何实际级别，用于关闭日志。
enum Level { LV_DEBUG = 0, LV_INFO = 1, LV_WARN = 2, LV_ERROR = 3, LV_OFF = 99 };

inline CRITICAL_SECTION& LogLock()
{
    static CRITICAL_SECTION cs;
    static std::once_flag once;
    std::call_once(once, []() { InitializeCriticalSection(&cs); });
    return cs;
}

inline Level& Threshold()
{
    static Level t = LV_INFO;
    return t;
}

inline std::wstring& LogFilePath()
{
    static std::wstring f;
    return f;
}

inline const char* LevelName(Level lv)
{
    switch (lv) {
    case LV_DEBUG: return "DEBUG";
    case LV_INFO:  return "INFO";
    case LV_WARN:  return "WARN";
    case LV_ERROR: return "ERROR";
    case LV_OFF:   return "OFF";
    }
    return "INFO";
}

// 取 exe 所在目录（宽字符，兼容中文路径）
inline std::wstring ExeDir()
{
    wchar_t exe[MAX_PATH] = { 0 };
    GetModuleFileNameW(nullptr, exe, MAX_PATH);
    std::wstring p = exe;
    size_t slash = p.find_last_of(L"\\/");
    return (slash == std::wstring::npos) ? L"." : p.substr(0, slash);
}

inline std::wstring ExeBaseName()
{
    wchar_t exe[MAX_PATH] = { 0 };
    GetModuleFileNameW(nullptr, exe, MAX_PATH);
    std::wstring p = exe;
    size_t slash = p.find_last_of(L"\\/");
    std::wstring base = (slash == std::wstring::npos) ? p : p.substr(slash + 1);
    size_t dot = base.find_last_of(L'.');
    if (dot != std::wstring::npos) base = base.substr(0, dot);
    return base;
}

inline std::wstring ToWide(const char* s)
{
    if (!s || !*s) return L"";
    int n = MultiByteToWideChar(CP_UTF8, 0, s, -1, nullptr, 0);
    std::wstring w(n, L'\0');
    MultiByteToWideChar(CP_UTF8, 0, s, -1, &w[0], n);
    if (!w.empty() && w.back() == L'\0') w.pop_back();
    return w;
}

// 长开日志句柄（受 LogLock 保护），避免每条日志 fopen/fclose。
inline FILE*& LogFile()
{
    static FILE* fp = nullptr;
    return fp;
}

inline void CloseLogFile()
{
    FILE*& fp = LogFile();
    if (fp) { fclose(fp); fp = nullptr; }
}

inline void OpenLogFile()
{
    FILE*& fp = LogFile();
    if (fp) return;
    if (!LogFilePath().empty())
        fp = _wfopen(LogFilePath().c_str(), L"ab");   // 二进制追加：行内已是 UTF-8 字节，不再让 CRT 转码
}

// 初始化日志文件与阈值。tag 可空（空则用 exe 基名）。
inline void Init(const char* tag)
{
    EnterCriticalSection(&LogLock());

    CloseLogFile();

    std::wstring dir = ExeDir() + L"\\logs";
    CreateDirectoryW(dir.c_str(), nullptr);   // 已存在则忽略

    std::wstring base = (tag && *tag) ? ToWide(tag) : ExeBaseName();
    LogFilePath() = dir + L"\\" + base + L".log";

    const char* e = getenv("MODEL3D_LOG");
    if (e && *e)
    {
        if (!strcmp(e, "0") || !strcmp(e, "off"))            Threshold() = LV_OFF;
        else if (!strcmp(e, "debug"))                        Threshold() = LV_DEBUG;
        else if (!strcmp(e, "info"))                         Threshold() = LV_INFO;
        else if (!strcmp(e, "warn"))                         Threshold() = LV_WARN;
        else if (!strcmp(e, "error"))                        Threshold() = LV_ERROR;
    }

    OpenLogFile();
    LeaveCriticalSection(&LogLock());
}

inline void RotateIfNeeded()
{
    const std::wstring& f = LogFilePath();
    if (f.empty()) return;

    struct _stat64 s;
    if (_wstat64(f.c_str(), &s) != 0) return;
    if (s.st_size <= 256 * 1024) return;

    CloseLogFile();
    std::wstring old = f + L".1";
    DeleteFileW(old.c_str());
    MoveFileW(f.c_str(), old.c_str());
    OpenLogFile();
}

inline void Write(Level lv, const char* fmt, va_list ap)
{
    if (lv < Threshold()) return;

    char msg[4096];
    vsnprintf(msg, sizeof(msg), fmt, ap);

    SYSTEMTIME st;
    GetLocalTime(&st);

    char line[4600];
    snprintf(line, sizeof(line),
             "[%04d-%02d-%02d %02d:%02d:%02d.%03d] [%-5s] %s\n",
             st.wYear, st.wMonth, st.wDay,
             st.wHour, st.wMinute, st.wSecond, st.wMilliseconds,
             LevelName(lv), msg);

    EnterCriticalSection(&LogLock());
    RotateIfNeeded();

    FILE* fp = LogFile();
    if (fp)
    {
        fputs(line, fp);
        fflush(fp);
    }
    LeaveCriticalSection(&LogLock());

    // 调试器可见（Windows 子系统下无控制台）
    wchar_t wline[4600];
    MultiByteToWideChar(CP_UTF8, 0, line, -1, wline, 4600);
    OutputDebugStringW(wline);
}

inline void Debug(const char* fmt, ...)
{
    va_list a; va_start(a, fmt); Write(LV_DEBUG, fmt, a); va_end(a);
}
inline void Info(const char* fmt, ...)
{
    va_list a; va_start(a, fmt); Write(LV_INFO, fmt, a); va_end(a);
}
inline void Warn(const char* fmt, ...)
{
    va_list a; va_start(a, fmt); Write(LV_WARN, fmt, a); va_end(a);
}
inline void Error(const char* fmt, ...)
{
    va_list a; va_start(a, fmt); Write(LV_ERROR, fmt, a); va_end(a);
}

} // namespace applog
