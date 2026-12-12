"""项目目录管理：直接调用 vendor 的 project_tool.py（init / scaffold-episode），不自己造结构。

附加实景自动回填（1.5 民宿实景接入）：把 `输入/实景/` 的真实 hash 文件名按 REF-SCENE-* 编号顺序
回填到 `输入/场景登记.md` 各条目的 `- 文件：` 字段，让场景登记不再是占位假名字。
"""
from __future__ import annotations

import json
import os
import re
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

    # ---- M2 漫剧 / 民宿：form 检测与设置 ----

    def form(self) -> str:
        """读项目 form：从 creator_authority.production_profile.choices.form 取；
        空字符串 = 未设置（默认按民宿处理）。"""
        cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        authority = cfg.get("creator_authority", {})
        if not isinstance(authority, dict):
            return ""
        choices = authority.get("production_profile", {}).get("choices", {})
        return str((choices or {}).get("form") or (choices or {}).get("production_form") or "")

    def set_form(self, form: str) -> None:
        """写项目 form（二维动态漫 / 国漫二次元 / 实拍 等）。
        只改 creator_authority.production_profile.choices.form 这一字段。"""
        cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        authority = cfg.setdefault("creator_authority", {})
        prod = authority.setdefault("production_profile", {})
        prod["status"] = "accepted"
        choices = prod.setdefault("choices", {})
        choices["form"] = form
        self.config_path.write_text(
            json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    def owner(self) -> str:
        """项目归属账号（short-drama.json 顶层 owner）；空 = 存量项目，视为管理员所有。"""
        try:
            cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        except Exception:
            return ""
        return str(cfg.get("owner") or "")

    def set_owner(self, username: str) -> None:
        cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        cfg["owner"] = username
        self.config_path.write_text(
            json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def note(self) -> str:
        """项目备注（short-drama.json 顶层 note）。"""
        cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        return str(cfg.get("note") or "")

    def update_basic(self, *, title: str | None = None, aspect: str | None = None,
                     target_seconds: int | None = None, note: str | None = None,
                     form: str | None = None) -> None:
        """改项目基础信息：标题 / 画幅 / 目标时长 / 备注 / form。只动 short-drama.json。"""
        cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        if title is not None:
            cfg["title"] = title
        fmt = cfg.setdefault("format", {})
        if aspect is not None:
            fmt["aspect_ratio"] = aspect
        if target_seconds is not None:
            fmt["target_seconds_per_episode"] = target_seconds
        if note is not None:
            cfg["note"] = note
        if form is not None:
            authority = cfg.setdefault("creator_authority", {})
            prod = authority.setdefault("production_profile", {})
            prod["status"] = "accepted"
            prod.setdefault("choices", {})["form"] = form
        self.config_path.write_text(
            json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )


def list_projects() -> list[Project]:
    root = settings.projects_root
    if not root.exists():
        return []
    return [Project(p) for p in sorted(root.iterdir()) if (p / "short-drama.json").exists()]


# ---- 实景自动回填（1.5）----

_REF_HEAD = re.compile(r"^## (REF-SCENE-\d+)\s*·", re.M)
_FILE_LINE = re.compile(r"^- 文件：(.+)$", re.M)


def sync_scene_registry(project: Project) -> list[tuple[str, str]]:
    """把实景目录按名字排序的文件，依次回填到场景登记.md 各 REF-SCENE-* 条目的 `- 文件：` 行。

    返回本次变更的 [(ref_id, new_filename), ...]；无变更返回 []。
    安全：只改 `- 文件：` 这一行，其他字段完全不动；文件不存在或 REF 条目缺失时跳过。
    """
    scenes_md = project.input_dir() / "场景登记.md"
    if not scenes_md.exists():
        return []
    photos_dir = project.input_dir() / "实景"
    if not photos_dir.exists():
        return []

    photos = sorted(p.name for p in photos_dir.iterdir()
                    if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"})
    if not photos:
        return []

    text = scenes_md.read_text(encoding="utf-8")
    # 提取所有 REF-SCENE-* 块的起止位置（按编号排序）
    matches = list(_REF_HEAD.finditer(text))
    if not matches:
        return []
    # 按 REF 编号排序（## REF-SCENE-01 → 01）
    matches.sort(key=lambda m: int(re.search(r"REF-SCENE-(\d+)", m.group(1)).group(1)))

    updates: list[tuple[str, str]] = []
    # 反向遍历才好做切片替换
    for i in range(len(matches)):
        m = matches[i]
        ref_id = m.group(1)
        start = m.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        block = text[start:end]
        # 实景照片不够时跳过（多登了 REF 但照片还没放满）
        photo_idx = len(updates)
        if photo_idx >= len(photos):
            break
        new_file = f"输入/实景/{photos[photo_idx]}"
        new_block, n = _FILE_LINE.subn(f"- 文件：{new_file}", block, count=1)
        if n == 1 and new_block != block:
            updates.append((ref_id, new_file))
            text = text[:start] + new_block + text[end:]

    if updates:
        scenes_md.write_text(text, encoding="utf-8")
    return updates
