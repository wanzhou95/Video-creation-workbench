"""段头/分镜时长不一致拦截与一键同步（2026-12-19 用户实测）。

段头 15s、正文分镜改到 28s 时⑤曾按段头 15s 提交，后半分镜被
压缩/丢弃。口径：分镜超时/段头跨度不符硬拦不提交不扣费，未填
满只警告；一键同步按分镜最大结束秒改段头+后续顺延，正文不动；
同步后段长 5–28s，超 28 明示拆段不截断。全部脱敏夹具/mock。
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import pd_video, pd_common, pd_segments
from app.project import Project
from app.tests._adapter_src import adapter_source

WEB = Path(__file__).resolve().parent.parent / "web"


def _seg(n, head, shots):
    return f"""## 段 {n}｜场 1｜荒林 · 段{n}｜{head}｜6分镜

**上传素材**：图片 1 = `s1_荒林.jpg`（荒林）

```
写实短剧，场景参考图片1。
{shots}
负向：不要字幕
```

"""


# 段1 段头15s 分镜到28s（超时）；段2 一致 12s（同步后顺延）
DOC = (
    _seg(1, "1:05–1:20｜15s",
         '分镜1（0-5秒）：全景，甲说："走。"\n'
         "分镜2（5-15s）：近景。\n"
         '分镜6（25-28s）：特写，甲说："劈！"')
    + _seg(2, "1:20–1:32｜12s", "分镜1（0-12s）：全景。"))


def _proj(tmp_path, doc=DOC):
    root = tmp_path / "proj"
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps({
        "title": "t", "format": {"aspect_ratio": "9:16"},
        "product_drama": {"flow": "drama10", "target_seconds": 600,
                          "target_model": "seedance-2.5"}},
        ensure_ascii=False), encoding="utf-8")
    (root / "剧集" / "EP001" / "视频提示词.md").write_text(
        doc, encoding="utf-8")
    p = Project(root)
    home = pd_common.asset_home(p.root)
    home.mkdir(parents=True, exist_ok=True)
    (home / "s1_荒林.jpg").write_bytes(b"\xff\xd8fake")
    return p


def test_overtime_detected_and_blocking():
    parsed = pd_segments.parse_segment_prompts(DOC)
    s1, s2 = parsed["segments"]
    assert s1["duration"] == 15 and s1["header_duration"] == 15
    assert s1["shot_max_end"] == 28 and s1["header_span"] == 15
    mm = s1["duration_mismatch"]
    assert mm["blocking"] is True and mm["kinds"] == ["overtime"]
    assert "段1" in mm["message"] and "段头15s" in mm["message"]
    assert "分镜最大结束28s" in mm["message"]
    assert "一键同步段头" in mm["message"]
    assert s2["duration_mismatch"] is None
    errs = pd_segments.validate_segments(parsed, "seedance-2.5")
    assert any("分镜时长与段头不一致" in e for e in errs)
    comp = pd_segments.segment_completeness(parsed, 27, "seedance-2.5")
    assert comp["duration_mismatch_count"] == 1
    assert comp["duration_mismatch_blocking_count"] == 1


def test_sync_header_28_shifts_following_body_untouched(tmp_path):
    p = _proj(tmp_path)
    pv = pd_segments.sync_segment_durations(p, confirm=False)
    assert pv["changed_count"] == 1 and pv["shifted_count"] == 1
    assert pv["total_before"] == 27 and pv["total_after"] == 40
    assert pv["total_delta"] == 13
    # 预览不写盘
    assert "15s" in (p.root / "剧集/EP001/视频提示词.md").read_text(
        encoding="utf-8")
    out = pd_segments.sync_segment_durations(
        p, confirm=True, expected_mtime=pv["existing_mtime"])
    assert out["backup"] and (p.root / out["backup"]).is_file()
    text = (p.root / "剧集/EP001/视频提示词.md").read_text(
        encoding="utf-8")
    assert "1:05–1:33｜28s" in text          # 段1 段头同步到 28s
    assert "1:33–1:45｜12s" in text          # 段2 起止顺延
    assert '甲说："劈！"' in text            # 正文台词不动
    st = pd_video.segments_status(p, model="seedance-2.5", resolution="480P")
    s1 = st["segments"][0]
    assert s1["duration"] == 28 and s1["submit_seconds"] == 28
    assert s1["duration_mismatch"] is None
    assert s1["price"]["cost"] == round(28 * 0.17, 2)
    assert st["duration_mismatches"] == []


def test_consistent_and_old_118_no_false_positive():
    doc = _seg(1, "0:00–0:12｜11.8s", "分镜1（0-11.8s）：全景。") \
        + _seg(2, "0:12–0:24｜12s", "分镜1（0-12秒）：全景。")
    parsed = pd_segments.parse_segment_prompts(doc)
    assert [s["duration_mismatch"] for s in parsed["segments"]] == [None, None]
    assert pd_segments.validate_segments(parsed, "seedance-2.5") == []
    _new, plan = pd_segments.sync_segment_duration_text(doc)
    assert plan["changed_count"] == 0 and plan["blocked"] == []


def test_underfill_warns_only_and_sync_shrinks():
    doc = _seg(1, "0:00–0:15｜15s", "分镜1（0-10s）：全景。")
    parsed = pd_segments.parse_segment_prompts(doc)
    mm = parsed["segments"][0]["duration_mismatch"]
    assert mm["kinds"] == ["underfill"] and mm["blocking"] is False
    assert "未填满" in mm["message"] and "仅警告不拦生成" in mm["message"]
    assert not any("不一致" in e
                   for e in pd_segments.validate_segments(parsed, "seedance-2.5"))
    new, plan = pd_segments.sync_segment_duration_text(doc)
    assert plan["changed_count"] == 1 and "0:00–0:10｜10s" in new


def test_span_mismatch_blocking_and_sync_fixes_range():
    doc = _seg(1, "0:00–0:20｜15s", "分镜1（0-15s）：全景。")
    parsed = pd_segments.parse_segment_prompts(doc)
    mm = parsed["segments"][0]["duration_mismatch"]
    assert mm["kinds"] == ["span"] and mm["blocking"] is True
    assert "跨度20s" in mm["message"]
    new, plan = pd_segments.sync_segment_duration_text(doc)
    assert plan["changed_count"] == 1 and "0:00–0:15｜15s" in new
    assert pd_segments.parse_segment_prompts(new)["segments"][0][
        "duration_mismatch"] is None


def test_span_only_header_no_seconds_blocking_and_sync():
    doc = _seg(1, "0:00–0:15", "分镜1（0-28s）：全景。")
    parsed = pd_segments.parse_segment_prompts(doc)
    mm = parsed["segments"][0]["duration_mismatch"]
    assert mm["kinds"] == ["span"] and mm["blocking"] is True
    assert mm["header_seconds"] == 15 and mm["shot_seconds"] == 28
    new, plan = pd_segments.sync_segment_duration_text(doc)
    assert plan["changed_count"] == 1 and "0:00–0:28｜28s" in new


def test_over_28_sync_blocked_not_truncated():
    doc = _seg(1, "0:00–0:15｜15s", "分镜1（0-32s）：全景。")
    parsed = pd_segments.parse_segment_prompts(doc)
    mm = parsed["segments"][0]["duration_mismatch"]
    assert mm["blocking"] is True and "拆段" in mm["message"]
    new, plan = pd_segments.sync_segment_duration_text(doc)
    assert plan["changed_count"] == 0 and new == doc
    assert plan["blocked"] and "拆段" in plan["blocked"][0]["reason"]


def test_run_segment_api_and_muse_blocked_no_charge(tmp_path, monkeypatch):
    p = _proj(tmp_path)
    called = []
    monkeypatch.setattr("app.pd_video.run_ciyuan_video",
                        lambda *a, **k: called.append(1))
    with pytest.raises(ValueError, match="分镜时长与段头不一致"):
        pd_video.run_segment_api(p, "EP001", 1, model="seedance-2.5")
    assert called == []                       # 未提交供应商、不扣费
    with pytest.raises(ValueError, match="分镜时长与段头不一致"):
        pd_video.create_segment_muse_task(p, "EP001", 1)
    # 一致段预览总价只算可生成段（不一致段不进总价）
    st = pd_video.segments_status(p, model="seedance-2.5", resolution="480P")
    assert st["preview_total_cost"] == round(12 * 0.17, 2)
    assert any("不一致" in e for e in st["errors"])


def test_prompt_override_edited_longer_blocked_after_save(tmp_path, monkeypatch):
    doc = _seg(1, "0:00–0:15｜15s", "分镜1（0-15s）：全景。")
    p = _proj(tmp_path, doc)
    called = []
    monkeypatch.setattr("app.pd_video.run_ciyuan_video",
                        lambda *a, **k: called.append(1))
    longer = ("写实短剧，场景参考图片1。\n分镜1（0-15s）：全景。\n"
              "分镜2（15-28s）：特写。\n负向：不要字幕")
    with pytest.raises(ValueError, match="分镜最大结束28s"):
        pd_video.run_segment_api(p, "EP001", 1, model="seedance-2.5",
                           prompt_override=longer)
    assert called == []
    # 改稿已落盘保留，同步段头后提交秒数=28
    assert "15-28s" in (p.root / "剧集/EP001/视频提示词.md").read_text(
        encoding="utf-8")
    pd_segments.sync_segment_durations(p, confirm=True, index=1)
    st = pd_video.segments_status(p, model="seedance-2.5", resolution="480P")
    assert st["segments"][0]["submit_seconds"] == 28


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import jobs, main, web_common, media, users
    from app.config import settings
    from fastapi.testclient import TestClient
    users.create_user("boss", "boss-pass-1", "admin")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"
    root.mkdir()
    monkeypatch.setattr(settings, "projects_root", root)
    monkeypatch.setattr(settings, "app_data_dir", tmp_path / "data")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(jobs, "_DB_PATH", tmp_path / "jobs.db")
    jobs.init_jobs_db()
    main.JOBS.clear()
    c = TestClient(main.app)
    assert c.post("/api/login", json={"username": "boss",
                                      "password": "boss-pass-1"}).status_code == 200
    r = c.post("/api/projects", json={"id": "dur_mm", "title": "时长不一致",
                                      "aspect": "9:16", "target_seconds": 600,
                                      "form": "商品短剧"})
    assert r.status_code == 201, r.text
    ep = root / "dur_mm" / "剧集" / "EP001"
    ep.mkdir(parents=True, exist_ok=True)
    (ep / "视频提示词.md").write_text(DOC, encoding="utf-8")
    home = ep / "设定图"
    home.mkdir(exist_ok=True)
    (home / "s1_荒林.jpg").write_bytes(b"\xff\xd8fake")
    return c


def test_batch_skips_mismatch_no_charge(env, monkeypatch):
    ran = []

    def fake_run(p, ep, index, *, model, resolution="480P", instruction="",
                 prompt_override=None, progress_cb=None):
        ran.append(index)
        return {"version": 1, "cost": 2.16, "path": "x.mp4"}

    monkeypatch.setattr(pd_video, "run_segment_api", fake_run)
    base = "/api/projects/dur_mm/product-drama"
    # 单段硬拦：400 不建 job
    r = env.post(f"{base}/segments/1/generate", json={"confirm": True})
    assert r.status_code == 400 and "不一致" in r.json()["detail"]
    # 同步接口预览→确认
    pv = env.post(f"{base}/segment-prompts/sync-durations",
                  json={"confirm": False}).json()
    assert pv["changed_count"] == 1 and pv["total_delta"] == 13
    # 批量：不一致段跳过不扣费，一致段照常
    r = env.post(f"{base}/segments/generate-all", json={"confirm": True})
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["total"] == 1
    assert any(x["index"] == 1 and "不一致" in x["reason"]
               for x in job["skipped"])
    for _ in range(100):
        j = env.get(f"/api/jobs/{job['id']}").json()
        if j.get("status") in ("done", "error", "cancelled"):
            break
        time.sleep(0.05)
    assert ran == [2]


def test_frontend_wiring():
    js = adapter_source()
    assert "pdSyncDurations" in js and "一键同步段头" in js
    assert "同步段头到分镜秒数" in js          # ⑤确认框恢复入口
    assert "duration_mismatch" in js
    assert "分镜最大结束" in js
