#pragma once

// ============================================================================
// mock/SceneConfig.h  -  演示场景参数外置（scene.ini）
//
// 原来 MockScene.h 把房间尺寸、架空高度、柱位、砖数等常量硬编码在函数体
// 里；这里收进 SceneConfig 结构体，缺省给一份和原场景一致的默认值。
// 可选读取 exe 同目录下的 scene.ini（键值对，# 注释）覆盖，不读文件时
// 行为与原来完全一致。
// ============================================================================

#include <cstdlib>
#include <cstdio>
#include <string>

namespace mockscene
{
    struct SceneConfig
    {
        // 房间中心（世界坐标，Z 向上，单位 cm）
        float roomX = 2000.0f;
        float roomY = -2000.0f;

        float lift        = 140.0f;   // 整体架空高度（地板底面）
        float postX       = 460.0f;  // 柱位相对房间中心
        float postHalfW   = 32.0f;   // 柱截面 half
        float beamHalfW   = 19.0f;   // 梁/撑截面 half
        float postBot     = -80.0f;  // 柱底标高
        float tipZ        = -70.0f;  // 斜撑落地点标高
        int   tileCount   = 5;       // 地砖每边数量
        float tileGap     = 2.0f;     // 砖缝宽
    };

    namespace detail
    {
        inline bool ParseFloat(const char* v, float& out)
        {
            if (!v || !*v) return false;
            out = (float)strtod(v, nullptr);
            return true;
        }
        inline bool ParseInt(const char* v, int& out)
        {
            if (!v || !*v) return false;
            out = (int)strtol(v, nullptr, 10);
            return true;
        }

        inline void ApplyKey(SceneConfig& c, const std::string& k, const std::string& v)
        {
            if (k == "roomX")      ParseFloat(v.c_str(), c.roomX);
            else if (k == "roomY") ParseFloat(v.c_str(), c.roomY);
            else if (k == "lift")  ParseFloat(v.c_str(), c.lift);
            else if (k == "postX") ParseFloat(v.c_str(), c.postX);
            else if (k == "postHalfW") ParseFloat(v.c_str(), c.postHalfW);
            else if (k == "beamHalfW") ParseFloat(v.c_str(), c.beamHalfW);
            else if (k == "postBot")   ParseFloat(v.c_str(), c.postBot);
            else if (k == "tipZ")      ParseFloat(v.c_str(), c.tipZ);
            else if (k == "tileCount") ParseInt(v.c_str(), c.tileCount);
            else if (k == "tileGap")   ParseFloat(v.c_str(), c.tileGap);
        }
    }

    // 从给定路径读 scene.ini；文件不存在或读失败时保留默认值。
    inline SceneConfig LoadConfig(const char* iniPath)
    {
        SceneConfig c;
        if (!iniPath || !*iniPath) return c;

        FILE* f = nullptr;
        if (fopen_s(&f, iniPath, "r") != 0 || !f) return c;

        char line[256];
        while (fgets(line, sizeof(line), f))
        {
            // 去换行
            char* l = line;
            while (*l == ' ' || *l == '\t') ++l;
            if (*l == '#' || *l == '\n' || *l == '\r' || *l == '\0') continue;

            char* eq = strchr(l, '=');
            if (!eq) continue;
            *eq = '\0';
            char* k = l;
            char* v = eq + 1;

            // 去两端空白与行尾注释
            char* vend = v;
            while (*vend && *vend != '\r' && *vend != '\n' && *vend != '#') ++vend;
            *vend = '\0';
            while (*k == ' ' || *k == '\t') ++k;
            while (eq[-1] == ' ' || eq[-1] == '\t') { eq[-1] = '\0'; --eq; }
            while (*v == ' ' || *v == '\t') ++v;
            while (*vend == '\0' && vend > v) { --vend; if (*vend != ' ' && *vend != '\t') break; *vend = '\0'; }

            detail::ApplyKey(c, k, v);
        }
        fclose(f);
        return c;
    }

    // 读取 exe 同目录下的 scene.ini（与 BuildDemo 同源）；找不到时回落到默认值。
    // 供相机轨道等场景相关代码复用同一配置，避免房间中心在多处写死。
    inline SceneConfig LoadConfigNearExe()
    {
        char ini[512];
        if (GetModuleFileNameA(nullptr, ini, sizeof(ini)) > 0)
        {
            char* slash = strrchr(ini, '\\');
            if (slash) { *(slash + 1) = '\0'; strncat_s(ini, sizeof(ini), "scene.ini", _TRUNCATE); }
            else strcpy_s(ini, sizeof(ini), "scene.ini");
            return LoadConfig(ini);
        }
        return SceneConfig();
    }
} // namespace mockscene
