# -*- coding: utf-8 -*-
"""
生成可交互 3D 轨道查看器 viewer.html（同目录 model.json + miramar_tex.png）。
- 几何内嵌为 JSON，避免 file:// 下 fetch GLB 被浏览器拦截。
- 鼠标左键/右键拖拽旋转，滚轮缩放，右键平移，R 复位。
"""
import os, json, base64, trimesh, numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)

# Three.js 版本与 CDN 前缀集中管理，升级库时只改这两处
THREE_VERSION = "0.160.0"
THREE_CDN = f"https://unpkg.com/three@{THREE_VERSION}"

scene = trimesh.load("miramar.obj", process=False)

verts_all = np.vstack([g.vertices for g in scene.geometry.values()])
center = (verts_all.min(0) + verts_all.max(0)) / 2.0
scale = (verts_all.max(0) - verts_all.min(0)).max()

# 纯色组的漫反射色（取自 MTL，与离线预览一致）
SOLID = {
    "wall":  (0.72, 0.68, 0.58),
    "roof":  (0.84, 0.81, 0.70),
    "door":  (0.28, 0.22, 0.16),
    "fence": (0.52, 0.50, 0.44),
}
TEXTURED = {"earth", "rock", "veg"}

groups = []
for name, g in scene.geometry.items():
    v = (g.vertices - center) / scale
    v = v.astype(np.float32)
    # 导出时 trimesh 会做 Z-up -> Y-up；这里统一前置：把高度从 Z 换到 Y
    v_up = np.column_stack([v[:, 0], v[:, 2], v[:, 1]]).astype(np.float32)
    f = np.asarray(g.faces, dtype=np.int32)
    uv = None
    if g.visual.uv is not None:
        uv = g.visual.uv.astype(np.float32)
    grp = {
        "name": name,
        "positions": v_up.reshape(-1).tolist(),
        "indices": f.reshape(-1).tolist(),
        "textured": name in TEXTURED,
    }
    if uv is not None:
        grp["uv"] = uv.reshape(-1).tolist()
    if name in SOLID:
        grp["color"] = SOLID[name]
    groups.append(grp)

model = {"groups": groups}
model_json = json.dumps(model, separators=(",", ":"))
with open("model.json", "w", encoding="utf-8") as fp:
    fp.write(model_json)

print("model.json bytes:", os.path.getsize("model.json"))
print("groups:", [(g["name"], len(g["positions"]) // 3, len(g["indices"]) // 3) for g in groups])

# 贴图 base64 内嵌
with open("miramar_tex.png", "rb") as fp:
    tex_b64 = base64.b64encode(fp.read()).decode("ascii")

HTML = r"""<!doctype html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>3D 模型查看器 · miramar</title>
<style>
  html,body{margin:0;height:100%;overflow:hidden;background:#101418;font-family:system-ui,"Microsoft YaHei",sans-serif}
  #c{display:block;width:100%;height:100%}
  #hud{position:fixed;left:14px;top:12px;color:#e8eef2;background:rgba(20,26,30,.72);
       padding:10px 13px;border-radius:10px;font-size:13px;line-height:1.7;backdrop-filter:blur(6px)}
  #hud b{font-size:14px}
  #hud kbd{background:#2c363d;border-radius:4px;padding:1px 6px;font-size:12px}
  #tip{position:fixed;right:14px;bottom:12px;color:#9fb0ba;font-size:12px;background:rgba(20,26,30,.6);padding:7px 11px;border-radius:8px}
</style>
</head>
<body>
<canvas id="c"></canvas>
<div id="hud"><b>3D 模型 · 可交互</b><br>
左键/右键拖拽：<kbd>旋转</kbd>　滚轮：<kbd>缩放</kbd><br>
Shift+拖拽：<kbd>平移</kbd>　按 <kbd>R</kbd>：复位视角</div>
<div id="tip" id="tip">Three.js 轨道视角 · 模型已内嵌</div>
<script type="importmap">
{"imports":{"three":"__THREE_BUILD__",
"three/addons/":"__THREE_ADDONS__"}}
</script>
<script type="module">
import * as THREE from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';

const MODEL = __MODEL_JSON__;
const TEX = "data:image/png;base64,__TEX_B64__";

const canvas=document.getElementById('c');
const renderer=new THREE.WebGLRenderer({canvas,antialias:true});
renderer.setPixelRatio(Math.min(devicePixelRatio,2));
renderer.setSize(innerWidth,innerHeight);
renderer.shadowMap.enabled=true;
renderer.outputColorSpace=THREE.SRGBColorSpace;

const scene=new THREE.Scene();
scene.background=new THREE.Color(0x101418);
scene.fog=new THREE.Fog(0x101418,4,12);

const camera=new THREE.PerspectiveCamera(50,innerWidth/innerHeight,0.01,100);
camera.position.set(1.4,1.1,1.6);

const controls=new OrbitControls(camera,renderer.domElement);
controls.enableDamping=true;
controls.dampingFactor=0.08;
controls.target.set(0,0,0);

// 灯光
scene.add(new THREE.HemisphereLight(0xcfe6ff,0x5a4a36,1.1));
const sun=new THREE.DirectionalLight(0xfff2dd,1.6);
sun.position.set(2.5,3.5,1.5);
sun.castShadow=true;
scene.add(sun);
const fill=new THREE.DirectionalLight(0x88aacc,0.4);
fill.position.set(-2,1,-2);
scene.add(fill);

const texLoader=new THREE.TextureLoader();
const map=texLoader.load(TEX);
map.colorSpace=THREE.SRGBColorSpace;
map.wrapS=map.wrapT=THREE.RepeatWrapping;

const root=new THREE.Group();
for(const g of MODEL.groups){
  const geo=new THREE.BufferGeometry();
  geo.setAttribute('position',new THREE.Float32BufferAttribute(g.positions,3));
  geo.setIndex(g.indices);
  if(g.uv) geo.setAttribute('uv',new THREE.Float32BufferAttribute(g.uv,2));
  geo.computeVertexNormals();
  let mat;
  if(g.textured){
    mat=new THREE.MeshStandardMaterial({map,roughness:0.95,metalness:0.0});
  }else{
    const c=new THREE.Color(...g.color);
    mat=new THREE.MeshStandardMaterial({color:c,roughness:0.9,metalness:0.0});
  }
  const mesh=new THREE.Mesh(geo,mat);
  mesh.castShadow=mesh.receiveShadow=true;
  root.add(mesh);
}
scene.add(root);

// 地面参考线（浅）
const grid=new THREE.GridHelper(2,20,0x334048,0x222c32);
grid.position.y=-0.35;
scene.add(grid);

addEventListener('keydown',e=>{ if(e.key==='r'||e.key==='R'){controls.reset();} });
addEventListener('resize',()=>{
  camera.aspect=innerWidth/innerHeight;camera.updateProjectionMatrix();
  renderer.setSize(innerWidth,innerHeight);
});
(function loop(){
  requestAnimationFrame(loop);
  controls.update();
  renderer.render(scene,camera);
})();
</script>
</body></html>"""

html = HTML.replace("__MODEL_JSON__", model_json).replace("__TEX_B64__", tex_b64)
html = html.replace("__THREE_BUILD__", f"{THREE_CDN}/build/three.module.js")
html = html.replace("__THREE_ADDONS__", f"{THREE_CDN}/examples/jsm/")
with open("viewer.html", "w", encoding="utf-8") as fp:
    fp.write(html)
print("viewer.html bytes:", os.path.getsize("viewer.html"))
