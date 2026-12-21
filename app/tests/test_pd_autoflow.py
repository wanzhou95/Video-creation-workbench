"""商品短剧一键自动化：选步/跳过已完成/过期重生/取消不推进/失败停住/状态持久化（mock）。"""
import json
import os
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import pd_assets, pd_auto, pd_video  # 拆分7a patch目标直引
from app import pd_assets, pd_common, pd_video
from app.project import Project
from tests.test_product_drama_segments import DOC
from app.tests._adapter_src import adapter_source

pd_auto.POLL_SEC = 0.01

# 完整性闸门下「已完成」夹具必须是真完整文档（目标60s、1场全覆盖、
# 台词「来了」与③ DOC 对齐），占位短文会被判未完成重跑
SCRIPT = ("# 测试剧\n\n## 人物表\n\n"
          "| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n"
          "|---|---|---|---|---|\n"
          "| 路人甲 | 30 | 店主 | 米白大衣，低马尾 | 坚定；配角 |\n\n"
          "#### 第1场｜街道 0:00–1:00\n"
          "**场景**｜外景·街道·清晨\n**人物**｜小林\n"
          "【段落1｜60s｜全景】小林走进画面。\n"
          "**小林**（抬头）：来了。\n")


def _proj(tmp_path, suite="api"):
    root = tmp_path / "proj"
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "输入" / "商品图").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps({
        "title": "t", "format": {"aspect_ratio": "16:9"},
        "generation_suite": suite,
        "creator_authority": {"production_profile": {"choices": {"form": "商品短剧"}}},
        "product_drama": {"flow": "drama10", "target_seconds": 60, "target_seconds_manual": True,
                          "target_model": "wan3", "inspiration": "女主翻身",
                          "product": {"name": "测试产品", "selling_points": "卖点",
                                      "price": "9.9"}}}, ensure_ascii=False),
        encoding="utf-8")
    (root / "输入" / "商品图" / "P00_产品包装_原图.png").write_bytes(b"\x89PNGfake")
    return Project(root)


def _wait(p, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        st = pd_auto.public_state(p)
        if st and st["status"] != "running":
            return st
        time.sleep(0.02)
    raise AssertionError(f"自动化未结束: {pd_auto.public_state(p)}")


def _fake_stage(monkeypatch, calls, fail_stage=""):
    docs = {"script-source": "原剧本.md", "product-implant": "剧本.md",
            "segment-prompts": "视频提示词.md"}

    def runner(p, ep, stage, cancel_event):
        calls.append(stage)
        if stage == fail_stage:
            raise pd_auto.AutoError("checker 校验未通过：mock")
        content = DOC if stage == "segment-prompts" else SCRIPT
        (p.ep_dir(ep) / docs[stage]).write_text(content, encoding="utf-8")
        return {"turns": 1}
    monkeypatch.setattr(pd_auto, "STAGE_API_RUNNER", runner)


def test_preview_blockers_and_estimate(tmp_path, monkeypatch):
    p = _proj(tmp_path)
    pv = pd_auto.preview(p, "EP001", 4)
    assert pv["will_run"] == [1, 2, 3, 4]
    assert pv["steps"][4]["beyond_target"] is True
    # Seedance 2.5 未配置提前拦截（只跑到⑤且 API 套；旧 happywan 回退）
    cfg = json.loads(p.config_path.read_text(encoding="utf-8"))
    cfg["product_drama"]["target_model"] = "happywan"
    p.config_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(pd_auto.settings, "ciyuanart_api_key", "")
    pv5 = pd_auto.preview(p, "EP001", 5)
    assert pv5["model"] == "seedance-2.5"
    assert any("CIYUANART_API_KEY" in b for b in pv5["blockers"])
    try:
        pd_auto.start(p, "EP001", 5, confirm=True)
        assert False
    except pd_auto.AutoError as e:
        assert "CIYUANART_API_KEY" in str(e)
    # 未确认不启动
    try:
        pd_auto.start(p, "EP001", 4, confirm=False)
        assert False
    except pd_auto.AutoError:
        pass


def test_run_to_assets_only(tmp_path, monkeypatch):
    """选到设定图只跑到④，不生成视频。"""
    p = _proj(tmp_path)
    calls = []
    _fake_stage(monkeypatch, calls)

    def fake_assets(p_, ep, suite=None, confirm=False, files=None, force=False):
        assert confirm is True
        home = pd_common.asset_home(p_.root, ep)
        home.mkdir(parents=True, exist_ok=True)
        for a in pd_assets.assets_status(p_, ep)["assets"]:
            (home / a["file"]).write_bytes(b"fake")
        return {"suite": suite, "results": [], "remaining_missing": []}
    monkeypatch.setattr(pd_assets, "generate_assets", fake_assets)  # 拆分7a：pd_auto已直引
    pd_auto.start(p, "EP001", 4, confirm=True)
    st = _wait(p)
    assert st["status"] == "done", st
    assert calls == ["script-source", "product-implant", "segment-prompts"]
    assert [s["status"] for s in st["steps"]] == \
        ["done", "done", "done", "done", "beyond_target"]
    assert not pd_auto.splice_path(p, "EP001").exists()


def test_run_to_video_with_splice_and_skip_done(tmp_path, monkeypatch):
    """已完成步跳过；跑到⑤含逐段生成与拼接。"""
    p = _proj(tmp_path)
    ep_dir = p.ep_dir("EP001")
    (ep_dir / "原剧本.md").write_text(SCRIPT, encoding="utf-8")
    (ep_dir / "剧本.md").write_text(SCRIPT, encoding="utf-8")
    (ep_dir / "视频提示词.md").write_text(DOC, encoding="utf-8")
    home = pd_common.asset_home(p.root)
    home.mkdir(parents=True, exist_ok=True)
    for a in pd_assets.assets_status(p)["assets"]:
        (home / a["file"]).write_bytes(b"fake")
    calls = []
    _fake_stage(monkeypatch, calls)

    def fake_seg(p_, ep, index, model=None, resolution="720P", instruction=""):
        out = p_.ep_dir(ep) / "制作成果" / "视频" / f"SEG-{index:02d}_v1.mp4"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"mp4fake")
        pd_video.register_segment_version(p_, ep, index, out, model=model, cost=1.0)
        return {"index": index, "path": out.relative_to(p_.root).as_posix()}
    monkeypatch.setattr(pd_video, "run_segment_api", fake_seg)  # 拆分7a：pd_auto已直引

    def fake_splice(p_, ep="EP001", runner=None):
        out = pd_auto.splice_path(p_, ep)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"final")
        return {"path": out.relative_to(p_.root).as_posix(), "segments": 2, "size": 5}
    monkeypatch.setattr(pd_video, "splice_segments", fake_splice)  # 拆分7a：pd_auto已直引
    pd_auto.start(p, "EP001", 5, confirm=True)
    st = _wait(p)
    assert st["status"] == "done", st
    assert calls == []  # ①②③已完成全跳过
    assert [s["status"] for s in st["steps"]] == ["skipped"] * 4 + ["done"]
    assert st["splice"]["path"].endswith("_成片.mp4")


def test_failure_stops_and_resume(tmp_path, monkeypatch):
    p = _proj(tmp_path)
    calls = []
    _fake_stage(monkeypatch, calls, fail_stage="product-implant")
    pd_auto.start(p, "EP001", 3, confirm=True)
    st = _wait(p)
    assert st["status"] == "failed" and "checker" in st["error"]
    assert [s["status"] for s in st["steps"][:3]] == ["done", "failed", "pending"]
    # 修正后继续：①跳过，从②续跑
    calls.clear()
    _fake_stage(monkeypatch, calls)
    pd_auto.start(p, "EP001", 3, confirm=True)
    st = _wait(p)
    assert st["status"] == "done", st
    assert calls == ["product-implant", "segment-prompts"]
    assert st["steps"][0]["status"] == "skipped"


def test_cancel_stops_advancing(tmp_path, monkeypatch):
    p = _proj(tmp_path, suite="muse")
    # Muse 套①建任务后一直等回写；取消后不推进②
    pd_auto.start(p, "EP001", 5, confirm=True)
    deadline = time.time() + 5
    while time.time() < deadline:
        st = pd_auto.public_state(p)
        if st and st.get("task_ids"):
            break
        time.sleep(0.02)
    out = pd_auto.cancel(p, "EP001")
    assert out["cancelled"] is True
    st = _wait(p)
    assert st["status"] == "cancelled", st
    assert not (p.ep_dir("EP001") / "剧本.md").exists()
    tasks = list((p.ep_dir("EP001") / ".muse-tasks").glob("*.json"))
    assert tasks and json.loads(tasks[0].read_text(encoding="utf-8"))["status"] == "cancelled"


def test_state_persisted_and_interrupted(tmp_path):
    """刷新恢复：状态落盘；线程不在时标 interrupted 可续跑。"""
    p = _proj(tmp_path)
    state = {"id": "AUTO-test", "ep": "EP001", "target_step": 4, "suite": "api",
             "model": "wan3", "status": "running", "started_at": time.time(),
             "steps": [], "detail": "x"}
    pd_auto._save_state(p, "EP001", state)
    st = pd_auto.public_state(p)
    assert st["interrupted"] is True and st["alive"] is False
    assert (p.ep_dir("EP001") / "自动化运行.json").is_file()


def _write_done_docs(p, stale=False):
    ep_dir = p.ep_dir("EP001")
    (ep_dir / "原剧本.md").write_text(SCRIPT, encoding="utf-8")
    (ep_dir / "剧本.md").write_text(SCRIPT, encoding="utf-8")
    (ep_dir / "视频提示词.md").write_text(DOC, encoding="utf-8")
    home = pd_common.asset_home(p.root)
    home.mkdir(parents=True, exist_ok=True)
    for a in pd_assets.assets_status(p)["assets"]:
        (home / a["file"]).write_bytes(b"fake")
    now = time.time()
    # stale：①比②③新（①刚重生），②③过期；否则按序递增未过期
    times = {"原剧本.md": now, "剧本.md": now - 100, "视频提示词.md": now - 90} \
        if stale else {"原剧本.md": now - 100, "剧本.md": now - 90,
                       "视频提示词.md": now - 80}
    for name, ts in times.items():
        os.utime(ep_dir / name, (ts, ts))
    for f in home.iterdir():
        os.utime(f, (now - 70, now - 70))


def test_stale_steps_regenerate_not_skip(tmp_path, monkeypatch):
    """②③已过期：preview 标将重新生成，执行真重跑②③④，不跳过。"""
    p = _proj(tmp_path)
    _write_done_docs(p, stale=True)
    pv = pd_auto.preview(p, "EP001", 4)
    assert pv["will_run"] == [2, 3, 4], pv
    assert [s["stale"] for s in pv["steps"]] == [False, True, True, False, False]
    assert any("已过期步将重新生成" in n for n in pv["notes"])
    calls, asset_forces = [], []
    _fake_stage(monkeypatch, calls)

    def fake_assets(p_, ep, suite=None, confirm=False, files=None, force=False):
        asset_forces.append(force)
        return {"suite": suite, "results": [], "remaining_missing": []}
    monkeypatch.setattr(pd_assets, "generate_assets", fake_assets)  # 拆分7a：pd_auto已直引
    pd_auto.start(p, "EP001", 4, confirm=True)
    st = _wait(p)
    assert st["status"] == "done", st
    assert calls == ["product-implant", "segment-prompts"]
    assert asset_forces == [True]  # ④已有图也强制重生
    assert [s["status"] for s in st["steps"]] == \
        ["skipped", "done", "done", "done", "beyond_target"]
    assert [s["rerun"] for s in st["steps"][:4]] == [False, True, True, True]
    assert "已重新生成" in st["steps"][1]["detail"]


def test_fresh_done_steps_still_skip(tmp_path):
    """未过期已完成：preview 不重跑（继续自动化同口径）。"""
    p = _proj(tmp_path)
    _write_done_docs(p, stale=False)
    pv = pd_auto.preview(p, "EP001", 4)
    assert pv["will_run"] == []
    assert not any(s["stale"] for s in pv["steps"])


def test_product_image_blocker_and_upload_recognized(tmp_path):
    """无商品图：preview 先拦截不启动；上传 hash 名 jpg 后④认并复制原图。"""
    p = _proj(tmp_path)
    _write_done_docs(p, stale=False)
    home = pd_common.asset_home(p.root)
    for f in home.iterdir():
        f.unlink()
    for f in (p.root / "输入" / "商品图").iterdir():
        f.unlink()
    pv = pd_auto.preview(p, "EP001", 4)
    assert any("上传商品图" in b for b in pv["blockers"]), pv["blockers"]
    try:
        pd_auto.start(p, "EP001", 4, confirm=True)
        assert False
    except pd_auto.AutoError as e:
        assert "上传商品图" in str(e)
    # 页面缩略图同源目录上传（hash 文件名）后不再拦截，④复制第一张原图
    (p.root / "输入" / "商品图" / "e03bd14551d594fa8a2369caa5ee7e19.jpg") \
        .write_bytes(b"\xff\xd8fakejpg")
    pv = pd_auto.preview(p, "EP001", 4)
    assert not any("上传商品图" in b for b in pv["blockers"])
    prod = next(a for a in pd_assets.assets_status(p)["assets"]
                if a["kind"] == "product")
    # 商品原图已自动关联落盘就绪，不再走生成复制
    assert prod["exists"] and prod["library_auto_linked"]
    assert (home / prod["file"]).read_bytes() == b"\xff\xd8fakejpg"


def test_frontend_wiring():
    web = Path(__file__).resolve().parent.parent / "web"
    js = adapter_source()
    for token in ("pdAutoBtn", "pdAutoPanel", "pdAutoOpenDialog", "一键自动化",
                  "/product-drama/auto/preview", "/product-drama/auto/start",
                  "/product-drama/auto/cancel", "取消自动化", "继续自动化",
                  "跑到", "已过期·将重新生成", "已重新生成",
                  "已完成且未过期步自动跳过"):
        assert token in js, token
