r"""引擎管线测试（不调模型）：建临时项目 → 假 LLM 跑三阶段 → 校验通过。
运行：cd app && .venv\Scripts\python -m pytest tests -q"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.engine import ORDER, run_stage  # noqa: E402
from app.project import Project  # noqa: E402
from tests.mock_llm import MockLLM  # noqa: E402


def test_engine_pipeline_with_mock_llm(tmp_path: Path):
    p = Project.init(tmp_path / "proj", title="管线测试", aspect="9:16", target_seconds=22)
    p.scaffold_episode("EP001", title="管线测试")
    mock = MockLLM()
    _NO_CHECK = {"storyboard", "image-prompts", "video-prompts", "novel-analyze", "develop", "product-analyze", "script-source", "product-implant", "segment-prompts", "manju-adapt", "manju-segments"}
    _ROOT_TARGETS = {"product-analyze", "novel-analyze", "develop"}  # target_scope="root" 的阶段
    for sid in ORDER:
        r = run_stage(p, "EP001", sid, "mock 简报", client=mock, max_turns=8)
        assert r.ok, f"{sid} 未通过:\n{r.check_output}\n{r.log}"
        if sid in _ROOT_TARGETS:
            assert (p.root / r.target).exists(), f"{sid} root scope 目标未找到: {r.target}"
        else:
            assert (p.ep_dir("EP001") / r.target).exists(), f"{sid} ep scope 目标未找到: {r.target}"
        # manju-segments：mock 整篇一次 overwrite（批校验要求每批段台词齐全，
        # 不能对半拆写），read+write+done=3 轮；其余 no-check 阶段 4 轮
        expect_turns = 3 if sid == "manju-segments" else \
            4 if sid in _NO_CHECK else 5
        assert r.turns == expect_turns, f"{sid} turns={r.turns} 期望 {expect_turns}"


def test_write_tool_rejects_other_files(tmp_path: Path):
    from app.engine import _Toolkit
    from app.skills import STAGES

    p = Project.init(tmp_path / "proj", title="白名单", aspect="9:16")
    p.scaffold_episode("EP001", title="白名单")
    kit = _Toolkit(p, "EP001", STAGES["write"])
    assert kit.write_file("short-drama.json", "{}").startswith("[拒绝]")
    assert kit.write_file("剧集/EP001/分镜.md", "x").startswith("[拒绝]")
    assert kit.write_file("剧集/EP001/剧本.md", "# EP001 测试\n").startswith("[已写入")
