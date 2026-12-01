"""假 LLM：按阶段把 vendor 自带样例文档分两次 write_file 写进项目，再 run_check。
只用来证明引擎管线（工具循环 / 白名单 / 校验 / 落盘）是通的——不调模型、不花钱。"""
from __future__ import annotations

from pathlib import Path

from app.config import settings
from app.llm import Reply, ToolCall

_EXAMPLE = settings.skills_root.parent / "examples" / "creator-first" / "EP001"
_DOC = {"write": "剧本.md", "assets": "视觉设定.md", "storyboard": "分镜.md"}


class MockLLM:
    def __init__(self, project_root: Path | None = None, source: Path = _EXAMPLE):
        self.source = source
        self.stage: str | None = None
        self.step = 0
        self._n = 0

    def chat(self, messages: list[dict], tools: list[dict]) -> Reply:
        sysmsg = messages[0]["content"]
        stage = next(s for s in _DOC if f"技能说明：short-drama-{s}" in sysmsg)
        if stage != self.stage:
            self.stage, self.step = stage, 0
        text = (self.source / _DOC[stage]).read_text(encoding="utf-8")
        cut = text.find("\n", len(text) // 2)
        first, second = text[:cut], text[cut:]
        self._n += 1
        calls = {
            0: [("read_file", {"path": "short-drama.json"})],
            1: [("write_file", {"path": f"剧集/EP001/{_DOC[stage]}", "content": first, "mode": "overwrite"})],
            2: [("write_file", {"path": _DOC[stage], "content": second, "mode": "append"})],
            3: [("run_check", {})],
        }.get(self.step, [])
        self.step += 1
        if not calls:
            return Reply(text=f"[mock] {_DOC[stage]} 完成")
        return Reply(tool_calls=[ToolCall(id=f"call_{self._n}_{i}", name=n, arguments=a) for i, (n, a) in enumerate(calls)])
