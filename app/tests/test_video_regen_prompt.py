"""视频重新生成改提示词+修改意见：⑤/节点同源段、创作页克隆新记录。

mock 生成不真扣费：改后提示词落盘为当前提示词，旧版备份+历史可查，
修改意见最高优先级拼顶部，Muse 任务携带，旧片/旧记录保留。
"""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import create_video as cv
from app import pd_assets, pd_common, pd_doc_edit, pd_video
from app.config import settings
from tests.test_product_drama_produce import _proj
from app.tests._adapter_src import adapter_source


def _ready_proj(tmp_path, monkeypatch):
    from app import media
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    p = _proj(tmp_path)
    home = pd_common.asset_home(p.root)
    home.mkdir(parents=True, exist_ok=True)
    for a in pd_assets.assets_status(p)["assets"]:
        (home / a["file"]).write_bytes(b"\xff\xd8fake")
    return p


def test_update_segment_prompt_backup_and_history(tmp_path, monkeypatch):
    p = _ready_proj(tmp_path, monkeypatch)
    seg = pd_video.segments_status(p)["segments"][0]
    out = pd_doc_edit.update_segment_prompt(p, "EP001", 1, seg["prompt"] + "\n镜头缓推",
                                   instruction="不要有人物", source="regen")
    assert out["changed"] and out["backup"]
    assert (p.root / out["backup"]).is_file()
    doc = (p.ep_dir("EP001") / "视频提示词.md").read_text(encoding="utf-8")
    assert "镜头缓推" in doc
    hist = pd_video.segments_status(p)["segments"][0]["prompt_history"]
    assert hist[0]["source"] == "previous" and "镜头缓推" not in hist[0]["prompt"]
    assert hist[-1]["instruction"] == "不要有人物"
    # 未改动不重复备份
    again = pd_doc_edit.update_segment_prompt(p, "EP001", 1, seg["prompt"] + "\n镜头缓推")
    assert again["changed"] is False and again["backup"] == ""
    with pytest.raises(ValueError):
        pd_doc_edit.update_segment_prompt(p, "EP001", 1, "  ")


def test_run_segment_api_prompt_override_and_instruction(tmp_path, monkeypatch):
    p = _ready_proj(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "ciyuanart_api_key", "mock-key")
    seen = {}

    def fake_ciyuan(client, payload, out_path, progress_cb=None):
        seen["payload"] = payload
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"\x00\x00\x00\x18ftypmp42fake")
        return {"task_id": "mock-task-1"}

    monkeypatch.setattr("app.pd_video.run_ciyuan_video", fake_ciyuan)
    seg = pd_video.segments_status(p)["segments"][0]
    out = pd_video.run_segment_api(
        p, "EP001", 1, model="seedance-2.5", client=object(),
        prompt_override=seg["prompt"] + "\n结尾定格产品",
        instruction="招牌文字保持清晰")
    assert out["version"] == 1
    prompt = seen["payload"]["prompt"]
    assert "结尾定格产品" in prompt
    assert "招牌文字保持清晰" in prompt.split("结尾定格产品")[0]
    assert "最高优先级" in prompt
    st = pd_video.segments_status(p)["segments"][0]
    assert "结尾定格产品" in st["prompt"]
    assert st["versions"][0]["instruction"] == "招牌文字保持清晰"
    assert "结尾定格产品" in st["versions"][0]["prompt"]
    assert st["prompt_history"][-1]["instruction"] == "招牌文字保持清晰"


def test_create_segment_muse_task_carries_edited_prompt(tmp_path, monkeypatch):
    p = _ready_proj(tmp_path, monkeypatch)
    seg = pd_video.segments_status(p)["segments"][0]
    out = pd_video.create_segment_muse_task(
        p, "EP001", 1, instruction="镜头再慢一点",
        prompt_override=seg["prompt"] + "\n雨声渐弱")
    task = out["task"]
    assert "雨声渐弱" in task["prompt"]
    assert "镜头再慢一点" in task["prompt"]
    assert task["params"]["user_instruction"] == "镜头再慢一点"
    assert task["params"]["prompt_edited"] is True
    assert "雨声渐弱" in task["params"]["segment_prompt"]
    assert "雨声渐弱" in pd_video.segments_status(p)["segments"][0]["prompt"]


def test_creation_regenerate_clones_and_keeps_old(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "app_data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "projects_root", tmp_path / "projects")
    alice = {"username": "alice", "role": "user"}
    rec = cv.create_record(alice, prompt="橘猫看海", model="muse",
                           mode="first_frame", duration=10, aspect="9:16",
                           resolution="720P", images=[("a.png", b"\x89PNG")])
    cv._update(rec["id"], status="succeeded", output_path=f"{rec['id']}/output.mp4")
    new = cv.regenerate_record(alice, rec["id"], prompt="橘猫看海，镜头缓推",
                               instruction="不要有人物")
    assert new["id"] != rec["id"] and new["parent_id"] == rec["id"]
    assert new["prompt"] == "橘猫看海，镜头缓推"
    assert new["instruction"] == "不要有人物" and new["prompt_edited"]
    assert len(new["images"]) == 1
    assert (cv.creation_home() / new["images"][0]).is_file()
    records = {r["id"]: r for r in cv.list_records(alice)}
    assert records[rec["id"]]["prompt"] == "橘猫看海"  # 旧记录不动
    tasks = [json.loads(t.read_text(encoding="utf-8")) for t in
             (tmp_path / "data" / "creation_media" / ".muse-tasks").glob("*.json")]
    mine = [t for t in tasks if t["params"]["create_id"] == new["id"]]
    assert len(mine) == 1
    assert "镜头缓推" in mine[0]["prompt"]
    assert "不要有人物" in mine[0]["prompt"]
    assert mine[0]["params"]["user_instruction"] == "不要有人物"
    with pytest.raises(ValueError):
        cv.regenerate_record(alice, rec["id"], prompt="  ")


def test_frontend_regen_wiring():
    adapter = adapter_source()
    for token in ("segRegenForm", "prompt_override", "data-cv-regen",
                  "/regenerate", "挂载素材不变", "修改意见（可选，最高优先级）",
                  "提示词历史"):
        assert token in adapter, token
    # 一键生成全部仍只带统一修改意见，不带单段 prompt_override
    gen_all = adapter.split("box.querySelector('#pdGenAll')")[1].split("box.querySelector('#pdSplice')")[0]
    assert "prompt_override" not in gen_all
    assert "instruction: instruction()" in gen_all
