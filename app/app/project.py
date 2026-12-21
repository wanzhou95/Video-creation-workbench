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

    def product_drama(self) -> dict:
        """商品短剧重构设置（short-drama.json 顶层 product_drama）。

        flow="drama10" = 新五步流程；缺省/其它 = 旧流程（存量项目不变）。
        其余键：target_seconds / target_model / product{name,selling_points,price}
        / instruction（剧本修改意见）/ inspiration / reference{file,duration}。
        """
        try:
            cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        val = cfg.get("product_drama")
        return val if isinstance(val, dict) else {}

    def set_product_drama(self, updates: dict) -> dict:
        cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        cur = cfg.get("product_drama") if isinstance(cfg.get("product_drama"), dict) else {}
        cur.update({k: v for k, v in (updates or {}).items() if v is not None})
        cfg["product_drama"] = cur
        self.config_path.write_text(
            json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return cur

    def manju_drama(self) -> dict:
        """漫剧新流程设置（short-drama.json 顶层 manju_drama）。

        flow="manju10" = 漫剧五步流程；缺省/其它 = 旧漫剧（已下线，
        只给提示）。其余键：target_seconds /
        target_seconds_manual / source_filename / selected_episodes。
        """
        try:
            cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        val = cfg.get("manju_drama")
        return val if isinstance(val, dict) else {}

    def set_manju_drama(self, updates: dict) -> dict:
        cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        cur = cfg.get("manju_drama") if isinstance(cfg.get("manju_drama"), dict) else {}
        cur.update({k: v for k, v in (updates or {}).items() if v is not None})
        cfg["manju_drama"] = cur
        self.config_path.write_text(
            json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return cur

    def note(self) -> str:
        """项目备注（short-drama.json 顶层 note）。"""
        cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        return str(cfg.get("note") or "")

    def update_basic(self, *, title: str | None = None, aspect: str | None = None,
                     target_seconds: int | None = None, note: str | None = None,
                     form: str | None = None,
                     clear_target_seconds: bool = False) -> None:
        """改项目基础信息：标题 / 画幅 / 目标时长 / 备注 / form。只动 short-drama.json。"""
        cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        if title is not None:
            cfg["title"] = title
        fmt = cfg.setdefault("format", {})
        if aspect is not None:
            fmt["aspect_ratio"] = aspect
        if clear_target_seconds:
            fmt["target_seconds_per_episode"] = None
        elif target_seconds is not None:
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

_REF_HEAD = re.compile(r"^## (REF-SCENE-\d+)\s*·\s*(.+)$", re.M)
_FILE_LINE = re.compile(r"^- 文件：(.+)$", re.M)
_PHOTO_EXT = {".jpg", ".jpeg", ".png", ".webp"}
_PLACEHOLDER = re.compile(r"^（(填|待补|按需)")


def _field(block: str, key: str) -> str:
    m = re.search(rf"^-\s*(?:\*\*)?{key}(?:\*\*)?\s*[：:]\s*(.*)$", block, re.M)
    return m.group(1).strip() if m else ""


def scene_photos(project: Project) -> list[str]:
    """输入/实景/ 里实际上传的照片文件名（排序）。"""
    d = project.input_dir() / "实景"
    if not d.exists():
        return []
    return sorted(p.name for p in d.iterdir()
                  if p.is_file() and p.suffix.lower() in _PHOTO_EXT)


def parse_scene_registry(project: Project) -> list[dict]:
    """解析 输入/场景登记.md 的 REF-SCENE-* 条目（以登记文档 + 实际照片为准）。

    每条：ref/place/file/desc/anchor/derived/photo_exists/desc_missing。
    desc_missing=True 表示描述还是占位提示（（填：…）/（待补…））或为空——
    下游写剧本前应先补描述，不能拿占位文字当真实空间描写。
    """
    scenes_md = project.input_dir() / "场景登记.md"
    if not scenes_md.exists():
        return []
    text = scenes_md.read_text(encoding="utf-8")
    matches = list(_REF_HEAD.finditer(text))
    photos = set(scene_photos(project))
    out = []
    for i, m in enumerate(matches):
        block = text[m.start():(matches[i + 1].start() if i + 1 < len(matches) else len(text))]
        file = _field(block, "文件")
        desc = _field(block, "描述")
        anchor = _field(block, "锚点")
        out.append({
            "ref": m.group(1),
            "place": _field(block, "地点") or m.group(2).strip(),
            "file": file,
            "desc": desc,
            "anchor": anchor,
            "derived": re.findall(r"REF-SCENE-\d+-[A-Za-z0-9]+", _field(block, "衍生")),
            "photo_exists": bool(file) and Path(file).name in photos,
            "desc_missing": not desc or bool(_PLACEHOLDER.match(desc)),
            "anchor_missing": not anchor or bool(_PLACEHOLDER.match(anchor)),
        })
    return out


def unregistered_photos(project: Project) -> list[str]:
    """已上传但还没登记进场景登记.md 的实景照片文件名。"""
    used = {Path(e["file"]).name for e in parse_scene_registry(project) if e["file"]}
    return [n for n in scene_photos(project) if n not in used]


def scene_registry_brief(project: Project) -> str:
    """把场景登记拼成下游阶段（剧本/视觉/分镜/提示词）共用的硬约束简报。

    无登记条目返回空串（非民宿项目不受影响）。描述缺失的条目明确标注，
    要求先补描述、不得按占位文字或想象编造空间。
    """
    entries = parse_scene_registry(project)
    if not entries:
        return ""
    lines = [
        "# 场景登记（以实景照片为准，硬约束）",
        "以下地点来自 输入/场景登记.md，每条对应一张实际上传的实景照片。"
        "不是所有镜头都要用场景登记图：只有脚本/分镜明确涉及已登记地点的镜头才绑定对应 "
        "REF-SCENE-* 与照片路径，地点名用原话、不得虚构地点；未涉及已登记场景的镜头不要强行套登记图，"
        "可按剧本描写文生或只带人物/道具参考。涉及登记地点时，空间、陈设、朝向、光线描写"
        "必须贴合登记的描述与锚点（即照片里的真实样子），不得编造照片里没有的家具、窗景或布局。"
        "连贯画面（与上一镜同场景连续动作）必须标注 continuous_with_prev，生成时首帧用上一段"
        "选定版尾帧接力，优先于场景登记图；换场景/非连贯镜头才用场景登记图作首帧。",
    ]
    for e in entries:
        lines.append(f"- {e['ref']} · {e['place']}｜照片：{e['file'] or '（未绑定照片）'}")
        if e["desc_missing"]:
            lines.append("  描述：（尚未填写——不要按想象补空间细节；"
                         "只能用地点名与锚点，缺口在产物里标注待补描述）")
        else:
            lines.append(f"  描述：{e['desc']}")
        if not e["anchor_missing"]:
            lines.append(f"  锚点：{e['anchor']}")
    free = unregistered_photos(project)
    if free:
        lines.append(f"另有 {len(free)} 张已上传实景照片尚未登记（{'、'.join(free)}），"
                     "未登记照片不进可选地点，不要在剧本里使用。")
    return "\n".join(lines)


def sync_scene_registry(project: Project) -> list[tuple[str, str]]:
    """只给「文件」缺失/占位/指向不存在照片的 REF 条目补绑一张未登记照片。

    已登记且照片真实存在的条目绝不改绑——用户在登记页选的哪张照片，
    阶段运行时就必须还是哪张（旧逻辑按文件名排序重排，会把登记关系洗掉）。
    返回本次变更的 [(ref_id, new_file), ...]。
    """
    scenes_md = project.input_dir() / "场景登记.md"
    if not scenes_md.exists():
        return []
    photos = scene_photos(project)
    if not photos:
        return []
    text = scenes_md.read_text(encoding="utf-8")
    matches = list(_REF_HEAD.finditer(text))
    if not matches:
        return []
    used = set()
    blocks = []
    for i, m in enumerate(matches):
        block = text[m.start():(matches[i + 1].start() if i + 1 < len(matches) else len(text))]
        blocks.append(block)
        name = Path(_field(block, "文件")).name
        if name in photos:
            used.add(name)
    free = [n for n in photos if n not in used]
    updates: list[tuple[str, str]] = []
    for i, m in enumerate(matches):
        if not free:
            break
        cur = Path(_field(blocks[i], "文件")).name
        if cur in photos:
            continue  # 已绑真实照片，不动
        new_file = f"输入/实景/{free.pop(0)}"
        if _FILE_LINE.search(blocks[i]):
            blocks[i] = _FILE_LINE.sub(f"- 文件：{new_file}", blocks[i], count=1)
        else:
            head, _, rest = blocks[i].partition("\n")
            blocks[i] = f"{head}\n- 文件：{new_file}\n{rest}"
        updates.append((m.group(1), new_file))
    if updates:
        head = text[:matches[0].start()]
        scenes_md.write_text(head + "".join(blocks), encoding="utf-8")
    return updates
