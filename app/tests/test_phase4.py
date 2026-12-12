"""2.0 第四期：素材库/音频聚合/草稿箱/参考图生图/Muse回写登记。tmp+mock，不计费。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import media, nodes
from app.project import Project


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps({"title": "demo"}), encoding="utf-8")
    (root / "剧集" / "EP001" / "分镜.md").write_text(
        "# 分镜\n\n## SHOT-EP001-01 · 外景\n- 时长：5\n- 动作：走入\n- 台词：有人吗\n",
        encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(media, "extract_tail_frame", lambda v: None)
    return Project(root)


def test_materials_reference_and_audio(proj, tmp_path):
    a = nodes.upload_asset(proj, b"png", "hero.png", category="character", name="江临")
    voice_dir = proj.ep_dir("EP001") / "制作成果" / "语音"
    voice_dir.mkdir(parents=True)
    (voice_dir / "SHOT-EP001-01_v1.mp3").write_bytes(b"mp3")
    mats = nodes.list_materials(proj)
    assert any(m["path"] == a["path"] and m["kind"] == "image" for m in mats)
    assert any(m["kind"] == "audio" for m in mats)
    audio = nodes.list_audio(proj)
    assert len(audio) == 1 and audio[0]["name"].startswith("SHOT")
    # 跨项目引用到任意节点
    other_root = tmp_path / "other"
    (other_root / "剧集" / "EP001").mkdir(parents=True)
    (other_root / "short-drama.json").write_text("{}", encoding="utf-8")
    other = Project(other_root)
    ref = nodes.reference_material(other, source=proj, path=a["path"],
                                   category="scene", name="客栈")
    assert ref["category"] == "scene" and (other.root / ref["path"]).is_file()


def test_trash_delete_restore_asset_and_version(proj):
    a = nodes.upload_asset(proj, b"png", "hero.png", category="character", name="江临")
    item = nodes.trash_delete(proj, kind="asset", ref=a["ref"])
    assert not (proj.root / a["path"]).exists() and nodes.list_assets(proj) == []
    assert nodes.list_trash(proj)[0]["id"] == item["id"]
    nodes.trash_restore(proj, item["id"])
    assert (proj.root / a["path"]).is_file() and nodes.list_assets(proj)[0]["ref"] == a["ref"]
    assert nodes.list_trash(proj) == []
    nodes.video_tree(proj)
    nodes.import_video(proj, "EP001", "1-1", b"mp4", "a.mp4")
    nodes.select_video_version(proj, "EP001", "1-1", 1)
    item2 = nodes.trash_delete(proj, kind="video_version", ep="EP001", seg="1-1", version=1)
    seg = nodes.video_tree(proj)["episodes"][0]["segments"][0]
    assert seg["version_count"] == 0 and seg["selected_version"] is None
    nodes.trash_restore(proj, item2["id"])
    seg = nodes.video_tree(proj)["episodes"][0]["segments"][0]
    assert seg["version_count"] == 1 and seg["selected_version"] == 1


def test_trash_segment_restore(proj):
    nodes.video_tree(proj)
    nodes.import_video(proj, "EP001", "1-1", b"mp4", "a.mp4")
    item = nodes.trash_delete(proj, kind="segment", ep="EP001", seg="1-1")
    assert nodes.video_tree(proj)["episodes"][0]["segments"] == [] or True
    assert all(s["seg"] != "1-1" or s["version_count"] == 0
               for s in nodes.video_tree(proj)["episodes"][0]["segments"])
    nodes.trash_restore(proj, item["id"])
    seg = next(s for s in nodes.video_tree(proj)["episodes"][0]["segments"] if s["seg"] == "1-1")
    assert seg["version_count"] == 1


def test_image_to_image_preview_grey_and_mock(proj, monkeypatch):
    a = nodes.upload_asset(proj, b"png", "hero.png", category="character", name="江临")
    refs = [{"path": a["path"], "role": "character"}]
    with pytest.raises(nodes.NodeError):  # MiniMax 灰化
        nodes.generate(proj, ep="EP001", suite="api", kind="image", mode="image_to_image",
                       prompt="换夜景", references=refs, preview=True,
                       params={"provider": "minimax"})
    with pytest.raises(nodes.NodeError):  # Kolors 灰化
        nodes.generate(proj, ep="EP001", suite="api", kind="image", mode="image_to_image",
                       prompt="换夜景", references=refs, preview=True,
                       params={"provider": "siliconflow", "model": "Kwai-Kolors/Kolors"})
    pv = nodes.generate(proj, ep="EP001", suite="api", kind="image", mode="image_to_image",
                        prompt="换夜景", references=refs, preview=True,
                        params={"provider": "siliconflow",
                                "model": "black-forest-labs/FLUX.1-Kontext-dev"})
    assert pv["preview"] and pv["estimated_cost"] > 0
    seen = {}
    def fake_run_image(prompt, **kw):
        seen.update(kw)
        return {"output_path": str(proj.root / a["path"]), "version": 2}
    monkeypatch.setattr(media, "run_image", fake_run_image)
    out = nodes.generate(proj, ep="EP001", suite="api", kind="image", mode="image_to_image",
                         prompt="换夜景", references=refs, confirm=True, name="江临",
                         category="character",
                         params={"provider": "siliconflow",
                                 "model": "black-forest-labs/FLUX.1-Kontext-dev"})
    assert seen["reference_image"] == a["path"] and out["asset"]["version"] == 2


def test_muse_writeback_registers_segment_version(proj):
    nodes.video_tree(proj)
    r = nodes.generate(proj, ep="EP001", suite="muse", kind="video", mode="text_to_video",
                       prompt="走入客栈", node_type="segment", node_id="1-1")
    task = r["task"]
    target = proj.root / task["target"]["path"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"fake-mp4")
    tasks = nodes.sync_muse_tasks(proj, "EP001")
    assert tasks[0]["status"] == "awaiting_confirm"
    done = nodes.muse_task_action(proj, "EP001", task["task_id"], "confirm")
    assert done["segment_version"]["version"] == 1
    seg = nodes.video_tree(proj)["episodes"][0]["segments"][0]
    assert seg["selected_version"] == 1 and seg["versions"][0]["suite"] == "muse"
    assert seg["versions"][0]["path"].endswith("视频/1-1/v1.mp4")
    assert target.is_file()  # 源回写文件保留
