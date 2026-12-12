"""Muse 队列预览：任务清单带 preview.exists，前端队列行渲染媒体预览/占位。tmp mock。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import nodes
from app.project import Project

def test_preview_flag(tmp_path):
    root = tmp_path / "demo"; (root / "剧集" / "EP001" / ".muse-tasks").mkdir(parents=True)
    (root / "short-drama.json").write_text('{"title":"demo"}', encoding="utf-8")
    task = {"task_id": "MT-1", "kind": "image", "status": "pending", "episode": "EP001",
            "target": {"path": "设定集/场景/出租屋/a_v1.png"}}
    (root / "剧集/EP001/.muse-tasks/MT-1.json").write_text(json.dumps(task, ensure_ascii=False), encoding="utf-8")
    p = Project(root)
    t = nodes.sync_muse_tasks(p, "EP001")[0]
    assert t["preview"] == {"exists": False, "path": "设定集/场景/出租屋/a_v1.png"}
    f = root / "设定集/场景/出租屋/a_v1.png"; f.parent.mkdir(parents=True); f.write_bytes(b"png")
    t = nodes.sync_muse_tasks(p, "EP001")[0]
    assert t["preview"]["exists"] is True and t["status"] == "awaiting_confirm"

def test_frontend_preview_markup():
    js = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(encoding="utf-8")
    for mark in ("data-task-doc", "点击看大图", "生成回写后这里会显示", "t.preview"):
        assert mark in js
