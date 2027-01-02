"""Same-frame OCR acquisition; no ADB device or native model download needed."""
import os
import sys
from types import SimpleNamespace

import pytest

from test_pipeline_generate import SCRIPT_DIR, install_ocr_provider, load_module


@pytest.fixture
def cli(monkeypatch, tmp_path):
    module = load_module("test_same_frame_ocr", SCRIPT_DIR / "generate_node.py")
    path = tmp_path / "main.json"
    path.write_text('{"Existing": {}}', encoding="utf-8")
    for key in ("SCREEN_SIZE", "SCREEN_WIDTH", "SCREEN_HEIGHT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(sys, "argv", ["generate_node.py", "目标", "TestNode", str(path)])
    monkeypatch.setattr(module, "resolve_pipeline_path", lambda _: path)
    monkeypatch.setattr(module, "connect_device", lambda: "synthetic-controller")
    writes = []
    monkeypatch.setattr(module, "merge_into_pipeline", lambda p,n,c,o: writes.append(c) or p)
    return module, path, writes


def _result(box=(1120, 690, 32, 30)):
    return {"text": "目标", "box": box, "score": .99}


@pytest.mark.parametrize("wrapped", [False, True])
@pytest.mark.parametrize("explicit", [False, True])
def test_modern_same_frame_metadata_and_explicit_override(cli, monkeypatch, wrapped, explicit):
    module, path, writes = cli
    calls = []
    def ocr(cid, region=None, *, include_metadata=False):
        assert include_metadata is True
        calls.append(cid)
        return {"results": [_result()], "coordinate_size": [1152, 720]}
    install_ocr_provider(monkeypatch, SimpleNamespace(fn=ocr) if wrapped else ocr)
    monkeypatch.setattr(module, "controller_screen_size", lambda *_: pytest.fail("separate capture"))
    if explicit:
        monkeypatch.setenv("SCREEN_SIZE", "1280x800")
    module.main()
    assert calls == ["synthetic-controller"]
    assert writes[0]["roi"] == ([1100, 670, 72, 70] if explicit else [1100, 670, 52, 50])


def test_modern_model_retry_uses_final_frame(cli, monkeypatch):
    module, _, writes = cli
    calls = []
    def ocr(cid, include_metadata=False):
        assert include_metadata is True
        calls.append("ocr")
        if len(calls) == 1:
            return "OCR 模型文件不存在"
        return {"results": [SimpleNamespace(**_result((700, 1260, 20, 20)))], "coordinate_size": [720, 1280]}
    install_ocr_provider(monkeypatch, ocr, SimpleNamespace(fn=lambda: calls.append("download")))
    monkeypatch.setattr(module, "controller_screen_size", lambda *_: pytest.fail("separate capture"))
    module.main()
    assert calls == ["ocr", "download", "ocr"]
    assert writes[0]["roi"] == [680, 1240, 40, 40]


@pytest.mark.parametrize("response", [None, [], "OCR other error", "OCR 模型文件不存在", {
    "results": [_result()], "coordinate_size": [1152, 0]}, {
    "results": [_result()], "coordinate_size": [True, 720]}, {
    "results": [_result()]}, {"coordinate_size": [1152, 720]}, {
    "results": None, "coordinate_size": [1152, 720]}, {"results": [], "coordinate_size": [1152, 720]}])
def test_modern_invalid_response_fails_before_write(cli, monkeypatch, response):
    module, path, writes = cli
    def ocr(cid, include_metadata=False):
        assert include_metadata is True
        return response
    install_ocr_provider(monkeypatch, ocr)
    monkeypatch.setattr(module, "controller_screen_size", lambda *_: pytest.fail("fallback must not hide bad data"))
    with pytest.raises(RuntimeError):
        module.main()
    assert not writes and path.read_text() == '{"Existing": {}}'


def test_modern_internal_typeerror_is_not_retried_as_legacy(cli, monkeypatch):
    module, path, writes = cli
    calls = []
    def ocr(cid, include_metadata=False):
        calls.append(include_metadata)
        raise TypeError("provider bug")
    install_ocr_provider(monkeypatch, ocr)
    monkeypatch.setattr(module, "controller_screen_size", lambda *_: pytest.fail("fallback"))
    with pytest.raises(TypeError, match="provider bug"):
        module.main()
    assert calls == [True] and not writes and path.read_text() == '{"Existing": {}}'


def test_legacy_model_retry_brackets_final_observation(cli, monkeypatch):
    module, _, writes = cli
    calls = []
    sizes = iter([(1280, 720), (720, 1280), (720, 1280)])
    def size(cid):
        calls.append("size")
        return next(sizes)
    def ocr(cid, region=None):
        calls.append("ocr")
        if calls.count("ocr") == 1:
            return "OCR 模型文件不存在"
        return [SimpleNamespace(**_result((700, 1260, 20, 20)))]
    install_ocr_provider(monkeypatch, SimpleNamespace(fn=ocr), lambda: calls.append("download"))
    monkeypatch.setattr(module, "controller_screen_size", size)
    module.main()
    assert calls == ["size", "ocr", "download", "size", "ocr", "size"]
    assert writes[0]["roi"] == [680, 1240, 40, 40]


@pytest.mark.skipif(not os.environ.get("MAAMCP_CONTRACT_VERSION"), reason="set MAAMCP_CONTRACT_VERSION to test installed release")
def test_installed_maamcp_public_api(cli, monkeypatch, tmp_path):
    """Run CLI acquisition through actual released API, fake only native boundary."""
    import maa_mcp
    from maa_mcp import vision
    import numpy as np
    from importlib.metadata import version
    expected = os.environ["MAAMCP_CONTRACT_VERSION"]
    assert version("maa-mcp") == expected
    module, _, writes = cli
    captures = []
    recognized = []
    frame = np.zeros((720, 1152, 3), dtype=np.uint8)
    def job(value):
        return SimpleNamespace(wait=lambda: SimpleNamespace(get=lambda: value))
    def capture():
        captures.append(frame)
        return job(frame)
    def recognize(kind, param, image):
        recognized.append(image)
        return job(SimpleNamespace(nodes=[SimpleNamespace(recognition=SimpleNamespace(all_results=[SimpleNamespace(**_result())]))]))
    controller = SimpleNamespace(post_screencap=capture)
    cid = vision.object_registry.register(controller)
    monkeypatch.setattr(module, "connect_device", lambda: cid)
    monkeypatch.setattr(vision, "check_ocr_files_exist", lambda: True)
    monkeypatch.setattr(vision, "get_or_create_tasker", lambda _: SimpleNamespace(post_recognition=recognize))
    monkeypatch.setattr(vision, "get_screenshots_dir", lambda: tmp_path)
    try:
        module.main()
        assert writes[0]["roi"] == [1100, 670, 52, 50]
        assert len(recognized) == 1 and recognized[0] is frame
        assert len(captures) == (1 if expected == "1.4.0" else 3)
    finally:
        vision.object_registry.unregister(cid)
