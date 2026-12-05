# 3D模型构建（com.yunlu.model3d）

一套**纯 CPU、零外部依赖**的 3D 工程，包含两条并行主线：

1. **桌面端软光栅应用**（`3D/`）：自写 CPU 软件光栅器，跑两个外壳——极光启动动画、桌面透明叠层可交互场景。
2. **地图沙盘建模管线**（`map3d/`）：从一张正交俯视地图截图，还原成带地形起伏与建筑体块的标准 OBJ 3D 模型，附多视角预览与校验工具。

> 市场身份：编号 15，包名 `com.yunlu.model3d`，中文名「3D模型构建」，平台 PC，分类工具，标签 3D / 渲染 / 地图，开发者 云麓。

---

## 一、快速开始

### 1. 桌面端两个 exe（编译产物，不在源码库内）

| 程序 | 形态 | 用途 |
|---|---|---|
| `3D/AuroraLauncher.exe` | 不透明全屏窗口 | 启动动画：极光天空 + 架空木构场景，播完自动退出 |
| `3D/PhysxPUBGMock.exe` | 透明穿透窗口（叠桌面） | 桌面叠层：实时渲染 + 鼠标转视角 + 射线命中 |

两个 exe 共用同一份场景与渲染管线，区别只在窗口外壳和是否播放极光。

- **看启动动画**：双击 `3D/AuroraLauncher.exe`，全屏播 9 秒，`ESC` / `空格` / 左键跳过。
- **看桌面叠层**：双击 `3D/PhysxPUBGMock.exe`，按住**鼠标中键**拖动转视角，`F8` 退出。

### 2. 地图模型重建（Python）

```bash
cd map3d
python build_map3d.py          # 默认参数重新生成 miramar.obj / .mtl / 贴图
python render_preview.py all   # 出俯视 / 透视 / 等轴测预览图
python validate_obj.py         # 校验 OBJ 索引、退化面、法线朝向、包围盒
```

导入 Blender / Unity / UE：`File > Import > Wavefront (.obj)`，OBJ + MTL + PNG 三件套放同一目录，单位 Metric，导入即为米制尺寸。

---

## 二、目录结构

```
3-3D模型/
├── README.md                 本文件（工程总览）
├── 开发记录.md               版本演进、修复与踩坑时间线
├── 后期方向展望.md            短中长期路线、技术债与明确不做的事
├── AI开发对话总结记录.md       多轮 AI 协作的诉求、分歧与结论归档
├── version.properties         版本台账（发版 / 打包脚本读取）
├── tools/
│   └── build_release.py       PC 包打包脚本
├── 3D/                       桌面端软光栅应用（C++）
│   ├── build.cmd              编译脚本（自动探测 MSVC / SDK）
│   ├── start_launcher.cmd     启动动画带参模板
│   ├── start_overlay.cmd      桌面叠层带参模板
│   ├── scene.ini.example      场景配置样例
│   ├── launcher.ini.example   启动动画配置样例
│   ├── core/
│   │   ├── mock/             ★ 本工程新写：场景 / 渲染 / 相机 / 两个 main
│   │   ├── visible/          原工程：从模拟内存读 PhysX 结构
│   │   ├── util/             原工程：数据结构 / 可见场景 / 射线
│   │   ├── ue4math/          原工程：向量 / 矩阵 / 四元数
│   │   └── math/
│   └── tools/                截图、BMP→PNG 等小工具
└── map3d/                    地图沙盘建模管线（Python / PIL）
    ├── build_map3d.py        主建模脚本（网格标定 / 高度场 / 建筑挤出 / 导出 OBJ）
    ├── render_preview.py      手写软光栅预览渲染（俯视 / 透视 / 等轴测 / 强立体斜视）
    ├── validate_obj.py         OBJ 合法性校验
    ├── check_boxes.py         建筑检测框叠回原图核对
    ├── make_compare.py        四联对比图
    ├── tool_calibrate.py      网格标定与亮度分布统计
    ├── build_viewer.py        模型 → 内嵌几何 JSON 的查看器生成脚本
    └── export_glb.py          GLB 导出脚本
```

★ 标记为工程内新写；`visible/` `util/` `ue4math/` `math/` 来自原 PhysX Raycast Trace 工程，原样拷贝未改。

---

## 三、构建

### 桌面端（需要 MSVC 14.44+ 与 Windows SDK 10.0.26100）

```bat
cd /d E:\new-address\3-3D模型\3D
build.cmd            编译两个目标
build.cmd aurora     只编启动动画
build.cmd mock       只编桌面叠层
```

`build.cmd` 自动探测 VS2022 BuildTools / Community / Enterprise 的最新 MSVC 工具集与最高版本 SDK；也可用环境变量 `MSVC` / `SDKI` / `SDKL` 手动覆盖路径。

### 地图建模（Python，纯 PIL，不依赖 numpy）

```bash
python build_map3d.py --auto-grid --auto-roi   自动标定网格 + 全图连通域检测
python build_map3d.py --decimate 2             自适应减面，顶点降到约 1/4
python build_map3d.py --step 2                  地形更精细（步长 2px）
python build_map3d.py --src 其他截图.png        换输入图
```

可调常量集中在 `build_map3d.py` 顶部：网格间距、屋顶亮度 / 饱和度判据、大 / 中尺度起伏强度、建筑高宽比与上下限、四坡顶脊高比例、聚落 ROI。

---

## 四、核心能力

### 桌面端软光栅管线

```
清透明画布 →（启动动画：极光 + 深空不透明底）
→ 深度预通道（半分辨率，1/z 最大保留，可分块多线程）
→ 面填充（半透明，体积感）
→ 特征边（硬边折痕 / 边界 + 软边同面剖分，软边仅地形）
→ HUD（GDI 抗锯齿文字，仅叠层版）
→ Present（UpdateLayeredWindow + 全局 alpha）
```

- 相机：轨道相机（拖拽转视角），启动动画走 Catmull-Rom 关键帧轨道；多屏落光标所在屏，竖屏有专用构图。
- 场景：架空木构（4 柱 + 圈梁 + 四面倒三角斜撑）、5×5 瓷砖、地形起伏；按木 / 瓷砖 / 墙 / 动态 / 地形分色。
- 极光：按真实发射谱线配色（557.7nm 黄绿 / 427.8nm 蓝紫 / 630nm 品红），双层帘幕 + 竖直丝缕 + 星点；五种天空预设。
- 配置外置：场景尺寸 / 柱位 / 砖数走 `scene.ini`，动画时长 / 帧率 / 跳过键 / 天空走 `launcher.ini`，缺省回落到内置默认。

### 地图沙盘建模原理

从一张俯视图恢复 3D，分三步：

1. **平面位置**：地图参考网格逐列 / 逐行求平均灰度定位网格线，间距零误差标定出像素→米比例尺。
2. **高度**：亮度当海拔代理，拆大尺度模糊（丘陵起伏）与中尺度减大尺度（沟壑 / 干河床凹沟）两个尺度叠加。
3. **建筑**：亮度 + 饱和度双判据排除暗地面与纯中性灰 UI 图标；bbox 挤出成盒体，顶部四坡，底部多延伸防坡地露缝；房基按外围一圈地形中位数压平，保证坐平。

模型分组：`terrain`（带 UV 与贴图）、`buildings_wall / roof / detail / annex / wallfence`；材质 `earth / rock / veg / wall / roof / door / fence`。

---

## 五、已知限制

1. **纯 CPU 软件渲染，帧率不高**。启动动画 1600×900 渲染再拉伸，空闲约 36~38fps，系统重负载会掉到 20fps 左右。
2. **无真实 DMA 数据**：桌面端场景全部来自 `MockScene.h` 合成几何；原工程偏移为历史版本，接真机需重新扫描。
3. **地图模型是灰盒**：门窗为贴墙暗面片，无真实凹槽；相邻连片房屋可能残留合并块；地形按顶点灰度多数投票粗分三材质。
4. **地图输入必须是正交俯视图**：斜视 / 透视 / 带旋转截图会让网格检测失准。
5. **高度为定性近似**：亮度推高程，不是真实 DEM；建筑高度按宽度比例推定；被图边裁切的聚落只含可见部分。

---

## 六、文档索引

| 文档 | 内容 |
|---|---|
| `开发记录.md` | 版本提交时间线、地图建模逐项修复、桌面端演进与踩坑清单 |
| `后期方向展望.md` | 短期 / 中期 / 长期路线、技术债、明确不做的事 |
| `AI开发对话总结记录.md` | 多轮协作中的诉求演变、被否决方案与最终结论 |

命令行参数、操作与调参位置见代码内注释与各脚本顶部常量；`3D/tools/` 下为截图与格式转换小工具。

