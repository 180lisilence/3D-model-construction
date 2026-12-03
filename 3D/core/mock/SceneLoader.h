#pragma once

// ============================================================================
// mock/SceneLoader.h  -  两个 main 共用的场景装载 / 逐帧加载状态
//
// main_mock.cpp（桌面叠层）和 main_launcher.cpp（启动动画）原先各抄了一份：
//   1. BuildDemo 之后填 FGameData、建三个 VisibleScene
//   2. HeightFieldFilter 谓词 + 地形一次性加载
//   3. 逐帧差值缓存（staticCache / dynamicCache / ptrCache ...）
// 这里把它们抽到一处，避免两边各改一遍漏掉一边。
// ============================================================================

#include "mock/MockScene.h"
#include "util/Data.h"
#include "util/VisibleScene.h"
#include "visible/Physx.h"

#include <set>
#include <unordered_map>

namespace sceneloader
{
    // 原版 RefreshDynamicLoadHeightField 里的过滤谓词，逐字照抄。
    // 不能直接调那个函数：它有 `if (newObjects.size() < 1500) return {}`
    // 的硬闸门，小场景永远进不去。
    inline bool HeightFieldFilter(const physx::ShapeDataT& shape_data)
    {
        PxGeometryType type = shape_data.mType;
        if (type == PxGeometryType::eHEIGHTFIELD)
        {
            physx::PxHeightFieldGeometryT field_geometry = (physx::PxHeightFieldGeometryT&)shape_data.Shape.GetGeometry();
            if (field_geometry.RowScale != 100.f) return true;   // 模糊 heightfield 丢掉
            return false;                                        // RowScale==100 才是真地形
        }
        return true;
    }

    // 逐帧加载用的差值缓存（对应原版加载器的 in-scene / cache / remove 集合）。
    struct SceneState
    {
        uint32_t lastTimestamp = 0;
        std::unordered_map<PrunerPayload, PxTransformT, PrunerPayloadHash> staticCache;
        std::unordered_map<PrunerPayload, PxTransformT, PrunerPayloadHash> dynamicCache;
        std::unordered_map<PrunerPayload, uint64_t, PrunerPayloadHash> ptrCache;
        std::unordered_map<PrunerPayload, uint64_t, PrunerPayloadHash> alwaysCheckShape;
        std::set<PrunerPayload> staticInScene;
        std::set<PrunerPayload> dynamicInScene;
        std::set<PrunerPayload> staticRemove;
        std::set<PrunerPayload> dynamicRemove;
    };

    // 把 DemoScene 挂到全局 GameData 上，并构造三个可见场景（地形 / 静态 / 动态）。
    // 调用方负责 delete 场景（进程退出时随全局释放即可）。
    inline void AttachDemo(const mockscene::DemoScene& demo)
    {
        GameData.PhysxInstancePtr  = demo.physxInstance;
        GameData.WorldOriginLocation = FVector(0, 0, 0);
        GameData.LoadRadius        = 5000.0f;
        GameData.PhysxRefreshLimit = 0;

        GameData.DynamicLoadScene  = new Physics::VisibleScene<PrunerPayload, PrunerPayloadHash>(Physics::prunerPayloadExtractor);
        GameData.DynamicRigidScene = new Physics::VisibleScene<PrunerPayload, PrunerPayloadHash>(Physics::prunerPayloadExtractor);
        GameData.HeightFieldScene   = new Physics::VisibleScene<uint64_t, Int64Hash>(Physics::int64Extractor);
    }

    // 地形一次性加载到 HeightFieldScene。返回地形网格（供统计 / 诊断）。
    inline std::vector<TriangleMeshData> LoadHeightField(const mockscene::DemoScene& demo)
    {
        std::vector<PrunerPayload> objects = demo.staticObjects;
        auto hfMeshes = physx::GetMeshData(objects, HeightFieldFilter, false);
        GameData.HeightFieldScene->UpdateMesh(hfMeshes, {});
        return hfMeshes;
    }
} // namespace sceneloader
