#!/usr/bin/env bash
# 重建立體島的 Blender 模型：assets/island-kit.glb（模型＋烘焙 AO）
# 需要：python3 + bpy（pip install bpy）或 Blender 4.2 以上；Node.js（壓縮用 gltf-transform）
set -e
cd "$(dirname "$0")/.."
RAW="$(mktemp -d)/kit-raw.glb"
if python3 -c "import bpy" 2>/dev/null; then python3 blender/build_island_kit.py "$RAW"; else blender -b -P blender/build_island_kit.py -- "$RAW"; fi
# meshopt 壓縮（three.js 用 MeshoptDecoder 解）；quantization-volume scene＝全部模型共用同一個縮放，描邊粗細才一致
npx -y @gltf-transform/cli@4 meshopt "$RAW" assets/island-kit.glb --quantization-volume scene
ls -la assets/island-kit.glb
