"""Project writer: real filesystem tests; optional installed MaaMCP CLI smoke."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/maa-pipeline-generate/scripts"
sys.path.insert(0, str(SCRIPTS))
import generate_node as generator


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "project"
    pipeline = root / "resource/base/pipeline"
    pipeline.mkdir(parents=True)
    (root / "interface.json").write_text('{"resource":[{"path":["./resource/base"]}]}', encoding="utf-8")
    monkeypatch.chdir(root)
    monkeypatch.delenv("MAAHUB_ROOT", raising=False)
    monkeypatch.delenv("PROJECT_ROOT", raising=False)
    return root, pipeline


def test_project_writer_merges_jsonc_preserving_data_and_overwrite_guard(project):
    root, pipeline = project
    file = pipeline / "existing.jsonc"
    original = '{/*comment*/"Keep": {"expected":["https://a/b // literal",], "next":["A"],},}'
    file.write_text(original, encoding="utf-8")
    data = {"recognition":"OCR", "expected":["角色"], "action":"DoNothing"}
    assert generator.merge_into_pipeline("existing.jsonc", "New", data, False) == str(file)
    expected = {"Keep":{"expected":["https://a/b // literal"],"next":["A"]},"New":data}
    assert json.loads(file.read_text(encoding="utf-8")) == expected
    before = file.read_bytes()
    with pytest.raises(RuntimeError, match="--overwrite"):
        generator.merge_into_pipeline(file, "New", {"action":"Click"}, False)
    assert file.read_bytes() == before
    generator.merge_into_pipeline(file, "New", {"action":"Click"}, True)
    assert json.loads(file.read_text(encoding="utf-8")) == {**expected,"New":{"action":"Click"}}


def test_project_writer_creates_relative_and_absolute_paths(project):
    root, pipeline = project
    for target in ("resource/base/pipeline/nested/new.json", pipeline / "absolute.json", "bare.json"):
        result = Path(generator.merge_into_pipeline(target, "N", {"action":"DoNothing"}, False))
        assert result.is_relative_to(pipeline)
        assert json.loads(result.read_text(encoding="utf-8")) == {"N":{"action":"DoNothing"}}


@pytest.mark.parametrize("bad", ["[]", "null", '"text"', '{"A":1,"A":2}', '{"A":{"x":1,"x":2}}',
                                '{"A":NaN}', '{"A":1e999}', '{,}', '{"A":[,]}', '{"A":', '{/* unfinished'])
def test_bad_existing_pipeline_never_replaced(project, bad):
    _, pipeline = project
    path = pipeline / "bad.json"
    path.write_text(bad, encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(RuntimeError):
        generator.merge_into_pipeline(path, "N", {"action":"DoNothing"}, True)
    assert path.read_bytes() == before
    assert list(pipeline.iterdir()) == [path]


def test_writer_rejects_outside_or_non_pipeline_paths(project):
    root, pipeline = project
    outside = root.parent / "outside.json"
    outside.write_bytes(b'{"keep":1}')
    interface_before = (root / "interface.json").read_bytes()
    for path in (outside, "../outside.json", root / "interface.json", "resource/base/pipeline/../bad.json",
                 root / "resource/base/unrelated.json", pipeline / "bad.txt"):
        with pytest.raises(RuntimeError):
            generator.merge_into_pipeline(path, "N", {}, True)
    assert outside.read_bytes() == b'{"keep":1}'
    assert (root / "interface.json").read_bytes() == interface_before
    assert not (root / "resource/base/unrelated.json").exists()
    assert list(pipeline.iterdir()) == []


def test_writer_rejects_symlink_file_and_directory(project):
    root, pipeline = project
    outside = root.parent / "outside"
    outside.mkdir()
    file = outside / "orig.json"
    file.write_bytes(b'{"keep":1}')
    try:
        (pipeline / "link.json").symlink_to(file)
        (pipeline / "link-dir").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Creating symlinks is unavailable")
    for path in (pipeline / "link.json", pipeline / "link-dir/new.json"):
        with pytest.raises(RuntimeError):
            generator.merge_into_pipeline(path, "N", {}, True)
    assert file.read_bytes() == b'{"keep":1}'
    assert not (outside / "new.json").exists()


def test_writer_rejects_declared_external_resource(project):
    root, _ = project
    outside = root.parent / "external/pipeline"
    outside.mkdir(parents=True)
    (root / "interface.json").write_text('{"resource":[{"path":["../external"]}]}', encoding="utf-8")
    with pytest.raises(RuntimeError):
        generator.merge_into_pipeline("new.json", "N", {}, False)
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("failure", ["serialize", "replace"])
def test_atomic_failure_preserves_bytes(project, monkeypatch, failure):
    _, pipeline = project
    path = pipeline / "old.json"
    path.write_bytes(b'{"Keep":{}}')
    if failure == "serialize":
        data = {"score": float("nan")}
    else:
        data = {"action":"DoNothing"}
        def fail_replace(source, destination):
            assert Path(source).parent == path.parent
            assert Path(destination) == path
            assert json.loads(Path(source).read_text(encoding="utf-8"))["N"] == data
            raise OSError("simulated replacement failure")
        monkeypatch.setattr(generator.os, "replace", fail_replace)
    with pytest.raises(RuntimeError):
        generator.merge_into_pipeline(path, "N", data, True)
    assert path.read_bytes() == b'{"Keep":{}}'
    assert list(pipeline.iterdir()) == [path]


@pytest.mark.skipif(importlib.util.find_spec("maa_mcp") is None, reason="optional installed MaaMCP required")
def test_real_cli_with_installed_maamcp_and_stub_device_ocr(project, tmp_path):
    root, pipeline = project
    # Script uses the actual installed MaaMCP modules and entry point. Only
    # physical device discovery/connection and OCR are replaced by safe stubs.
    launcher = '''import sys, runpy, importlib.metadata
sys.path.insert(0, sys.argv[1])
import maa_mcp.adb, maa_mcp.vision
from maa_mcp.pipeline_tools import load_pipeline, save_pipeline
print("MaaMCP", importlib.metadata.version("maa-mcp"))
maa_mcp.adb.find_adb_device_list=lambda: ["stub-device"]
maa_mcp.adb.connect_adb_device=lambda _: "stub-controller"
maa_mcp.vision.ocr=lambda *_args, **_kwargs: [{"text":"Target", "box":[10,20,30,40], "score":0.99}]
script=sys.argv[1]+"/generate_node.py"
sys.argv=[script]+sys.argv[2:]
runpy.run_path(script,run_name="__main__")
'''
    home = tmp_path / "home"
    data_dir = tmp_path / "data"
    home.mkdir()
    data_dir.mkdir()
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home),
           "XDG_DATA_HOME": str(data_dir), "APPDATA": str(data_dir), "LOCALAPPDATA": str(data_dir),
           "WIN_PD_OVERRIDE_LOCAL_APPDATA": str(data_dir), "WIN_PD_OVERRIDE_APPDATA": str(data_dir),
           "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    path = pipeline / "old.json"
    path.write_text('{"Keep":{"action":"DoNothing"}}', encoding="utf-8")
    args = [sys.executable, "-c", launcher, str(SCRIPTS), "Target", "New"]
    dims = ["--screen-width", "1280", "--screen-height", "720", "--action", "DoNothing"]
    for target in (path, pipeline / "new.json"):
        result = subprocess.run([*args, str(target), *dims], cwd=root, env=env, capture_output=True, encoding="utf-8", timeout=60)
        assert result.returncode == 0, result.stdout + result.stderr
        assert "[OK]" in result.stdout
        loaded = json.loads(target.read_text(encoding="utf-8"))
        assert loaded["New"]["roi"] == [0,0,60,80]
        if target == path:
            assert loaded["Keep"] == {"action":"DoNothing"}
    before = path.read_bytes()
    result = subprocess.run([*args, str(path), *dims], cwd=root, env=env, capture_output=True, encoding="utf-8", timeout=60)
    assert result.returncode != 0 and "[OK]" not in result.stdout
    assert path.read_bytes() == before
    outside = root.parent / "forbidden.json"
    result = subprocess.run([*args, str(outside), *dims], cwd=root, env=env, capture_output=True, encoding="utf-8", timeout=60)
    assert result.returncode != 0 and "[OK]" not in result.stdout
    assert not outside.exists()
