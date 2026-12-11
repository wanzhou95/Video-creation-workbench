"""2.0 第一期节点层：聚合/写回冲突/三层资产/双套任务清单。tmp 项目，不碰真实数据，不计费。"""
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
    (root / "剧集" / "EP001" / "剧本.md").write_text("# 剧本\n", encoding="utf-8")
    (root / "剧集" / "EP001" / "分镜.md").write_text(
        "# 分镜\n\n## SHOT-EP001-01 · 客栈外景\n- 时长：5\n- 运镜：推镜\n- 起点：门外\n"
        "- 动作：走入\n- 终点：柜台前\n- 台词：有人吗\n- 输入参考图：REF-CHAR-01\n\n"
        "### 首帧提示词\n> inn exterior\n", encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    return Project(root)


def test_aggregate_and_text_conflict(proj):
    agg = nodes.aggregate(proj)
    assert agg["suite"] in ("api", "muse") and agg["shots"][0]["dialogue"] == "有人吗"
    mtime = agg["texts"][0]["mtime"]
    nodes.save_text(proj, "EP001", "剧本.md", "# 新剧本\n", mtime)
    with pytest.raises(nodes.ConflictError):
        nodes.save_text(proj, "EP001", "剧本.md", "# 冲突\n", mtime - 100)


def test_shot_save_syncs_md(proj):
    board = proj.ep_dir("EP001") / "分镜.md"
    nodes.save_shot(proj, "EP001", "SHOT-EP001-01", {"台词": "店家在吗", "时长": "6"},
                    int(board.stat().st_mtime))
    text = board.read_text(encoding="utf-8")
    assert "- 台词：店家在吗" in text and "- 时长：6" in text and "## SHOT-EP001-01" in text
    with pytest.raises(nodes.NodeError):
        nodes.save_shot(proj, "EP001", "SHOT-EP001-01", {"evil": "x"})


def test_three_layer_asset_upload(proj):
    e1 = nodes.upload_asset(proj, b"png1", "a.png", category="character", name="江临")
    assert e1["ref"] == "REF-CHAR-01" and "人物/江临/身份" in e1["path"]
    e2 = nodes.upload_asset(proj, b"png2", "b.png", category="character", name="江临", look="夜行衣")
    assert "造型/夜行衣" in e2["path"] and e2["ref"] != e1["ref"]
    e3 = nodes.upload_asset(proj, b"png3", "c.png", category="prop", name="断剑", character="江临")
    assert "人物/江临/道具/断剑" in e3["path"]
    assert (proj.root / "设定集" / "人物" / "江临" / "人物.md").exists()
    assert (proj.root / "设定集" / "人物" / "江临" / "造型" / "夜行衣" / "造型.md").exists()
    again = nodes.upload_asset(proj, b"png4", "d.png", category="character", name="江临")
    assert again["ref"] == e1["ref"] and again["version"] == e1["version"] + 1


def test_muse_task_manifest_and_suite(proj):
    nodes.set_project_suite(proj, "muse")
    assert nodes.effective_suite(proj, "EP001") == "muse"
    assert nodes.effective_suite(proj, "EP001", "api") == "api"  # 节点级覆盖
    res = nodes.generate(proj, ep="EP001", suite=None, kind="image", mode="text_to_image",
                         prompt="江临四视图", node_type="character", category="character",
                         name="江临", fragments=["stable_hands"])
    task = res["task"]
    assert task["status"] == "pending" and "五指清晰" in task["prompt"]
    assert (proj.ep_dir("EP001") / ".muse-tasks" / f"{task['task_id']}.json").exists()
    job = media.get_job(task["task_id"])
    assert job["suite"] == "muse" and job["cost"] == 0 and job["task_file"]
    with pytest.raises(nodes.NodeError):  # A 套图片无 confirm 不生成
        nodes.generate(proj, ep="EP001", suite="api", kind="image", mode="text_to_image",
                       prompt="x", category="character", name="江临")
