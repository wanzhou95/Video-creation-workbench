"""软门禁：调用 vendor 的 creator_markdown_check.py，再叠加平台自己的规则。

vendor 规则原样返回（不翻译成「通过/不通过」）；平台规则只在传入 duration_range 时生效，
用来保证每镜时长是视频模型能接受的整数秒。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .config import settings

_CHECK = settings.skills_root / "short-drama" / "scripts" / "creator_markdown_check.py"
_SHOT_SPLIT = re.compile(r"^## (SHOT-[^\n]+)$", re.M)
_DURATION = re.compile(r"^-\s*\**\s*时长\s*\**\s*[：:]\s*([0-9]+(?:\.[0-9]+)?)\s*(?:s|秒)", re.M)


@dataclass
class CheckResult:
    """校验结果：output 为脚本原文（ERROR/WARNING 行原样保留，前端原样展示）。"""
    ok: bool
    output: str

    @property
    def errors(self) -> list[str]:
        """仅抽 ERROR 行（引擎「错误回喂重试」与前端红条都用它）。"""
        return [ln for ln in self.output.splitlines() if ln.startswith("ERROR")]


def _duration_errors(ep_dir: Path, low: int, high: int) -> list[str]:
    board = ep_dir / "分镜.md"
    if not board.exists():
        return []
    text = board.read_text(encoding="utf-8")
    parts = _SHOT_SPLIT.split(text)
    errors: list[str] = []
    for i in range(1, len(parts), 2):
        shot = parts[i].strip()
        body = parts[i + 1] if i + 1 < len(parts) else ""
        match = _DURATION.search(body)
        if not match:
            errors.append(f"ERROR: {shot}: 缺少「- 时长：Ns」，每镜必须写 {low}–{high} 的整数秒")
            continue
        value = float(match.group(1))
        if not value.is_integer() or not (low <= value <= high):
            errors.append(
                f"ERROR: {shot}: 时长 {match.group(1)}s 不合规；每镜必须是 {low}–{high} 的整数秒"
                "（视频模型只收整数秒）"
            )
    return errors


def run_check(
    ep_dir: Path,
    project_root: Path,
    *,
    partial: bool,
    duration_range: tuple[int, int] | None = None,
) -> CheckResult:
    args = [sys.executable, str(_CHECK), str(ep_dir), "--project-root", str(project_root)]
    if partial:
        args.append("--partial")
    env = {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", **os.environ}
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    output = (r.stdout + r.stderr).strip()
    ok = r.returncode == 0
    if duration_range:
        extra = _duration_errors(ep_dir, *duration_range)
        if extra:
            output = "\n".join(filter(None, [output, *extra]))
            ok = False
    return CheckResult(ok=ok, output=output)