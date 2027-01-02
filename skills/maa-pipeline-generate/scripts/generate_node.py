"""
maa-pipeline-generate: 自动生成 OCR 文本节点并合并到指定 pipeline。

3 步工作流:
1. 连接 ADB 设备
2. 直接 ocr() 拿目标文字 box + score + 算 ROI
3. 合并到目标 pipeline

用法:
    python generate_node.py <target_text> <node_name> <pipeline_file>
    [--action ACTION] [--expand N] [--overwrite]
"""

import argparse
import inspect
import json
import os
import sys
import tempfile
import stat
from pathlib import Path

from project_paths import find_project_root, resolve_pipeline_path, _load_json

# Windows GBK 编码下 emoji/特殊字符报错 → 强制 UTF-8
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass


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

def screen_size_from_metadata(metadata: object) -> tuple[int, int] | None:
    """Read the full controller coordinate size returned by MaaMCP metadata."""
    if not isinstance(metadata, dict):
        return None
    size = metadata.get("coordinate_size")
    if (
        isinstance(size, (list, tuple))
        and len(size) == 2
        and all(
            isinstance(value, int)
            and not isinstance(value, bool)
            and value > 0
            for value in size
        )
    ):
        return int(size[0]), int(size[1])
    return None


def controller_screen_size(controller_id) -> tuple[int, int]:
    """Read a separate capture (legacy best-effort coordinate check only)."""
    from maa_mcp.vision import screencap

    try:
        metadata = getattr(screencap, "fn", screencap)(controller_id, include_metadata=True)
    except Exception as exc:
        raise RuntimeError(f"读取 controller 截图尺寸失败: {exc}") from exc
    size = screen_size_from_metadata(metadata)
    if size is None:
        raise RuntimeError(
            "无法从 controller metadata 获取基准尺寸；请显式传入 "
            "--screen-width/--screen-height 或设置 SCREEN_SIZE"
        )
    return size


def _val(r, key):
    """兼容 OCRResult 对象 (r.text) 和 dict (r['text'])。"""
    return getattr(r, key, None) if hasattr(r, key) else r[key]


def connect_device():
    from maa_mcp.adb import find_adb_device_list, connect_adb_device
    devices = getattr(find_adb_device_list, "fn", find_adb_device_list)()
    if not devices:
        raise RuntimeError("未找到 ADB 设备，请启动模拟器或打开 USB 调试")
    if len(devices) > 1:
        print(f"发现 {len(devices)} 个设备，使用第一个: {devices[0]}")
    ctrl = getattr(connect_adb_device, "fn", connect_adb_device)(devices[0])
    if not ctrl:
        raise RuntimeError(f"设备连接失败: {devices[0]}")
    return ctrl


def _ocr_supports_metadata(ocr):
    """Do not interpret an OCR execution error as an unsupported parameter."""
    try:
        parameter = inspect.signature(ocr).parameters.get("include_metadata")
    except (TypeError, ValueError):
        return False
    return parameter is not None and parameter.kind in (
        inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY,
    )


def find_target_box(controller_id, target_text, explicit_size=None):
    """Return box, score and full-frame size from one OCR observation if supported."""
    from maa_mcp.vision import ocr
    from maa_mcp.download import check_and_download_ocr

    call_ocr = getattr(ocr, "fn", ocr)
    supports_metadata = _ocr_supports_metadata(call_ocr)

    def recognize():
        if supports_metadata:
            return call_ocr(controller_id, include_metadata=True), None
        # Old providers cannot give same-frame identity. Bracket the successful
        # OCR attempt with independent captures (best effort, not a proof).
        before = controller_screen_size(controller_id) if explicit_size is None else None
        return call_ocr(controller_id), before

    results, before = recognize()
    if isinstance(results, str) and "OCR 模型文件不存在" in results:
        print("OCR 模型不存在，开始下载...")
        getattr(check_and_download_ocr, "fn", check_and_download_ocr)()
        results, before = recognize()
    if isinstance(results, str):
        raise RuntimeError(f"OCR 失败: {results}")

    if supports_metadata:
        size = screen_size_from_metadata(results)
        if size is None:
            raise RuntimeError("OCR 返回无效 coordinate_size，无法确认识别帧尺寸")
        results = results.get("results")
    else:
        size = explicit_size
        if explicit_size is None:
            size = before
            if controller_screen_size(controller_id) != before:
                raise RuntimeError(
                    "OCR 前后 controller 坐标尺寸发生变化，OCR box 与基准尺寸可能来自不同屏幕；"
                    "请恢复目标画面后重试，或显式传入 --screen-width/--screen-height"
                )
    if not isinstance(results, (list, tuple)):
        raise RuntimeError("OCR 失败: 未返回有效的识别结果列表")
    # User-selected coordinates remain authoritative (must match the OCR box).
    size = explicit_size or size

    matched = [r for r in results if target_text in (_val(r, "text") or "")]
    if not matched:
        raise RuntimeError(
            f"OCR 未在屏幕找到 '{target_text}'\n"
            f"请确认游戏窗口在前台，且该文字当前可见"
        )

    # 多匹配提示
    if len(matched) > 1:
        sorted_m = sorted(matched, key=lambda r: _val(r, "score"), reverse=True)
        diff = _val(sorted_m[0], "score") - _val(sorted_m[1], "score")
        if diff < 0.05:
            print(f"[WARN] 多个候选 score 接近 (差 {diff:.3f} < 0.05):")
            for i, r in enumerate(sorted_m):
                box = _val(r, "box")
                print(f"  [{i}] box={list(box)}, score={_val(r, 'score'):.3f}, text='{_val(r, 'text')}'")
            print("自动选 score 最高的")
        else:
            print(f"找到 {len(matched)} 个候选，自动选 score 最高的")

    best = max(matched, key=lambda r: _val(r, "score"))
    return list(_val(best, "box")), _val(best, "score"), size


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

def merge_into_pipeline(pipeline_file, node_name, node_config, overwrite) -> str:
    """Merge into a selected project resource, not MaaMCP's app-data staging area."""
    path = resolve_pipeline_path(pipeline_file)
    temp_path = None
    try:
        existing = _load_json(path) if path.exists() else {}
        if not isinstance(existing, dict):
            raise ValueError("pipeline 顶层必须是 JSON object")
        if node_name in existing and not overwrite:
            raise ValueError(f"节点 '{node_name}' 已存在，加 --overwrite 参数才能覆盖")
        existing[node_name] = node_config
        # Serialize before making directories or touching existing bytes.
        serialized = json.dumps(existing, ensure_ascii=False, indent=4, allow_nan=False) + "\n"
        old_mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else None
        path.parent.mkdir(parents=True, exist_ok=True)
        # Check again after mkdir, and immediately before replacement.
        if resolve_pipeline_path(path) != path:
            raise ValueError("pipeline 路径发生变化")
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=".pipeline-", suffix=".tmp", delete=False) as f:
            temp_path = Path(f.name)
            f.write(serialized)
        if old_mode is not None and os.name != "nt":
            temp_path.chmod(old_mode)
        if resolve_pipeline_path(path) != path:
            raise ValueError("pipeline 路径发生变化")
        os.replace(temp_path, path)
        return str(path)
    except (OSError, ValueError, TypeError) as exc:
        raise RuntimeError(f"写入 pipeline 失败: {exc}") from exc
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(
        description="自动生成 Pipeline OCR 文本节点 (3 步工作流)"
    )
    parser.add_argument("target_text", help="目标文字")
    parser.add_argument("node_name", help="节点名 (PascalCase)")
    parser.add_argument("pipeline_file", help="目标 pipeline 路径")
    parser.add_argument(
        "--action", default="Click",
        choices=["Click", "DoNothing", "LongPress", "Swipe", "ClickKey", "InputText"],
    )
    parser.add_argument("--expand", type=int, default=20, help="ROI 扩边像素（推荐 20-30，可先用 generate_sweep.py 测试）")
    parser.add_argument("--post-delay", type=int, default=500)
    parser.add_argument("--timeout", type=int, default=2000)
    parser.add_argument(
        "--screen-width",
        type=int,
        default=None,
        help="基准宽度；缺省时优先读环境变量，否则从 OCR 同帧 metadata（旧版前后截图校验）获取",
    )
    parser.add_argument(
        "--screen-height",
        type=int,
        default=None,
        help="基准高度；缺省时优先读环境变量，否则从 OCR 同帧 metadata（旧版前后截图校验）获取",
    )
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    try:
        explicit_size = get_screen_size(args.screen_width, args.screen_height)
        if args.expand < 0:
            raise ValueError("expand 不能为负数")
    except ValueError as exc:
        parser.error(str(exc))
    # 显式项目相对路径优先；裸文件名按 Interface 声明资源消歧。
    path = resolve_pipeline_path(args.pipeline_file)
    print(f"目标 pipeline: {path}")

    # === Step 1: 连接设备 ===
    print("\n=== Step 1: 连接设备 ===")
    ctrl = connect_device()
    print(f"已连接: {ctrl}")
    # === Step 2: OCR + 算 ROI ===
    print(f"\n=== Step 2: OCR 找 '{args.target_text}' ===")
    box, score, (screen_w, screen_h) = find_target_box(ctrl, args.target_text, explicit_size)
    print(f"基准分辨率: {screen_w}x{screen_h}")
    try:
        roi = compute_roi(box, args.expand, screen_w, screen_h)
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc
    print(f"匹配: box={box}, score={score:.3f}")
    print(f"扩大 ROI (expand={args.expand}): {roi}")

    # === Step 3: 合并 ===
    print(f"\n=== Step 3: 合并到 {path.name} ===")
    node_config = {
        "recognition": "OCR",
        "expected": [args.target_text],
        "roi": roi,
        "action": args.action,
        "post_delay": args.post_delay,
        "timeout": args.timeout,
    }
    result_path = merge_into_pipeline(str(path), args.node_name, node_config, args.overwrite)
    print(f"[OK] 已写入: {result_path}")

    # 回显
    print("\n" + "=" * 50)
    print(f"基准分辨率: {screen_w}x{screen_h}")
    print(f"OCR score: {score:.3f}")
    print(f"原始 box: {box}")
    print(f"扩大 ROI: {roi}")
    print(f"节点 {args.node_name} 已合并到 {path.name}")
    print("=" * 50)
    print("\n建议使用 maa-pipeline-testing 验证节点稳定性")


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as e:
        print(f"\n[ERR] {e}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print("\n用户取消", file=sys.stderr)
        sys.exit(130)
