"""漫剧第二季关联：新建项目继承原项目资产，独立演进不回写。

继承（复制，非引用）：项目级共享 人物表.md、共享 设定图/ 顶层
文件（人物/场景/道具图文件名不变 + 差异化/提示词状态 json，
同脸参考仍挂继承图）、画风（short-drama.json style_* 定版）、
世界观/设定类文档（有则继承并标注来源）。
独立：新项目原文版本窗口空起步（默认不带剧本）、分集/②–⑤/
费用账本各自独立；原项目文件只读不改，新项目改人物表/新增
造型不回写。季数=原季数+1（无季数视为第1季→第2季），同一
原项目可关联多个后续季。仅同账号自己的 manju10 项目可作来源，
admin 不跨账号继承（存量无 owner 视为管理员自己的项目）。
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

CHARACTER_REL = "人物表.md"
ASSET_HOME_REL = "设定图"
_IMG_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
_STYLE_KEYS = ("style_id", "style_name", "style_prompt", "style_negative",
               "style_ref", "style_desc", "style_color_light",
               "style_line_texture", "style_source", "style_changed_at")
# 世界观/设定类文档：项目根、输入/、项目开发/ 下文件名含这些词的 md
_WORLD_WORDS = ("世界观", "设定集", "项目设定", "背景设定")
_WORLD_DIRS = ("", "输入", "项目开发")


class SeasonError(ValueError):
    """关联来源非法/继承失败（调用方回滚新建目录，不留残项目）。"""


def season_of(manju: dict | None) -> int:
    try:
        n = int((manju or {}).get("season") or 1)
    except (TypeError, ValueError):
        n = 1
    return n if n >= 1 else 1


def season_source(manju: dict | None) -> dict:
    src = (manju or {}).get("season_source")
    return src if isinstance(src, dict) else {}


def season_label(manju: dict | None) -> str:
    """列表/卡片季数标签：第N季·关联自 名称（ID）；无关联返回空。"""
    src = season_source(manju)
    if not src.get("project_id"):
        return ""
    return (f"第{season_of(manju)}季·关联自 "
            f"{src.get('title') or src['project_id']}（{src['project_id']}）")


def _cfg(p) -> dict:
    try:
        cfg = json.loads(Path(p.config_path).read_text(encoding="utf-8"))
    except Exception:
        return {}
    return cfg if isinstance(cfg, dict) else {}


def project_title(p) -> str:
    return str(_cfg(p).get("title") or Path(p.root).name)


def own_manju10(p, username: str, role: str = "") -> bool:
    """来源资格：manju10 + 同账号自己（admin 不跨账号；无 owner
    存量项目视为管理员自己的，普通账号不可继承）。"""
    if (p.manju_drama() or {}).get("flow") != "manju10":
        return False
    owner = p.owner()
    if owner:
        return bool(username) and owner == username
    return role == "admin"


def validate_source(src_p, *, username: str, role: str = "",
                    source_id: str = "") -> None:
    """新建前校验来源，非法明确报错（不建半成品）。"""
    if src_p is None:
        raise SeasonError(
            f"关联的原项目「{source_id}」不存在，未新建项目；"
            "请从自己的漫剧项目里重新选择")
    if (src_p.manju_drama() or {}).get("flow") != "manju10":
        raise SeasonError(
            f"关联的原项目「{project_title(src_p)}（{source_id}）」"
            "不是漫剧新流程（manju10）项目，不能作第二季来源，未新建项目")
    if not own_manju10(src_p, username, role):
        raise SeasonError(
            f"关联的原项目「{source_id}」不是当前账号自己的漫剧项目"
            "（账号隔离，管理员也不跨账号继承），未新建项目")


def source_option(p) -> dict:
    manju = p.manju_drama() or {}
    return {"id": Path(p.root).name, "title": project_title(p),
            "season": season_of(manju),
            "label": (f"{project_title(p)}（{Path(p.root).name}）"
                      f"·第{season_of(manju)}季"),
            "season_label": season_label(manju)}


def linked_children(projects, pid: str, *, username: str = "",
                    role: str = "") -> list[dict]:
    """关联自 pid 的后续季项目清单（删除原项目时明示影响用）。

    普通账号只列自己的；admin 列全部（其本就可见全部项目）。
    """
    out = []
    for p in projects:
        manju = p.manju_drama() or {}
        src = season_source(manju)
        if src.get("project_id") != pid:
            continue
        if role != "admin" and p.owner() != username:
            continue
        out.append({"id": Path(p.root).name, "title": project_title(p),
                    "season": season_of(manju),
                    "season_label": season_label(manju)})
    out.sort(key=lambda x: (x["season"], x["id"]))
    return out


def delete_impact_text(children: list[dict]) -> str:
    if not children:
        return ""
    names = "、".join(
        f"第{c['season']}季 {c['title']}（{c['id']}）" for c in children)
    return (f"⚠️ 已有 {len(children)} 个关联季项目：{names}。"
            "继承时已复制人物表/设定图/画风等资产到各季项目，"
            "副本独立演进，删除原项目不影响已继承资产，"
            "各季项目仍可继续制作；只是之后不能再从原项目新建关联季。")


def _character_count(text: str) -> int:
    try:
        from . import manju_adapt as _ma
        return len(_ma._character_rows(text))
    except Exception:
        return 0


def _world_docs(src_p) -> list[Path]:
    docs: list[Path] = []
    seen: set[str] = set()
    for rel_dir in _WORLD_DIRS:
        d = Path(src_p.root) / rel_dir if rel_dir else Path(src_p.root)
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.md")):
            if f.name == CHARACTER_REL:
                continue
            if not any(w in f.name for w in _WORLD_WORDS):
                continue
            rel = f.relative_to(Path(src_p.root)).as_posix()
            if rel not in seen:
                seen.add(rel)
                docs.append(f)
    return docs


def inherit(src_p, dst_p) -> dict:
    """把原项目资产复制进新项目，返回继承清单（计数带单位字段）。

    只读原项目、只写新项目；任一步失败抛 SeasonError，
    调用方回滚删除新建目录。
    """
    src_id = Path(src_p.root).name
    src_title = project_title(src_p)
    src_season = season_of(src_p.manju_drama())
    season = src_season + 1
    note = (f"<!-- 继承自 {src_title}（{src_id}）·第{src_season}季，"
            f"本项目为第{season}季；副本独立演进，不回写原项目 -->\n")
    try:
        # 共享人物表
        character_count = 0
        char_src = Path(src_p.root) / CHARACTER_REL
        if char_src.is_file():
            text = char_src.read_text(encoding="utf-8", errors="replace")
            if text.strip():
                character_count = _character_count(text)
                dst = Path(dst_p.root) / CHARACTER_REL
                dst.write_text(
                    text if "继承自" in text[:200] else note + text,
                    encoding="utf-8")
        # 共享设定图：顶层文件全复制（图 + 状态 json），文件名不变；
        # 历史/备份子目录不带（旧版图不进新季）
        images: list[str] = []
        state_files: list[str] = []
        home_src = Path(src_p.root) / ASSET_HOME_REL
        if home_src.is_dir():
            home_dst = Path(dst_p.root) / ASSET_HOME_REL
            home_dst.mkdir(parents=True, exist_ok=True)
            for f in sorted(home_src.iterdir()):
                if not f.is_file():
                    continue
                shutil.copyfile(f, home_dst / f.name)
                if f.suffix.lower() in _IMG_EXTS:
                    images.append(f.name)
                else:
                    state_files.append(f.name)
        # 世界观/设定类文档（有则继承，标注来源）
        docs: list[str] = []
        for f in _world_docs(src_p):
            rel = f.relative_to(Path(src_p.root))
            text = f.read_text(encoding="utf-8", errors="replace")
            if not text.strip():
                continue
            dst = Path(dst_p.root) / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(
                text if "继承自" in text[:200] else note + text,
                encoding="utf-8")
            docs.append(rel.as_posix())
        # 画风定版（style_* 原样复制；参考图在原项目内则一并复制）
        src_cfg = _cfg(src_p)
        style = {k: src_cfg[k] for k in _STYLE_KEYS if k in src_cfg}
        if style:
            ref = str(style.get("style_ref") or "").strip()
            if ref and not ref.startswith(("http://", "https://")):
                ref_src = (Path(src_p.root) / ref).resolve()
                if (ref_src.is_file()
                        and Path(src_p.root).resolve() in ref_src.parents):
                    ref_dst = Path(dst_p.root) / ref
                    if not ref_dst.exists():
                        ref_dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(ref_src, ref_dst)
            dst_cfg = _cfg(dst_p)
            dst_cfg.update(style)
            Path(dst_p.config_path).write_text(
                json.dumps(dst_cfg, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8")
    except SeasonError:
        raise
    except Exception as e:  # noqa: BLE001 继承失败统一回滚口径
        raise SeasonError(
            f"从原项目「{src_title}（{src_id}）」继承资产失败：{e}；"
            "新建项目已回滚，未留残项目") from e
    return {
        "season": season,
        "season_source": {
            "project_id": src_id,
            "title": src_title,
            "season": src_season,
            "inherited_at": datetime.now().isoformat(timespec="seconds"),
            "character_count": character_count,
            "character_unit": "人",
            "image_count": len(images),
            "image_unit": "张",
            "images": images,
            "state_file_count": len(state_files),
            "doc_count": len(docs),
            "doc_unit": "份",
            "docs": docs,
            "style_id": str(style.get("style_id") or ""),
            "style_name": str(style.get("style_name") or ""),
            "note": ("继承副本独立演进、不回写原项目；新项目原文"
                     "版本窗口空起步，默认不带剧本，分集/②–⑤/"
                     "费用账本独立"),
        },
    }
