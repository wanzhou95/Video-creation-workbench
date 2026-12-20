"""⑤保留显示：③变更/损坏后已登记视频段不消失，横幅提醒手动处理。"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import product_drama as pd
from tests.test_product_drama_produce import _proj


def _register(p, indices):
    ep = p.root / "剧集" / "EP001"
    vid = ep / "制作成果" / "视频"
    vid.mkdir(parents=True, exist_ok=True)
    reg = {}
    for i in indices:
        rel = f"剧集/EP001/制作成果/视频/SEG-{i:02d}_v1.mp4"
        (p.root / rel).write_bytes(b"\x00\x00\x00\x18ftypmp42fake")
        reg[str(i)] = {"versions": [{"version": 1, "path": rel}],
                       "selected": 1}
    (ep / "段版本.json").write_text(
        json.dumps(reg, ensure_ascii=False), encoding="utf-8")


def test_normal_consistent_no_orphan(tmp_path):
    p = _proj(tmp_path)  # DOC 2段
    _register(p, [1])
    st = pd.segments_status(p)
    assert len(st["segments"]) == 2
    assert st["orphan_segments"] == []
    assert st["orphan_warning"] == ""


def test_doc_fragment_zero_segments_keeps_registered(tmp_path):
    p = _proj(tmp_path)
    _register(p, [1, 2])
    (p.root / "剧集" / "EP001" / "视频提示词.md").write_text(
        "场景：雪沟\n分镜1（3s）无段头碎片", encoding="utf-8")
    st = pd.segments_status(p)
    assert st["segments"] == []
    assert [s["index"] for s in st["orphan_segments"]] == [1, 2]
    assert all(s["orphan"] and s["versions"] and s["selected"] == 1
               for s in st["orphan_segments"])
    assert "保留显示" in st["orphan_warning"]


def test_registry_beyond_doc_kept_as_orphan(tmp_path):
    p = _proj(tmp_path)  # DOC 2段，登记多出段3
    _register(p, [1, 3])
    st = pd.segments_status(p)
    assert [s["index"] for s in st["segments"]] == [1, 2]
    assert [s["index"] for s in st["orphan_segments"]] == [3]
    assert "段3" in st["orphan_warning"]


def test_doc_save_gate_blocks_fragment_overwrite(tmp_path, monkeypatch):
    from fastapi import HTTPException
    from app import main
    p = _proj(tmp_path)
    monkeypatch.setattr(main, "_project", lambda pid: p)
    with pytest.raises(HTTPException) as ei:
        main.write_doc("x", "视频提示词.md",
                       main.DocIn(content="只有一段碎片，无段头"))
    assert ei.value.status_code == 400
    assert "保存已拦截" in ei.value.detail
    # 原文档未被覆盖
    text = (p.root / "剧集" / "EP001" / "视频提示词.md").read_text(
        encoding="utf-8")
    assert len(pd.parse_segment_prompts(text)["segments"]) == 2


def test_doc_save_normal_backs_up_old(tmp_path, monkeypatch):
    from app import main
    from tests.test_product_drama_segments import DOC
    p = _proj(tmp_path)
    monkeypatch.setattr(main, "_project", lambda pid: p)
    out = main.write_doc("x", "视频提示词.md", main.DocIn(content=DOC))
    assert out["ok"]
    hist = list((p.root / "剧集" / "EP001" / "历史").glob("视频提示词_v*.md"))
    assert len(hist) == 1

def test_orphan_cards_inject_grid_style():
    """③为0段时工具条不渲染，保留卡片渲染前必须注入网格样式，
    否则 seg-grid/seg-card/video 无 CSS，卡片通栏、视频撑满整屏。"""
    js = (Path(__file__).resolve().parent.parent / "web" / "adapter.js"
          ).read_text(encoding="utf-8")
    i = js.index("const orphanHtml")
    assert "ensureSegGridStyle();" in js[max(0, i - 400):i]
    assert "'<div class=\"seg-grid\">' + d.orphan_segments.map" in js

def test_orphan_select_version_when_doc_zero_segments(tmp_path):
    p = _proj(tmp_path)
    _register(p, [1])
    ep = p.root / "剧集" / "EP001"
    rel2 = "剧集/EP001/制作成果/视频/SEG-01_v2.mp4"
    (p.root / rel2).write_bytes(b"\x00\x00\x00\x18ftypmp42fake")
    reg = json.loads((ep / "段版本.json").read_text(encoding="utf-8"))
    reg["1"]["versions"].append({"version": 2, "path": rel2})
    (ep / "段版本.json").write_text(
        json.dumps(reg, ensure_ascii=False), encoding="utf-8")
    (ep / "视频提示词.md").write_text(
        "场景：雪沟\n分镜1（3s）无段头碎片", encoding="utf-8")
    out = pd.select_segment_version(p, "EP001", 1, 2)
    assert out["selected"] == 2
    st = pd.segments_status(p)
    assert st["segments"] == []
    assert st["orphan_segments"][0]["selected"] == 2
    with pytest.raises(ValueError):
        pd.select_segment_version(p, "EP001", 1, 99)
    reg = json.loads((ep / "段版本.json").read_text(encoding="utf-8"))
    reg["1"]["versions"].append(
        {"version": 3, "path": "剧集/EP001/制作成果/视频/SEG-01_v3.mp4"})
    (ep / "段版本.json").write_text(
        json.dumps(reg, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError):
        pd.select_segment_version(p, "EP001", 1, 3)
    reg = json.loads((ep / "段版本.json").read_text(encoding="utf-8"))
    assert reg["1"]["selected"] == 2


def test_orphan_select_buttons_bound():
    js = (Path(__file__).resolve().parent.parent / "web" / "adapter.js"
          ).read_text(encoding="utf-8")
    assert "scope._orphanSegments" in js
    assert "box._orphanSegments = d.orphan_segments" in js
    i = js.index("if (!d.segments.length && orphanHtml)")
    assert "bindSegToolbar(box);" in js[i:i + 500]
