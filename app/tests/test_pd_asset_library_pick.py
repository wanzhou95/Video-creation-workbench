"""④从素材库选择设定图回归：复制落盘等同上传替换，源保留、旧图备份。

tmp 项目 mock，不计费，不碰真实数据。
"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import media, nodes, product_drama
from app.project import Project

SEG = ("## 段 1｜场 1｜医院 · 缴费\n\n"
       "**上传素材**：图 1 = `s4b_医院缴费窗口.jpg`（场景首帧）\n\n"
       "```text\n分镜1（0-5s）：医院缴费窗口铁栅格半开 图1\n```\n")


def _proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001" / "设定图" / "历史").mkdir(parents=True)
    (root / "输入" / "商品图").mkdir(parents=True)
    (root / "输入" / "参考视频" / "关键帧").mkdir(parents=True)
    cfg = {"title": "demo", "generation_suite": "muse",
           "creator_authority": {"production_profile": {"choices": {"form": "商品短剧"}}},
           "format": {"aspect_ratio": "9:16"},
           "product_drama": {"flow": "drama10", "target_seconds": 600,
                             "target_model": "seedance-2.5"}}
    (root / "short-drama.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    (root / "剧集" / "EP001" / "视频提示词.md").write_text(SEG, encoding="utf-8")
    # 素材库来源：历史版本图 + 输入商品图；参考视频帧不进素材库
    (root / "剧集" / "EP001" / "设定图" / "历史"
     / "s4b_医院缴费窗口_v1.jpg").write_bytes(b"old-version")
    (root / "输入" / "商品图" / "包装.png").write_bytes(b"product")
    (root / "输入" / "参考视频" / "关键帧" / "f001.jpg").write_bytes(b"frame")
    return Project(root)


def test_library_lists_history_and_input_not_video_frames(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    paths = [m["path"] for m in nodes.list_materials(p)
             if m["kind"] == "image"]
    assert any("历史/s4b_医院缴费窗口_v1.jpg" in x for x in paths)
    assert any(x.startswith("输入/商品图/") for x in paths)
    assert not any("参考视频" in x for x in paths)


def test_pick_from_library_lands_ready_and_keeps_source(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    home = p.root / "剧集" / "EP001" / "设定图"
    (home / "s4b_医院缴费窗口.jpg").write_bytes(b"wrong-image")
    out = product_drama.pick_asset_from_library(
        p, "EP001", kind="scene", name="医院缴费窗口",
        file_id="s4b_医院缴费窗口.jpg",
        source_path="剧集/EP001/设定图/历史/s4b_医院缴费窗口_v1.jpg")
    assert out["status"] == "picked_from_library"
    assert (home / "s4b_医院缴费窗口.jpg").read_bytes() == b"old-version"
    # 源保留 + 旧图备份历史
    assert (home / "历史" / "s4b_医院缴费窗口_v1.jpg").read_bytes() == b"old-version"
    backups = [f.read_bytes() for f in (home / "历史").glob("s4b_医院缴费窗口_v*.jpg")]
    assert b"wrong-image" in backups
    st = product_drama.assets_status(p, "EP001")
    a = st["assets"][0]
    assert a["exists"] and not a["prompt_stale"] and st["ready"]


def test_pick_rejects_outside_and_non_image(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    for bad in ("../outside.jpg", "剧集/EP001/视频提示词.md", "不存在.jpg"):
        try:
            product_drama.pick_asset_from_library(
                p, "EP001", kind="scene", name="医院缴费窗口",
                file_id="s4b_医院缴费窗口.jpg", source_path=bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    assert not (p.root / "剧集" / "EP001" / "设定图"
                / "s4b_医院缴费窗口.jpg").exists()


def test_frontend_library_pick_wiring():
    adapter = (Path(__file__).resolve().parent.parent / "web"
               / "adapter.js").read_text(encoding="utf-8")
    for token in ("从素材库选择", "data-pd-library", "pdLibSearch",
                  "pdLibFilter", "assets/from-library", "确认覆盖设定图"):
        assert token in adapter, token


def test_frontend_materials_browser_entry_on_assets_page():
    """④顶部素材库入口（浏览管理）与每卡选图替换区分，工作室/节点都接线。"""
    adapter = (Path(__file__).resolve().parent.parent / "web"
               / "adapter.js").read_text(encoding="utf-8")
    for token in ("data-pd-materials-browser", "pdMaterialsBrowserBtn()",
                  "bindPdMaterialsBrowser(box, reload)",
                  "bindPdMaterialsBrowser(pdBox",
                  "pdMatSearch", "pdMatFilter", "pdMatGrid",
                  "素材库（本项目聚合）", "data-pd-mat-ref",
                  "openMaterialReference"):
        assert token in adapter, token
    # 入口按钮出现在批量下载旁（工作室 </div> 与节点 </p> 两种工具栏）
    assert adapter.count("pdMaterialsBrowserBtn()") == 2  # 工作室+节点两处工具栏
    # 节点素材库引用登记走共享函数，不再有第二份预览逻辑
    assert adapter.count("materials/reference/preview") == 1


def test_frontend_material_dialogs_paginate_not_squish():
    """124 项全渲染曾把网格行压成细条：两弹窗都分页 24/页+行高不压缩。"""
    adapter = (Path(__file__).resolve().parent.parent / "web"
               / "adapter.js").read_text(encoding="utf-8")
    for token in ("MAT_PAGE_SIZE = 24", "matPagerHtml('pdLibPage')",
                  "matPagerHtml('pdMatPage')", "上一页", "下一页",
                  "grid-auto-rows:max-content", "align-content:start",
                  "page = 1; render()"):
        assert token in adapter, token
    # 两个网格都走分页切片，不再 list.map 全量渲染
    assert adapter.count("pg.items.map") == 2
    assert adapter.count("loading=\"lazy\"") >= 2
