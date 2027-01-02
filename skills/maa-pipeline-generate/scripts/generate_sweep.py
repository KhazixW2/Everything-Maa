"""
maa-pipeline-generate ROI Sweep 测试工具。

用法:
    python generate_sweep.py <target_text> <box> [expands] --screen-width W --screen-height H
    python generate_sweep.py "角色" "46,1248,50,30" --screen-width 720 --screen-height 1280
    python generate_sweep.py "角色" "46,1248,50,30" 0,5,10,15,20,25,30,50,100 --screen-width 720 --screen-height 1280

输出:
    在 generate_sweep/sweep_<text>_<fingerprint>.json 生成测试 pipeline
    打印每条 expand 的 ROI 范围
    然后用 run_pipeline 逐个测试（手动）
"""

import argparse
import hashlib
import os
import re
import sys
import json
import tempfile
from pathlib import Path

from project_paths import find_project_root


def get_screen_size(width: int | None, height: int | None) -> tuple[int, int] | None:
    """Read a positive explicit size (CLI > SCREEN_SIZE > split env), or None."""

    def validate(w: int, h: int) -> tuple[int, int]:
        if type(w) is not int or type(h) is not int or w <= 0 or h <= 0:
            raise ValueError("屏幕宽高必须为正整数")
        return w, h

    if width is not None or height is not None:
        if width is None or height is None:
            raise ValueError("必须同时提供 --screen-width 和 --screen-height")
        return validate(width, height)

    env_size = os.getenv("SCREEN_SIZE")
    if env_size is not None:
        parts = env_size.lower().strip().split("x")
        if len(parts) != 2:
            raise ValueError("SCREEN_SIZE 必须为 WxH 格式，宽高均为正整数")
        try:
            return validate(int(parts[0]), int(parts[1]))
        except ValueError as exc:
            raise ValueError("SCREEN_SIZE 必须为 WxH 格式，宽高均为正整数") from exc

    env_w = os.getenv("SCREEN_WIDTH")
    env_h = os.getenv("SCREEN_HEIGHT")
    if env_w is not None or env_h is not None:
        if env_w is None or env_h is None:
            raise ValueError("必须同时设置 SCREEN_WIDTH 和 SCREEN_HEIGHT")
        try:
            return validate(int(env_w), int(env_h))
        except ValueError as exc:
            raise ValueError("SCREEN_WIDTH 和 SCREEN_HEIGHT 必须为正整数") from exc

    return None

def sanitize_filename(name: str) -> str:
    safe = re.sub(r"[\\/]+", "_", name)
    safe = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff _\-]+", "_", safe)
    return safe.strip("_ ") or "target_text"


def sweep_filename(target_text: str, box: tuple[int, int, int, int],
                   expands: list[int], screen_w: int, screen_h: int) -> str:
    """Use unsanitized input for identity; the bounded readable prefix is only a hint."""
    identity = json.dumps([target_text, box, [screen_w, screen_h], expands],
                          ensure_ascii=True, separators=(",", ":"))
    fingerprint = hashlib.sha256(identity.encode("ascii")).hexdigest()
    return f"sweep_{sanitize_filename(target_text)[:24]}_{fingerprint}.json"


def parse_expands(arg: str) -> list[int]:
    """解析 '0,5,10,20' 字符串为 [0, 5, 10, 20]"""
    return [int(x.strip()) for x in arg.split(",")]


def parse_box(arg: str) -> tuple[int, int, int, int]:
    """解析 'x,y,w,h' 字符串为 (x, y, w, h) 元组"""
    parts = [int(x.strip()) for x in arg.split(",")]
    if len(parts) != 4:
        raise ValueError(f"box 格式错误: {arg}，应为 'x,y,w,h'")
    return tuple(parts)


def compute_roi(box, expand, screen_w: int, screen_h: int) -> list[int]:
    """Expand the observed box and clamp all four edges to controller bounds."""
    x, y, w, h = box
    if screen_w <= 0 or screen_h <= 0 or w <= 0 or h <= 0 or expand < 0:
        raise ValueError("屏幕尺寸和 box 宽高必须为正数，expand 不能为负数")
    if x >= screen_w or y >= screen_h or x + w <= 0 or y + h <= 0:
        raise ValueError("box 不在当前 controller 坐标范围内，请确认基准尺寸")
    left = max(0, x - expand)
    top = max(0, y - expand)
    right = min(screen_w, x + w + expand)
    bottom = min(screen_h, y + h + expand)
    return [left, top, right - left, bottom - top]

def make_sweep_pipeline(
    target_text: str,
    box: tuple[int, int, int, int],
    expands: list[int],
    output_path: str,
    screen_w: int,
    screen_h: int,
) -> dict:
    """生成 ROI sweep 测试 pipeline"""
    nodes = {}
    for e in expands:
        roi = compute_roi(box, e, screen_w, screen_h)
        node_name = f"Sweep_{target_text}_e{e}"
        nodes[node_name] = {
            "recognition": "OCR",
            "expected": [target_text],
            "roi": roi,
            "action": "DoNothing",  # 只测识别，不点
            "post_delay": 100,
            "timeout": 2000,
        }
    # Publish only a complete JSON document, preserving the previous same-input
    # artifact if serialization or replacement fails. Close before replace on Windows.
    path = Path(output_path)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=".sweep-", suffix=".tmp", delete=False) as f:
            temp_path = Path(f.name)
            json.dump(nodes, f, ensure_ascii=False, indent=2)
        os.replace(temp_path, path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return nodes


def main():
    parser = argparse.ArgumentParser(description="生成多个 ROI expand 变体用于实机识别测试")
    parser.add_argument("target_text")
    parser.add_argument("box")
    parser.add_argument("expands", nargs="?", default="0,5,10,15,20,25,30,50,100")
    parser.add_argument("--screen-width", type=int, default=None)
    parser.add_argument("--screen-height", type=int, default=None)
    args = parser.parse_args()

    target_text = args.target_text
    try:
        box = parse_box(args.box)
        expands = parse_expands(args.expands)
        size = get_screen_size(args.screen_width, args.screen_height)
    except ValueError as exc:
        parser.error(str(exc))
    if size is None:
        parser.error(
            "必须用 --screen-width/--screen-height 或 SCREEN_SIZE / SCREEN_WIDTH + SCREEN_HEIGHT 提供当前基准尺寸；"
            "不要在横竖屏未知时假设 720x1280"
        )
    screen_w, screen_h = size
    # Validate every ROI before creating the output directory or touching files.
    try:
        for expand in expands:
            compute_roi(box, expand, screen_w, screen_h)
    except ValueError as exc:
        parser.error(str(exc))
    PROJECT_ROOT = find_project_root()

    output_dir = PROJECT_ROOT / "generate_sweep"
    output_dir.mkdir(exist_ok=True)
    output_path = output_dir / sweep_filename(target_text, box, expands, screen_w, screen_h)

    nodes = make_sweep_pipeline(target_text, box, expands, str(output_path), screen_w, screen_h)

    print(f"生成 sweep pipeline: {output_path}")
    print(f"目标文字: {target_text}")
    print(f"原始 box: {box}")
    print(f"测试 expand: {expands}")
    print()
    print("ROI 范围预览:")
    for name, node in nodes.items():
        print(f"  {name}: roi={node['roi']}")

    print()
    print("=" * 60)
    print("下一步: 用 run_pipeline 逐个测试 (action: DoNothing)")
    sample_expand = 20 if 20 in expands else expands[0]
    sample_entry = f"Sweep_{target_text}_e{sample_expand}"
    print(f"  run_pipeline(pipeline_path={str(output_path)!r}, entry={sample_entry!r}, ...)")
    print()
    print("测试后选最佳 expand, 然后从项目根目录运行:")
    generate_node = Path(__file__).resolve().with_name("generate_node.py")
    print(f'  python "{generate_node}" "{target_text}" <NodeName> <target_pipeline> --expand <best> --overwrite')


if __name__ == "__main__":
    # CLI output includes OCR text and paths; pipes on Windows may use a
    # legacy code page that cannot encode them (even after JSON is written).
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    main()
