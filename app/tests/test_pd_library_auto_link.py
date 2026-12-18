"""图片只进素材库自动关联④回归（2026-12-18 用户定版）。

③资产清单出来后缺图按文件名/资产名/词干自动关联素材库图片
落盘就绪；多候选/无匹配明示待选不乱配；已有图不被覆盖；
商品原图优先；①②③输入清单只列图片名不读内容。
tmp 项目 mock，不计费，不碰真实数据。
"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import media, product_drama
from app.engine import _Toolkit
from app.project import Project
from app.skills import STAGES

SEG = ("## 段 1｜场 1｜医院 · 缴费\n\n"
       "**上传素材**：图 1 = `s4b_医院缴费窗口.jpg`（场景首帧）、"
       "图 2 = `03_苏语安_童年.jpg`（苏语安童年造型）、"
       "图 3 = `_ref_product.png`（垃圾袋包装）、"
       "图 4 = `转让协议.jpg`（转让协议道具）、"
       "图 5 = `s9_不存在的场景.jpg`（场景首帧）\n\n"
       "```text\n分镜1（0-5s）：医院缴费窗口铁栅格半开，苏语安童年站在柜台前 图1 图2\n```\n")


def _proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001" / "设定图").mkdir(parents=True)
    (root / "输入" / "商品图").mkdir(parents=True)
    (root / "素材库").mkdir(parents=True)
    cfg = {"title": "demo", "generation_suite": "muse",
           "creator_authority": {"production_profile": {"choices": {"form": "商品短剧"}}},
           "format": {"aspect_ratio": "9:16"},
           "product_drama": {"flow": "drama10", "target_seconds": 600,
                             "target_model": "seedance-2.5",
                             "product": {"name": "垃圾袋"}}}
    (root / "short-drama.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    (root / "剧集" / "EP001" / "视频提示词.md").write_text(SEG, encoding="utf-8")
    return Project(root)


def _by_file(st):
    return {a["file"]: a for a in st["assets"]}


def test_auto_link_by_stem_name_and_product_original(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    # 素材库：词干同名（无 s4b_ 前缀）、人物名+造型、道具简称
    (p.root / "素材库" / "医院缴费窗口.jpg").write_bytes(b"scene-img")
    (p.root / "素材库" / "苏语安童年造型.png").write_bytes(b"char-img")
    # 商品原图在输入/商品图，包装资产自动关联原图不重画
    (p.root / "输入" / "商品图" / "白底图.png").write_bytes(b"product-orig")
    st = product_drama.assets_status(p, "EP001")
    assets = _by_file(st)
    scene = assets["s4b_医院缴费窗口.jpg"]
    assert scene["exists"] and scene["library_auto_linked"]
    assert scene["library_source"] == "素材库/医院缴费窗口.jpg"
    home = p.root / "剧集" / "EP001" / "设定图"
    assert (home / "s4b_医院缴费窗口.jpg").read_bytes() == b"scene-img"
    # 源文件保留
    assert (p.root / "素材库" / "医院缴费窗口.jpg").read_bytes() == b"scene-img"
    char = assets["03_苏语安_童年.png"]
    assert char["exists"] and char["library_auto_linked"]
    assert (home / "03_苏语安_童年.png").read_bytes() == b"char-img"
    prod = assets["_ref_product.png"]
    assert prod["exists"] and prod["library_auto_linked"]
    assert prod["library_matched_by"] == "商品原图优先"
    assert (home / "_ref_product.png").read_bytes() == b"product-orig"
    # 无匹配明示待选，不乱配、不落盘
    none = assets["s9_不存在的场景.jpg"]
    assert not none["exists"] and none["library_match"] == "none"
    assert not (home / "s9_不存在的场景.jpg").exists()
    # 再次刷新：来源仍明示，不重复复制覆盖
    st2 = product_drama.assets_status(p, "EP001")
    assert _by_file(st2)["s4b_医院缴费窗口.jpg"]["library_auto_linked"]


def test_auto_link_ambiguous_waits_for_pick(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    (p.root / "素材库" / "转让协议.jpg").write_bytes(b"a")
    (p.root / "输入" / "转让协议.png").write_bytes(b"b")
    st = product_drama.assets_status(p, "EP001")
    prop = _by_file(st)["转让协议.jpg"]
    # 精确文件名唯一（素材库那张）优先于词干多候选
    assert prop["exists"] and prop["library_source"] == "素材库/转让协议.jpg"


def test_auto_link_multiple_same_stem_ambiguous(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    (p.root / "素材库" / "医院缴费窗口.jpg").write_bytes(b"a")
    (p.root / "输入" / "医院缴费窗口.png").write_bytes(b"b")
    st = product_drama.assets_status(p, "EP001")
    scene = _by_file(st)["s4b_医院缴费窗口.jpg"]
    assert not scene["exists"] and scene["library_match"] == "ambiguous"
    assert len(scene["library_candidates"]) == 2
    home = p.root / "剧集" / "EP001" / "设定图"
    assert not list(home.glob("s4b_医院缴费窗口.*"))


def test_auto_link_never_overwrites_existing(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    home = p.root / "剧集" / "EP001" / "设定图"
    (home / "s4b_医院缴费窗口.jpg").write_bytes(b"generated")
    (p.root / "素材库" / "医院缴费窗口.jpg").write_bytes(b"library")
    st = product_drama.assets_status(p, "EP001")
    scene = _by_file(st)["s4b_医院缴费窗口.jpg"]
    assert scene["exists"] and not scene["library_auto_linked"]
    assert (home / "s4b_医院缴费窗口.jpg").read_bytes() == b"generated"


def test_text_stage_listing_only_names_library_images(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    (p.root / "素材库" / "医院缴费窗口.jpg").write_bytes(b"\x89PNG" + b"\x00" * 1000)
    (p.root / "输入" / "商品图" / "白底图.png").write_bytes(b"\x89PNG" + b"\x00" * 1000)
    for stage_id in ("script-source", "product-implant", "segment-prompts"):
        assert "素材库/*" in STAGES[stage_id].inputs, stage_id
        kit = _Toolkit(p, "EP001", STAGES[stage_id])
        listing = kit.input_listing()
        assert "素材库/医院缴费窗口.jpg" in listing, stage_id
        assert "素材库图片" in listing and "勿用 read_file" in listing
        # 模型试图读图只拿到短拒绝，不灌二进制
        out = kit.read_file("素材库/医院缴费窗口.jpg")
        assert out.startswith("[二进制文件]") and len(out) < 500


def test_frontend_auto_link_card_wiring():
    adapter = (Path(__file__).resolve().parent.parent / "web"
               / "adapter.js").read_text(encoding="utf-8")
    for token in ("素材库自动关联", "library_auto_linked",
                  "素材库待选", "素材库未匹配·待选",
                  "自动关联④"):
        assert token in adapter, token
    assert "不自动对应" not in adapter
