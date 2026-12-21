"""项目列表轻量加载回归（2026-12-17 用户截图：列表/换项目加载慢）。

根因：/api/projects 对每个商品短剧项目跑 segments_status 逐视频
ffprobe 读时长（冷 11.3s）。方案1 列表只读配置卡片字段；方案2
⑤完成判定只查段版本登记 selected+成片文件存在。tmp，mock 不计费。
"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import main, pd_assets, pd_auto, pd_video, web_common, product_drama  # 拆分7a patch目标直引
from app.project import Project

SEG = ("## 段 1｜场 1｜街道 · 开场\n\n"
       "**上传素材**：图 1 = `s1_街道.jpg`（场景首帧）\n\n"
       "```text\n分镜1（0-5s）：清晨街道空镜 图1\n```\n")


def _proj(tmp_path):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    cfg = {"title": "demo", "owner": "alice", "note": "备注",
           "creator_authority": {"production_profile": {"choices": {"form": "商品短剧"}}},
           "format": {"aspect_ratio": "9:16", "target_seconds_per_episode": 600},
           "product_drama": {"flow": "drama10", "target_seconds": 600}}
    (root / "short-drama.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    (root / "剧集" / "EP001" / "视频提示词.md").write_text(SEG, encoding="utf-8")
    return Project(root)


def test_light_meta_skips_heavy_status(tmp_path, monkeypatch):
    p = _proj(tmp_path)
    def boom(*a, **k):
        raise AssertionError("列表轻量模式不应跑重状态计算")
    monkeypatch.setattr(pd_video, "segments_status", boom)  # 拆分7a：调用方已直引
    monkeypatch.setattr(pd_assets, "assets_status", boom)  # 拆分7a：调用方已直引
    monkeypatch.setattr(web_common, "_pd_step_state", boom)
    m = main._meta(p, light=True)
    # 卡片字段齐全（列表/换项目弹窗实际用的）
    assert m["id"] == "demo" and m["title"] == "demo"
    assert m["aspect"] == "9:16" and m["seconds"] == 600
    assert m["episode"] == "EP001" and m["owner"] == "alice"
    assert m["note"] == "备注" and m["form"] == "商品短剧"
    assert m["product_drama"]["flow"] == "drama10"
    assert m["docs"] == [] and m["pd_step_done"] == {}


def test_step5_done_lightweight(tmp_path, monkeypatch):
    p = _proj(tmp_path)
    def boom(*a, **k):
        raise AssertionError("⑤完成判定不应跑 segments_status/ffprobe")
    monkeypatch.setattr(pd_video, "segments_status", boom)  # 拆分7a：调用方已直引
    assert pd_auto.step_done(p, "EP001", 5) is False
    # 登记选定版 + 成片文件 + 拼接成片齐 → 完成
    film = p.root / "剧集/EP001/制作成果/段视频/SEG-01_v1.mp4"
    film.parent.mkdir(parents=True)
    film.write_bytes(b"mp4")
    product_drama.register_segment_version(p, "EP001", 1, film)
    assert product_drama.segments_selected_done(p, "EP001") is True
    assert pd_auto.step_done(p, "EP001", 5) is False  # 还没拼接成片
    splice = pd_auto.splice_path(p, "EP001")
    splice.parent.mkdir(parents=True, exist_ok=True)
    splice.write_bytes(b"mp4")
    assert pd_auto.step_done(p, "EP001", 5) is True
    # 选定版文件被删 → 不算完成（旧口径只看 selected 数字会误判）
    film.unlink()
    assert product_drama.segments_selected_done(p, "EP001") is False
