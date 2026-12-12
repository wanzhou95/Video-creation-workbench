"""2.0 第二期：多REF/首尾帧/能力矩阵/硅基流动通道/队列闭环。tmp+mock，不计费。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import checker, media, nodes
from app.project import Project


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps(
        {"title": "demo", "format": {"aspect_ratio": "9:16"}}), encoding="utf-8")
    for rel in ["设定集/人物/江临/身份/REF-CHAR-01_v1.png", "设定集/场景/客栈/REF-SCENE-01_v1.png",
                "输入/实景/inn.jpg"]:
        f = root / rel; f.parent.mkdir(parents=True, exist_ok=True); f.write_bytes(b"png")
    (root / "剧集" / "EP001" / "分镜.md").write_text(
        "# 分镜\n\n## SHOT-EP001-01 · 客栈外景\n- 时长：5\n- 运镜：推镜\n- 起点：门外\n"
        "- 动作：走入\n- 终点：柜台前\n- 台词：有人吗\n- 台词声音：关\n"
        "- 输入参考图：REF-CHAR-01（顺序：1）· 设定集/人物/江临/身份/REF-CHAR-01_v1.png；"
        "REF-SCENE-01（顺序：2）· 设定集/场景/客栈/REF-SCENE-01_v1.png（控制：人物与场景一致；不得控制：换装）\n\n"
        "## SHOT-EP001-02 · 柜台\n- 时长：5\n- 运镜：固定\n- 起点：柜台\n- 动作：抬头\n"
        "- 终点：对视\n- 台词：客官\n- 连续：SHOT-EP001-01\n"
        "- 输入参考图：REF-SCENE-01（顺序：1）· 输入/实景/inn.jpg\n", encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(media.settings, "projects_root", tmp_path)
    return Project(root)


def test_parse_multi_ref_and_chain(proj):
    plans = media.parse_shots(proj.ep_dir("EP001"))
    assert [r["role"] for r in plans[0].refs] == ["character", "scene"]
    assert plans[0].dialogue_voice is False
    assert plans[1].chain_prev == "SHOT-EP001-01"


def test_build_job_reference_and_first_last(proj):
    plan = media.parse_shots(proj.ep_dir("EP001"))[0]
    job = media.build_video_job(proj, plan, ep="EP001", run_id="t1", resolution="480P", provider="wan3")
    assert job["parameters"]["mode"] == "reference_image"
    assert len(job["references"]) == 2
    assert all(b["role"] == "reference_image" for b in job["reference_bindings"])
    assert "不生成台词声音" in job["prompt"] and job["parameters"]["dialogue_voice"] is False
    job2 = media.build_video_job(proj, plan, ep="EP001", run_id="t2", resolution="480P",
                                 provider="wan3", first_frame="a.png", last_frame="b.png")
    assert [b["role"] for b in job2["reference_bindings"]] == ["first_frame", "last_frame"]
    with pytest.raises(media.MediaError):  # MiniMax 参考图未确认，灰化拦截
        media.build_video_job(proj, plan, ep="EP001", run_id="t3", resolution="480P",
                              provider="minimax-h3")


def test_preview_video_spec_no_billing(proj, monkeypatch):
    monkeypatch.setattr(media.settings, "wan3_model", "wan3.0-video")
    prev = media.preview_video_spec(proj, media.VideoJobSpec(
        prompt="江临走入客栈", duration=5, provider="wan3", mode="reference_image",
        references=[{"path": "设定集/人物/江临/身份/REF-CHAR-01_v1.png", "role": "character"}],
        dialogue_voice=False))
    assert prev["estimated_cost"] == 1.5 and prev["mode"] == "reference_image"
    assert "不生成台词声音" in prev["prompt"]


def test_checker_ref_reachability(proj):
    assert checker._ref_reachability_errors(proj.root, proj.ep_dir("EP001")) == []
    board = proj.ep_dir("EP001") / "分镜.md"
    board.write_text(board.read_text(encoding="utf-8").replace(
        "设定集/场景/客栈/REF-SCENE-01_v1.png", "设定集/场景/客栈/不存在.png"), encoding="utf-8")
    errs = checker._ref_reachability_errors(proj.root, proj.ep_dir("EP001"))
    assert errs and "不存在" in errs[0]


def test_siliconflow_image_and_voice_mock(proj, monkeypatch):
    import requests
    monkeypatch.setattr(media.settings, "siliconflow_api_key", "test-key")
    class R:
        status_code = 200; content = b"imgbytes"; text = ""
        def json(self): return {"images": [{"url": "https://example.com/a.png"}]}
        def raise_for_status(self): pass
    monkeypatch.setattr(requests, "post", lambda *a, **k: R())
    monkeypatch.setattr(requests, "get", lambda *a, **k: R())
    res = media.run_image("江临", pid="demo", provider="siliconflow", anchor_label="REF-CHAR-01")
    assert res["provider"] == "siliconflow-image" and res["status"] == "succeeded"
    assert Path(res["output_path"]).read_bytes() == b"imgbytes"
    v = media.run_voice("有人吗", pid="demo", provider="siliconflow", shot="SHOT-EP001-01")
    assert v["provider"] == "siliconflow-speech" and v["cost"] > 0


def test_muse_queue_chain_and_confirm(proj):
    nodes.set_project_suite(proj, "muse")
    t1 = nodes.generate(proj, ep="EP001", suite="muse", kind="video", mode="text_to_video",
                        prompt="第一镜", node_id="SHOT-EP001-01",
                        params={"dialogue_voice": False})["task"]
    t2 = nodes.generate(proj, ep="EP001", suite="muse", kind="video", mode="first_frame",
                        prompt="第二镜", node_id="SHOT-EP001-02",
                        params={"chain_prev": "SHOT-EP001-01"})["task"]
    assert t2["blocked_by"] == t1["task_id"] and t2["dialogue_voice"] is True
    assert t1["dialogue_voice"] is False and "不生成台词声音" in t1["prompt"]
    batch = nodes.next_muse_batch(proj, "EP001")
    assert [t["task_id"] for t in batch] == [t1["task_id"]]  # 链内串行
    with pytest.raises(nodes.NodeError):
        nodes.muse_task_action(proj, "EP001", t2["task_id"], "claim")
    nodes.muse_task_action(proj, "EP001", t1["task_id"], "claim")
    nodes.muse_task_action(proj, "EP001", t1["task_id"], "generating")
    # 假回写
    target = proj.root / t1["target"]["path"]
    target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(b"fake-mp4")
    synced = {t["task_id"]: t for t in nodes.sync_muse_tasks(proj, "EP001")}
    assert synced[t1["task_id"]]["status"] == "awaiting_confirm"
    done = nodes.muse_task_action(proj, "EP001", t1["task_id"], "confirm")
    assert done["status"] == "done"
    after = {t["task_id"]: t for t in nodes.sync_muse_tasks(proj, "EP001")}
    assert after[t2["task_id"]]["claimable"] is True
    assert after[t2["task_id"]]["stale"] is True  # 上一镜选定后下游首帧过期标记
    assert media.get_job(t1["task_id"])["selected"] == 1


def test_node_preview_and_confirm_gate(proj):
    prev = nodes.generate(proj, ep="EP001", suite="api", kind="video", mode="text_to_video",
                          prompt="客栈", node_id="SHOT-EP001-01", preview=True,
                          params={"provider": "wan3", "duration": 5})
    assert prev["preview"] and prev["estimated_cost"] >= 0
    with pytest.raises(nodes.NodeError):  # 无 confirm 不计费生成
        nodes.generate(proj, ep="EP001", suite="api", kind="video", mode="text_to_video",
                       prompt="客栈", node_id="SHOT-EP001-01", params={"provider": "wan3"})
    img = nodes.generate(proj, ep="EP001", suite="api", kind="image", mode="text_to_image",
                         prompt="江临", preview=True, params={"provider": "siliconflow"})
    assert img["model"] == "Kwai-Kolors/Kolors" and img["estimated_cost"] == 0
