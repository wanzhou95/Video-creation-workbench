"""一句话改稿指令（不要有人物）必须进任务并被 checker 拦截。"""
from pathlib import Path

from app import checker, nodes
from app.project import Project


def _proj(tmp_path):
    root = tmp_path / "minsu_x"
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "short-drama.json").write_text(
        '{"form":"实拍","studio":"minsu","episode":"EP001"}', encoding="utf-8")
    (root / "剧集" / "EP001" / "剧本.md").write_text("# EP001 旧\n女人：你好。\n", encoding="utf-8")
    return Project(root)


def test_instruction_in_task_prompt_top_and_params(tmp_path):
    p = _proj(tmp_path)
    out = nodes.create_stage_task(p, ep="EP001", stage="write",
                                  user_instruction="不要有人物")
    t = out["task"]
    assert t["params"]["user_instruction"] == "不要有人物"
    assert t["prompt"].startswith("# 【最高优先级】用户一句话指令")
    assert "1. 不要有人物" in t["prompt"] and "纯空镜" in t["prompt"]
    assert t["checker"]["user_instruction"] == "不要有人物"


def test_new_instruction_supersedes_old_task(tmp_path):
    p = _proj(tmp_path)
    old = nodes.create_stage_task(p, ep="EP001", stage="write")["task"]
    out = nodes.create_stage_task(p, ep="EP001", stage="write",
                                  user_instruction="不要有人物")
    assert out["created"] and out["task"]["task_id"] != old["task_id"]
    tasks = {t["task_id"]: t for t in nodes.list_muse_tasks(p, "EP001")}
    assert tasks[old["task_id"]]["status"] == "cancelled"


def test_checker_blocks_people_when_no_people(tmp_path):
    ep = tmp_path / "EP001"; ep.mkdir()
    (ep / "剧本.md").write_text(
        "# EP001\n女人拖着行李走下石阶。\n主人：住一晚？\n[OS] 旁白：海在往前走。\n",
        encoding="utf-8")
    errs = checker.instruction_errors("write", ep, "不要有人物")
    assert errs and "用户指令未落实" in errs[0] and "重生" in errs[0]


def test_checker_allows_empty_shots_and_narration(tmp_path):
    ep = tmp_path / "EP001"; ep.mkdir()
    (ep / "剧本.md").write_text(
        "# EP001 推开门，就是海\n> 本集纯空镜，不要有人物。\n"
        "石阶小巷向下延伸，巷口正对海湾，蓝色渔船轻晃。\n"
        "[OS] 旁白：推开门，就是海。\n[SFX] 海风。\n", encoding="utf-8")
    assert checker.instruction_errors("write", ep, "不要有人物") == []


def test_frontend_passes_instruction():
    js = (Path(__file__).resolve().parents[1] / "web" / "adapter.js").read_text(encoding="utf-8")
    assert "runStage('write', '剧本', btn, { instruction: t, skipConfirm: true })" in js
    assert "instruction=" in js
