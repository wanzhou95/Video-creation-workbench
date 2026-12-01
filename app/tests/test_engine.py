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
    for sid in ORDER:
        r = run_stage(p, "EP001", sid, "mock 简报", client=mock, max_turns=8)
        assert r.ok, f"{sid} 未通过:\n{r.check_output}\n{r.log}"
        assert (p.ep_dir("EP001") / r.target).exists()
        assert r.turns == 5


def test_write_tool_rejects_other_files(tmp_path: Path):
    from app.engine import _Toolkit
    from app.skills import STAGES

    p = Project.init(tmp_path / "proj", title="白名单", aspect="9:16")
    p.scaffold_episode("EP001", title="白名单")
    kit = _Toolkit(p, "EP001", STAGES["write"])
    assert kit.write_file("short-drama.json", "{}").startswith("[拒绝]")
    assert kit.write_file("剧集/EP001/分镜.md", "x").startswith("[拒绝]")
    assert kit.write_file("剧集/EP001/剧本.md", "# EP001 测试\n").startswith("[已写入")
