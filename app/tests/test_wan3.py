r"""Wan3（百炼万相3.0）适配器测试：全部离线/零花费，不发起真实 HTTP。
运行：cd app && .venv\Scripts\python -m pytest tests -q"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import media  # noqa: E402
from app import wan3_adapter as wan3  # noqa: E402

ADAPTER = Path(__file__).resolve().parent.parent / "app" / "wan3_adapter.py"


def _png() -> bytes:
    return b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def test_price_by_resolution_and_model():
    """万相3.0 按分辨率计价，与官方表格一致；H3 仍按模型计价。"""
    assert media.price_for("wan3.0-video", "480P") == 0.3
    assert media.price_for("wan3.0-video", "720P") == 0.6
    assert media.price_for("wan3.0-video", "1080P") == 1.2
    assert media.price_for("wan3.0-video-prime", "480P") == 0.45
    assert media.price_for("MiniMax-H3-Lite", "480P") == 0.16
    assert media.price_for("未登记模型", "480P") == 0.0


def test_provider_dispatch(monkeypatch):
    monkeypatch.setattr(media.settings, "video_provider", "wan3")
    monkeypatch.setattr(media.settings, "wan3_model", "wan3.0-video")
    monkeypatch.setattr(media.settings, "wan3_configured", True)
    assert media.active_provider() == "wan3"
    assert media.active_model() == "wan3.0-video"
    assert media.provider_ready() is True
    cmd = media._adapter_cmd("wan3")
    assert cmd[1].endswith("wan3_adapter.py")
    assert len(cmd) == 2, "wan3 适配器是独立脚本，不应再传 provider 参数"
    assert "-h3" in " ".join(media._adapter_cmd("minimax-h3"))
    assert media.available_resolutions("wan3") == ["480P", "720P", "1080P"]


def test_build_job_uses_active_provider(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(media.settings, "video_provider", "wan3")
    monkeypatch.setattr(media.settings, "app_data_dir", tmp_path)
    project = SimpleNamespace(root=tmp_path, config_path=tmp_path / "config.json")
    project.config_path.write_text(json.dumps({"format": {"aspect_ratio": "9:16"}}), encoding="utf-8")
    plan = media.ShotPlan(
        shot="SHOT-001", title="测试镜", duration=5, move="推镜", start="起点",
        action="动作", end="终点", first_frame_prompt="", ref_path="输入/实景/a.png",
        ref_pending=False, control_text="光线；构图", avoid_text="换脸",
    )
    job = media.build_video_job(project, plan, ep="EP001", run_id="run1", resolution="480P")
    assert job["adapter"] == "wan3"
    assert job["parameters"]["resolution"] == "480P"
    assert job["reference_bindings"][0]["role"] == "first_frame"
    assert job["handle_path"].endswith("handle.json")


def test_payload_encodes_first_frame_as_data_uri(tmp_path: Path, monkeypatch):
    image = tmp_path / "first.png"
    image.write_bytes(_png())
    monkeypatch.setenv("WAN3_MODEL", "wan3.0-video")
    job = {
        "project_root": str(tmp_path),
        "prompt": "镜头缓缓推进，暖色调。",
        "parameters": {"duration": 5, "resolution": "480P", "ratio": "9:16"},
        "references": ["first.png"],
        "reference_bindings": [{
            "role": "first_frame", "order": 1, "slot_id": "REF-1", "path": "first.png",
            "label": "首帧", "may_control": ["构图"], "must_not_control": ["换脸"],
        }],
    }
    payload = wan3._payload(job, token="unused")
    assert payload["model"] == "wan3.0-video"
    assert payload["parameters"]["duration"] == 5
    assert payload["parameters"]["prompt_extend"] is False
    media_item = payload["input"]["media"][0]
    assert media_item["type"] == "first_frame"
    assert media_item["url"].startswith("data:image/png;base64,")
    assert base64.b64decode(media_item["url"].split(",", 1)[1]) == _png()


def test_collect_never_resubmits(tmp_path: Path, monkeypatch):
    """collect 模式只查询既有 task_id：任何创建任务的 POST 都必须被视为回归。"""
    calls: list[str] = []

    def fake_request(url, **kw):
        calls.append(url)
        return ({"output": {"task_status": "SUCCEEDED",
                            "video_url": "https://example.test/result.mp4"}}, None)

    monkeypatch.setattr(wan3, "_request_json", fake_request)
    monkeypatch.setattr(wan3, "_download", lambda job, url: tmp_path / "result.mp4")
    job = {"collect_provider_job_id": "task-123", "outputs": ["out.mp4"]}
    source, tid = wan3._poll(job, base="https://example.test", token="x",
                             task_id="task-123", interval=0, timeout=1)
    assert tid == "task-123"
    assert len(calls) == 1
    assert calls[0].endswith("/api/v1/tasks/task-123")
    assert "video-synthesis" not in calls[0]


def test_handle_atomic_write(tmp_path: Path):
    handle = tmp_path / "nested" / "handle.json"
    wan3._record_handle({"handle_path": str(handle)}, "abc-123")
    assert json.loads(handle.read_text(encoding="utf-8")) == {"provider_job_id": "abc-123"}
    assert not list(tmp_path.rglob("*.tmp"))


def test_error_summary_redacts_secrets():
    detail = wan3._safe_detail("Bearer sk-abcdefghijklmnop @ C:/Users/alger/.env")
    assert detail is None
    url = wan3._safe_detail("see https://dashscope.aliyuncs.com/api/v1")
    assert url is None
    assert wan3._safe_detail("duration must be an integer") == "duration must be an integer"


def test_cli_invalid_job_does_not_leak(tmp_path: Path):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    proc = subprocess.run(
        [sys.executable, str(ADAPTER)], input="not-json", capture_output=True,
        text=True, encoding="utf-8", errors="replace", timeout=30, env=env,
    )
    payload = json.loads(proc.stdout)
    assert proc.returncode == 1
    assert "error" in payload
    assert payload["error"]["submitted"] is False
    serialized = json.dumps(payload)
    assert "DASHSCOPE_API_KEY" not in serialized
