#pragma once
// ============================================================================
// [归档参考 · 当前未接入构建] 2026-12-27 分层梳理标注：
// 游戏模块偏移常量集合，全工程无 #include 引用（当前内存读取走 DMALibrary/
// MockMemory 与 Physx.h 内联偏移）。保留作为逆向参考数据，勿在新代码中直接
// 依赖；后续若恢复偏移表，应迁移到独立的 platform/offsets 模块并由配置注入。
// ============================================================================
#include <cstddef>
#include <cstdint>

namespace Offset {
    constexpr ptrdiff_t XenuineDecrypt = 0xE874628;
    constexpr ptrdiff_t UWorld = 0x102dcb68;
    constexpr ptrdiff_t GameInstance = 0x160;
    constexpr ptrdiff_t LocalPlayer = 0x38;
    constexpr ptrdiff_t PlayerController = 0x30;
    constexpr ptrdiff_t PlayerCameraManager = 0x4c0;
    constexpr ptrdiff_t CameraCacheLocation = 0xa60;
    constexpr ptrdiff_t CameraCacheRotation = 0x4d4;
    constexpr ptrdiff_t CameraCacheFOV = 0xa6c;
    constexpr ptrdiff_t WorldToMap = 0x9b4;

    constexpr uint64_t Physx = 0xFD07848;
}

