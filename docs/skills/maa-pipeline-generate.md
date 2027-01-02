# Maa Pipeline Generate

本目录包含 MaaFramework pipeline OCR 节点生成工具。

## 包含内容

- `scripts/generate_node.py`: 生成单个 OCR 节点并合并到目标 pipeline 文件
- `scripts/generate_sweep.py`: 批量生成不同 expand 值的 sweep pipeline，辅助选择最佳 ROI
- `SKILL.md`: skill 说明文档
- `adapters/maahub/skills/maa-pipeline-generate.json`: MaaHub 发布元信息

## 使用方法

### 生成单个节点

```bash
python "<skill-dir>/scripts/generate_node.py" "目标文字" NodeName resource/base/pipeline/main.json --expand 20 --overwrite
```

### 扫描 expand 值

```bash
python "<skill-dir>/scripts/generate_sweep.py" "目标文字" "x,y,w,h" 0,5,10,15,20,25,30 --screen-width 1280 --screen-height 720
```

## 说明

- `generate_node.py` 根据真实 OCR 结果生成节点并原子写入项目文件。优先 CLI / `SCREEN_SIZE` / `SCREEN_WIDTH` + `SCREEN_HEIGHT`，否则用 MaaMCP v1.4.0 的同帧 OCR metadata `coordinate_size`，不额外查询尺寸；v1.3.1 保留 OCR 前后尺寸尽力校验。支持同帧 API 却无效时停止，不降级。请在运行脚本的 Python 解释器中升级 `python -m pip install --upgrade "maa-mcp>=1.4.0"`，而不是只升级隔离的 MCP server。显式尺寸始终优先，但必须匹配 OCR box；禁止使用缩放后的 `image_size`。
- `generate_sweep.py` 生成一个 sweep pipeline，用于通过 run_pipeline 验证不同 expand 值的效果；必须提供实际坐标尺寸，例中 1280×720 仅为 16:9 横屏示例。输出路径包含原始文字、box、尺寸及有序 expand 列表的指纹；不同输入保留独立文件，同一输入原子更新。以 CLI 打印的路径及节点名为准。
- 生成的 Click 节点不写死 `target`，由 MaaFramework 点击识别框中心；非文字元素用截图裁剪 + TemplateMatch。
- UI 流程尚未探明时先回到 `maa-workflow-build` 的 EXPLORE 阶段实测，再据此生成节点。
- 目标 pipeline 支持项目相对路径和项目内绝对路径；仅允许主 Interface 声明资源的 `pipeline/` 子目录内的 JSON/JSONC。拒绝外部目标、符号链接和非法文件；原子更新并仅在成功后打印真实路径。JSONC 注释及格式不保留，其他节点的值保留；MaaMCP 自身暂存目录用单独的 load/save 工具。
