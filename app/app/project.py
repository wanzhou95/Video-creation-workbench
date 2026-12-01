"""项目目录管理：直接调用 vendor 的 project_tool.py（init / scaffold-episode），不自己造结构。"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from .config import settings

_PROJECT_TOOL = settings.skills_root / "short-drama" / "scripts" / "project_tool.py"


def _run_tool(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    env = {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", **os.environ}
    return subprocess.run(
        [sys.executable, str(_PROJECT_TOOL), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=cwd, env=env,
    )


class Project:
    def __init__(self, root: Path):
        self.root = root.resolve()

    # ---- 路径 ----
    @property
    def config_path(self) -> Path:
        """项目配置 short-drama.json（标题/画幅/目标时长/提示词语言）。"""
        return self.root / "short-drama.json"

    def ep_dir(self, ep: str) -> Path:
        """某一集的目录：剧集/<ep>/（五份 md 与引擎日志都在这里）。"""
        return self.root / "剧集" / ep

    def input_dir(self) -> Path:
        """输入材料目录：卖点.md / 场景登记.md / 实景/。"""
        return self.root / "输入"

    def resolve(self, rel: str) -> Path:
        """把文档里的相对路径解析成绝对路径，并限制在项目目录内。"""
        p = (self.root / rel).resolve()
        if self.root not in p.parents and p != self.root:
            raise PermissionError(f"路径越界: {rel}")
        return p

    # ---- 创建 ----
    @classmethod
    def init(cls, root: Path, *, title: str, aspect: str = "9:16", target_seconds: int | None = None,
             prompt_language: str = "en", language: str = "zh-CN") -> "Project":
        if (root / "short-drama.json").exists():
            raise FileExistsError(f"项目已存在: {root}")
        args = ["init", "--title", title, "--language", language, "--prompt-language", prompt_language,
                "--aspect-ratio", aspect]
        if target_seconds:
            args += ["--target-seconds", str(target_seconds)]
        r = _run_tool(*args, str(root))
        if r.returncode != 0:
            raise RuntimeError(f"project_tool init 失败:\n{r.stdout}\n{r.stderr}")
        proj = cls(root)
        proj.input_dir().mkdir(parents=True, exist_ok=True)
        return proj

    def scaffold_episode(self, ep: str, title: str | None = None) -> Path:
        args = ["scaffold-episode"]
        if title:
            args += ["--title", title]
        r = _run_tool(*args, str(self.root), ep)
        if r.returncode != 0:
            raise RuntimeError(f"scaffold-episode 失败:\n{r.stdout}\n{r.stderr}")
        d = self.ep_dir(ep)
        d.mkdir(parents=True, exist_ok=True)
        # scaffold 会给五份文档都放一个 `<!-- 待补全 -->` 占位；校验脚本的 --partial 只容忍「缺失」不容忍「空骨架」，
        # 所以把刚生成的占位 md 移除，各阶段运行时再写出真正的文档。
        for f in d.glob("*.md"):
            if "待补全" in f.read_text(encoding="utf-8"):
                f.unlink()
        return d

    def status(self) -> str:
        r = _run_tool("status", str(self.root))
        return r.stdout + r.stderr


def list_projects() -> list[Project]:
    root = settings.projects_root
    if not root.exists():
        return []
    return [Project(p) for p in sorted(root.iterdir()) if (p / "short-drama.json").exists()]
