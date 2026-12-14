"""节点工作台与工作室流程对齐：四类项目文档集/步号/阶段路由/左侧分类。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import media, nodes
from app.project import Project


def _proj(tmp_path, monkeypatch, form, extra=None):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    cfg = {"title": "demo",
           "creator_authority": {"production_profile": {"choices": {"form": form}}}}
    cfg.update(extra or {})
    (root / "short-drama.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    return Project(root)


def _docs(agg):
    return [(t["step_mark"], t["name"], t["stage"]) for t in agg["texts"]]


def test_drama10_docs_and_views(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, "商品短剧", {"product_drama": {"flow": "drama10"}})
    # 流程外真实存在的旧文档进其他文档，不冒充步骤
    (p.ep_dir("EP001") / "分镜.md").write_text("# 旧分镜\n", encoding="utf-8")
    agg = nodes.aggregate(p)
    assert agg["flow"]["studio_label"] == "商品短剧工作室"
    assert agg["flow"]["flow_label"] == "10分钟植入五步"
    assert _docs(agg) == [("①", "原剧本.md", "script-source"),
                          ("②", "剧本.md", "product-implant"),
                          ("③", "视频提示词.md", "segment-prompts")]
    assert [t["name"] for t in agg["other_texts"]] == ["分镜.md"]
    labels = [v["label"] for v in agg["flow"]["views"]]
    assert "④ 设定图" in labels and "③⑤ 段卡片" in labels
    assert "分镜创作" not in labels and "视频创作" not in labels
    assert all(t["status_label"] == "未生成" for t in agg["texts"])
    # 原剧本可编辑保存回原路径
    nodes.save_text(p, "EP001", "原剧本.md", "# 原剧本\n")
    assert (p.ep_dir("EP001") / "原剧本.md").read_text(encoding="utf-8") == "# 原剧本\n"


def test_product_old_docs(tmp_path, monkeypatch):
    agg = nodes.aggregate(_proj(tmp_path, monkeypatch, "商品短剧"))
    assert agg["flow"]["flow_label"] == "带货短片旧流程"
    assert _docs(agg)[0] == ("①", "商品分析.md", "product-analyze")
    assert ("③", "剧本.md", "write") in _docs(agg)
    assert "原剧本.md" not in [t["name"] for t in agg["texts"]]


def test_manju_docs(tmp_path, monkeypatch):
    agg = nodes.aggregate(_proj(tmp_path, monkeypatch, "二维动态漫"))
    assert agg["flow"]["studio_label"] == "漫剧工作室"
    assert _docs(agg)[:2] == [("②", "原著分析.md", "novel-analyze"),
                              ("②", "分集大纲.md", "develop")]
    assert ("⑤", "分镜.md", "storyboard") in _docs(agg)
    assert "商品分析.md" not in [t["name"] for t in agg["texts"]]


def test_minsu_docs(tmp_path, monkeypatch):
    agg = nodes.aggregate(_proj(tmp_path, monkeypatch, "实拍"))
    assert agg["flow"]["studio_label"] == "民宿工作室"
    assert _docs(agg)[0] == ("③", "剧本.md", "write")
    names = [t["name"] for t in agg["texts"]]
    assert "原著分析.md" not in names and "商品分析.md" not in names
    labels = [v["label"] for v in agg["flow"]["views"]]
    assert "分镜创作" in labels and "视频创作" in labels


def test_frontend_flow_align_wiring():
    adapter = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(encoding="utf-8")
    assert "flow.studio_label" in adapter and "flow.flow_label" in adapter
    assert "data-goto-studio" in adapter and "nodeSegBox" in adapter
    assert "③⑤ 段卡片" in adapter and "第④步「设定图」" in adapter
    assert "other_texts" in adapter
