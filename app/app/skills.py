"""技能注册表：把 vendor/drama-skills 的 SKILL.md 与 references 变成阶段引擎可用的系统提示。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .config import settings

_FRONTMATTER = re.compile(r"^---\n.*?\n---\n", re.S)


@dataclass(frozen=True)
class Skill:
    name: str
    refs: tuple[str, ...] = ()          # 额外拼进系统提示的 references 文件名（相对 references/）

    @property
    def dir(self) -> Path:
        return settings.skills_root / self.name

    @property
    def references_dir(self) -> Path:
        return self.dir / "references"

    def _read(self, path: Path) -> str:
        return path.read_text(encoding="utf-8")

    @lru_cache(maxsize=16)
    def system_prompt(self) -> str:
        """SKILL.md（去掉 frontmatter）+ 指定 references 全文；其余 references 由 read_file 工具按需读。"""
        body = _FRONTMATTER.sub("", self._read(self.dir / "SKILL.md")).strip()
        parts = [f"# 技能说明：{self.name}\n\n{body}"]
        for ref in self.refs:
            p = self.references_dir / ref
            if p.exists():
                parts.append(f"\n\n# 参考资料：references/{ref}\n\n{self._read(p)}")
        parts.append(
            "\n\n# 运行环境说明（由应用注入）\n"
            "你在无人值守的自动流程里工作：用户不会回复你。请直接用工具完成任务，不要提问、不要只给建议。\n"
            "可用工具：read_file（读项目文件或本技能 references/ 下的参考文档）、"
            "write_file（写本阶段目标文档，长文档可用 mode=append 分多次写）、"
            "run_check（运行跨文档校验脚本，ERROR 必须修到 0）。"
            "文档里的相对路径均相对于项目根目录。完成后用一句话说明产出即可。"
        )
        return "".join(parts)


@dataclass(frozen=True)
class Stage:
    """一个阶段 = 一个技能 + 一个目标文档 + 一组输入文档（白名单）。"""
    id: str
    skill: Skill
    target: str                       # 相对 剧集/<EP>/
    inputs: tuple[str, ...] = field(default_factory=tuple)   # 相对项目根目录，可含通配
    partial_check: bool = True        # 目标文档之后的阶段还没产出时用 --partial 校验


WRITE = Skill("short-drama-write", ("stage-contract.md", "screenplay-format.md"))
ASSETS = Skill("short-drama-assets", ("stage-contract.md", "continuity-and-locks.md"))
STORYBOARD = Skill("short-drama-storyboard", ())   # references 改为按需读一次，不再每轮重发

STAGES: dict[str, Stage] = {
    "write": Stage("write", WRITE, "剧本.md", inputs=("short-drama.json", "输入/*", "项目文档/*")),
    "assets": Stage("assets", ASSETS, "视觉设定.md", inputs=("short-drama.json", "输入/*", "项目文档/*", "剧集/*/剧本.md")),
    "storyboard": Stage(
        "storyboard", STORYBOARD, "分镜.md",
        inputs=("short-drama.json", "输入/*", "剧集/*/剧本.md", "剧集/*/视觉设定.md", "剧集/*/图片提示词.md"),
    ),
}
ORDER = ("write", "assets", "storyboard")
