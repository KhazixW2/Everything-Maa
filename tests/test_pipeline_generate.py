from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT_DIR = ROOT / "skills" / "maa-pipeline-generate" / "scripts"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("script_name", ["generate_node.py", "generate_sweep.py"])
def test_find_project_root_uses_target_project_not_skill_location(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script_name: str
):
    module = load_module(f"test_{script_name.replace('.', '_')}", SCRIPT_DIR / script_name)
    project_root = tmp_path / "MaaExample"
    nested = project_root / "assets" / "resource" / "base"
    nested.mkdir(parents=True)
    (project_root / "assets" / "interface.json").write_text("{}", encoding="utf-8")

    monkeypatch.chdir(nested)
    monkeypatch.delenv("MAAHUB_ROOT", raising=False)
    monkeypatch.delenv("PROJECT_ROOT", raising=False)

    assert module.find_project_root() == project_root.resolve()


@pytest.mark.parametrize("script_name", ["generate_node.py", "generate_sweep.py"])
def test_find_project_root_respects_explicit_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script_name: str
):
    module = load_module(f"test_env_{script_name.replace('.', '_')}", SCRIPT_DIR / script_name)
    explicit_root = tmp_path / "ExplicitProject"
    explicit_root.mkdir()
    monkeypatch.setenv("PROJECT_ROOT", str(explicit_root))

    assert module.find_project_root() == explicit_root.resolve()


def test_screen_size_prefers_explicit_dimensions_and_reads_controller_metadata():
    module = load_module("test_generate_node_screen", SCRIPT_DIR / "generate_node.py")

    assert module.get_screen_size(1280, 720) == (1280, 720)
    assert module.screen_size_from_metadata(
        {"coordinate_size": (1280, 720), "image_size": (720, 1280)}
    ) == (1280, 720)
    assert module.screen_size_from_metadata({"coordinate_size": [720, 0]}) is None
    assert module.screen_size_from_metadata({"image_size": [720, 1280]}) is None


def test_controller_screen_size_reads_coordinate_metadata(
    monkeypatch: pytest.MonkeyPatch,
):
    module = load_module("test_generate_node_controller", SCRIPT_DIR / "generate_node.py")
    calls = []

    maa_mcp = types.ModuleType("maa_mcp")
    vision = types.ModuleType("maa_mcp.vision")

    def fake_screencap(controller_id, include_metadata=False):
        calls.append((controller_id, include_metadata))
        assert include_metadata is True
        return {"coordinate_size": [1280, 720], "image_size": [1920, 1080]}

    vision.screencap = fake_screencap
    maa_mcp.vision = vision
    monkeypatch.setitem(sys.modules, "maa_mcp", maa_mcp)
    monkeypatch.setitem(sys.modules, "maa_mcp.vision", vision)

    assert module.controller_screen_size("controller-1") == (1280, 720)
    assert calls == [("controller-1", True)]


def test_controller_screen_size_rejects_missing_coordinate_size(
    monkeypatch: pytest.MonkeyPatch,
):
    module = load_module(
        "test_generate_node_metadata_error", SCRIPT_DIR / "generate_node.py"
    )

    maa_mcp = types.ModuleType("maa_mcp")
    vision = types.ModuleType("maa_mcp.vision")
    vision.screencap = lambda controller_id, include_metadata=False: {
        "image_size": [720, 1280]
    }
    maa_mcp.vision = vision
    monkeypatch.setitem(sys.modules, "maa_mcp", maa_mcp)
    monkeypatch.setitem(sys.modules, "maa_mcp.vision", vision)

    with pytest.raises(RuntimeError, match="无法从 controller metadata"):
        module.controller_screen_size("controller-1")


def test_sweep_screen_size_requires_explicit_or_environment_dimensions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    module = load_module("test_generate_sweep_screen", SCRIPT_DIR / "generate_sweep.py")
    monkeypatch.delenv("SCREEN_SIZE", raising=False)
    monkeypatch.delenv("SCREEN_WIDTH", raising=False)
    monkeypatch.delenv("SCREEN_HEIGHT", raising=False)

    assert module.get_screen_size(720, 1280) == (720, 1280)
    assert module.get_screen_size(None, None) is None


def test_sweep_cli_rejects_missing_dimensions_before_writing_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    module = load_module(
        "test_generate_sweep_cli_error", SCRIPT_DIR / "generate_sweep.py"
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["generate_sweep.py", "角色", "10,20,30,40"])
    monkeypatch.delenv("SCREEN_SIZE", raising=False)
    monkeypatch.delenv("SCREEN_WIDTH", raising=False)
    monkeypatch.delenv("SCREEN_HEIGHT", raising=False)

    with pytest.raises(SystemExit) as exc_info:
        module.main()

    assert exc_info.value.code == 2
    assert not (tmp_path / "generate_sweep").exists()


def test_find_project_root_accepts_jsonc_and_assets_layout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    module = load_module("test_project_paths_assets", SCRIPT_DIR / "project_paths.py")
    project_root = tmp_path / "MaaJsonc"
    assets = project_root / "assets"
    (assets / "resource").mkdir(parents=True)
    (assets / "interface.jsonc").write_text(
        '{"resource": [{"path": ["./resource/base"]}],}',
        encoding="utf-8",
    )
    monkeypatch.chdir(assets)
    monkeypatch.delenv("MAAHUB_ROOT", raising=False)
    monkeypatch.delenv("PROJECT_ROOT", raising=False)

    context = module.find_project_context()

    assert context.root == project_root.resolve()
    assert context.interface_path == (assets / "interface.jsonc").resolve()


def test_resolve_pipeline_path_uses_declared_resource(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    module = load_module("test_project_paths_resolve", SCRIPT_DIR / "project_paths.py")
    project_root = tmp_path / "MaaRootInterface"
    base = project_root / "resource" / "base"
    pipeline = base / "pipeline" / "main.json"
    pipeline.parent.mkdir(parents=True)
    pipeline.write_text("{}", encoding="utf-8")
    (project_root / "interface.json").write_text(
        '{"resource": [{"path": ["./resource/base"]}]}',
        encoding="utf-8",
    )
    monkeypatch.chdir(project_root)
    monkeypatch.delenv("MAAHUB_ROOT", raising=False)
    monkeypatch.delenv("PROJECT_ROOT", raising=False)

    assert module.resolve_pipeline_path("main.json") == pipeline.resolve()
    assert module.resolve_pipeline_path(
        "resource/base/pipeline/new.json", project_root
    ) == project_root / "resource" / "base" / "pipeline" / "new.json"


def test_resolve_pipeline_path_rejects_ambiguous_bare_filename(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    module = load_module("test_project_paths_ambiguous", SCRIPT_DIR / "project_paths.py")
    project_root = tmp_path / "MaaOverlay"
    interface = project_root / "interface.json"
    interface.parent.mkdir(parents=True)
    interface.write_text(
        '{"resource": [{"path": ["./resource/base", "./resource/channel"]}]}',
        encoding="utf-8",
    )
    for resource_name in ("base", "channel"):
        path = project_root / "resource" / resource_name / "pipeline" / "main.json"
        path.parent.mkdir(parents=True)
        path.write_text("{}", encoding="utf-8")
    monkeypatch.chdir(project_root)
    monkeypatch.delenv("MAAHUB_ROOT", raising=False)
    monkeypatch.delenv("PROJECT_ROOT", raising=False)

    with pytest.raises(RuntimeError, match="多个声明资源"):
        module.resolve_pipeline_path("main.json")


def test_find_project_root_does_not_fallback_to_git_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    module = load_module("test_project_paths_git", SCRIPT_DIR / "project_paths.py")
    (tmp_path / ".git").mkdir()
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MAAHUB_ROOT", raising=False)
    monkeypatch.delenv("PROJECT_ROOT", raising=False)

    with pytest.raises(RuntimeError, match="无法定位项目根目录"):
        module.find_project_root()


@pytest.mark.parametrize(
    ("environment", "dimensions", "expected"),
    [
        ({}, (None, None), None),
        ({"SCREEN_SIZE": "1080x1920"}, (None, None), (1080, 1920)),
        (
            {"SCREEN_WIDTH": "1440", "SCREEN_HEIGHT": "2560"},
            (None, None),
            (1440, 2560),
        ),
        (
            {"SCREEN_SIZE": "1080x1920", "SCREEN_WIDTH": "1440", "SCREEN_HEIGHT": "2560"},
            (None, None),
            (1080, 1920),
        ),
        (
            {"SCREEN_SIZE": "1080x1920", "SCREEN_WIDTH": "1440", "SCREEN_HEIGHT": "2560"},
            (900, 1600),
            (900, 1600),
        ),
    ],
)
@pytest.mark.parametrize("script_name", ["generate_node.py", "generate_sweep.py"])
def test_generate_scripts_screen_size(
    monkeypatch: pytest.MonkeyPatch, environment, dimensions, expected, script_name
):
    module = load_module("test_generate_screen_size", SCRIPT_DIR / script_name)
    for key in ("SCREEN_SIZE", "SCREEN_WIDTH", "SCREEN_HEIGHT"):
        monkeypatch.delenv(key, raising=False)
    for key, value in environment.items():
        monkeypatch.setenv(key, value)

    assert module.get_screen_size(*dimensions) == expected


def install_ocr_provider(monkeypatch, ocr, download=lambda: None):
    """Inject only external provider boundary; run actual generator acquisition."""
    maa_mcp = types.ModuleType("maa_mcp")
    vision = types.ModuleType("maa_mcp.vision")
    vision.ocr = ocr
    model = types.ModuleType("maa_mcp.download")
    model.check_and_download_ocr = download
    maa_mcp.vision = vision
    maa_mcp.download = model
    monkeypatch.setitem(sys.modules, "maa_mcp", maa_mcp)
    monkeypatch.setitem(sys.modules, "maa_mcp.vision", vision)
    monkeypatch.setitem(sys.modules, "maa_mcp.download", model)


@pytest.mark.parametrize(
    "coordinate_size, box, expected",
    [
        ((720, 1280), [700, 1260, 20, 20], [680, 1240, 40, 40]),
        ((1280, 720), [710, 310, 80, 30], [690, 290, 120, 70]),
        ((1152, 720), [1120, 690, 32, 30], [1100, 670, 52, 50]),
    ],
)
def test_generate_node_cli_uses_controller_coordinate_size(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, coordinate_size, box, expected
):
    module = load_module("test_generate_node_cli", SCRIPT_DIR / "generate_node.py")
    for key in ("SCREEN_SIZE", "SCREEN_WIDTH", "SCREEN_HEIGHT"):
        monkeypatch.delenv(key, raising=False)
    output = tmp_path / "main.json"
    monkeypatch.setattr(sys, "argv", ["generate_node.py", "目标", "TestNode", str(output)])
    monkeypatch.setattr(module, "resolve_pipeline_path", lambda _: output)
    monkeypatch.setattr(module, "connect_device", lambda: "stub-controller")
    calls = []
    def size(ctrl):
        calls.append("size")
        return coordinate_size
    def ocr(controller_id):
        calls.append("ocr")
        return [{"text": "目标", "box": box, "score": 0.99}]
    monkeypatch.setattr(module, "controller_screen_size", size)
    install_ocr_provider(monkeypatch, ocr)
    captured = {}

    def capture_pipeline(pipeline_file, node_name, node_config, overwrite):
        captured.update(path=pipeline_file, name=node_name, config=node_config)
        return pipeline_file

    monkeypatch.setattr(module, "merge_into_pipeline", capture_pipeline)
    module.main()

    assert calls == ["size", "ocr", "size"]
    assert captured["path"] == str(output)
    assert captured["name"] == "TestNode"
    assert captured["config"]["roi"] == expected


@pytest.mark.parametrize("after", [(720, 1280), None])
def test_generate_node_cli_size_change_or_missing_never_writes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, after
):
    module = load_module("test_generate_node_size_change", SCRIPT_DIR / "generate_node.py")
    for key in ("SCREEN_SIZE", "SCREEN_WIDTH", "SCREEN_HEIGHT"):
        monkeypatch.delenv(key, raising=False)
    path = tmp_path / "main.json"
    path.write_text('{"Existing": {}}', encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["generate_node.py", "目标", "TestNode", str(path)])
    monkeypatch.setattr(module, "resolve_pipeline_path", lambda _: path)
    monkeypatch.setattr(module, "connect_device", lambda: "c")
    sizes = iter([(1280, 720), after])
    def size(_):
        result = next(sizes)
        if result is None:
            raise RuntimeError("无法从 controller metadata 获取基准尺寸")
        return result
    monkeypatch.setattr(module, "controller_screen_size", size)
    install_ocr_provider(monkeypatch, lambda cid: [{"text": "目标", "box": [710,310,80,30], "score": .99}])
    monkeypatch.setattr(module, "merge_into_pipeline", lambda *_: pytest.fail("unexpected write"))
    with pytest.raises(RuntimeError, match="尺寸"):
        module.main()
    assert path.read_text(encoding="utf-8") == '{"Existing": {}}'


def test_generate_node_cli_explicit_size_skips_metadata(monkeypatch, tmp_path):
    module = load_module("test_generate_node_explicit", SCRIPT_DIR / "generate_node.py")
    path = tmp_path / "main.json"
    monkeypatch.setenv("SCREEN_SIZE", "720x1280")
    monkeypatch.setattr(sys, "argv", ["generate_node.py", "目标", "N", str(path), "--screen-width", "1280", "--screen-height", "720", "--expand", "10"])
    monkeypatch.setattr(module, "resolve_pipeline_path", lambda _: path)
    monkeypatch.setattr(module, "connect_device", lambda: "c")
    monkeypatch.setattr(module, "controller_screen_size", lambda *_: pytest.fail("unexpected metadata query"))
    install_ocr_provider(monkeypatch, lambda cid: [{"text": "目标", "box": [710,310,80,30], "score": .99}])
    saved = []
    monkeypatch.setattr(module, "merge_into_pipeline", lambda p,n,c,o: saved.append(c) or p)
    module.main()
    assert saved[0]["roi"] == [700,300,100,50]


@pytest.mark.parametrize("script_name", ["generate_node.py", "generate_sweep.py"])
@pytest.mark.parametrize("environment, dimensions", [
    ({}, (720, None)),
    ({}, (0, 1280)),
    ({}, (-1, 720)),
    ({"SCREEN_SIZE":"0x720"}, (None,None)),
    ({"SCREEN_SIZE":"unknown"}, (None,None)),
    ({"SCREEN_WIDTH":"1280"}, (None,None)),
    ({"SCREEN_WIDTH":"1280", "SCREEN_HEIGHT":"-720"}, (None,None)),
])
def test_invalid_screen_size_does_not_silently_guess(monkeypatch, script_name, environment, dimensions):
    module = load_module("test_invalid_screen", SCRIPT_DIR / script_name)
    for key in ("SCREEN_SIZE", "SCREEN_WIDTH", "SCREEN_HEIGHT"):
        monkeypatch.delenv(key, raising=False)
    for key, value in environment.items():
        monkeypatch.setenv(key,value)
    with pytest.raises(ValueError):
        module.get_screen_size(*dimensions)


@pytest.mark.parametrize("script_name", ["generate_node.py", "generate_sweep.py"])
def test_roi_clamps_all_edges_and_rejects_wrong_coordinate_space(script_name):
    module = load_module("test_roi", SCRIPT_DIR / script_name)
    assert module.compute_roi([710,310,80,30],10,1280,720) == [700,300,100,50]
    assert module.compute_roi([2,3,20,10],10,1152,720) == [0,0,32,23]
    assert module.compute_roi([1140,710,12,10],10,1152,720) == [1130,700,22,20]
    with pytest.raises(ValueError, match="坐标范围"):
        module.compute_roi([1200,310,80,30],10,720,1280)
    with pytest.raises(ValueError):
        module.compute_roi([10,20,30,40],-1,1280,720)


@pytest.mark.parametrize("source", ["cli", "env", "split"])
def test_sweep_cli_real_subprocess_landscape(tmp_path, source):
    (tmp_path / "interface.json").write_text("{}", encoding="utf-8")
    env = os.environ.copy()
    for key in ("SCREEN_SIZE","SCREEN_WIDTH","SCREEN_HEIGHT","MAAHUB_ROOT","PROJECT_ROOT"):
        env.pop(key,None)
    args = [sys.executable, str(SCRIPT_DIR/"generate_sweep.py"), "目标", "710,310,80,30", "10"]
    if source == "cli":
        args += ["--screen-width","1280","--screen-height","720"]
        env["SCREEN_SIZE"] = "720x1280"
    elif source == "env":
        env["SCREEN_SIZE"] = "1280x720"
    else:
        env["SCREEN_WIDTH"], env["SCREEN_HEIGHT"] = "1280", "720"
    # Exercise a redirected legacy Windows code page on every CI platform.
    env["PYTHONIOENCODING"] = "cp1252"
    result = subprocess.run(args, cwd=tmp_path, env=env, capture_output=True)
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
    assert "目标" in result.stdout.decode("utf-8")
    file, = (tmp_path / "generate_sweep").glob("*.json")
    node = json.loads(file.read_text(encoding="utf-8"))["Sweep_目标_e10"]
    assert node["roi"] == [700,300,100,50]
    assert node["action"] == "DoNothing" and node["timeout"] == 2000


def test_sweep_cli_invalid_box_leaves_output_unwritten(tmp_path, monkeypatch):
    module = load_module("test_sweep_invalid_box", SCRIPT_DIR / "generate_sweep.py")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["generate_sweep.py", "目标", "1200,310,80,30", "10", "--screen-width", "720", "--screen-height", "1280"])
    with pytest.raises(SystemExit) as exc_info:
        module.main()
    assert exc_info.value.code == 2
    assert not (tmp_path / "generate_sweep").exists()


def test_generate_node_cli_missing_initial_metadata_never_ocrs_or_writes(monkeypatch, tmp_path):
    module = load_module("test_generate_node_missing_initial", SCRIPT_DIR / "generate_node.py")
    for key in ("SCREEN_SIZE", "SCREEN_WIDTH", "SCREEN_HEIGHT"):
        monkeypatch.delenv(key, raising=False)
    path = tmp_path / "main.json"
    monkeypatch.setattr(sys, "argv", ["generate_node.py", "目标", "N", str(path)])
    monkeypatch.setattr(module, "resolve_pipeline_path", lambda _: path)
    monkeypatch.setattr(module, "connect_device", lambda: "c")
    def missing(_):
        raise RuntimeError("无法从 controller metadata 获取基准尺寸")
    monkeypatch.setattr(module, "controller_screen_size", missing)
    install_ocr_provider(monkeypatch, lambda cid: pytest.fail("unexpected OCR"))
    monkeypatch.setattr(module, "merge_into_pipeline", lambda *_: pytest.fail("unexpected write"))
    with pytest.raises(RuntimeError, match="基准尺寸"):
        module.main()
    assert not path.exists()


def test_generate_node_cli_invalid_dimensions_fail_before_connect(monkeypatch, tmp_path):
    module = load_module("test_generate_node_invalid_cli", SCRIPT_DIR / "generate_node.py")
    path = tmp_path / "main.json"
    monkeypatch.setattr(sys, "argv", ["generate_node.py", "目标", "N", str(path), "--screen-width", "0", "--screen-height", "720"])
    monkeypatch.setattr(module, "connect_device", lambda: pytest.fail("unexpected ADB connection"))
    with pytest.raises(SystemExit) as exc_info:
        module.main()
    assert exc_info.value.code == 2
    assert not path.exists()


def run_sweep_subprocess(project, text, box, expands, width, height):
    env = os.environ.copy()
    for key in ("SCREEN_SIZE", "SCREEN_WIDTH", "SCREEN_HEIGHT", "MAAHUB_ROOT", "PROJECT_ROOT"):
        env.pop(key, None)
    env["PYTHONIOENCODING"] = "cp1252"
    return subprocess.run(
        [sys.executable, str(SCRIPT_DIR / "generate_sweep.py"), text, box, expands,
         "--screen-width", str(width), "--screen-height", str(height)],
        cwd=project, env=env, capture_output=True,
    )


@pytest.mark.parametrize("second", [
    ("角色?A", "690,310,80,30", "10", 1280, 720),  # same sanitized text
    ("角色/A", "700,310,80,30", "10", 1280, 720),  # different box
    ("角色/A", "690,310,80,30", "10", 720, 1280),  # different dimensions
    ("角色/A", "690,310,80,30", "10,5", 1280, 720),  # different expands
])
def test_sweep_distinct_inputs_keep_independent_output_and_real_entry(tmp_path, second):
    (tmp_path / "interface.json").write_text("{}", encoding="utf-8")
    first = ("角色/A", "690,310,80,30", "10", 1280, 720)
    result = run_sweep_subprocess(tmp_path, *first)
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
    path, = (tmp_path / "generate_sweep").glob("*.json")
    previous = path.read_bytes()
    assert "entry='Sweep_角色/A_e10'" in result.stdout.decode("utf-8")
    assert json.loads(previous)["Sweep_角色/A_e10"]["roi"] == [680, 300, 100, 50]
    result = run_sweep_subprocess(tmp_path, *second)
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
    paths = list((tmp_path / "generate_sweep").glob("*.json"))
    assert len(paths) == 2
    assert path.read_bytes() == previous
    other = next(p for p in paths if p != path)
    nodes = json.loads(other.read_text(encoding="utf-8"))
    assert nodes[f"Sweep_{second[0]}_e10"]["expected"] == [second[0]]
    if second[3] == 720:
        assert nodes[f"Sweep_{second[0]}_e10"]["roi"] == [680, 300, 40, 50]
    # Same input uses the same deterministic path, while invalid input never writes.
    result = run_sweep_subprocess(tmp_path, *first)
    assert result.returncode == 0
    assert sorted((tmp_path / "generate_sweep").glob("*")) == sorted(paths)
    assert path.read_bytes() == previous
    for invalid in [("角色/A", "900,310,80,30", "10", 720, 1280),
                    ("角色/A", "690,310,80,30", "-1", 1280, 720),
                    ("角色/A", "690,310,80,30", "10", 0, 720),
                    ("角色/A", "690,310,80,30", "10,", 1280, 720)]:
        before = {p: p.read_bytes() for p in paths}
        result = run_sweep_subprocess(tmp_path, *invalid)
        assert result.returncode == 2
        assert {p: p.read_bytes() for p in (tmp_path / "generate_sweep").glob("*")} == before


@pytest.mark.parametrize("failure", ["serialize", "replace"])
def test_sweep_atomic_write_failure_preserves_existing_output(tmp_path, monkeypatch, failure):
    module = load_module("test_sweep_atomic", SCRIPT_DIR / "generate_sweep.py")
    output = tmp_path / "sweep.json"
    output.write_text('{"old": true}', encoding="utf-8")
    if failure == "serialize":
        def fail_dump(nodes, stream, **kwargs):
            stream.write('{"partial":')
            raise OSError("simulated disk write failure")
        monkeypatch.setattr(module.json, "dump", fail_dump)
    else:
        def fail_replace(source, destination):
            assert Path(source).parent == output.parent
            assert Path(destination) == output
            assert json.loads(Path(source).read_text(encoding="utf-8"))
            raise OSError("simulated replace failure")
        monkeypatch.setattr(module.os, "replace", fail_replace)
    with pytest.raises(OSError, match="simulated"):
        module.make_sweep_pipeline("目标", (10, 20, 30, 40), [10], str(output), 1280, 720)
    assert output.read_text(encoding="utf-8") == '{"old": true}'
    assert list(tmp_path.iterdir()) == [output]
