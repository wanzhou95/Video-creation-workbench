"""新建项目目标时长默认空口径（2026-12-21 用户批准修复）。

旧口径：民宿/漫剧新建前端写死 22s 且清空提交强制回 22，概要/卡片/页头
空值回落假秒数，编辑清空保存不生效。新口径三类型统一默认空，
空值显示「未设时长」，PATCH 显式 null 清空、未传字段保持不变，
存量已存 22 不动。tmp，零费用。
"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import main
from app.project import Project

WEB = Path(__file__).resolve().parent.parent / "web"


def _proj(tmp_path, fmt_extra):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    cfg = {"title": "demo", "owner": "alice",
           "creator_authority": {"production_profile": {"choices": {"form": "实拍"}}},
           "format": {"aspect_ratio": "9:16", **fmt_extra}}
    (root / "short-drama.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    return Project(root)


def test_meta_seconds_none_when_unset(tmp_path):
    p = _proj(tmp_path, {"target_seconds_per_episode": None})
    assert main._meta(p, light=True)["seconds"] is None


def test_meta_seconds_keeps_stock_22(tmp_path):
    p = _proj(tmp_path, {"target_seconds_per_episode": 22})
    assert main._meta(p, light=True)["seconds"] == 22


def test_update_basic_clear_target_seconds(tmp_path):
    p = _proj(tmp_path, {"target_seconds_per_episode": 22})
    p.update_basic(title="改名")  # 未传时长保持不变
    assert main._meta(p, light=True)["seconds"] == 22
    p.update_basic(clear_target_seconds=True)
    assert main._meta(p, light=True)["seconds"] is None
    cfg = json.loads(p.config_path.read_text(encoding="utf-8"))
    assert cfg["format"]["target_seconds_per_episode"] is None


def test_frontend_no_hardcoded_default_seconds():
    projects = (WEB / "adapter-projects.js").read_text(encoding="utf-8")
    assert "|| 22" not in projects
    assert "target_seconds: parseInt(q('pfSeconds').value, 10) || null" in projects
    assert "留空=未设时长" in projects
    assert "syncSecondsField" in projects  # 切类型同步标签/上限
    assert "'未设时长'" in projects  # 项目卡空值显示
    init = (WEB / "adapter-init.js").read_text(encoding="utf-8")
    assert "META.seconds || 22" not in init
    assert "未设时长" in init
    studio = (WEB / "adapter-studio-common.js").read_text(encoding="utf-8")
    assert "meta.seconds || 22" not in studio
    parse_load = (WEB / "adapter-parse-load.js").read_text(encoding="utf-8")
    assert "meta.seconds || 22" not in parse_load
