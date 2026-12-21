"""③续写/轮次事故回归（2026-12-18 羊年垃圾袋）：30轮到顶断掉、
续写整篇 overwrite 重写段数变少、write_file 缺 content 白耗轮次。
mock 验证，不调模型不扣费。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.engine import _Toolkit, _scaled_turns, run_stage  # noqa: E402
from app.llm import Reply, ToolCall  # noqa: E402
from app.project import Project  # noqa: E402
from app.skills import STAGES  # noqa: E402
from app.tests._adapter_src import adapter_source


def _proj(tmp_path: Path) -> Project:
    p = Project.init(tmp_path / "proj", title="续写轮次", aspect="9:16",
                     target_seconds=600)
    p.scaffold_episode("EP001", title="续写轮次")
    p.set_product_drama({"flow": "drama10", "target_seconds": 600})
    return p


def _seg(n: int) -> str:
    return (f"## 段{n}｜场{n}（0:00-0:12，12秒）\n上传素材：\n图1=主角.jpg\n"
            "```text\n整体描述：推进。\n引用：图1 主角。\n"
            "分镜1（0-2秒）：抬头。\n分镜2（2-4秒）：走近。\n"
            "分镜3（4-6秒）：停步。\n分镜4（6-8秒）：开口。\n"
            "分镜5（8-10秒）：反应。\n分镜6（10-12秒）：收尾。\n"
            "音效：环境声。\n风格：写实。\n负向：字幕、水印。\n```\n")


def test_continue_mode_rejects_overwrite(tmp_path: Path):
    p = _proj(tmp_path)
    kit = _Toolkit(p, "EP001", STAGES["segment-prompts"], continue_mode=True)
    kit.target.parent.mkdir(parents=True, exist_ok=True)
    kit.target.write_text(_seg(1) + _seg(2), encoding="utf-8")
    out = kit.write_file("视频提示词.md", _seg(1), mode="overwrite")
    assert out.startswith("[拒绝]") and "续写" in out
    assert "段2" in kit.target.read_text(encoding="utf-8")  # 旧版保留
    out = kit.write_file("视频提示词.md", _seg(3), mode="append")
    assert out.startswith("[已写入 append]")


def test_overwrite_shrink_blocked_after_first(tmp_path: Path):
    p = _proj(tmp_path)
    kit = _Toolkit(p, "EP001", STAGES["segment-prompts"],
                   require_overwrite_first=True)
    out = kit.write_file("视频提示词.md", _seg(1) + _seg(2) + _seg(3),
                         mode="overwrite")
    assert out.startswith("[已写入 overwrite]")
    out = kit.write_file("视频提示词.md", _seg(1), mode="overwrite")
    assert out.startswith("[拒绝]") and "少于现有" in out
    assert "段3" in kit.target.read_text(encoding="utf-8")


class _MalformedThenWrite:
    """先发缺 content 的空调用，再正常写一段后停。"""
    def __init__(self):
        self.step = 0
        self.saw_param_error = False

    def chat(self, messages, tools):
        self.step += 1
        if any("参数错误" in str(m.get("content") or "")
               for m in messages if m.get("role") == "tool"):
            self.saw_param_error = True
        if self.step <= 3:
            return Reply(tool_calls=[ToolCall(
                id=f"bad{self.step}", name="write_file",
                arguments={"path": "视频提示词.md", "mode": "append"})])
        if self.step == 4:
            return Reply(tool_calls=[ToolCall(
                id="w1", name="write_file",
                arguments={"path": "视频提示词.md", "content": _seg(1),
                           "mode": "overwrite"})])
        return Reply(text="完成")


def test_missing_content_tolerated_and_turns_extended(tmp_path: Path):
    p = _proj(tmp_path)
    (p.ep_dir("EP001") / "剧本.md").write_text("# 剧本\n场1 台词。\n",
                                               encoding="utf-8")
    mock = _MalformedThenWrite()
    # max_turns=4：3 次空调用不计轮次，仍能写成并收尾判定
    res = run_stage(p, "EP001", "segment-prompts", "mock 简报",
                    client=mock, max_turns=4)
    assert mock.saw_param_error
    assert (p.ep_dir("EP001") / "视频提示词.md").is_file()
    # 只写 1 段/600s 完整性不足：必须明示未完成原因而非静默结束
    assert not res.ok
    assert "未完成" in res.incomplete_reason


class _AlwaysTool:
    def __init__(self):
        self.calls = 0

    def chat(self, messages, tools):
        self.calls += 1
        return Reply(tool_calls=[ToolCall(
            id=f"r{self.calls}", name="read_file",
            arguments={"path": "剧集/EP001/剧本.md"})])


def test_turn_limit_scaled_by_target_and_reason(tmp_path: Path):
    p = _proj(tmp_path)
    (p.ep_dir("EP001") / "剧本.md").write_text("# 剧本\n场1 台词。\n",
                                               encoding="utf-8")
    # 600s≈50段：轮次上限放大到 >30，不再写死 30 轮断掉
    assert _scaled_turns(p, "EP001", "segment-prompts", 30) > 30
    # 模型只重复读同一文件：无进展先自动续跑重下发任务2次，
    # 仍无进展早停，不烧满放大后的轮次
    mock = _AlwaysTool()
    res = run_stage(p, "EP001", "segment-prompts", "mock 简报", client=mock)
    assert res.turns <= 24, res.turns
    assert any("自动续跑" in x for x in res.log), res.log
    assert "无进展" in res.incomplete_reason


def test_frontend_shows_incomplete_reason():
    root = Path(__file__).resolve().parent.parent
    adapter = adapter_source()
    assert "j.incomplete_reason" in adapter
    main = (root / "app" / "main.py").read_text(encoding="utf-8") + (root / "app" / "routes_projects.py").read_text(encoding="utf-8")  # 6c: _run_job 搬 routes_projects
    assert "incomplete_reason" in main
