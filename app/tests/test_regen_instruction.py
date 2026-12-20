"""单镜/全部重新生成修改意见：进 params + prompt 顶部硬约束，不被去重吞。tmp+mock，不计费。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import media, nodes
from app.project import Project
from app.tests._adapter_src import adapter_source

BOARD = """# 分镜
## SHOT-EP001-01 · 坡道
- 时长：5
- 起点：坡道高处
- 动作：镜头缓推
- 终点：海湾
- 输入参考图：REF-SCENE-01（顺序：1）· 输入/实景/slope.jpg《海边坡道》（用途：起始帧；控制：坡道与海湾；不得控制：人物）
### 首帧提示词
> seaside slope
## SHOT-EP001-02 · 露台
- 时长：5
- 起点：露台
- 动作：镜头横移
- 终点：远山
- 输入参考图：REF-SCENE-01（顺序：1）· 输入/实景/slope.jpg《海边坡道》（用途：起始帧；控制：坡道与海湾；不得控制：人物）
### 首帧提示词
> terrace
"""


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "输入" / "实景").mkdir(parents=True)
    (root / "输入" / "实景" / "slope.jpg").write_bytes(b"jpg")
    (root / "short-drama.json").write_text(json.dumps(
        {"title": "demo", "generation_suite": "muse",
         "format": {"aspect_ratio": "16:9"}}), encoding="utf-8")
    (root / "剧集" / "EP001" / "分镜.md").write_text(BOARD, encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(media, "extract_tail_frame", lambda v: None)
    return Project(root)


def _tasks(proj):
    return nodes.list_muse_tasks(proj, "EP001")


def test_single_shot_instruction_in_params_and_prompt_top(proj):
    out = nodes.export_episode_muse(
        proj, "EP001", regenerate=True, shots=["SHOT-EP001-01"],
        user_instruction="不要有人物；镜头再慢一点")
    assert len(out["created"]) == 1
    tasks = _tasks(proj)
    assert len(tasks) == 1                      # 意见只作用本镜，不串其他镜
    t = tasks[0]
    assert t["node"]["id"] == "1-1"
    assert t["params"]["user_instruction"] == "不要有人物；镜头再慢一点"
    assert t["params"]["user_instructions"] == ["不要有人物", "镜头再慢一点"]
    assert t["prompt"].startswith("# 【最高优先级】用户修改意见")
    assert "1. 不要有人物" in t["prompt"] and "2. 镜头再慢一点" in t["prompt"]
    assert "纯空镜" in t["prompt"]              # 不要有人物展开


def test_empty_instruction_not_carried(proj):
    out = nodes.export_episode_muse(proj, "EP001", regenerate=True,
                                    shots=["SHOT-EP001-01"], user_instruction="  ")
    assert len(out["created"]) == 1
    t = _tasks(proj)[0]
    assert "user_instruction" not in t["params"]
    assert "用户修改意见" not in t["prompt"]


def test_regen_all_instruction_applies_to_each(proj):
    out = nodes.export_episode_muse(proj, "EP001", regenerate=True,
                                    user_instruction="招牌文字保持清晰")
    assert len(out["created"]) == 2
    for t in _tasks(proj):
        assert t["params"]["user_instruction"] == "招牌文字保持清晰"
        assert t["prompt"].startswith("# 【最高优先级】用户修改意见")
        assert "招牌文字保持清晰" in t["prompt"]


def test_new_instruction_not_swallowed_by_dedupe(proj):
    first = nodes.export_episode_muse(proj, "EP001", regenerate=True,
                                      shots=["SHOT-EP001-01"])
    assert len(first["created"]) == 1
    again = nodes.export_episode_muse(proj, "EP001", regenerate=True,
                                      shots=["SHOT-EP001-01"])
    assert again["created"] == [] and len(again["skipped"]) == 1   # 无意见仍去重
    new = nodes.export_episode_muse(proj, "EP001", regenerate=True,
                                    shots=["SHOT-EP001-01"],
                                    user_instruction="镜头再慢一点")
    assert len(new["created"]) == 1                                # 新意见不被吞
    assert new["superseded"] == first["created"]
    by_id = {t["task_id"]: t for t in _tasks(proj)}
    assert by_id[first["created"][0]]["status"] == "cancelled"
    assert by_id[new["created"][0]]["params"]["user_instruction"] == "镜头再慢一点"
    same = nodes.export_episode_muse(proj, "EP001", regenerate=True,
                                     shots=["SHOT-EP001-01"],
                                     user_instruction="镜头再慢一点")
    assert same["created"] == [] and len(same["skipped"]) == 1     # 同意见去重


def test_api_suite_prompt_carries_instruction(proj):
    plan = media.parse_shots(proj.ep_dir("EP001"))[0]
    job = media.build_video_job(proj, plan, ep="EP001", run_id="t1",
                                resolution="480P", provider="wan3",
                                user_instruction="不要有人物")
    assert job["prompt"].startswith("# 【最高优先级】用户修改意见")
    assert "不要有人物" in job["prompt"] and job["user_instruction"] == "不要有人物"
    plain = media.build_video_job(proj, plan, ep="EP001", run_id="t2",
                                  resolution="480P", provider="wan3")
    assert "用户修改意见" not in plain["prompt"]


def test_frontend_dialog_and_queue_card_copy():
    root = Path(__file__).resolve().parents[2]
    js = adapter_source()
    assert "修改意见（可选）" in js
    assert "不要有人物 / 镜头再慢一点 / 招牌文字保持清晰" in js
    assert "JSON.stringify({ shot, confirm: true, instruction })" in js
    assert "JSON.stringify({ instruction })" in js
    assert "修改意见（最高优先级）" in js       # 队列卡可见
    assert "if (!v) return;" in js              # 取消不建任务
