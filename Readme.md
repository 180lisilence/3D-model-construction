# 3D 可视化 / 启动动画

一套用**纯 CPU 软件光栅器**跑出来的 3D 线框渲染器，两个壳：

| 程序 | 形态 | 用途 |
|---|---|---|
| `3D\AuroraLauncher.exe` | 不透明全屏窗口 | 启动器的启动动画：极光天空 + 架空木构场景，播完自动退出 |
| `3D\PhysxPUBGMock.exe` | 透明穿透窗口（叠桌面） | 桌面叠层：实时渲染 + 鼠标转视角 + 射线命中 |

两个 exe 共用同一份场景、同一套渲染管线，区别只在窗口外壳和是否播放极光。

---

## 快速开始

**看启动动画**

```
双击 3D\AuroraLauncher.exe
```

全屏播放 9 秒，按 `ESC` / `空格` / 点一下鼠标可以立刻跳过，播完自动退出。

**看桌面叠层**

```
双击 3D\PhysxPUBGMock.exe
```

桌面上下叠一层半透明的 3D 场景。按住**鼠标中键**拖动转视角，`F8` 退出。

---

## 目录结构

```
31\
├── Readme.md              本文件
├── 使用手册.md             全部命令行参数、操作、调参位置
├── 制作思路.md             为什么这么做，以及踩过的坑
├── 实现方向.md             后续可以往哪走
└── 3D\
    ├── AuroraLauncher.exe        启动动画（产物）
    ├── PhysxPUBGMock.exe         桌面叠层（产物）
    ├── start_launcher.cmd        双击即可（带参数模板）
    ├── start_overlay.cmd         双击即可（带参数模板）
    ├── build.cmd                 编译脚本（自动探测 MSVC/SDK）
    ├── scene.ini.example         场景配置样例（复制为 scene.ini 生效）
    ├── launcher.ini.example       启动动画配置样例（复制为 launcher.ini 生效）
    │
    ├── core\                     全部源码
    │   ├── mock\
    │   │   ├── Aurora.h          ★ 极光天空 + 预设
    │   │   ├── MockScene.h       ★ 合成场景（房间 / 四柱 / 斜撑 / 瓷砖 / 地形）
    │   │   ├── SceneConfig.h      ★ 场景参数外置（scene.ini）
    │   │   ├── SceneLoader.h     ★ 两个 main 共用的加载逻辑
    │   │   ├── HoloOverlay.h     渲染器（深度预通道 + 特征边 + GDI 文字）
    │   │   ├── MockRender.h      32 位预乘 alpha 画布 + 分层窗口
    │   │   ├── ViewOrbit.h       轨道相机（拖拽转视角）
    │   │   ├── EmbreeCompat.h    自写 BVH，替掉 Embree4
    │   │   ├── MockMemory.h      模拟地址空间
    │   │   ├── main_launcher.cpp ★ 启动动画主程序
    │   │   ├── main_mock.cpp     桌面叠层主程序
    │   │   ├── DMALibrary\       影子头（替掉真实 DMA 依赖）
    │   │   └── embree4\          影子头（指向 EmbreeCompat）
    │   ├── visible\Physx.h       原项目：从模拟内存里读 PhysX 结构
    │   ├── util\                 原项目：数据结构 / 可见场景 / 射线
    │   ├── ue4math\              原项目：向量 / 矩阵 / 四元数
    │   └── math\
    ├── build\                    编译中间产物（obj / pdb）
    ├── shots\                    效果图
    └── tools\                    截图、BMP→PNG 等小工具
```

★ 标记的文件是这个工程里新写的；其余来自原 PhysX Raycast Trace 工程，**原样拷贝，未改一行**。

---

## 构建

```
cd /d E:\new-address\3-3D模型\3D
build.cmd            编译两个目标
build.cmd aurora     只编启动动画
build.cmd mock       只编桌面叠层
```

`build.cmd` 自动探测 VS2022 BuildTools/Community/Enterprise 的最新 MSVC 工具集
与 Windows SDK 最高版本；也可用环境变量 `MSVC` / `SDKI` / `SDKL` 手动覆盖路径。

需要：MSVC（14.44+）+ Windows SDK 10.0.26100。

## 场景配置（可选）

复制 `3D\scene.ini.example` 为同目录 `scene.ini`，可在不改源码、不重编译的情况下
调整房间中心、架空高度、柱位/柱粗/梁粗、柱底/斜撑落点、地砖格数与砖缝。缺省值
与内置演示场景一致；删除 `scene.ini` 即回落到默认。

## 天空预设

启动动画支持 `--sky` 选背景气氛：`aurora`（默认绿极光）、`aurora-red`（红极光）、
`dusk`（紫橙黄昏）、`starfield`（纯星空）、`overcast`（灰冷阴天）。

---

## 这一版里做了什么

- 房间改成**架空木构**：4 根柱 + 柱顶圈梁 + 每面一个**倒三角斜撑**，地面抬高 140cm，地形起伏完整保留
- 地板铺 **5×5 瓷地板砖**，砖缝 2cm，缝里露出楼板
- 新增**极光天空**：按真实极光发射谱线配色（557.7nm 黄绿 / 427.8nm 蓝紫 / 630nm 品红），双层帘幕 + 竖直丝缕 + 星点
- 新增**启动动画**外壳：推近入场 → 缓慢环绕 → 淡出，全屏不透明，可跳过
- **场景分色**：木构件（柱/梁/撑）、瓷砖、墙体、动态、地形分别配色，图例随 HUD 显示
- **天空预设**：绿极光 / 红极光 / 黄昏 / 星空 / 阴天五种，`--sky` 切换
- **配置外置**：场景尺寸/柱位/砖数等抽到 `scene.ini`，改场景不必重编译
- **关键帧轨道相机**：入场相机走 Catmull-Rom 关键帧插值；多屏时落到光标所在显示器；竖屏有专用构图（机位抬高、注视点下沉、fov 收紧）
- **启动器外壳**：底部进度线 + 阶段文案 + 加载超时兜底；`launcher.ini` 配置时长/帧率/可跳过/跳过键/天空；默认 30fps 让出加载余量
- **帧序列导出**：`--dump-frames N dir` 一次跑完存 N 张 BMP，供 ffmpeg 合成 mp4/gif
- **深度预通道多线程**：三批网格分块并行写深度，网格很少时自动回退单线程
- **编译脚本自动探测** MSVC 与 SDK 版本，支持环境变量覆盖

---

## 已知限制

1. **软件渲染，帧率不高**。启动动画按 1600×900 渲染再拉伸到屏幕，空闲时约 36~38fps；系统有重负载（比如开着大型游戏）会掉到 20fps 左右。
2. **全屏时有独占全屏应用在前台，启动动画会被盖住**。`WS_EX_TOPMOST` 管不了独占全屏（游戏会绕过 DWM 合成）。正常桌面环境下不受影响。
3. **没有真正的 DMA 数据**。场景全部来自 `MockScene.h` 的合成几何，原工程的 `Offset.h` 里那套偏移是历史版本，接真机需要重新扫描（见 `实现方向.md`）。
4. 极光是**逐像素 CPU 算的**，没有用 GPU。要更高帧率得改成 D3D/OpenGL（见 `实现方向.md`）。

---

## 文档

- 参数、操作、调参位置 → `使用手册.md`
- 设计决策与踩坑记录 → `制作思路.md`
- 后续路线 → `实现方向.md`
