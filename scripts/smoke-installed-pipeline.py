#!/usr/bin/env python3
"""Run the shipped generator with real MaaMCP/native OCR on a synthetic frame.

Only ADB discovery/connection is substituted. No physical device, game, clicks
or external OCR download is permitted. Verify files produced by the actual
generator entrypoint, not a mocked writer.
"""
from __future__ import annotations

import argparse
from functools import wraps
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import runpy
import sys
import zipfile

import cv2
import numpy as np
from maa.controller import CustomController
from maa_mcp import adb, vision
from maa_mcp.core import object_registry
from maa_mcp.paths import get_data_dir, get_ocr_dir

MODEL_SHA256 = "c98af2a094b75986dd73b1f362a30e9eaeeffa1cf28a8a9fea80e6ccc8538baf"
MODEL_FILES = ("det.onnx", "rec.onnx", "keys.txt")
WIDTH, HEIGHT = 1280, 720
TEXT = "TARGET"


class SyntheticController(CustomController):
    def __init__(self):
        self.frame = np.full((HEIGHT, WIDTH, 3), 255, dtype=np.uint8)
        cv2.putText(self.frame, TEXT, (1030, 665), cv2.FONT_HERSHEY_SIMPLEX,
                    1.1, (0, 0, 0), 2)
        super().__init__()

    def connect(self):
        return True

    def request_uuid(self):
        return "everything-maa-installed-smoke"

    def screencap(self):
        return self.frame


def prepare_model(archive: Path, home: Path) -> None:
    assert get_data_dir().resolve().is_relative_to(home.resolve()), "MaaMCP data dir escaped isolated home"
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == MODEL_SHA256, "OCR archive authentication failed"
    folder = get_ocr_dir()
    folder.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        for name in MODEL_FILES:
            (folder / name).write_bytes(z.read(name))


def field(item, name):
    return item[name] if isinstance(item, dict) else getattr(item, name)


def expected_roi(result):
    matches = [r for r in (result["results"] if isinstance(result, dict) else result)
               if TEXT in field(r, "text")]
    assert matches, f"real OCR model did not detect {TEXT!r}"
    best = max(matches, key=lambda r: field(r, "score"))
    x, y, w, h = map(int, field(best, "box"))
    assert x > 720, f"fixture must exercise landscape coordinates, got {(x,y,w,h)}"
    left, top = max(0, x - 20), max(0, y - 20)
    return [left, top, min(WIDTH, x + w + 20) - left, min(HEIGHT, y + h + 20) - top]


def run_cli(script: Path, target: str, name: str, overwrite=False) -> int:
    args = [str(script), TEXT, name, target, "--action", "DoNothing"]
    if overwrite:
        args.append("--overwrite")
    old_argv = sys.argv
    sys.argv = args
    sys.path.insert(0, str(script.parent))
    try:
        runpy.run_path(str(script), run_name="__main__")
        return 0
    except SystemExit as exc:
        return int(exc.code or 0)
    finally:
        sys.argv = old_argv
        sys.path.pop(0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--script", type=Path, required=True)
    parser.add_argument("--provider", choices=["1.3.1", "1.4.0"], required=True)
    parser.add_argument("--ocr-archive", type=Path, required=True)
    parser.add_argument("--home", type=Path, required=True)
    args = parser.parse_args()
    assert importlib.metadata.version("maa-mcp") == args.provider
    script = args.script.resolve(strict=True)
    prepare_model(args.ocr_archive.resolve(strict=True), args.home)
    root = Path.cwd().resolve()
    assert root.is_relative_to(args.home.parent.resolve()), "smoke requires disposable project"
    model_project = root / "resource" / "base" / "pipeline"
    model_project.mkdir(parents=True, exist_ok=True)
    (root / "interface.json").write_text(json.dumps({
        "resource": [{"name": "Smoke", "path": ["resource/base"]}],
    }), encoding="utf-8")
    os.environ["MAAHUB_ROOT"] = str(root)
    for key in ("SCREEN_SIZE", "SCREEN_WIDTH", "SCREEN_HEIGHT"):
        os.environ.pop(key, None)

    controller = SyntheticController()
    assert controller.post_connection().wait().succeeded
    cid = object_registry.register(controller)
    old_adb_find, old_adb_connect = adb.find_adb_device_list, adb.connect_adb_device
    old_ocr, old_capture = vision.ocr, vision.screencap
    real_ocr, real_capture = getattr(old_ocr, "fn", old_ocr), getattr(old_capture, "fn", old_capture)
    observations, captures = [], []
    # Preserve the real Python signature (including optional metadata support)
    # while counting its actual calls and recording real native OCR results.
    @wraps(real_ocr)
    def observed_ocr(*a, **kw):
        result = real_ocr(*a, **kw)
        observations.append((kw, result))
        return result

    @wraps(real_capture)
    def observed_capture(*a, **kw):
        captures.append(kw)
        return real_capture(*a, **kw)

    adb.find_adb_device_list = lambda: ["synthetic-controller"]
    adb.connect_adb_device = lambda _: cid
    vision.ocr, vision.screencap = observed_ocr, observed_capture
    try:
        path = model_project / "fresh.json"
        assert not path.exists()
        assert run_cli(script, "resource/base/pipeline/fresh.json", "Smoke") == 0
        assert path.is_file(), "generator reported success without creating file"
        assert len(observations) == 1, observations
        kw, result = observations[-1]
        if args.provider == "1.4.0":
            assert kw.get("include_metadata") is True
            assert result["coordinate_size"] == [WIDTH, HEIGHT]
            assert not captures, "same-frame metadata path must not add independent screenshots"
        else:
            assert isinstance(result, list)
            assert len(captures) == 2, "legacy provider must retain before/after size check"
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["Smoke"]["roi"] == expected_roi(result)
        assert data["Smoke"]["action"] == "DoNothing"
        original = data["Smoke"]
        # Existing file: preserve prior nodes and reject overwrite by default.
        assert run_cli(script, str(path), "Second") == 0
        assert json.loads(path.read_text(encoding="utf-8"))["Smoke"] == original
        previous = path.read_bytes()
        assert run_cli(script, str(path), "Smoke") != 0
        assert path.read_bytes() == previous
        # Out-of-project path must fail before writing anything.
        outside = root.parent / "outside.json"
        outside.write_text('{"untouched":{}}', encoding="utf-8")
        before = outside.read_bytes()
        assert run_cli(script, str(outside), "Escaped") != 0
        assert outside.read_bytes() == before
        print(f"PASS installed generator / MaaMCP {args.provider}: real OCR, landscape ROI, "
              "new/existing project write, duplicate/escape rejection", flush=True)
    finally:
        adb.find_adb_device_list, adb.connect_adb_device = old_adb_find, old_adb_connect
        vision.ocr, vision.screencap = old_ocr, old_capture
        tasker_key = f"_tasker_{cid}"
        tasker = object_registry.get(tasker_key)
        if tasker is not None:
            tasker.post_stop().wait()
        object_registry.unregister(tasker_key)
        object_registry.unregister(cid)


if __name__ == "__main__":
    main()
