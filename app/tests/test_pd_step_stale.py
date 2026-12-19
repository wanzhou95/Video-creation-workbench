"""商品短剧④过期判定按内容指纹，不按文件时间。

回归（2026-12-16 用户截图）：④共8张已就绪8张缺0张，步骤条仍标
「•过期」。根因是旧口径拿③文件 mtime 与设定图目录里最旧文件比，
③被重新保存/清理占位行 touch、或目录里有未引用旧图，就永久误标，
一键自动化还会把④当过期重跑。tmp 项目，mock 不计费。
"""
import json, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import media, pd_auto, product_drama
from app.project import Project

SEG = ("## 段 1｜场 1｜街道 · 开场\n\n"
       "**上传素材**：图 1 = `s1_街道.jpg`（场景首帧）、"
       "图 2 = `p1_木勺.jpg`（道具）\n\n"
       "```text\n分镜1（0-5s）：清晨街道空镜，木勺放在石桌上 图1 图2\n```\n")


def _proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    cfg = {"title": "demo", "generation_suite": "muse",
           "creator_authority": {"production_profile": {"choices": {"form": "商品短剧"}}},
           "format": {"aspect_ratio": "9:16"},
           "product_drama": {"flow": "drama10", "target_seconds": 600,
                             "target_model": "wan3"}}
    (root / "short-drama.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    (root / "剧集" / "EP001" / "视频提示词.md").write_text(SEG, encoding="utf-8")
    return Project(root)


def _ready_images(p):
    """两张引用图落盘并按当前③总结记指纹（模拟生成/上传完成）。"""
    home = p.root / "剧集/EP001/设定图"
    home.mkdir(parents=True, exist_ok=True)
    for a in product_drama.assets_status(p, "EP001")["assets"]:
        f = home / a["file"]
        f.write_bytes(b"jpg")
        product_drama._record_asset_prompt(
            p, "EP001", a["file"], a["prompt_raw"],
            image_mtime=f.stat().st_mtime)
    assert product_drama.assets_status(p, "EP001")["ready"] is True


def test_ready_assets_not_stale_when_prompts_touched(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    _ready_images(p)
    ep = p.root / "剧集/EP001"
    full = ("# 剧本\n\n## 人物表\n\n| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n"
        "|---|---|---|---|---|\n| 路人甲 | 30 | 店主 | 米白大衣低马尾 | 坚定；配角 |\n\n"
        "### 第1场｜街道｜0:00–10:00\n**场景**｜外景·街道·清晨\n"
        "**人物**｜路人甲\n【段落1｜600s｜全景】街道空镜。\n")
    (ep / "原剧本.md").write_text(full, encoding="utf-8")
    (ep / "剧本.md").write_text(full, encoding="utf-8")
    # ③之后被重新保存/touch（内容没变）+ 目录里有未引用旧图
    future = time.time() + 3600
    os.utime(ep / "视频提示词.md", (future, future))
    old = ep / "设定图/旧剧本遗留图.jpg"
    old.write_bytes(b"old")
    past = time.time() - 86400
    os.utime(old, (past, past))
    assert pd_auto.step_stale(p, "EP001", 4) is False
    assert pd_auto.step_stale_reason(p, "EP001", 4) == ""
    # 一键自动化不再把④当过期重跑
    plan = {s["step"]: s for s in pd_auto._plan(p, "EP001", 4)}
    assert plan[4]["done"] is True and plan[4]["stale"] is False
    assert plan[4]["will_run"] is False


def test_true_stale_names_asset_and_upload_clears(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    _ready_images(p)
    ep = p.root / "剧集/EP001"
    # ③改了场景引用内容（清晨街道 -> 雨夜巷口）：该张真过期并点名
    (ep / "视频提示词.md").write_text(
        SEG.replace("清晨街道空镜", "雨夜巷口积水倒影霓虹"), encoding="utf-8")
    assert pd_auto.step_stale(p, "EP001", 4) is True
    reason = pd_auto.step_stale_reason(p, "EP001", 4)
    assert "s1_街道.jpg" in reason
    # 上传替换该张后指纹刷新，过期解除
    product_drama.upload_custom_asset(
        p, "EP001", b"new", "任意名.jpg", kind="scene", name="街道",
        file_id="s1_街道.jpg")
    assert pd_auto.step_stale(p, "EP001", 4) is False


def test_missing_assets_not_stale(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    # 图未齐是未完成，不是过期
    assert pd_auto.step_stale(p, "EP001", 4) is False
    assert pd_auto.step_done(p, "EP001", 4) is False


def test_frontend_step_bar_shows_done_and_reason():
    web = Path(__file__).resolve().parent.parent / "web"
    html = (web / "index.html").read_text(encoding="utf-8")
    assert "pd_step_done" in html and "pd_step_stale_reason" in html
