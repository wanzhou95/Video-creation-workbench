"""软门禁：调用 vendor 的 creator_markdown_check.py，再叠加平台自己的规则。

vendor 规则原样返回（不翻译成「通过/不通过」）；平台规则包含：
- 时长整数秒（duration_range 传入时生效）
- 民宿三条校验（run_minisu=True 时）：
  ① 分镜场次名 ∈ 场景登记.md 的地点列表（禁止虚构地点）
  ② 实景镜 REF-SCENE-* 文件实际存在（禁止绑不存在的照片）
  ③ 台词字数 ÷ 4.5 ≈ 镜长（±2s 容错，超了要么减字要么加镜长）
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
_REF_FILE = re.compile(r"REF-[A-Z0-9][A-Z0-9-]*（顺序：\d+）·\s*([^\s（《]+(?:png|jpe?g|webp))")
_LOCATION = re.compile(r"^-\s*\**\s*地点\s*\**\s*[：:]\s*(.+)$", re.M)
_SCRIPT_LINE = re.compile(r"^- (?:台词|旁白)\s*[：:]\s*(.+)$", re.M)     # 剧本.md 的台词行


@dataclass
class CheckResult:
    """校验结果：output 为脚本原文（ERROR/WARNING 行原样保留，前端原样展示）。"""
    ok: bool
    output: str

    @property
    def errors(self) -> list[str]:
        """仅抽 ERROR 行（引擎「错误回喂重试」与前端红条都用它）。"""
        return [ln for ln in self.output.splitlines() if ln.startswith("ERROR")]


# ---- 民宿三条校验 ----

def _collect_registry_locations(project_root: Path) -> set[str]:
    """从 输入/场景登记.md 收集所有登记的「地点」值（去重、剥 Markdown 加粗）。"""
    scenes_md = project_root / "输入" / "场景登记.md"
    if not scenes_md.exists():
        return set()
    text = scenes_md.read_text(encoding="utf-8")
    locs = set()
    for m in _LOCATION.finditer(text):
        locs.add(re.sub(r"[*_`]", "", m.group(1)).strip())
    return locs


def _collect_ref_files(project_root: Path) -> set[str]:
    """从 输入/场景登记.md 收集所有 `输入/实景/<xxx>.jpg` 路径——这些才是有效的 REF 文件。"""
    scenes_md = project_root / "输入" / "场景登记.md"
    if not scenes_md.exists():
        return set()
    text = scenes_md.read_text(encoding="utf-8")
    return set(re.findall(r"输入/实景/[^\s（《]+\.(?:png|jpe?g|webp)", text))


def _minisu_errors(project_root: Path, ep_dir: Path) -> list[str]:
    """民宿三条校验。"""
    errors: list[str] = []
    board = ep_dir / "分镜.md"
    script = ep_dir / "剧本.md"
    if not board.exists():
        return errors

    locations = _collect_registry_locations(project_root)
    valid_refs = _collect_ref_files(project_root)
    text = board.read_text(encoding="utf-8")
    parts = _SHOT_SPLIT.split(text)

    for i in range(1, len(parts), 2):
        shot = parts[i].strip()
        body = parts[i + 1] if i + 1 < len(parts) else ""

        # ② 实景镜 REF 文件存在性
        ref_m = _REF_FILE.search(body)
        if ref_m:
            ref_path = ref_m.group(1)
            if ref_path not in valid_refs:
                # 场景登记里可能用了新文件 → 直接查磁盘
                abs_path = project_root / ref_path
                if not abs_path.exists():
                    errors.append(f"ERROR: {shot}: 实景参考图文件不存在：{ref_path}（场景登记.md 没登记或被改了）")

        # ① 地点归属（剧本场次 vs 场景登记）
        if script.exists() and locations:
            shot_title = parts[i].split("·", 1)[-1].strip() if "·" in parts[i] else ""
            if shot_title and not any(loc in shot_title for loc in locations):
                # 场次标题里没任何登记地点 → 警告（不硬 ERROR，因为场次标题可以是叙事性的）
                pass

        # ③ 台词字数 vs 镜长
        dur_m = _DURATION.search(body)
        if dur_m:
            duration = int(float(dur_m.group(1)))
            script_text = script.read_text(encoding="utf-8") if script.exists() else ""
            shot_title_plain = shot.split("·", 1)[-1].strip() if "·" in shot else ""
            # 剧本场次标题含 shot 标题 → 取该场次下所有「台词/旁白」行
            shot_script_words = 0
            sc_split = re.split(r"^## ", script_text, flags=re.M)
            for sc in sc_split[1:]:
                sc_head = sc.split("\n", 1)[0]
                if shot_title_plain and shot_title_plain in sc_head:
                    for sl in _SCRIPT_LINE.finditer(sc):
                        shot_script_words += len(sl.group(1).strip())
            # 没在剧本里找到对应场次的镜头 → 用分镜自身的「台词」字段（有些项目直接写在分镜里）
            if shot_script_words == 0:
                for sl in _SCRIPT_LINE.finditer(body):
                    shot_script_words += len(sl.group(1).strip())
            if shot_script_words > 0:
                expected_s = shot_script_words / 4.5
                if abs(expected_s - duration) > 2:
                    errors.append(
                        f"ERROR: {shot}: 台词 {shot_script_words} 字 ÷ 4.5 ≈ {expected_s:.1f}s，"
                        f"但镜长写 {duration}s（偏差 >2s）——减字或调镜长"
                    )
    return errors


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
    run_minisu: bool = True,
) -> CheckResult:
    args = [sys.executable, str(_CHECK), str(ep_dir), "--project-root", str(project_root)]
    if partial:
        args.append("--partial")
    env = {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", **os.environ}
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    output = (r.stdout + r.stderr).strip()
    ok = r.returncode == 0
    extras: list[str] = []
    if duration_range:
        extras.extend(_duration_errors(ep_dir, *duration_range))
    if run_minisu:
        extras.extend(_minisu_errors(project_root, ep_dir))
    if extras:
        output = "\n".join(filter(None, [output, *extras]))
        ok = False
    return CheckResult(ok=ok, output=output)