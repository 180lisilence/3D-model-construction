#pragma once

// ============================================================================
// mock/ObjModel.h  -  OBJ / MTL 加载封装（方向五：OBJ 加载与材质系统统一）
//
// 基于 header-only 的 tinyobjloader（third_party/tinyobjloader，MIT），
// 把 Wavefront OBJ + MTL 解析成与本工程渲染管线对齐的网格结构：
//   verts / indices / uvs / faceMaterial / materials。
//
// 坐标系：本工程世界坐标 Z 向上；map3d 导出的 OBJ 已是 Z-up，这里直映射，
// 不做轴交换。法线（vn）缺失时留空，由渲染侧按需要计算。
//
// 宽路径支持：tinyobj 的文件重载用 char ifstream，在中文路径（如用户名含
// 中文）下打不开。这里走 istream 重载，OBJ/MTL 都用宽字符路径打开，兼容
// 非 ASCII 安装目录。纯 CPU、零第三方运行库。
// ============================================================================

#include "math/math.h"

#include <sys/stat.h>
#include <windows.h>

#include <fstream>
#include <map>
#include <string>
#include <vector>

#include "tiny_obj_loader.h"

namespace objmodel
{
    struct Material
    {
        std::string name;
        float diffuse[3] = { 0.8f, 0.8f, 0.8f };
        std::string diffuseTex;   // map_Kd 贴图文件名（可能为空）
    };

    struct Mesh
    {
        std::vector<Vector3> verts;            // 与 attrib 顶点一一对应
        std::vector<uint32_t> indices;        // 三角面索引（fan 已拆）
        std::vector<Vector2> uvs;              // 与 verts 对齐，缺省 (0,0)
        std::vector<int> faceMaterial;         // 每三角面材质 id（-1 = 无材质）
        std::vector<Material> materials;
        bool valid = false;
        std::string err;
    };

    // 从宽字符路径转 UTF-8 std::string（兼容中文路径）。
    inline std::string Narrow(const std::wstring& w)
    {
        if (w.empty()) return std::string();
        int n = WideCharToMultiByte(CP_UTF8, 0, w.c_str(), (int)w.size(), nullptr, 0, nullptr, nullptr);
        std::string s(n, '\0');
        WideCharToMultiByte(CP_UTF8, 0, w.c_str(), (int)w.size(), &s[0], n, nullptr, nullptr);
        return s;
    }

    // 取 exe 所在目录（宽字符）。
    inline std::wstring ExeDirW()
    {
        wchar_t exe[MAX_PATH] = { 0 };
        GetModuleFileNameW(nullptr, exe, MAX_PATH);
        std::wstring p = exe;
        size_t slash = p.find_last_of(L"\\/");
        return (slash == std::wstring::npos) ? L"." : p.substr(0, slash);
    }

    // 从宽路径提取其所在目录（含结尾分隔符）。
    inline std::wstring DirOfW(const std::wstring& path)
    {
        size_t slash = path.find_last_of(L"\\/");
        return (slash == std::wstring::npos) ? std::wstring() : path.substr(0, slash + 1);
    }

    // 在 exe 目录候选位置里找模型文件；找到返回存在的宽路径，否则空串。
    // 候选：exe 平铺 / exe/map3d/ / exe/../map3d/（开发期 3D/ 下运行）。
    inline std::wstring ResolveModelPathW(const char* modelName)
    {
        if (!modelName || !*modelName) return std::wstring();

        std::wstring dir = ExeDirW();
        std::wstring wname(modelName, modelName + strlen(modelName));

        std::wstring candidates[3] = {
            dir + L"\\" + wname,
            dir + L"\\map3d\\" + wname,
            dir + L"\\..\\map3d\\" + wname,
        };

        struct _stat64 st;
        for (const auto& c : candidates)
        {
            if (_wstat64(c.c_str(), &st) == 0)
            {
                return c;
            }
        }
        return std::wstring();
    }

    // 宽路径 MTL reader：复刻 MaterialFileReader，但用宽字符路径打开流，
    // 绕开 tinyobj 内部 char ifstream 的中文路径问题。
    class WideMtlReader : public tinyobj::MaterialReader
    {
    public:
        explicit WideMtlReader(const std::wstring& baseDir) : baseDir_(baseDir) {}

        bool operator()(const std::string& matId,
                       std::vector<tinyobj::material_t>* materials,
                       std::map<std::string, int>* matMap,
                       std::string* warn, std::string* err) override
        {
            // matId 是 MTL 文件名（ASCII），逐字符转宽即可。
            std::wstring wmatId(matId.begin(), matId.end());
            std::wstring wpath = baseDir_ + wmatId;

            std::ifstream matIStream(wpath.c_str());
            if (!matIStream)
            {
                if (warn) *warn += "Material file not found: " + matId;
                return false;
            }
            tinyobj::LoadMtl(matMap, materials, &matIStream, warn, err);
            return true;
        }

    private:
        std::wstring baseDir_;
    };

    // 解析宽路径 OBJ/MTL。返回 Mesh，valid 表示成功。
    inline Mesh Load(const std::wstring& wpath)
    {
        Mesh out;

        tinyobj::attrib_t attrib;
        std::vector<tinyobj::shape_t> shapes;
        std::vector<tinyobj::material_t> materials;
        std::string warn, err;

        std::ifstream ifs(wpath.c_str());
        if (!ifs)
        {
            out.err = "Cannot open file [" + Narrow(wpath) + "]";
            return out;
        }

        WideMtlReader reader(DirOfW(wpath));
        bool ok = tinyobj::LoadObj(&attrib, &shapes, &materials, &warn, &err,
                                   &ifs, &reader, true);
        if (!ok)
        {
            out.err = err.empty() ? "tinyobj::LoadObj 失败" : err;
            return out;
        }
        if (attrib.vertices.empty())
        {
            out.err = "OBJ 顶点为空";
            return out;
        }

        // 材质转换
        for (const auto& m : materials)
        {
            Material mm;
            mm.name = m.name;
            mm.diffuse[0] = m.diffuse[0];
            mm.diffuse[1] = m.diffuse[1];
            mm.diffuse[2] = m.diffuse[2];
            mm.diffuseTex = m.diffuse_texname;
            out.materials.push_back(std::move(mm));
        }

        // 顶点（直映射，Z-up）
        const size_t vertCount = attrib.vertices.size() / 3;
        out.verts.reserve(vertCount);
        for (size_t i = 0; i < vertCount; ++i)
        {
            out.verts.emplace_back(
                attrib.vertices[3 * i + 0],
                attrib.vertices[3 * i + 1],
                attrib.vertices[3 * i + 2]);
        }

        // UV：按顶点索引填；缺失的 texcoord 留 (0,0)
        out.uvs.assign(vertCount, Vector2(0.0f, 0.0f));
        const size_t tcCount = attrib.texcoords.size() / 2;
        for (const auto& shape : shapes)
        {
            for (const auto& idx : shape.mesh.indices)
            {
                if (idx.texcoord_index >= 0 && (size_t)idx.texcoord_index < tcCount)
                {
                    out.uvs[(size_t)idx.vertex_index] = Vector2(
                        attrib.texcoords[2 * idx.texcoord_index + 0],
                        attrib.texcoords[2 * idx.texcoord_index + 1]);
                }
            }
        }

        // 面：四边形 / 多边形统一 fan 拆成三角形（triangulate=true 时库已拆）
        for (const auto& shape : shapes)
        {
            const auto& mesh = shape.mesh;
            size_t faceStart = 0;
            for (size_t i = 0; i < mesh.num_face_vertices.size(); ++i)
            {
                int nfv = mesh.num_face_vertices[i];
                int matId = (i < mesh.material_ids.size()) ? mesh.material_ids[i] : -1;
                if (nfv < 3)
                {
                    faceStart += (size_t)nfv;
                    continue;
                }
                for (int k = 1; k + 1 < nfv; ++k)
                {
                    out.indices.push_back((uint32_t)mesh.indices[faceStart].vertex_index);
                    out.indices.push_back((uint32_t)mesh.indices[faceStart + k].vertex_index);
                    out.indices.push_back((uint32_t)mesh.indices[faceStart + k + 1].vertex_index);
                    out.faceMaterial.push_back(matId);
                }
                faceStart += (size_t)nfv;
            }
        }

        if (out.indices.empty())
        {
            out.err = "OBJ 三角形为空";
            return out;
        }

        out.valid = true;
        if (!warn.empty()) out.err = warn;   // 警告不阻断加载
        return out;
    }
} // namespace objmodel
