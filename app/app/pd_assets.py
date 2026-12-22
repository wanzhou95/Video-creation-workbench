"""商品短剧④设定图资产层（拆分第4b/4c步自 product_drama.py 搬出）。

状态/双框/素材库关联/差异化/提示词汇总（4b）+ 生成簇
generate_assets/custom_asset/上传/重下载/素材库选取（4c），逐字搬运。
顶层 import pd_script/pd_segments/provider_errors，单向无循环；
文件 IO 助手已归 pd_common（7b）顶层直引；extract_assets 7b 随簇
并入本模块。转发层 product_drama.py 已于拆分7c删除，
调用方与测试一律直引本模块。
ensure_character_prompts 与 generate_assets 同在本模块裸名调用，
monkeypatch 须 patch pd_assets.ensure_character_prompts（4c 已改测试）。
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import provider_errors

from .pd_common import (
    _backup_doc_version, _prompts_path, asset_home, load_segments,
    resolve_asset_path,
)
from .pd_script import (
    _APPEAR_WORDS, _NEUTRAL_EXPRESSION, _TRANSIENT_STATE_WORDS,
    _character_stale_state_path, _clauses, _clean_desc,
    character_table_gaps, character_table_prompt_part, character_table_view,
    load_character_table,
)
from .pd_segments import (
    _GENERIC_ASSET_NAMES, _IMG_EXTS, _PRICE_PITCH_RE, _asset_display_name,
    _is_file_doc, _prompt_template_only, _stem_descriptive, asset_kind,
    parse_segment_prompts, repair_segment_format_text,
)


_ASSET_IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")
_VERSION_STEM = re.compile(r"(.+)_v(\d+)$")


# -------------------------------------------------- 资产作用域（漫剧共享④）
# scope=None 时全部走商品短剧默认（剧集/<ep>/设定图、ep 下文档），
# 行为零变化；漫剧④传 scope 覆盖：home=项目级共享 设定图/、
# state_dir=状态 json 落点、parsed=选中集③合并解析（段带 episode
# 标注）、characters/char_table/ct_view=共享人物表、cfg={}、
# exclude_kinds={product,product_use}、current_episode 主列表口径、
# diff_docs/diff_target_rel=差异化源文档、ledger_eps/muse_ep。
def _scope_home(p, ep: str, scope) -> Path:
    return Path(scope["home"]) if scope and scope.get("home") \
        else asset_home(p.root, ep)


def _scope_state_dir(p, ep: str, scope) -> Path:
    if scope and scope.get("state_dir"):
        return Path(scope["state_dir"])
    return p.root / "剧集" / ep


def _scope_parsed(p, ep: str, scope) -> dict:
    if scope and scope.get("parsed") is not None:
        return scope["parsed"]
    return load_segments(p.root, ep)


def _scope_characters(p, ep: str, scope):
    if scope and scope.get("characters") is not None:
        return (scope["characters"], scope.get("char_table") or
                {"found": bool(scope["characters"]), "sources": []},
                scope.get("ct_view") or {})
    char_table = load_character_table(p.root, ep)
    return char_table["characters"], char_table, character_table_view(p, ep)


def _scope_cfg(p, scope) -> dict:
    if scope and scope.get("cfg") is not None:
        return scope["cfg"]
    return p.product_drama() or {}


def _scope_excluded(scope) -> set:
    return set((scope or {}).get("exclude_kinds") or ())


def _check_kind_allowed(kind: str, scope) -> None:
    if kind in _scope_excluded(scope):
        raise ValueError(
            f"漫剧④无产品图/产品使用图：{kind} 类资产已被排除，"
            "请回③把该素材改成人物/场景/道具，或删掉该挂载")


def _scan_unreferenced_assets(home: Path, known_files: set,
                              project_root: Path) -> list[dict]:
    """设定图目录里未被当前③引用的图片，按素材分组（正图+_vN 版本）。

    根因（2026-12-16 用户截图）：换剧本/换③后，旧剧本设定图仍被
    当「自定义资产」混进④主列表，_vN 版本文件因基名不在当前清单
    里也单独成卡（659a00d 的版本过滤只认当前清单基名），列表被
    旧图撑长、缺图统计被污染。口径：主列表只放当前③引用资产；
    未引用图按组进折叠区，_vN 一律不单独成卡，只随正图组展示
    版本数、清理时整组移走。被引用素材的 _vN 版本不进未引用区。
    """
    if not home.is_dir():
        return []
    known_stems = {Path(x).stem for x in known_files}
    groups: dict[str, list[Path]] = {}
    for f in sorted(home.iterdir()):
        if not f.is_file() or f.suffix.lower() not in _ASSET_IMG_EXTS:
            continue
        if f.name in known_files:
            continue
        m = _VERSION_STEM.fullmatch(f.stem)
        base_stem = m.group(1) if m else f.stem
        if m and base_stem in known_stems:
            continue  # 当前引用素材的历史版本，不是孤儿图
        groups.setdefault(base_stem, []).append(f)
    out = []
    for base_stem in sorted(groups):
        files = groups[base_stem]
        base = next((f for f in files
                     if not _VERSION_STEM.fullmatch(f.stem)), None)
        versions = sorted(
            (f for f in files if _VERSION_STEM.fullmatch(f.stem)),
            key=lambda f: int(_VERSION_STEM.fullmatch(f.stem).group(2)))
        rep = base or (versions[-1] if versions else files[0])
        kind = asset_kind(rep.name, base_stem)
        out.append({
            "file": base.name if base else rep.name,
            "name": base_stem, "kind": kind, "segments": [],
            "custom": True, "unreferenced": True, "exists": True,
            "path": rep.relative_to(project_root).as_posix(),
            "size": rep.stat().st_size, "mtime": int(rep.stat().st_mtime),
            "style_stale": False, "character_table_stale": False,
            "versions": [f.name for f in versions],
            "group_files": [f.name for f in files],
            "file_count": len(files),
            "prompt_raw": "", "prompt": "",
            "prompt_parts": {"fixed": "", "variable": "",
                             "system_variable": "", "full": "",
                             "manual_locked": False},
            "prompt_fixed": "", "prompt_variable": "",
            "prompt_system_variable": "", "prompt_full": "",
            "prompt_manual_locked": False,
            "prompt_note": "未被当前③段提示词引用（旧剧本/旧清单遗留）",
        })
    return out


def cleanup_unreferenced_assets(p, ep: str = "EP001", *,
                                files: list[str] | None = None,
                                cleanup_all: bool = False,
                                scope=None) -> dict:
    """清理未引用旧图：整组（正图+_vN 版本）移到 设定图/历史/
    未引用清理_<时间>/，不直接抹除，可找回。只动当前③未引用组；
    传入被引用文件名明确报错，绝不误删在用图。删除免费。"""
    status = assets_status(p, ep, **({"scope": scope} if scope else {}))
    orphans = status.get("unreferenced") or []
    if cleanup_all:
        targets = orphans
    else:
        wanted = {str(x) for x in (files or []) if str(x).strip()}
        if not wanted:
            raise ValueError("没有指定要清理的未引用旧图")
        targets = [a for a in orphans
                   if a["file"] in wanted
                   or wanted.intersection(a.get("group_files") or [])]
        hit = set()
        for a in targets:
            hit.add(a["file"])
            hit.update(a.get("group_files") or [])
        unknown = sorted(wanted - hit)
        if unknown:
            raise ValueError(
                "这些图不在未引用旧图里（可能正被当前③引用），已拒绝清理："
                + "、".join(unknown))
    home = _scope_home(p, ep, scope)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest_dir = home / "历史" / f"未引用清理_{stamp}"
    moved = []
    for a in targets:
        for name in a.get("group_files") or [a["file"]]:
            src = home / Path(name).name
            if not src.is_file():
                continue
            dest_dir.mkdir(parents=True, exist_ok=True)
            dst = dest_dir / src.name
            n = 2
            while dst.exists():
                dst = dest_dir / f"{src.stem}_{n}{src.suffix}"
                n += 1
            shutil.move(str(src), str(dst))
            moved.append(dst.relative_to(p.root).as_posix())
    return {"ok": True, "cleaned_groups": len(targets),
            "cleaned_files": len(moved), "moved": moved,
            "backup_dir": (dest_dir.relative_to(p.root).as_posix()
                           if moved else ""),
            "remaining_unreferenced": len(orphans) - len(targets)}


def _asset_prompt_state_path(project_root: Path, ep: str, scope=None) -> Path:
    if scope and scope.get("state_dir"):
        return Path(scope["state_dir"]) / ".asset-prompt-state.json"
    return project_root / "剧集" / ep / ".asset-prompt-state.json"


def _prompt_hash(raw: str) -> str:
    return hashlib.sha256((raw or "").encode("utf-8")).hexdigest()


def _record_asset_prompt(p, ep: str, file: str, raw: str, *,
                         image_mtime: float = 0,
                         pending: bool = False,
                         summary_raw: str | None = None,
                         scope=None) -> None:
    """记录设定图生成时③总结提示词的指纹：③/人物表内容变化后，
    已有图与当前总结不一致即标过期提醒重新生成（不自动重生）。
    指纹按③总结（summary_raw）记，不按用户在确认框改过的生成提示词，
    免得改过提示词的图永远误标过期。Muse 任务建时 pending 记录，
    旧图 mtime 未更新前仍标过期，巡检回写新图后自动消。"""
    try:
        path = _asset_prompt_state_path(p.root, ep, scope)
        state = {}
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 无状态文件从空开始
            state = {}
        state[file] = {"hash": _prompt_hash(
                           raw if summary_raw is None else summary_raw),
                       "gen_hash": _prompt_hash(raw),
                       "image_mtime": float(image_mtime or 0),
                       "pending": bool(pending),
                       "ts": time.time()}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    except Exception:  # noqa: BLE001 指纹记录失败不阻断生成
        pass


def _asset_prompt_stale(state: dict, a: dict, raw: str, f: Path,
                        legacy_raw: str | None = None) -> bool:
    """已有设定图是否没按当前③总结提示词生成（人物/场景/道具/使用图同口径）。

    有指纹记录：与当前③总结不一致标过期（③改了该资产引用内容）；
    无指纹记录：仅人物图带造型时标过期（修复前生成、没带造型），
    其余旧图不凭空标过期。Muse 待回写时旧图仍标过期。
    上传替换/重新生成都会重记当前指纹，对应过期随之解除。"""
    if not f.is_file():
        return False
    rec = (state or {}).get(a.get("file") or "")
    if not rec:
        return bool(a.get("kind") == "character"
                    and (a.get("look_desc") or ""))
    if rec.get("hash") != _prompt_hash(raw) and not (
            legacy_raw and rec.get("hash") == _prompt_hash(legacy_raw)):
        # legacy_raw：双框改造前旧组装顺序的汇总。内容没变只是
        # 固定/差异重排时不误标过期；内容真变了新旧指纹都对不上
        return True
    if rec.get("pending") and f.stat().st_mtime <= float(
            rec.get("image_mtime") or 0):
        return True
    return False

# -------------------------------------------------- ④提示词双框
# 2026-12-18 用户定版：④提示词拆固定框（只读，系统组装：画风
# 硬约束/三视图规格/空镜/负向等）+ 差异框（可编辑：本人物/
# 场景/道具具体内容），底部预览拼接全文，提交与预览逐字一致。
# 组装只在后端做（固定在前、差异在后，段落内容不增删、语义
# 不变），不增加模型调用。用户改差异框后手动锁定落盘，系统
# 重新汇总（人物表/③/差异化）不静默覆盖，可一键恢复汇总。
def _manual_prompt_path(project_root: Path, ep: str, scope=None) -> Path:
    if scope and scope.get("state_dir"):
        return Path(scope["state_dir"]) / ".asset-prompt-manual.json"
    return project_root / "剧集" / ep / ".asset-prompt-manual.json"


def _load_manual_prompts(project_root: Path, ep: str, scope=None) -> dict:
    try:
        data = json.loads(_manual_prompt_path(
            project_root, ep, scope).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 无锁定记录=全走系统汇总
        return {}


def _write_manual_prompts(p, ep: str, data: dict, scope=None) -> None:
    path = _manual_prompt_path(p.root, ep, scope)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                    encoding="utf-8")


def _set_manual_prompt(p, ep: str, file: str, variable: str,
                       scope=None) -> None:
    data = _load_manual_prompts(p.root, ep, scope)
    data[file] = {"variable": str(variable or "").strip(),
                  "locked": True, "ts": time.time()}
    _write_manual_prompts(p, ep, data, scope)


def _clear_manual_prompt(p, ep: str, file: str, scope=None) -> bool:
    data = _load_manual_prompts(p.root, ep, scope)
    if file not in data:
        return False
    data.pop(file, None)
    _write_manual_prompts(p, ep, data, scope)
    return True


_FIXED_SEG_PREFIXES = (
    "【全剧风格】", "全剧风格色调：", "【同人同脸", "【同脸参考",
    "表情中性自然", "干净浅灰背景", "机位：广角", "严格空镜",
    "文件纸张平铺特写", "年龄、发型与服装以")
_FIXED_CLAUSE_MARKERS = (
    "干净背景", "干净浅灰背景", "主体完整", "无文字", "无水印",
    "无人物", "严格空镜", "画面中没有任何人物", "无人脸", "无人影",
    "不要出现任何角色", "光线色调与剧本一致", "包装正面",
    "不改包装", "写实摄影", "无额外文字", "文件纸张平铺",
    "印刷标题", "红色印章", "不出现可读个人信息", "无手部特写")


def _is_fixed_segment(seg: str) -> bool:
    if seg.startswith(_FIXED_SEG_PREFIXES):
        return True
    if "同一画面内" in seg and "三视图" in seg:
        return True  # 人物图规格句（三视图全身+人脸近景同图）
    if "不要默认套用黑色西装" in seg:
        return True
    clauses = [c.strip() for c in seg.split("，") if c.strip()]
    return bool(clauses) and all(
        any(m in c for m in _FIXED_CLAUSE_MARKERS) for c in clauses)


def _split_asset_prompt(raw: str, kind: str = "") -> tuple[str, str]:
    """系统汇总 raw → (固定段, 差异段)，段落只分类重排不增删。

    固定：画风/全剧风格、三视图规格、空镜机位、背景/无文字、
    同脸年龄约束、中性表情、通用负向。差异：人物差异/状态/
    人物表/线索、场景名/环境/要素、道具描述、产品使用环境。
    识别不了的段默认进差异框（用户可见可改，不丢失）。"""
    body = re.sub(r"【画风硬约束：[^】]*】[^\n]*(\n避免：[^\n]*)?\n?",
                  "", raw or "")
    body = re.sub(r"\n?【画风定版：[^】]*】[^\n]*(\n避免：[^\n]*)?",
                  "", body)
    body = re.sub(r"\n?【修改意见[^】]*】.*$", "", body, flags=re.S)
    fixed: list[str] = []
    variable: list[str] = []
    anti = {x.strip() for x in _ANTI_SAMENESS.split("、") if x.strip()}
    # 先按句号分段；含固定子句的 ； 串（场景机位/空镜）再拆子句
    # 分类，人物差异/线索的 ； 串整段进差异框不碎片化
    segs: list[str] = []
    for seg in (s.strip() for s in re.split(r"[。\n]+", body)):
        if not seg:
            continue
        if "；" in seg or ";" in seg:
            subs = [x.strip() for x in re.split(r"[；;]+", seg) if x.strip()]
            if any(_is_fixed_segment(x) or x.startswith(
                    ("场景首帧空镜图：", "道具图：", "产品使用图："))
                   for x in subs):
                segs.extend(subs)
                continue
        segs.append(seg)
    for seg in segs:
        seg = seg.strip("、，, ")
        if not seg:
            continue
        if all(x.strip() in anti for x in seg.split("、") if x.strip()):
            # 模型负向自带句号时通用负向成独立段，仍归固定框
            fixed.append("负向：" + seg)
            continue
        if seg.startswith("负向："):
            items = [x.strip() for x in seg[3:].split("、") if x.strip()]
            var_items = [x for x in items if x not in anti]
            fix_items = [x for x in items if x in anti]
            if var_items:
                variable.append("负向：" + "、".join(var_items))
            if fix_items:
                fixed.append("负向：" + "、".join(fix_items))
            continue
        if seg.startswith(("道具图：", "场景首帧空镜图：", "场景首帧图：",
                           "产品使用图：")) and "，" in seg:
            clauses = [c.strip() for c in seg.split("，") if c.strip()]
            variable.append(clauses[0])
            for c in clauses[1:]:
                (fixed if any(m in c for m in _FIXED_CLAUSE_MARKERS)
                 else variable).append(c)
            continue
        (fixed if _is_fixed_segment(seg) else variable).append(seg)
    join = lambda segs: "\n".join(s + "。" for s in segs)  # noqa: E731
    return join(fixed), join(variable)


def _assemble_asset_prompt(fixed: str, variable: str,
                           instruction: str = "") -> str:
    """双框拼接全文（预览=提交的唯一口径）：固定框 + 差异框
    (+ 修改意见硬约束段)。只做拼接不改字，下游不得再注入。"""
    full = (fixed or "").strip()
    var = str(variable or "").strip()
    if var:
        full = (full + "\n" + var) if full else var
    instr = str(instruction or "").strip()
    if instr:
        full += "\n【修改意见·最高优先级，必须遵守】" + instr
    return full


def _prompt_parts(kind: str, system_raw: str, style,
                  manual_entry: dict | None = None,
                  extra_fixed: str = "") -> dict:
    """状态接口双框分段：fixed（含画风硬约束头）/variable/full。

    body_raw 为指纹口径（固定正文+差异，不含画风头，与改造前
    prompt_raw 同层）；手动锁定差异纳入 body_raw/full，系统
    汇总只更新 fixed 与 system_variable，不覆盖锁定内容。"""
    from . import styles as _styles
    fixed_body_raw, system_var_raw = _split_asset_prompt(system_raw, kind)
    fixed_body = _styles.strip_style_conflicts(fixed_body_raw, style)
    system_variable = _styles.strip_style_conflicts(system_var_raw, style)
    if extra_fixed and extra_fixed.strip() not in fixed_body:
        fixed_body = (fixed_body + "\n" + extra_fixed.strip()
                      if fixed_body else extra_fixed.strip())
    locked = bool(manual_entry and manual_entry.get("locked"))
    variable = (str(manual_entry.get("variable") or "").strip()
                if locked else system_variable)
    head = _styles.style_head(style)
    fixed = (head + "\n" + fixed_body) if head and fixed_body else \
        (head or fixed_body)
    body_raw = _assemble_asset_prompt(fixed_body, variable)
    return {"fixed": fixed, "fixed_body": fixed_body,
            "variable": variable, "system_variable": system_variable,
            "full": _assemble_asset_prompt(fixed, variable),
            "body_raw": body_raw, "manual_locked": locked}


def _legacy_full_variable(text: str, kind: str = "") -> str | None:
    """识别旧全文 override（改造前确认框回传的完整提示词）。

    含固定规格标记才算旧全文：抽出差异段迁移为手动锁定，
    避免新组装把固定段拼两遍；无标记的短文本按差异内容处理。"""
    t = str(text or "")
    if not re.search(r"【画风硬约束|【全剧风格】|机位：广角|"
                     r"严格空镜：画面中没有任何人物|"
                     r"同一画面内[^。]*三视图", t):
        return None
    _fixed, variable = _split_asset_prompt(t, kind)
    return variable


def _status_all_assets(status: dict) -> list:
    return status.get("all_assets") or status.get("assets") or []


def save_manual_asset_prompt(p, ep: str, file: str,
                             variable: str, scope=None) -> dict:
    """卡片提示词编辑保存：差异框内容手动锁定落盘（免费）。"""
    var = str(variable or "").strip()
    if not var:
        raise ValueError("差异框不能为空：请填写本图的具体内容，"
                         "或点「恢复系统汇总」回到系统提示词")
    asset = next((a for a in _status_all_assets(
        assets_status(p, ep, **({"scope": scope} if scope else {}))) if a["file"] == file), None)
    if asset is None:
        raise ValueError(f"设定图清单里没有 {file}，无法保存提示词")
    if asset["kind"] == "product":
        raise ValueError("产品图用上传原图，不 AI 重画，没有提示词可改")
    _set_manual_prompt(p, ep, file, var, scope)
    return next(a for a in _status_all_assets(
        assets_status(p, ep, **({"scope": scope} if scope else {}))) if a["file"] == file)


def clear_manual_asset_prompt(p, ep: str, file: str, scope=None) -> dict:
    """恢复系统汇总：清除手动锁定，差异框回到当前系统汇总。"""
    cleared = _clear_manual_prompt(p, ep, file, scope)
    asset = next((a for a in _status_all_assets(
        assets_status(p, ep, **({"scope": scope} if scope else {}))) if a["file"] == file), None)
    return {"ok": True, "file": file, "cleared": cleared,
            "manual_locked": False, "asset": asset}


def _heal_missing_asset(home: Path, fname: str,
                        allow_history: bool = False) -> bool:
    """正图缺失但版本文件还在时恢复正图，④自动显示不重生。

    根因（2026-12-16 实测）：生成产物落 _vN 版本文件、正图
    复制/回写中断或被移走时，④只认正图判缺图，已生成的图
    看不见。优先同目录最高版 _vN，其次（有生成记录时）
    历史/ 最高版备份，复制回正图。"""
    dst = home / fname
    if dst.is_file() and dst.stat().st_size > 0:
        return True
    stem = Path(fname).stem
    for d in (home, home / "历史") if allow_history else (home,):
        cands = []
        if d.is_dir():
            for f in d.iterdir():
                if not f.is_file() or f.suffix.lower() not in _ASSET_IMG_EXTS:
                    continue
                m = _VERSION_STEM.fullmatch(f.stem)
                if m and m.group(1) == stem and f.stat().st_size > 0:
                    cands.append((int(m.group(2)), f))
        if cands:
            try:
                shutil.copyfile(max(cands)[1], dst)
            except OSError:
                return False
            return dst.is_file()
    return False


# -------------------------------------------------- 素材库图片自动关联④
# 2026-12-18 用户定版：图片只进素材库、不进文本模型；③资产清单
# 出来后系统按文件名/资产名/词干把素材库图片自动关联到④对应
# 资产（等同从素材库选择落盘就绪），匹配不上/多候选明示待选
# 不乱配。只补缺图，已有图绝不被自动关联覆盖（旧图不丢）。
def _library_link_state_path(project_root: Path, ep: str, scope=None) -> Path:
    if scope and scope.get("state_dir"):
        return Path(scope["state_dir"]) / ".asset-library-links.json"
    return project_root / "剧集" / ep / ".asset-library-links.json"


def _load_library_links(project_root: Path, ep: str, scope=None) -> dict:
    try:
        data = json.loads(_library_link_state_path(
            project_root, ep, scope).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 无记录=还没自动关联过
        return {}


def _norm_match_key(text: str) -> str:
    """匹配键归一：去分隔符/通用后缀，03_苏语安_童年 与 苏语安童年造型 同键。"""
    t = re.sub(r"[\s_\-·・/\\]+", "", str(text or "")).lower()
    for suffix in ("场景首帧图", "场景首帧", "人物三视图", "三视图",
                   "人物图", "设定图", "造型图", "造型", "道具图",
                   "道具", "图片", "首帧"):
        if t.endswith(suffix) and len(t) > len(suffix):
            t = t[:-len(suffix)]
    return t


def _asset_match_keys(a: dict) -> set[str]:
    keys = set()
    for raw in (Path(str(a.get("file") or "")).stem,
                _stem_descriptive(a.get("file") or ""),
                a.get("name") or "",
                (a.get("character") or "") + (a.get("look_tag") or "")):
        k = _norm_match_key(raw)
        if k and k not in _GENERIC_ASSET_NAMES:
            keys.add(k)
    return keys


def _library_image_candidates(p) -> list[dict]:
    """自动关联候选：素材库上传 + 输入素材（商品图等）+ 设定集登记图。

    不含剧集/设定图本身与历史版本（那是关联目标，防自匹配/旧版乱配），
    不含参考视频关键帧。聚合展示口径与 nodes.list_materials 一致，
    这里只取可自动关联的来源。"""
    out = []
    for base in (p.root / "素材库", p.root / "输入", p.root / "设定集"):
        if not base.is_dir():
            continue
        for f in sorted(base.rglob("*")):
            if not f.is_file() or f.suffix.lower() not in _IMG_EXTS:
                continue
            rel = f.relative_to(p.root).as_posix()
            if "参考视频" in rel or f.stat().st_size <= 0:
                continue
            out.append({"path": rel, "file": f, "name": f.name,
                        "stem": f.stem,
                        "keys": {_norm_match_key(f.stem),
                                 _norm_match_key(_stem_descriptive(f.name))}
                        - {""}})
    return out


def _match_library_image(a: dict, candidates: list[dict],
                         product_first: str = "") -> dict:
    """分级匹配：商品原图优先 > 精确文件名/词干 > 资产名/词干归一。

    最高级唯一候选才关联；多候选 ambiguous 待用户选，零候选 none，
    绝不按相似度乱配。"""
    if a.get("kind") == "product" and product_first:
        hit = next((c for c in candidates
                    if c["path"] == product_first), None)
        if hit:
            return {"match": "linked", "candidate": hit,
                    "matched_by": "商品原图优先"}
    stem = Path(str(a.get("file") or "")).stem
    by_name = [c for c in candidates
               if c["name"] == Path(str(a.get("file") or "")).name]
    if len(by_name) == 1:
        return {"match": "linked", "candidate": by_name[0],
                "matched_by": "文件名精确匹配"}
    if len(by_name) > 1:
        return {"match": "ambiguous", "candidates": by_name,
                "matched_by": "文件名精确匹配"}
    exact = [c for c in candidates if c["stem"] == stem]
    if len(exact) == 1:
        return {"match": "linked", "candidate": exact[0],
                "matched_by": "文件名精确匹配"}
    if len(exact) > 1:
        return {"match": "ambiguous", "candidates": exact,
                "matched_by": "文件名精确匹配"}
    keys = _asset_match_keys(a)
    hits = [c for c in candidates if keys & c["keys"]]
    if len(hits) == 1:
        return {"match": "linked", "candidate": hits[0],
                "matched_by": "资产名/词干匹配"}
    if len(hits) > 1:
        return {"match": "ambiguous", "candidates": hits,
                "matched_by": "资产名/词干匹配"}
    return {"match": "none", "candidates": []}


def _auto_link_library_assets(p, ep: str, expanded: list[dict],
                              home: Path, scope=None) -> dict:
    """③清单资产缺图时自动关联素材库图片落盘就绪（免费、不扣费）。

    返回 {资产file: {match, source_path, matched_by, candidates}}；
    已有图只回读既往关联来源（文件大小/mtime 对得上才标自动关联，
    被重生/替换过不再冒充）。落盘等同从素材库选择：复制为资产
    文件、登记资产表、源文件保留；只补缺图不覆盖已有图。"""
    from . import media as _media, nodes as _nodes
    links = _load_library_links(p.root, ep, scope)
    candidates = _library_image_candidates(p)
    product_imgs = _media.product_images(p.root)
    product_first = product_imgs[0] if product_imgs else ""
    out: dict[str, dict] = {}
    changed = False
    for a in expanded:
        fname = a["file"]
        f = resolve_asset_path(home, fname)
        if f.is_file():
            rec = links.get(Path(fname).stem) or {}
            if rec.get("source_path") and rec.get("size") == f.stat().st_size \
                    and abs(float(rec.get("mtime") or 0)
                            - f.stat().st_mtime) < 2:
                out[fname] = {"match": "linked",
                              "source_path": rec["source_path"],
                              "matched_by": rec.get("matched_by") or "",
                              "candidates": []}
            continue
        m = _match_library_image(a, candidates, product_first)
        if m["match"] != "linked":
            out[fname] = {"match": m["match"], "source_path": "",
                          "matched_by": m.get("matched_by") or "",
                          "candidates": [c["path"]
                                         for c in m.get("candidates") or []]}
            continue
        src = m["candidate"]["file"]
        home.mkdir(parents=True, exist_ok=True)
        dst = home / (Path(fname).stem + src.suffix.lower())
        try:
            # 缺图口径下同 stem 不应有图；万一有异扩展名旧图先备份
            for ext in _IMG_EXTS:
                old = home / (Path(fname).stem + ext)
                if old.is_file():
                    _backup_asset_file(home, old.name)
                    if old.name != dst.name:
                        old.unlink()
            shutil.copyfile(src, dst)
        except OSError:
            out[fname] = {"match": "none", "source_path": "",
                          "matched_by": "", "candidates": []}
            continue
        category = _KIND_CATEGORY.get(a["kind"], "prop")
        try:
            _nodes.register_asset(
                p, category=category, name=a["name"], file_path=dst,
                version=_next_asset_version(p, category, a["name"]),
                source="library_auto", locked=(a["kind"] == "product"))
        except Exception:  # noqa: BLE001 登记失败不阻断落盘就绪
            pass
        links[Path(fname).stem] = {
            "source_path": m["candidate"]["path"],
            "matched_by": m["matched_by"], "file": dst.name,
            "size": dst.stat().st_size, "mtime": dst.stat().st_mtime,
            "ts": time.time()}
        changed = True
        out[fname] = {"match": "linked",
                      "source_path": m["candidate"]["path"],
                      "matched_by": m["matched_by"], "candidates": [],
                      "just_linked": True}
    if changed:
        try:
            path = _library_link_state_path(p.root, ep, scope)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(links, ensure_ascii=False, indent=2),
                            encoding="utf-8")
        except Exception:  # noqa: BLE001 来源记录失败不阻断关联
            pass
    return out


# -------------------------------------------------- 人物提示词差异化
# 根因（2026-12-18 用户反馈）：人物图提示词固定模板只换人物表字段，
# 全剧人物同风格同脸。改为三层：全剧风格DNA（每剧一份）+人物差异轴
# （同剧互斥）+剧情状态，由文本模型批量产出缓存落盘；无缓存/过期/
# 生成失败明示回落固定模板，不静默。场景/道具只带风格色调。
_CHARACTER_PROMPT_FILE = "人物差异化提示词.json"
_ANTI_SAMENESS = ("不要网红脸、不要精修磨皮感、不要与同剧其他人物同脸、"
                  "不要统一妆容发型、不要影楼定妆照感")


def _character_prompt_path(project_root: Path, ep: str, scope=None) -> Path:
    if scope and scope.get("state_dir"):
        return Path(scope["state_dir"]) / _CHARACTER_PROMPT_FILE
    return project_root / "剧集" / ep / _CHARACTER_PROMPT_FILE


def _diff_target_rel(ep: str, scope) -> str:
    if scope and scope.get("diff_target_rel"):
        return scope["diff_target_rel"]
    return f"剧集/{ep}/{_CHARACTER_PROMPT_FILE}"


def _character_prompt_source_hash(project_root: Path, ep: str,
                                  scope=None) -> str:
    """差异化源指纹：只认影响人物差异的内容。

    ③的上传清单/时间码/负向行/挂载修复不改变人物差异，旧口径
    全文哈希让每次③小修都判过期、反复弹付费确认。归一化去掉
    这些易变行与空白，剧本/人物表/分镜画面真变才过期。"""
    h = hashlib.sha256()
    ep_dir = project_root / "剧集" / ep
    if scope and scope.get("diff_docs"):
        docs = [(label, Path(path)) for label, path in scope["diff_docs"]]
    else:
        docs = [(fname, ep_dir / fname) for fname in
                ("原剧本.md", "剧本.md", "视频提示词.md", "人物表.md")]
    for fname, f in docs:
        h.update(fname.encode())
        if f.is_file():
            text = f.read_text(encoding="utf-8", errors="replace")
            if fname.endswith("视频提示词.md"):
                keep = []
                for line in text.splitlines():
                    t = line.strip()
                    if t.startswith(("**上传素材**", "上传素材", "负向",
                                     "音效", "风格")):
                        continue
                    t = re.sub(r"\d{1,2}:\d{2}(?::\d{2})?\s*[-–—~]\s*"
                               r"\d{1,2}:\d{2}(?::\d{2})?", "", t)
                    t = re.sub(r"[（(][^）)]*\d+(?:\.\d+)?\s*[-–—~]\s*"
                               r"\d+(?:\.\d+)?\s*s[）)]", "", t)
                    t = re.sub(r"[（(]\s*[）)]", "", t)
                    t = re.sub(r"图\s*\d+", "", t)
                    if t:
                        keep.append(t)
                text = "\n".join(keep)
            h.update(re.sub(r"\s+", "", text).encode())
    return h.hexdigest()[:16]


_CHARACTER_PROMPT_CONSENT_FILE = ".character-prompts-consent.json"


def _character_prompt_consent(p, ep: str, scope=None) -> dict:
    """差异化付费确认的长期授权：用户确认过一次后同项目自动
    刷新不再弹确认（默认自动口径），费用口径变化才需再确认。"""
    path = _scope_state_dir(p, ep, scope) / _CHARACTER_PROMPT_CONSENT_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 无授权记录=未确认过
        return {}


def _record_character_prompt_consent(p, ep: str, model: str = "",
                                     scope=None) -> None:
    path = _scope_state_dir(p, ep, scope) / _CHARACTER_PROMPT_CONSENT_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(
            {"approved": True, "model": model,
             "ts": datetime.now(timezone.utc).astimezone()
             .isoformat(timespec="seconds")},
            ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception:  # noqa: BLE001 授权落盘失败不阻塞生成
        pass


def character_prompt_cache(p, ep: str = "EP001", scope=None) -> dict:
    """差异化提示词缓存状态：missing/fresh/stale/invalid 明示。"""
    path = _character_prompt_path(p.root, ep, scope)
    cur = _character_prompt_source_hash(p.root, ep, scope)
    base = {"status": "missing", "style_dna": {}, "prompts": {},
            "source_hash": cur, "generated_by": "", "updated_at": "",
            "target": _diff_target_rel(ep, scope),
            "note": "差异化提示词将自动生成（默认开启，无需手动点）；"
                    "生成完成前人物图暂回落固定模板，完成后按全剧"
                    "风格+人物差异+剧情状态组装"}
    if not path.is_file():
        return base
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(
                data.get("prompts"), dict):
            raise ValueError("结构不合法")
    except Exception as e:  # noqa: BLE001
        return {**base, "status": "invalid",
                "note": f"差异化提示词缓存无法解析（{e}），将自动重新"
                        "生成修复；完成前回落固定模板"}
    out = {**base, "style_dna": data.get("style_dna") or {},
           "prompts": data.get("prompts") or {},
           "generated_by": data.get("generated_by") or "",
           "updated_at": data.get("updated_at") or ""}
    if data.get("source_hash") != cur:
        out["status"] = "stale"
        out["note"] = ("剧本/人物表/③已变更，差异化提示词已过期，"
                       "将自动刷新（无需手动点）；完成前人物图暂回落"
                       "固定模板")
    else:
        out["status"] = "fresh"
        out["note"] = ("差异化提示词已就绪：人物图按全剧风格+人物"
                       "差异+剧情状态组装；已有图不自动重生，"
                       "可单张重生小批验证差异度")
    return out


def _style_dna_text(style_dna) -> str:
    if isinstance(style_dna, str):
        return style_dna.strip()
    if not isinstance(style_dna, dict):
        return ""
    labels = {"era": "时代", "region": "地域", "class_atmosphere": "阶层氛围",
              "tone": "色调", "lighting": "光线",
              "clothing_texture": "服装质感", "makeup": "妆发程度"}
    parts = [f"{labels.get(k, k)}：{v}" for k, v in style_dna.items()
             if str(v or "").strip()]
    return "，".join(parts)


def _compose_character_prompt(raw: str, cache: dict, file: str) -> tuple[str, str]:
    """三层组装：风格层+差异层+状态层+原规格（三视图/人物表/线索）。"""
    entry = (cache.get("prompts") or {}).get(file)
    if cache.get("status") != "fresh" or not isinstance(entry, dict):
        return raw, "template_fallback"
    layers = []
    dna = _style_dna_text(cache.get("style_dna"))
    if dna:
        layers.append("【全剧风格】" + dna)
    if str(entry.get("difference") or "").strip():
        layers.append("【人物差异】" + str(entry["difference"]).strip())
    if str(entry.get("state") or "").strip():
        layers.append("【剧情状态】" + str(entry["state"]).strip())
    body = "。".join(layers + [raw.rstrip("。")]) + "。"
    neg = str(entry.get("negative") or "").strip()
    body += "负向：" + "、".join(x for x in (neg, _ANTI_SAMENESS) if x) + "。"
    return body, "differentiated"


def _current_asset_raw(a: dict, parsed, cfg, style, characters,
                       prompt_cache: dict) -> tuple[str, str, str]:
    """当前④提示词汇总 raw（状态展示/指纹记录共用同一口径）。

    人物含差异化三层组装，场景/道具含全剧风格色调。2026-12-18
    修复：单张重生指纹曾只记基础总结、状态却按三层组装比对，
    重生后永远标「人物表过期」。所有记录指纹处必须走这里或
    assets_status 的 prompt_raw，禁止另算一份。
    """
    if a["kind"] == "product":
        return "", "", "template"
    raw, note = summarize_asset_prompt(a, parsed, cfg, style,
                                       characters=characters)
    prompt_source = "template"
    if a["kind"] == "character":
        raw, prompt_source = _compose_character_prompt(
            raw, prompt_cache, a["file"])
        if prompt_source == "template_fallback":
            note = (note + "；" if note else "") + (
                "差异化提示词" + ("已过期" if prompt_cache["status"] == "stale"
                                  else "未生成")
                + "，差异化提示词自动生成中/待确认，完成前暂回落"
                  "固定模板（易同风格同脸）")
    elif a["kind"] in ("scene", "prop") and prompt_cache["status"] == "fresh":
        dna = _style_dna_text(prompt_cache.get("style_dna"))
        if dna:
            raw = raw.rstrip("。") + "。全剧风格色调：" + dna + "。"
    return raw, note, prompt_source


def save_character_prompts(p, ep: str = "EP001", *, style_dna=None,
                           prompts: dict | None = None, scope=None) -> dict:
    """查看/编辑后保存差异化提示词（免费）；保存即按当前剧本生效。"""
    if prompts is not None and not isinstance(prompts, dict):
        raise ValueError("prompts 必须是 {文件名: {difference,state,negative}}")
    cur = character_prompt_cache(p, ep, scope)
    data = {"source_hash": _character_prompt_source_hash(p.root, ep, scope),
            "style_dna": style_dna if style_dna is not None
            else cur.get("style_dna") or {},
            "prompts": prompts if prompts is not None
            else cur.get("prompts") or {},
            "generated_by": "manual_edit",
            "updated_at": datetime.now(timezone.utc).astimezone()
            .isoformat(timespec="seconds")}
    path = _character_prompt_path(p.root, ep, scope)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        hist = path.parent / "历史"
        hist.mkdir(parents=True, exist_ok=True)
        n = len(list(hist.glob("人物差异化提示词_v*.json"))) + 1
        shutil.copyfile(path, hist / f"人物差异化提示词_v{n}.json")
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    return character_prompt_cache(p, ep, scope)


def _character_asset_files(p, ep: str, scope=None) -> list[dict]:
    parsed = _scope_parsed(p, ep, scope)
    characters = _scope_characters(p, ep, scope)[0]
    from . import pd_looks as _looks
    out = []
    for a in extract_assets(parsed):
        if a["kind"] == "character":
            out.extend(_looks.expand_character_asset(a, characters))
    return out


def generate_character_prompts(p, ep: str = "EP001", *,
                               suite: str | None = None,
                               confirm: bool = False,
                               preview: bool = False, client=None,
                               scope=None) -> dict:
    """文本模型批量产出三层差异化提示词并缓存；Muse¥0队列/付费确认。

    生成失败/解析失败明示报错且不写缓存，④继续回落固定模板并标注。
    """
    from . import nodes
    suite = nodes.effective_suite(p, ep, suite)
    ep_dir = p.root / "剧集" / ep
    if scope and scope.get("diff_docs"):
        docs = [(label, Path(path),
                 Path(path).relative_to(p.root).as_posix())
                for label, path in scope["diff_docs"]
                if Path(path).is_file() and Path(path).stat().st_size > 0]
    else:
        docs = [(f, ep_dir / f, f"剧集/{ep}/{f}") for f in
                ("原剧本.md", "剧本.md", "视频提示词.md", "人物表.md")
                if (ep_dir / f).is_file() and (ep_dir / f).stat().st_size > 0]
    assets = _character_asset_files(p, ep, scope)
    if not docs or not assets:
        raise ValueError("还没有剧本/③人物清单，先生成剧本与③段提示词，"
                         "再生成差异化提示词")
    files = list(dict.fromkeys(a["file"] for a in assets))
    source_hash = _character_prompt_source_hash(p.root, ep, scope)
    _studio = (scope or {}).get("studio_label") or "商品短剧"
    instruction = (
        f"为{_studio}④人物设定图批量产出差异化提示词，只输出 JSON，"
        "不要解释、不要代码围栏。结构：{\"source_hash\": \""
        + source_hash + "\", \"style_dna\": {\"era\":\"\",\"region\":\"\","
        "\"class_atmosphere\":\"\",\"tone\":\"\",\"lighting\":\"\","
        "\"clothing_texture\":\"\",\"makeup\":\"}, \"prompts\": "
        "{\"<文件名>\": {\"difference\":\"\",\"state\":\"\","
        "\"negative\":\"\"}}}。\n"
        "style_dna 从①②剧本提取全剧风格：时代/地域/阶层氛围/色调/"
        "光线/服装质感/妆发程度，全剧人物共用保证同一世界。\n"
        "每人 difference 写差异轴：年龄感/脸型/五官特征/身材/气质/"
        "发型/服装档次/标志物；同剧不同人物之间必须互斥分配（圆脸与长脸、"
        "高瘦与壮实、素颜与浓妆等拉开），与人物表年龄造型不矛盾，"
        "不编造剧本没有的身份。negative 排除其他人物的显著特征与"
        "标志服饰，并排除网红脸/精修统一妆容。\n"
        "同一人物多造型文件（如 01_苏总_前期 与 01_苏总_换装后）是"
        "同一人：各套 difference 必须共享同一脸型/五官/标志特征与"
        "年龄锚点，互斥只在不同人物之间、绝不能把同人两套拉成两张脸；"
        "每套 difference 必须写明本套年龄，多造型按剧情时间顺序年龄"
        "只能顺向变化（童年→成年→老年递进），后期不得比前期年轻，"
        "同期间换装前后同龄（如约60岁换装后仍约60岁）；同人后套"
        "negative 必须排除换脸、变年轻、年轻化磨皮。\n"
        "state 按该造型在剧情中的处境写常态生活痕迹与情绪气质"
        "（落魄/翻身/前期/后期），临时雨淋/脏污/泪痕/单场状态不写。\n"
        "必须覆盖全部文件，键名逐字一致：" + "、".join(files) + "\n"
        "输入文档：" + "、".join(rel for _f, _p, rel in docs))
    if preview:
        return {"preview": True, "suite": suite,
                "model": "Muse 队列" if suite == "muse"
                else "DeepSeek-V4.1-Flash（火山方舟）",
                "estimated_cost": 0 if suite == "muse" else None,
                "cost_note": "Muse 套 ¥0，巡检生成回写差异化提示词缓存"
                if suite == "muse" else
                "付费文本模型按 token 计费（输入约¥1/百万、输出约¥4/百万，"
                "闲时），一份差异化提示词预计几分钱；确认后才调用",
                "characters": files,
                "auto_approved": bool(
                    _character_prompt_consent(p, ep, scope).get("approved")),
                "target": _diff_target_rel(ep, scope),
                "cache": character_prompt_cache(p, ep, scope)}
    if suite == "muse":
        task_id = f"MT-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:6]}"
        manifest = {
            "task_id": task_id, "suite": "muse", "kind": "text",
            "mode": "character_prompts", "project": p.root.name,
            "episode": ep,
            "node": {"type": "character_prompts", "id": "人物差异化提示词",
                     "label": "生成差异化提示词"},
            "asset": None, "prompt": instruction, "negative_prompt": "",
            "params": {"character_prompts": True},
            "inputs": [{"path": rel, "role": "script",
                        "label": f} for f, _p, rel in docs],
            "references": [], "dialogue_voice": True, "chain_prev": "",
            "blocked_by": "", "stale": False, "history": [],
            "target": {"path": _diff_target_rel(ep, scope),
                       "version": 1},
            "status": "pending",
            "created_at": datetime.now(timezone.utc).astimezone()
            .isoformat(timespec="seconds"),
            "result": None}
        task_dir = p.root / "剧集" / ((scope or {}).get("muse_ep") or ep) \
            / ".muse-tasks"
        task_dir.mkdir(parents=True, exist_ok=True)
        (task_dir / f"{task_id}.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        return {"suite": "muse", "status": "muse_task",
                "task_id": task_id,
                "target": _diff_target_rel(ep, scope)}
    if not confirm and not _character_prompt_consent(
            p, ep, scope).get("approved"):
        raise ValueError("付费文本生成差异化提示词需 confirm=true"
                         "（计费闸门）；先 preview 看模型与费用口径")
    if confirm:
        # 首次确认即长期授权：之后同项目自动刷新不再弹确认，
        # 生成失败重试也不重复弹（费用口径不变）
        _record_character_prompt_consent(
            p, ep, "DeepSeek-V4.1-Flash（火山方舟）", scope)
    if client is None:
        from .config import settings
        from .llm import LLMClient
        client = LLMClient.from_settings(settings, account=p.owner())
    material = [f"# {f}\n" + fp.read_text(
        encoding="utf-8", errors="replace")[:30000] for f, fp, _r in docs]
    try:
        client.cost_context = (p.root.name, ep, "character-prompts")
    except Exception:  # noqa: BLE001
        pass
    reply = client.chat(
        [{"role": "system",
          "content": "你是短剧视觉设定师，只输出 JSON。"},
         {"role": "user",
          "content": instruction + "\n\n" + "\n\n".join(material)}],
        tools=[])
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "",
                  (reply.text or "").strip()).strip()
    try:
        data = json.loads(text)
        prompts = data["prompts"]
        assert isinstance(prompts, dict)
    except Exception:
        raise ValueError("文本模型返回的差异化提示词无法解析，未写入缓存；"
                         "④继续回落固定模板，可重试")
    missing = [f for f in files if not isinstance(prompts.get(f), dict)
               or not str(prompts[f].get("difference") or "").strip()]
    if missing:
        raise ValueError("差异化提示词覆盖不全，缺：" + "、".join(missing)
                         + "；未写入缓存，④继续回落固定模板，可重试")
    out = save_character_prompts(p, ep, style_dna=data.get("style_dna") or {},
                                 prompts={f: prompts[f] for f in files},
                                 scope=scope)
    # save 标 manual_edit，纠正来源为文本模型
    path = _character_prompt_path(p.root, ep, scope)
    saved = json.loads(path.read_text(encoding="utf-8"))
    saved["generated_by"] = getattr(client, "used_label", "") or "api_text"
    path.write_text(json.dumps(saved, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    return {"suite": "api", "status": "generated",
            "model": saved["generated_by"],
            "usage": getattr(reply, "usage", {}),
            "target": _diff_target_rel(ep, scope),
            "characters": files,
            "cache": character_prompt_cache(p, ep, scope)}


def _pending_character_prompt_task(p, ep: str, source_hash: str,
                                   scope=None):
    """已有同源 Muse 差异化任务在排队/生成中则复用，不重复建。"""
    task_dir = p.root / "剧集" / ((scope or {}).get("muse_ep") or ep) \
        / ".muse-tasks"
    if not task_dir.is_dir():
        return None
    for f in sorted(task_dir.glob("*.json"), reverse=True):
        try:
            t = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 坏任务文件跳过
            continue
        if t.get("mode") == "character_prompts" and \
                t.get("status") in ("pending", "claimed", "generating") and \
                source_hash in (t.get("prompt") or ""):
            return t.get("task_id")
    return None


def ensure_character_prompts(p, ep: str = "EP001", *, suite: str | None = None,
                             confirm: bool = False, client=None,
                             scope=None) -> dict:
    """默认自动差异化：缓存 fresh 零调用；缺失/过期自动生成。

    Muse 套自动建 ¥0 队列任务（同源去重）；付费套必须 confirm
    （前端进④弹一次确认或人物图生成确认框含文本费后传入），
    未 confirm 只返回 needs_confirm 不调用不扣费。生成失败不抛，
    返回 fallback 明示回落固定模板，不阻塞场景/道具/⑤。
    """
    from . import nodes
    cache = character_prompt_cache(p, ep, scope)
    if cache["status"] == "fresh":
        return {"status": "fresh", "cache": cache, "auto": True,
                "note": "差异化提示词缓存有效，零调用"}
    suite = nodes.effective_suite(p, ep, suite)
    if suite == "muse":
        pending = _pending_character_prompt_task(
            p, ep, cache["source_hash"], scope)
        if pending:
            return {"status": "muse_task", "task_id": pending, "auto": True,
                    "cache": cache,
                    "note": "差异化提示词 Muse 任务已在排队，巡检回写后"
                            "自动生效；完成前人物图暂回落固定模板"}
    elif not confirm and not _character_prompt_consent(
            p, ep, scope).get("approved"):
        return {"status": "needs_confirm", "auto": True, "cache": cache,
                "note": "付费文本自动生成差异化提示词需确认（含文本费"
                        "约几分钱，缓存后不再收）；未确认前回落固定模板"}
    try:
        out = generate_character_prompts(
            p, ep, suite=suite,
            confirm=confirm or bool(
                _character_prompt_consent(p, ep, scope).get("approved")),
            client=client, scope=scope)
    except Exception as e:  # noqa: BLE001 失败明示回落，不阻塞其他图
        return {"status": "fallback", "auto": True,
                "cache": character_prompt_cache(p, ep, scope),
                "error": str(e),
                "note": f"差异化提示词自动生成失败（{e}），人物图回落"
                        "固定模板（易同风格同脸），可点刷新重试；"
                        "场景/道具图与⑤不受影响"}
    out = {**out, "auto": True}
    if out.get("status") == "muse_task":
        out["note"] = ("已自动建 Muse 差异化提示词任务 ¥0，巡检回写后"
                       "自动生效；完成前人物图暂回落固定模板")
    else:
        out["note"] = "差异化提示词已自动生成并缓存，后续零调用复用"
    return out


_ASSET_SKIP_FILE = ".asset-skip.json"
_OPTIONAL_MOUNTS_FILE = ".optional-mounts.json"


def _ep_state_json(p, ep: str, fname: str, scope=None) -> dict:
    try:
        data = json.loads((_scope_state_dir(p, ep, scope) / fname).read_text(
            encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_ep_state_json(p, ep: str, fname: str, data: dict,
                         scope=None) -> None:
    d = _scope_state_dir(p, ep, scope)
    d.mkdir(parents=True, exist_ok=True)
    (d / fname).write_text(json.dumps(data, ensure_ascii=False, indent=1),
                           encoding="utf-8")


def asset_skip_files(p, ep: str = "EP001", scope=None) -> set:
    """④「不生成」清单：批量跳过不扣费、⑤挂载降级文字描述。"""
    return {str(k) for k, v in _ep_state_json(
        p, ep, _ASSET_SKIP_FILE, scope).items() if v}


def set_asset_skip(p, ep: str, file: str, skip: bool, scope=None) -> dict:
    file = Path(str(file or "")).name
    if not file:
        raise ValueError("缺文件名")
    data = _ep_state_json(p, ep, _ASSET_SKIP_FILE, scope)
    if skip:
        data[file] = True
    else:
        data.pop(file, None)
    _write_ep_state_json(p, ep, _ASSET_SKIP_FILE, data, scope)
    return {"file": file, "skip_generate": bool(skip),
            "note": ("已标记不生成：批量生成跳过不扣费，⑤引用段降级为"
                     "文字描述由视频模型自行生成，可恢复生成"
                     if skip else "已恢复生成：回到缺图/批量生成清单")}


def optional_mounts(p, ep: str = "EP001", scope=None) -> dict:
    """⑤手动移除挂载清单 {段号: [文件名]}，可恢复重新挂载。"""
    out = {}
    for k, v in _ep_state_json(p, ep, _OPTIONAL_MOUNTS_FILE, scope).items():
        if isinstance(v, list):
            out[str(k)] = [str(x) for x in v]
    return out


def set_segment_mount_optional(p, ep: str, index: int, file: str,
                               optional: bool, scope=None) -> dict:
    file = Path(str(file or "")).name
    if not file:
        raise ValueError("缺文件名")
    data = optional_mounts(p, ep, scope)
    cur = data.get(str(index), [])
    if optional and file not in cur:
        cur.append(file)
    if not optional:
        cur = [x for x in cur if x != file]
    if cur:
        data[str(index)] = cur
    else:
        data.pop(str(index), None)
    _write_ep_state_json(p, ep, _OPTIONAL_MOUNTS_FILE, data, scope)
    return {"index": index, "file": file, "optional": bool(optional),
            "note": ("已移除挂载：本段不再等这张图，提示词保留文字描述"
                     "由视频模型自行生成，图号已同步，可恢复挂载"
                     if optional else "已恢复挂载：本段重新引用这张设定图")}


def auto_repair_deterministic(p, ep: str = "EP001",
                              characters: dict | None = None,
                              scope=None) -> dict:
    """确定性格式问题识别即自动修复落盘备份，不等用户点按钮。

    只自动修：重复挂载去重、参考行重复、占位时间码、未引用
    补参考句、漏挂补挂、段头同步。拆分/重排/删段/改台词仍
    需用户确认（手动按钮预览）。返回已自动修复清单供横幅报告。
    """
    f = (Path(scope["unit_dir"]) / "视频提示词.md"
         if scope and scope.get("unit_dir")
         else _prompts_path(p.root, ep))
    if not f.is_file():
        return {"changed": False, "items": []}
    text = f.read_text(encoding="utf-8", errors="replace")
    # 段头/分镜时长不一致涉及费用变化，仍需用户确认同步，不自动改
    if any((s.get("duration_mismatch") or {}).get("blocking")
           for s in parse_segment_prompts(text)["segments"]):
        return {"changed": False, "items": []}
    new_text, plan = repair_segment_format_text(
        text, renumber=False,
        characters=characters if characters is not None
        else load_character_table(p.root, ep)["characters"])
    if not plan["changed"] or plan["splits"] or plan["order_sorted"] \
            or plan["renumbered"] or plan["blocked"]:
        return {"changed": False, "items": [],
                "remaining_issues": plan.get("remaining_issues") or []}
    items = []
    for x in plan.get("deduped_uploads") or []:
        items.append(f"{x['label']}重复挂载已去重：{'、'.join(x['files'])}")
    for x in plan.get("referenced_unreferenced") or []:
        items.append(f"{x['label']}未引用挂载已补参考句：{'、'.join(x['files'])}")
    for x in plan.get("mounts_fixed") or []:
        items.append(f"{x['label']}已补挂{x['name']}")
    for x in plan.get("header_synced") or []:
        items.append(f"{x['label']}段头已同步")
    if not items and new_text == text:
        return {"changed": False, "items": []}
    backup = _backup_doc_version(p, f)
    f.write_text(new_text, encoding="utf-8")
    return {"changed": True, "items": items, "backup": backup}


def delete_asset_image(p, ep: str, fname: str, scope=None) -> dict:
    """④删除/取消选定图片：移入设定图/历史/删除_<时间>/可恢复，
    卡片回到缺图待选；⑤引用该图的段变为缺图（道具降级文字，
    人物/场景/产品阻断生成），不改③挂载清单。免费。"""
    import shutil as _sh
    from datetime import datetime as _dt
    home = _scope_home(p, ep, scope)
    src = resolve_asset_path(home, fname)
    if not src.is_file():
        raise ValueError(f"图片不存在：{fname}（已是缺图待选状态）")
    stamp = _dt.now().strftime("%Y%m%d-%H%M%S")
    dest_dir = home / "历史" / f"删除_{stamp}"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    _sh.move(str(src), str(dest))
    parsed = _scope_parsed(p, ep, scope)
    affected = [((s.get("ep_id") + " ") if s.get("ep_id") else "")
                + s["label"] for s in parsed["segments"]
                if any(Path(u["file"]).stem == src.stem
                       for u in s.get("uploads") or [])]
    _who = "人物/场景" if _scope_excluded(scope) else "人物/场景/产品"
    return {"ok": True, "file": src.name,
            "backup": dest.relative_to(p.root).as_posix(),
            "affected_segments": affected,
            "note": "已移入备份可恢复，卡片回到缺图待选；⑤引用段"
                    + ("、".join(affected) if affected else "无")
                    + "变为缺图（道具自动降级文字描述，"
                      f"{_who}需补图后才能生成）"}


def _owner_for_assets(p) -> str:
    """③通道就绪按项目主人账号判断（key 池指派）；无 owner 存量项目
    返回空串，configured 按回落规则判定（回落开走全局、关则灰化明示）。"""
    from . import key_pool as _kp
    try:
        return _kp.account_for_pid(p.root.name)
    except Exception:  # noqa: BLE001 就绪提示不因读配置失败整页报错
        return ""


def assets_status(p, ep: str = "EP001", scope=None) -> dict:
    """设定图状态：提取清单 + 是否已落盘 + 缺图影响的段。

    scope（漫剧共享④）：parsed=选中集③合并、characters=共享人物表、
    home=项目级共享设定图目录、exclude_kinds 排除产品类并明示警告、
    current_episode 决定主列表（只显本集引用，其他选中集引用折叠
    单列不计数、未引用按全部选中集判定防误删共享图）。
    """
    parsed = _scope_parsed(p, ep, scope)
    characters, char_table, ct_view = _scope_characters(p, ep, scope)
    # 人物表保存后变更人物已有图 → 过期提醒（图重新生成后 mtime 更新自动消）
    ct_state = {}
    if not scope:
        try:
            ct_state = json.loads(_character_stale_state_path(
                p.root, ep).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 无状态文件=没编辑过人物表
            ct_state = {}
    prompt_state = {}
    try:
        prompt_state = json.loads(_asset_prompt_state_path(
            p.root, ep, scope).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 无指纹记录=旧图待核对
        prompt_state = {}
    home = _scope_home(p, ep, scope)
    # 已生成待下载：最新生图记录 download_failed 的卡片明示可
    # 重新下载（不重新生成不重复扣费），区别于生成失败
    try:
        from . import media as _media_dl
        _dl_failed = {}
        for _lep in ((scope or {}).get("ledger_eps") or [ep]):
            _dl_failed.update(
                _media_dl.latest_download_failed(p.root.name, _lep))
    except Exception:  # noqa: BLE001 账本读不出不阻断清单
        _dl_failed = {}
    prompt_cache = character_prompt_cache(p, ep, scope)
    cfg = _scope_cfg(p, scope)
    from . import styles as _styles
    style_changed = _styles.style_changed_at(p)
    _style = _styles.project_style(p, ep)
    assets = []
    from . import pd_looks as _looks
    expanded = []
    _extracted = extract_assets(parsed)
    _excluded = _scope_excluded(scope)
    excluded_assets = [a for a in _extracted if a["kind"] in _excluded]
    if excluded_assets:
        _extracted = [a for a in _extracted
                      if a["kind"] not in _excluded]
    # 商品图映射：外部③把商品写成 p1_<商品名>.jpg 等道具编码、
    # 括号名只写商品名时，按项目产品名识别为产品图，用上传原图
    # 不 AI 重绘包装（既有口径）。只认名称归一后互含且足够长、
    # 且清单里还没有产品图时映射，不为单个文件名写死特例。
    _prod_name = str(((cfg.get("product") or {}).get("name")
                      if isinstance(cfg.get("product"), dict) else "")
                     or "").strip()
    _prod_key = _norm_match_key(_prod_name)
    if _prod_key and not any(a["kind"] == "product" for a in _extracted):
        for a in _extracted:
            if a["kind"] != "prop":
                continue
            _keys = {_norm_match_key(a.get("name") or ""),
                     _norm_match_key(_stem_descriptive(a.get("file") or ""))}
            if any(len(k) >= 3 and (k in _prod_key or _prod_key in k)
                   for k in _keys if k):
                a["kind"] = "product"
                break
    for a in _extracted:
        # 人物按造型展开：每套造型一张图（三视图+人脸同图）；清单
        # 已拆造型（01_张佳琳_前期/02_张佳琳_后期、C01/C02）只返回
        # 本套一张，造型按归一化人名+造型标签对人物表取，不二次展开
        if a["kind"] == "character":
            expanded.extend(_looks.expand_character_asset(a, characters))
        else:
            expanded.append(a)
    # 同一文件名只保留一张卡：清单基名按人物表展开与清单已拆
    # 造型条目可能指向同一文件（如 01_苏晚 展开前期 + 清单
    # 01_苏晚_前期），重复条目会让缺图统计/批量生成把同一张
    # 图生成两次重复扣费；保留首现条目并合并引用段。
    _deduped: list[dict] = []
    _expanded_by_file: dict[str, dict] = {}
    for a in expanded:
        hit = _expanded_by_file.get(a["file"])
        if hit is None:
            _expanded_by_file[a["file"]] = a
            _deduped.append(a)
        else:
            for seg_idx in a.get("segments") or []:
                if seg_idx not in (hit.get("segments") or []):
                    hit.setdefault("segments", []).append(seg_idx)
    expanded = _deduped
    # 多造型引用段按造型拆分：后期卡不再重复标全部段引用
    _looks.assign_look_segments(expanded, parsed["segments"], characters)
    # 图片只进素材库：③清单缺图先按文件名/资产名/词干自动关联
    # 素材库图片落盘就绪（免费），匹配不上/多候选卡面明示待选
    library_links = _auto_link_library_assets(p, ep, expanded, home, scope)
    manual_prompts = _load_manual_prompts(p.root, ep, scope)
    expanded_files = {x["file"] for x in expanded}
    for a in expanded:
        f = resolve_asset_path(home, a["file"])
        if not f.is_file():
            _heal_missing_asset(
                home, a["file"],
                allow_history=a["file"] in prompt_state)
            f = resolve_asset_path(home, a["file"])
        # 缺图预备：从③引用段总结专属图片提示词（场景空镜/人物外貌），
        # ③变更后未生成图的总结随之更新；提取不足带 prompt_note 提醒补充
        system_raw, note, prompt_source = _current_asset_raw(
            a, parsed, cfg, _style, characters, prompt_cache)
        # 双框分段：固定（画风头+规格）/差异（具体内容，手动
        # 锁定优先）/拼接全文；同脸参考指令是系统固定段，首套
        # 在清单内（批量先出首套）或已落盘时进固定框，预览=提交
        _ref = _looks.generation_reference(a, home, p.root)
        _extra_fixed = (_same_face_ref_instruction(_ref["file"])
                        if _ref and (_ref["exists"]
                                     or _ref["file"] in expanded_files)
                        else "")
        parts = (_prompt_parts(a["kind"], system_raw, _style,
                               manual_prompts.get(a["file"]),
                               extra_fixed=_extra_fixed)
                 if a["kind"] != "product" else
                 {"fixed": "", "fixed_body": "", "variable": "",
                  "system_variable": "", "full": "", "body_raw": "",
                  "manual_locked": False})
        raw = parts["body_raw"]
        if parts["manual_locked"]:
            prompt_source = "manual_locked"
        char_base = _looks.normalize_character_name(
            a.get("character") or a["name"], a["file"])[0] \
            if a["kind"] == "character" else ""
        link = library_links.get(a["file"]) or {}
        prompt_stale = _asset_prompt_stale(
            prompt_state, a, raw, f,
            legacy_raw=(system_raw if parts["variable"]
                        == parts["system_variable"] else None))
        if link.get("just_linked") and f.is_file():
            # 素材库自动关联图视为用户确认图，记指纹消过期（同上传替换）
            prompt_stale = False
            _record_asset_prompt(p, ep, f.name, raw,
                                 image_mtime=f.stat().st_mtime, scope=scope)
        assets.append({**a, "prompt_file": a["file"],
                       "file": f.name if f.is_file() else a["file"],
                       "exists": f.is_file(),
                       "path": f.relative_to(p.root).as_posix() if f.is_file() else "",
                       "size": f.stat().st_size if f.is_file() else 0,
                        "mtime": int(f.stat().st_mtime) if f.is_file() else 0,
                       # 切画风前生成的图：卡面标「旧画风·已过期」，不误认新图
                       "style_stale": bool(f.is_file() and style_changed
                                           and f.stat().st_mtime < style_changed),
                       "prompt_stale": prompt_stale,
                       "character_table_stale": bool(prompt_stale or (
                           not parts["manual_locked"]
                           and a["kind"] == "character" and f.is_file()
                           and char_base in (ct_state.get("changed") or [])
                           and f.stat().st_mtime
                           < float(ct_state.get("updated_at") or 0))),
                       "prompt_raw": raw, "prompt_note": note,
                       "prompt_source": prompt_source,
                       "prompt_parts": {k: parts[k] for k in (
                           "fixed", "fixed_body", "variable",
                           "system_variable", "full", "manual_locked")},
                       "prompt_fixed": parts["fixed"],
                       "prompt_variable": parts["variable"],
                       "prompt_system_variable": parts["system_variable"],
                       "prompt_full": parts["full"],
                       "prompt_manual_locked": parts["manual_locked"],
                       "_prompt_incomplete": bool(
                           a["kind"] != "product" and not (
                               parts["manual_locked"]
                               and len(parts["variable"].strip()) >= 4
                               and not _prompt_template_only(
                                   parts["variable"]))
                           and (_prompt_template_only(system_raw)
                                or (a["kind"] in ("prop", "scene")
                                    and "提示词不完整" in str(
                                        note or "")))),
                       "library_auto_linked": link.get("match") == "linked",
                       "library_source": link.get("source_path") or "",
                       "library_matched_by": link.get("matched_by") or "",
                       "library_match": link.get("match") or "",
                       "library_candidates": link.get("candidates") or [],
                       "reference": _ref,
                       "download_failed": (
                           {"job_id": _dl_failed[Path(a["file"]).stem]["id"],
                            "error": _dl_failed[Path(a["file"]).stem].get("error") or "",
                            "created_at": _dl_failed[Path(a["file"]).stem].get("created_at")}
                           if Path(a["file"]).stem in _dl_failed else None),
                        "has_character_table": bool(
                            a["kind"] == "character"
                            and char_base in characters),
                        # 单张生成确认框展示的拼接全文（双框预览=提交；
                       # 产品图不 AI 重画）
                       "prompt": ("产品图用上传原图，不 AI 重画"
                                  if a["kind"] == "product"
                                  else parts["full"])})
    # 首套重生后后套标过期提醒：后套是按旧首套保脸生成的，
    # 首套图更新后需按新首套重生，否则同人两张脸
    _by_char: dict[str, list[dict]] = {}
    for a in assets:
        if a["kind"] == "character" and a.get("character"):
            _by_char.setdefault(a["character"], []).append(a)
    for _group in _by_char.values():
        if len(_group) < 2:
            continue
        _group.sort(key=lambda x: (x.get("look_index") or 0,
                                   _looks.tag_order(x.get("look_tag") or "")
                                   or 0))
        _first = _group[0]
        for a in _group[1:]:
            a["reference_stale"] = bool(
                a["exists"] and _first["exists"]
                and (_first.get("mtime") or 0) > (a.get("mtime") or 0))
            if a["reference_stale"]:
                a["character_table_stale"] = True
                warn = (f"首套造型图 {_first['file']} 已更新，"
                        "本套需按新首套重新生成保同一张脸")
                a["prompt_note"] = ((a["prompt_note"] + "；")
                                    if a.get("prompt_note") else "") + warn
    # 空提示词拦截标记：只剩模板空句/道具无描述的图批量不生成不扣费；
    # 不同资产总结提示词完全相同多半是描述丢失，报警
    from collections import defaultdict as _dd
    _by_hash = _dd(list)
    for a in assets:
        if a["kind"] != "product" and a.get("prompt_raw"):
            _by_hash[_prompt_hash(a["prompt_raw"])].append(a)
    for a in assets:
        dup = [x["file"] for x in _by_hash.get(
            _prompt_hash(a.get("prompt_raw") or ""), [])
            if x["file"] != a["file"]] if a.get("prompt_raw") else []
        a["prompt_duplicate_with"] = dup
        # 不完整口径按系统汇总原文判定（双框重排后固定段在前，
        # 模板空句识别不能看拼接序）；手动锁定补了具体内容即解除
        a["prompt_incomplete"] = bool(a.pop("_prompt_incomplete", False))
        if dup:
            warn = ("提示词与 " + "、".join(dup) + " 完全相同，"
                    "疑似描述丢失，请核对③引用段")
            a["prompt_note"] = (a["prompt_note"] + "；"
                                if a.get("prompt_note") else "") + warn
    # 跨集引用标注（漫剧共享④）：每卡标引用集与引用段数（单位明示），
    # 同一文件跨集一张卡；过期原因双向明示，完整当前不假过期。
    _seg_by_index = {seg["index"]: seg for seg in parsed["segments"]}
    _current_episode = (scope or {}).get("current_episode")
    for a in assets:
        _refs: dict = {}
        for _idx in a.get("segments") or []:
            _seg = _seg_by_index.get(_idx) or {}
            _ep_no = _seg.get("episode")
            if _ep_no is None:
                continue
            _r = _refs.setdefault(_ep_no, {
                "episode": _ep_no, "ep_id": _seg.get("ep_id") or "",
                "segments": []})
            _r["segments"].append(_seg.get("original_index") or _idx)
        a["reference_episodes"] = [
            {**_refs[k], "segment_count": len(_refs[k]["segments"])}
            for k in sorted(_refs)]
        a["reference_segment_count"] = sum(
            r["segment_count"] for r in a["reference_episodes"])
        a["shared_across_episodes"] = len(a["reference_episodes"]) > 1
        a["current_episode_referenced"] = (
            _current_episode is None or _current_episode in _refs)
        a["segment_count"] = len(
            (_refs.get(_current_episode) or {}).get("segments") or [])
        _reasons = []
        if a.get("style_stale"):
            _reasons.append("画风已切换，本图为旧画风生成，已过期")
        if a.get("prompt_stale"):
            _reasons.append("③段提示词/人物表已变更，本图提示词已过期")
        if a.get("reference_stale"):
            _reasons.append("首套造型图已更新，本套需按新首套重生保同脸")
        a["stale_reasons"] = _reasons
        a["stale"] = bool(_reasons)
    # 未被当前③引用的旧图（换剧本/换③遗留）不进主列表、不计
    # 缺图统计，归入 unreferenced 折叠区；还没有③时节点页独立
    # 生成的自定义图仍在主列表（无清单可引用，不算孤儿）。
    # 漫剧口径：未引用按全部选中集③判定，其他选中集在用的共享图
    # 绝不进可清理区；被排除的产品类文件同样不算孤儿。
    known = {a["file"] for a in assets}
    known |= {a["prompt_file"] for a in assets if a.get("prompt_file")}
    known |= {a["base_file"] for a in assets if a.get("base_file")}
    known |= {a["file"] for a in excluded_assets}
    orphans = _scan_unreferenced_assets(home, known, p.root)
    if parsed["segments"]:
        unreferenced = orphans
    else:
        assets.extend(orphans)
        unreferenced = []
    _skip = asset_skip_files(p, ep, scope)
    for a in assets:
        a["skip_generate"] = a["file"] in _skip
    # 主列表只显当前集③引用；其他选中集引用折叠单列不计数
    all_assets = assets
    if _current_episode is not None and parsed["segments"]:
        assets = [a for a in all_assets
                  if a.get("current_episode_referenced")
                  or a.get("unreferenced")]
        other_episode_assets = [
            a for a in all_assets
            if not a.get("current_episode_referenced")
            and not a.get("unreferenced")]
    else:
        other_episode_assets = []
    missing = [a for a in assets
               if not a["exists"] and not a.get("skip_generate")]
    skipped_missing = [a for a in assets
                       if not a["exists"] and a.get("skip_generate")]
    # 缺图分口径对账：缺图=可生成+提示词不完整跳过；不生成单列。
    # 批量按钮张数=可生成张数，不把跳过项算进按钮误导计费。
    missing_generatable = [a for a in missing
                           if not a.get("prompt_incomplete")]
    missing_incomplete = [a for a in missing
                          if a.get("prompt_incomplete")]
    from . import media as _media
    from .config import settings as _settings
    prov = _asset_image_provider()
    model = (_settings.seedream_image_model if prov == "volcengine"
             else _settings.siliconflow_image_model if prov == "siliconflow"
             else _settings.minimax_image_model)
    from . import pd_looks as _looks2
    char_assets = []
    for a in all_assets:
        if a["kind"] != "character" or a.get("unreferenced"):
            continue
        _base, _tag = _looks2.normalize_character_name(
            a.get("character") or a["name"], a["file"])
        char_assets.append((_base, a.get("look_tag") or _tag))
    gaps = character_table_gaps(characters, char_assets)
    _ep_seg_counts: dict = {}
    for _seg in parsed["segments"]:
        if _seg.get("episode") is not None:
            _ep_seg_counts[_seg["episode"]] = \
                _ep_seg_counts.get(_seg["episode"], 0) + 1
    _warnings = []
    if excluded_assets:
        _warnings.append(
            "③引用了产品图/产品使用图（"
            + "、".join(a["file"] for a in excluded_assets)
            + "）：漫剧④无产品图/产品使用图，已排除不生成；"
              "请回③改成人物/场景/道具或删掉该挂载")
    return {"assets": assets, "all_assets": all_assets,
            "other_episode_assets": other_episode_assets,
            "other_episode_count": len(other_episode_assets),
            "other_episode_missing_count": sum(
                1 for a in other_episode_assets if not a["exists"]),
            "excluded_assets": excluded_assets,
            "warnings": _warnings,
            "shared_assets": bool(scope),
            "asset_home": home.relative_to(p.root).as_posix()
            if home.is_relative_to(p.root) else str(home),
            "current_episode": _current_episode,
            "selected_episodes": (scope or {}).get("selected_episodes")
            or [],
            "episode_segment_counts": _ep_seg_counts,
            "total_segment_count": len(parsed["segments"]),
            "missing": missing,
            "missing_generatable": missing_generatable,
            "missing_incomplete": missing_incomplete,
            "skipped_missing": skipped_missing,
            "unreferenced": unreferenced,
            "unreferenced_count": len(unreferenced),
            "unreferenced_file_count": sum(
                a.get("file_count", 1) for a in unreferenced),
            "character_table": {
                "found": char_table["found"],
                "count": ct_view.get("count") or 0,
                "source": ct_view.get("source") or "",
                "source_label": ct_view.get("source_label") or "",
                "parse_ok": ct_view.get("parse_ok", True),
                "sources": char_table["sources"],
                "names": sorted({(v.get("name") or k)
                                  for k, v in characters.items()}),
                **gaps},
            "character_prompts": prompt_cache,
            "ready": bool(assets) and not missing,
            "segment_count": (_ep_seg_counts.get(_current_episode, 0)
                              if _current_episode is not None
                              else len(parsed["segments"])),
            "image_provider": prov, "image_model": model,
            "image_price": _media.IMAGE_PRICE.get(model, 0),
            "image_channels": _media.image_channels(
                _owner_for_assets(p))}


def _asset_image_provider(provider: str | None = None) -> str:
    """④设定图默认生图通道：显式指定优先；未指定默认火山 Seedream
    （全局默认已统一，key 未配置时明确报错不静默回落 MiniMax）。
    费用在确认框明示。"""
    from . import media as _media
    return _media.default_image_provider(provider)


def _final_asset_prompt(p, ep: str, a: dict, cfg: dict,
                        parsed: dict | None = None, scope=None) -> str:
    """确认框展示 = 实际发出的最终提示词（画风硬约束已注入）。"""
    from . import styles as _styles
    _style = _styles.project_style(p, ep)
    raw = a.get("prompt_raw") or summarize_asset_prompt(
        a, parsed if parsed is not None else _scope_parsed(p, ep, scope),
        cfg, _style,
        characters=_scope_characters(p, ep, scope)[0])[0]
    return _styles.apply_style_to_prompt(raw, _style)


def _character_aspect(style: dict | None, role: str = "turnaround") -> str:
    """人物图画幅：横幅 16:9 适配三视图全身+人脸近景同图排布。"""
    return "16:9"


def _character_body(name: str, style: dict | None, role: str = "turnaround",
                    look_label: str = "") -> str:
    """人物图主体句：每套造型一张图，三视图全身+人脸近景同图。

    真人画风强约束实拍照片 + 英文锁同一真人，剔动漫版式词防带偏
    （见 styles._strip_sheet_layout）；非真人画风同规格按画风块走。"""
    from . import pd_looks as _looks, styles as _styles
    return _looks.character_body(
        name, role, photoreal=_styles.is_photoreal(style),
        look_label=look_label)


def _asset_prompt(a: dict, cfg: dict, style: dict | None = None) -> str:
    """无段提示词可总结时的兜底模板（节点页自定义素材等）。"""
    name, kind = a["name"], a["kind"]
    prod = cfg.get("product") if isinstance(cfg.get("product"), dict) else {}
    if kind == "character":
        from . import pd_looks as _looks
        base, _tag = _looks.normalize_character_name(
            a.get("character") or name, a.get("file") or "")
        return (_character_body(base or name, style,
                                a.get("asset_role") or "sheet",
                                a.get("look_label") or "")
                + "，干净浅灰背景，无文字无水印。年龄、发型与服装以"
                "差异框补充描述为准，不要默认套用黑色西装或职业正装"
                "造型，除非描述明确要求。")
    if kind == "scene":
        scene_name = _asset_display_name(a.get("file") or "", name)
        return (f"场景首帧空镜图：{scene_name}，严格空镜，画面中没有任何人物、"
                "无人脸、无人影，光线色调与剧本一致，无文字无水印。")
    if kind == "product_use":
        return (f"产品使用图：人物手持/使用{prod.get('name') or name}的真实使用场景，"
                "包装正面清晰可读且与参考的商品原图完全一致，不改包装文字与版式，"
                "写实摄影，无额外文字水印。")
    prop_name = _asset_display_name(a.get("file") or "", name)
    # 无本体描述不套文件模板硬凑可生成：只剩模板空句，
    # 由不完整闸门拦截/批量跳过，用户补描述后生成
    return f"道具图：{prop_name}，干净背景，主体完整，无文字无水印。"


# ---------------------------------------------- 设定图提示词总结（规则提取）
# 根因（2026-12-16 实测）：旧 _asset_prompt 只用文件名+类别套模板，
# 「场景首帧图：路口救人，空镜无人物」没带任何场景描述，模型按
# 「救人」生成了人物特写。缺图预备时必须从③段提示词引用该素材的
# 段落里总结专属图片提示词：场景取环境空镜、人物取外貌服装、
# 道具取物件本身。规则提取，不加付费文本调用；提取不到足够描述
# 时返回 prompt_note 让用户在确认框补充，不编造无关描述。
_ENV_WORDS = ("路口", "街道", "马路", "斑马线", "积水", "水洼", "雨", "雪",
              "车内", "轿车", "汽车", "方向盘", "挡风玻璃", "后座", "副驾",
              "车窗", "车门", "走廊", "病房", "医院", "急诊", "抢救室",
              "工厂", "车间", "仓库", "办公室", "客厅", "卧室", "厨房",
              "门口", "门外", "窗", "灯", "桌", "椅", "柜", "货架", "地面",
              "墙", "天光", "清晨", "黄昏", "夜晚", "夜", "阳光", "阴沉",
              "冷灰", "色调", "早市", "菜叶", "纸箱", "柏油", "地砖",
              "楼", "店", "站台", "码头", "海边", "沙滩", "山", "桥")
_PERSON_WORDS = ("老人", "三人", "两人", "她", "他", "手指", "指尖", "眼睛",
                 "瞳孔", "睫毛", "脸", "护士", "司机", "男人", "女人",
                 "女孩", "男孩", "人物", "人影", "手背", "喉结", "眉头",
                 "看向", "盯着", "转身", "中景", "近景", "特写", "过肩",
                 "侧拍", "平视", "仰拍", "俯拍")
# 场景陈设名词：引用段里出现即作为空镜画面要素（车内场景靠它补齐）
_SCENE_NOUNS = ("方向盘", "手刹", "后视镜", "化妆镜", "挡风玻璃", "车窗",
                "车门把手", "后座", "副驾", "驾驶座", "斑马线", "红绿灯",
                "路灯", "招牌", "柜台", "货架", "病床", "手术灯", "办公桌",
                "沙发", "茶几", "餐桌", "灶台", "货车", "轿车", "纸箱")
# 服装/配饰标志物：段线索隔离与负向排除用。2026-12-16 实测：
# 「张佳琳伸手把她的围裙带子扶正」把连景琳的围裙捡进张佳琳
# 后期提示词——线索服装词必须与本套造型一致，他人标志物排除。
_GARMENT_WORDS = ("围裙", "袖套", "工牌", "西装", "衬衫", "工装", "制服",
                  "礼服裙", "连衣裙", "针织衫", "毛衣", "卫衣", "夹克",
                  "棉袄", "大衣", "外套", "校服", "运动裤", "长裤",
                  "牛仔裤", "球鞋", "平底鞋", "皮鞋", "布鞋", "靴",
                  "帽", "围巾", "领带", "眼镜", "耳钉", "耳环", "项链",
                  "金链", "金戒指", "戒指", "手表", "公文包", "书包",
                  "手机壳", "珍珠", "裙子", "裤缝")


def _garments_in(text: str) -> list:
    return [g for g in _GARMENT_WORDS if g in (text or "")]


def _garment_consistent(garment: str, look_desc: str) -> bool:
    return any(garment in g or g in garment
               for g in _garments_in(look_desc))


def _own_look_desc(info: dict | None, look_index: int) -> str:
    if not info:
        return ""
    looks = info.get("looks") or []
    if looks:
        return looks[min(max(look_index, 0), len(looks) - 1)]["desc"]
    return info.get("look") or ""


def _other_garments(characters: dict | None, base_name: str,
                    info: dict | None, look_index: int) -> list:
    """其他人物/其他造型的标志服饰（本套造型没有的），负向排除。"""
    own = _own_look_desc(info, look_index)
    out = []
    for name, other in (characters or {}).items():
        descs = [x["desc"] for x in other.get("looks") or []]
        if not descs and other.get("look"):
            descs = [other["look"]]
        for i, desc in enumerate(descs):
            if name == base_name and i == look_index:
                continue
            for g in _garments_in(desc):
                if not _garment_consistent(g, own) and g not in out:
                    out.append(g)
    return out


def _seg_env_line(seg: dict) -> str:
    """段代码块的整体描述行 → 环境短语（去掉时长/分镜/节奏说明）。"""
    parts = []
    for line in (seg.get("prompt") or "").splitlines():
        line = line.strip()
        if not line or line.startswith(("分镜", "音效", "风格", "负向")) \
                or "人物形象参考" in line or "场景参考" in line:
            if parts:
                break
            continue
        parts.append(line)
    keep = [c for c in _clauses("。".join(parts))
            if not re.search(r"\d+(?:\.\d+)?\s*秒|分镜|节奏", c)
            and not c.startswith("负向")
            and not any(w in c for w in ("不要字幕", "不要水印", "负向："))
            and c not in ("写实电影感短剧", "写实电影感", "电影感短剧")]
    return "，".join(dict.fromkeys(keep))


def _seg_style_line(seg: dict) -> str:
    m = re.search(r"^风格\s*[:：]\s*(.+)$", seg.get("prompt") or "", re.M)
    return _clean_desc(m.group(1)) if m else ""


# 道具本体描述判定（2026-12-19 山珍海味小罐实测）：引用段里提到
# 道具的子句多是人物动作句（岳小满把小罐举到胸前/又看了一眼
# 小罐/拿干布擦外壁），旧提取照单全收凑成提示词，主体还是泛称
# 「关键道具」。口径与转让协议一致：提取不到材质/形状/颜色/状态
# 等物体本体描述 = 提示词不完整，单张拦截、批量跳过不扣费，
# 不拿动作句或资产名模板硬凑到可生成。
_PROP_BODY_WORDS = (
    "陶", "瓷", "木", "竹", "铁", "铜", "铝", "塑料", "玻璃", "纸",
    "布", "皮", "石", "陶瓷", "金属", "不锈钢", "搪瓷", "瓦", "藤",
    "圆", "方", "长", "扁", "粗", "细", "厚", "薄", "大", "小",
    "旧", "新", "破", "裂", "缺口", "磨损", "斑驳", "锈", "脏",
    "沾", "粘", "粉", "灰", "油", "水渍", "划痕", "凹", "凸",
    "红", "黑", "白", "黄", "绿", "蓝", "灰色", "褐", "金", "银",
    "罐口", "罐身", "罐盖", "瓶口", "瓶身", "盖子", "把手", "提手",
    "外壁", "内壁", "表面", "边缘", "底部", "顶部", "封口", "标签",
    "印章", "红章", "落款", "签名", "字迹", "印刷", "手写", "摊开",
    "平铺", "折叠", "卷起", "系着", "绑着", "装满", "盛着", "空着",
    "现金", "钞票", "硬币", "钥匙", "锁", "绳", "线", "针", "刀",
    "碗", "盘", "杯", "壶", "锅", "篮", "筐", "袋", "箱", "盒",
    "信封", "地址条", "单据", "票据", "协议", "合同", "账本")
_PROP_ACTION_WORDS = (
    "把", "拿", "举", "看", "擦", "握", "抱", "递", "推", "拉",
    "放下", "打开", "关上", "拎", "提着", "端着", "捧", "摸", "碰",
    "转身", "走", "跑", "站", "坐", "蹲", "说", "喊", "笑", "哭",
    "盯", "望", "瞥", "伸手", "抬手", "低头", "抬头", "点头",
    "摇头", "胸前", "手里", "手中", "怀里", "肩上", "背上")


def _prop_body_clause(clause: str, keys: list, char_names: set) -> bool:
    """子句是否含道具本体描述（材质/形状/颜色/状态），非人物动作。"""
    c = str(clause or "").strip()
    if not c or c.startswith("负向") or "不要字幕" in c:
        return False
    if any(n and n in c for n in char_names):
        return False
    if any(w in c for w in _PERSON_WORDS):
        return False
    # 动作句：含动作词且本体词不足两个，判动作不判本体
    body_hits = [w for w in _PROP_BODY_WORDS if w in c]
    if any(w in c for w in _PROP_ACTION_WORDS) and len(body_hits) < 2:
        return False
    if not body_hits:
        return False
    # 只有资产名本身（如「小罐」含罐）不算本体描述，
    # 须另有材质/状态/颜色等修饰
    key_chars = set("".join(keys))
    extra = [w for w in body_hits if not set(w) <= key_chars]
    return bool(extra)


def summarize_asset_prompt(a: dict, parsed: dict | None,
                           cfg: dict, style: dict | None = None,
                           characters: dict | None = None) -> tuple[str, str]:
    """从③段提示词引用该素材的段落总结专属图片提示词。

    返回 (提示词, 不完整提醒)；提醒非空表示规则提取不到足够描述，
    差异框要提示用户补充，提醒本身不发给生图模型。
    """
    kind, name = a.get("kind") or "prop", a.get("name") or ""
    segs = [s for s in (parsed or {}).get("segments") or []
            if any(u.get("file") in (a.get("file"), a.get("base_file"))
                   for u in s.get("uploads") or [])]
    from . import pd_looks as _looks
    char_base, _char_tag = _looks.normalize_character_name(
        a.get("character") or name, a.get("file") or "")
    if not segs:
        # 无段引用但有人物表：人物图仍按人物表生成，不套空模板
        info = (characters or {}).get(
            char_base) if kind == "character" else None
        if info:
            part, note = character_table_prompt_part(
                info, a.get("look_index") or 0)
            body = _character_body(char_base or name, style,
                                   a.get("asset_role") or "sheet",
                                   a.get("look_label") or "")
            if part:
                body += "。人物表（" + info.get("source", "") + "）：" + part
            body += "。" + _NEUTRAL_EXPRESSION
            body += "。干净浅灰背景，不带具体场景剧情，无文字无水印。"
            return body, note
        return _asset_prompt(a, cfg, style), (
            "提示词不完整：③段提示词里没有引用这张图的段落，"
            "请在差异框补充画面描述再生成" if parsed else "")
    char_names = {_looks.normalize_character_name(
                      u.get("character") or u["name"], u["file"])[0]
                  for s in (parsed or {}).get("segments") or []
                  for u in s.get("uploads") or []
                  if asset_kind(u.get("source") or u["file"], u["name"]) == "character"}
    char_names |= set((characters or {}).keys())
    if kind == "scene":
        disp = _asset_display_name(a.get("file") or "", name)
        # 防引用段错位污染：s4b 被段16（收车）与段21（缴费窗口）引用时，
        # 只取与场景名关键词重合最高的段总结环境
        bigrams = {disp[i:i + 2] for i in range(len(disp) - 1)}
        if bigrams and len(segs) > 1:
            scored = [(sum(1 for b in bigrams
                            if b in (s.get("scene") or "")
                            or b in (s.get("prompt") or "")), s)
                      for s in segs]
            best = max(x[0] for x in scored)
            if best > 0:
                segs = [s for sc, s in scored if sc == best]
        seg_scene = next((s["scene"] for s in segs if s.get("scene")), "")
        if _PRICE_PITCH_RE.search(seg_scene):
            seg_scene = re.split(r"[·・]", seg_scene)[0].strip()
        scene_name = disp if disp not in _GENERIC_ASSET_NAMES \
            and not _PRICE_PITCH_RE.search(disp) else \
            (seg_scene or "场景首帧")
        env = list(dict.fromkeys(
            x for x in (_seg_env_line(s) for s in segs)
            if x and not _PRICE_PITCH_RE.search(x)))[:2]
        elems: list[str] = []
        for s in segs:
            for sh in s.get("shots") or []:
                for c in _clauses(sh["text"]):
                    if any(w in c for w in _ENV_WORDS) \
                            and not _PRICE_PITCH_RE.search(c) \
                            and not any(n in c for n in char_names) \
                            and not any(w in c for w in _PERSON_WORDS) \
                            and c not in elems:
                        elems.append(c)
            if len(elems) >= 6:
                break
        nouns = [n for n in _SCENE_NOUNS
                 if any(n in (s.get("prompt") or "") for s in segs)
                 and not any(n in e for e in elems)]
        if nouns:
            elems.append("陈设：" + "、".join(nouns[:8]))
        if "车内" in disp:
            scene_name = "轿车车内空间"
        style = next((_seg_style_line(s) for s in segs if _seg_style_line(s)), "")
        body = "；".join(x for x in [
            f"场景首帧空镜图：{scene_name}",
            ("环境：" + "；".join(env)) if env else "",
            ("画面要素：" + "，".join(elems[:6])) if elems else "",
            "机位：广角全景建立镜头，交代空间布局与纵深",
            ("光线色调：" + style) if style else "",
            "严格空镜：画面中没有任何人物、无人脸、无人影、无手部特写，"
            "不要出现任何角色，无文字无水印"] if x)
        # 场景名本身是明确地点（客厅/卫生院走廊）即有环境主体，
        # 可生成空镜；只有泛称/某地且无环境要素才不完整拦截
        _generic_scene = scene_name in _GENERIC_ASSET_NAMES or \
            scene_name in ("某地", "场景", "地点", "室内", "室外")
        note = "" if (env or elems or not _generic_scene) else (
            "提示词不完整：引用段里没提取到场景环境描述，"
            "请在差异框补充地点/时间/光线/陈设再生成")
        return body + "。", note
    if kind == "character":
        base_name = char_base or name
        # 多造型：段线索只取本造型段落，后期服装不串进前期图（反之亦然）；
        # 编码变体资产 segs 已按文件过滤（C01 只含前期段），不重复判定
        info0 = (characters or {}).get(base_name)
        # 编码变体资产 base_file==file（清单已按造型拆段）；展开造型
        # 资产 base_file 是原单图，仍需按段造型判定过滤线索
        is_code_variant = bool(a.get("look_tag")) and \
            a.get("base_file") == a.get("file")
        if info0 and len(info0.get("looks") or []) > 1 \
                and not is_code_variant:
            from . import pd_looks as _looks
            segs = [s for s in segs
                    if _looks.detect_segment_look(
                        s, base_name, info0["looks"])[0]
                    == (a.get("look_index") or 0)]
        own_look = _own_look_desc(info0, a.get("look_index") or 0)
        other_garments = _other_garments(
            characters, base_name, info0, a.get("look_index") or 0)
        clues: list[str] = []
        dropped_garments: list[str] = []
        for s in segs:
            for sh in s.get("shots") or []:
                if base_name not in sh["text"]:
                    continue
                for c in _clauses(sh["text"]):
                    # 只留本人线索：含其他人物名的子句是别人的外貌，不能混入
                    # 场景临时状态线索（雨水打湿裙摆/滴水）不进人物图
                    # 线索隔离：服装词须与本套造型一致，他人标志物
                    # （围裙/袖套/工牌等）不串入；动作句里的他人
                    # 服饰（把她的围裙带子扶正）同样剔除
                    foreign = [g for g in _garments_in(c)
                               if g in other_garments
                               or (own_look
                                   and not _garment_consistent(g, own_look))]
                    for g in foreign:
                        if g not in dropped_garments:
                            dropped_garments.append(g)
                    if any(w in c for w in _APPEAR_WORDS) and c not in clues \
                            and not foreign \
                            and not any(w in c for w in
                                        _TRANSIENT_STATE_WORDS
                                        + ("雨水", "积水", "湿冷")) \
                            and not any(n in c for n in char_names
                                        if n != base_name):
                        clues.append(c)
            if len(clues) >= 5:
                break
        body = _character_body(base_name, style,
                               a.get("asset_role") or "sheet",
                               a.get("look_label") or "")
        # 人物表优先（年龄/本套造型/气质），段提示词线索叠加在后
        from . import pd_looks as _looks3
        info = _looks3.character_info(characters, base_name)
        notes = []
        if info:
            part, look_note = character_table_prompt_part(
                info, a.get("look_index") or 0)
            if part:
                body += "。人物表（" + info.get("source", "") + "）：" + part
            if look_note and a.get("look_tag") and \
                    a.get("base_file") == a.get("file"):
                # 清单已拆的指定造型图，不提示在确认框切换成其他造型
                look_note = look_note.split("人物表含多套造型")[0].rstrip("；")
            if look_note:
                notes.append(look_note)
            if not info.get("look"):
                notes.append(
                    f"人物表里{base_name}缺造型列（发型/服装），提示词只有"
                    "年龄/身份，可在①②补造型或点「补生成人物表」")
        elif characters is not None:
            notes.append(
                f"缺人物表：{base_name}不在①原剧本/②植入剧本的人物表里，"
                "提示词仅来自段提示词线索，年龄发型可能随机；"
                "去①/②文档补人物表，或点④「补生成人物表」后重新生成")
        if clues:
            clues.sort(key=lambda c: base_name not in c)  # 本人名的线索优先
            body += "。外貌服装线索（来自段提示词）：" + "；".join(clues[:5])
        if not (info and info.get("look")) and not clues:
            # 匹配不到造型时不编造统一服装，也不让模型默认西装套装
            body += ("。年龄、发型与服装以差异框补充描述为准，"
                     "不要默认套用黑色西装或职业正装造型，"
                     "除非描述明确要求")
        # 负向名单：被剔除线索里的他人服饰优先（真实项目人物多，
        # 围裙这类实际串入项不能被名单上限挤掉）
        negative = dropped_garments + [g for g in other_garments
                                       if g not in dropped_garments]
        if negative:
            body += ("。不要穿戴非本造型服饰：不要"
                     + "、不要".join(negative[:16])
                     + "，只穿本套造型服装")
        if a.get("look_tag") or (info and len(info.get("looks") or []) > 1):
            from . import pd_looks as _looks4
            body += "。" + _looks4.identity_age_constraint(
                base_name, (info or {}).get("age") or "",
                a.get("look_tag") or "")
        body += "。" + _NEUTRAL_EXPRESSION
        body += "。干净浅灰背景，不带具体场景剧情，无文字无水印。"
        if not clues and not info:
            notes.append(
                f"提示词不完整：段提示词未描述{base_name}的外貌/年龄/发型/服装，"
                "请在差异框补充再生成，避免生成随机长相")
        return body, "；".join(notes)
    if kind == "product_use":
        prod = cfg.get("product") if isinstance(cfg.get("product"), dict) else {}
        env = next((_seg_env_line(s) for s in segs if _seg_env_line(s)), "")
        body = _asset_prompt(a, cfg, style)
        if env:
            body = body.rstrip("。") + f"。使用场景环境：{env}。"
        return body, ""
    # 道具：只取物体本体描述子句（材质/形状/颜色/状态），人物
    # 动作句一律过滤；提取不到 = 提示词不完整拦截/批量跳过，
    # 不拿动作句或模板硬凑。长名逐字匹配不到时用词干简称模糊
    # 匹配（作坊转让协议道具→转让协议→协议），长词优先。
    disp = _asset_display_name(a.get("file") or "", name)
    keys = []
    for cand in (disp, _stem_descriptive(a.get("file") or "")):
        cand = re.sub(r"(道具|设定图|参考图|使用图|图)$", "", cand or "")
        if len(cand) >= 2 and cand not in keys:
            keys.append(cand)
    for cand in list(keys):
        for i in range(1, len(cand) - 1):
            suffix = cand[i:]
            if len(suffix) >= 2 and suffix not in keys:
                keys.append(suffix)
        # 核心名词单字（小罐→罐）：本体描述常写陶罐/罐口，
        # 不逐字含资产名；单字只作本体子句匹配，不单独判完整
        if len(cand) >= 2 and cand[-1] not in keys:
            keys.append(cand[-1])
    keys.sort(key=len, reverse=True)
    clues, clue_segs = [], []
    for s in segs:
        for sh in s.get("shots") or []:
            clauses = _clauses(sh["text"])
            for i, cl in enumerate(clauses):
                if not any(k in cl for k in keys):
                    continue
                # 本句与相邻子句都须过本体判定（协议旁现金/红章
                # 这类物体状态可留，人物动作句不留）
                for j in (i, i - 1, i + 1, i + 2):
                    if 0 <= j < len(clauses):
                        cc = clauses[j]
                        if cc not in clues and _prop_body_clause(
                                cc, keys, char_names):
                            clues.append(cc)
                            if s not in clue_segs:
                                clue_segs.append(s)
    clues.sort(key=lambda cl: -max(
        (len(k) for k in keys if k in cl), default=0))
    env = next((_seg_env_line(s) for s in clue_segs
                if _seg_env_line(s)), "") if clues else ""
    body = f"道具图：{disp}"
    if clues:
        body += "，" + "；".join(clues[:3])
    if env:
        body += f"。所处环境：{env}"
    if clues and _is_file_doc(disp, a.get("file") or ""):
        body += ("。文件纸张平铺特写，印刷标题与文字行清晰成行、"
                 "红色印章醒目，不出现可读个人信息，干净背景，"
                 "主体完整居中，无人物，无水印。")
    else:
        body += "。干净背景，主体完整居中，无人物，无文字无水印。"
    note = "" if clues else (
        "提示词不完整：引用段里没提取到该道具的本体描述"
        "（材质/形状/颜色/状态），人物动作句不算描述，"
        "请在差异框补充材质/形状/颜色再生成；"
        "批量生成将跳过本张不扣费")
    return body, note


def _same_face_ref_instruction(ref_file: str) -> str:
    """提交提示词追加：参考图是同人首套，必须同一张脸只换造型。"""
    return (f"【同脸参考·最高优先级】参考图 {ref_file} 是同一人物的"
            "首套造型图：本图必须是同一人同一张脸，五官、脸型、"
            "标志特征与参考图一致，仅服装、发型、年龄状态按本套"
            "造型变化；年龄按剧情顺向、后期不得比前期年轻，"
            "同期间换装同龄；不要换脸、不要变成另一个人、"
            "不要年轻化磨皮。")


def _image_channel_supports_reference(provider: str, model: str) -> bool:
    from . import media as _media
    cap = _media.IMAGE_PROVIDERS.get(provider) or {}
    if not cap.get("reference_image"):
        return False
    models = cap.get("reference_models")
    return not models or model in models

def _dedupe_assets_by_file(assets: list[dict]) -> list[dict]:
    """同一文件名只生成一次（防重复条目重复扣费），保留首现顺序。"""
    seen: set[str] = set()
    out: list[dict] = []
    for a in assets:
        if a["file"] in seen:
            continue
        seen.add(a["file"])
        out.append(a)
    return out


def generate_assets(p, ep: str = "EP001", *, suite: str | None = None,
                    confirm: bool = False, files: list[str] | None = None,
                    force: bool = False, provider: str | None = None,
                    model: str | None = None,
                    prompt_overrides: dict | None = None,
                    prompt_variable_overrides: dict | None = None,
                    character_prompts_auto: bool = True,
                    scope=None) -> dict:
    """缺图生成：产品图直接复制上传原图登记；其余 Muse 建任务 / API 生图（confirm 门禁）。

    API 生图产物复制归位到 设定图/<素材文件名> 并登记资产表；
    Muse 任务 target 同样指向该文件名，巡检回写即落位，确认后登记。
    force=True（上游过期重生）：已有设定图也全部重新生成，旧图先备份到
    设定图/历史/；产品图仍复制上传原图，无上传但已有产品图时保留现有图。
    """
    from . import media, nodes
    status = assets_status(p, ep, **({"scope": scope} if scope else {}))
    cfg = _scope_cfg(p, scope)
    home = _scope_home(p, ep, scope)
    pool = status["assets"] if force else status["missing"]
    todo = _dedupe_assets_by_file(
        [a for a in pool if not a.get("skip_generate")
         and (not files or a["file"] in files)])
    _skip_results = [{**a, "status": "skipped_not_generate",
                      "note": "已标记不生成，批量跳过未计费；"
                              "⑤降级文字描述，可恢复生成"}
                     for a in status["assets"]
                     if a.get("skip_generate")
                     and (not files or a["file"] in files)
                     and (force or not a["exists"])]
    # 生成时校验前置（步骤可任意打开）：缺③段提示词/缺商品图整批先拦，
    # 不建孤儿任务、不计费；单张重生（files 指定）不受段提示词缺失影响。
    if not status["segment_count"] and not files:
        raise ValueError("还缺③段提示词：先去③生成段提示词，再生成设定图")
    for a in todo:
        if (a["kind"] == "product" and not media.product_images(p.root)
                and not (home / a["file"]).is_file()):
            raise ValueError(
                "还缺商品图：先去①剧本来源上传商品图"
                "（产品图用原图不 AI 重画），再生成设定图")
    home.mkdir(parents=True, exist_ok=True)
    suite = nodes.effective_suite(p, ep, suite)
    # 默认自动差异化：含人物图且缓存缺失/过期时自动生成（Muse ¥0
    # 建任务；付费套 confirm 已含文本费口径，前端确认框明示）。
    # 用户已逐张改提示词（overrides 覆盖全部人物图）则不自动生成。
    # 失败明示回落不阻塞场景/道具；成功后刷新状态按三层提示词组装。
    # character_prompts_auto=False（批量逐张调用的后续张）：整批
    # 只尝试一次，失败回落（缓存仍非 fresh）不再逐张重复付费
    # 文本调用，后续张直接用已生成缓存或固定模板。
    char_todo = [a for a in todo if a["kind"] == "character"
                 and not (prompt_overrides or {}).get(a["file"])
                 and a["file"] not in (prompt_variable_overrides or {})
                 and not a.get("prompt_manual_locked")]
    cp_auto = None
    if character_prompts_auto and char_todo and \
            status.get("character_prompts", {}).get("status") != "fresh":
        cp_auto = ensure_character_prompts(
            p, ep, suite=suite, confirm=confirm, scope=scope)
        if cp_auto.get("status") == "generated":
            status = assets_status(p, ep, **({"scope": scope} if scope else {}))
            pool = status["assets"] if force else status["missing"]
            todo = _dedupe_assets_by_file(
                [a for a in pool if not a.get("skip_generate")
                 and (not files or a["file"] in files)])
    # 批量整批统一通道：确认框选的 provider/model 在此校验后全批共用；
    # Muse 套不走付费通道，provider/model 忽略
    if suite != "muse":
        provider, model = media.validate_image_channel(provider, model)
        # 计费门禁整批前置：未确认不复制产品图、不生成任何一张
        if not confirm and any(a["kind"] != "product" for a in todo):
            raise ValueError("A 套设定图生成需 confirm=true（计费闸门）")
    # 批量顺序保证首套先出：同人物后套排到首套之后（API 落盘后
    # 后套挂参考；Muse 后套任务 blocked_by 首套任务串行认领）
    from . import pd_looks as _looks_order
    _ordered: list[dict] = []
    for a in todo:
        if a["kind"] == "character" and _looks_order.is_later_look(a):
            _first_idx = next(
                (i for i, x in enumerate(todo)
                 if x["kind"] == "character"
                 and x.get("character") == a.get("character")
                 and not _looks_order.is_later_look(x)), None)
            if _first_idx is not None and all(
                    x["file"] != todo[_first_idx]["file"]
                    for x in _ordered):
                _ordered.append(todo[_first_idx])
        if all(x["file"] != a["file"] for x in _ordered):
            _ordered.append(a)
    todo = _ordered
    results = list(_skip_results)
    stopped = None
    for a in todo:
        # 空提示词拦截：只剩模板空句/道具无描述的图不生成不扣费，
        # 其余图继续；单张可在差异框补充描述后生成
        _var_ov = (prompt_variable_overrides or {}).get(a["file"])
        if a.get("kind") != "product" and a.get("prompt_incomplete") \
                and not (str(_var_ov or "").strip()
                         and not _prompt_template_only(str(_var_ov))):
            results.append({**a, "status": "skipped_incomplete_prompt",
                            "error": "提示词不完整已拦截未生成未计费："
                                     + (a.get("prompt_note") or
                                        "提示词只剩模板空句，请补充主体描述"),
                            "note": "提示词不完整已跳过，未计费；"
                                    "点单张生成补充描述后再生成"})
            continue
        if a["kind"] == "product":
            imgs = media.product_images(p.root)
            dst = home / a["file"]
            if not imgs:
                if dst.is_file():
                    results.append({**a, "status": "kept_existing",
                                    "note": "无新上传商品图，保留已有产品图"})
                    continue
                results.append({**a, "status": "missing_product_image",
                                "note": "先在①上传商品图，产品图用原图不 AI 重画"})
                continue
            src = p.root / imgs[0]
            if force:
                _backup_asset_file(home, a["file"])
            shutil.copyfile(src, dst)
            entry = nodes.register_asset(p, category="product", name=a["name"],
                                         file_path=dst, version=1, source="upload",
                                         locked=True)
            results.append({**a, "status": "copied_original", "asset": entry})
            continue
        if force:
            _backup_asset_file(home, a["file"])
        # 双框组装（与单张同一口径）：固定框系统组装 + 差异框
        # 内容拼接，预览=提交逐字一致，下游不再注入画风。
        # prompt_variable_overrides=差异框新内容；旧 prompt_overrides
        # 全文先抽差异段迁移（防固定段拼两遍），无固定标记的
        # 短文本按差异内容处理。改过差异即手动锁定落盘。
        from . import styles as _styles2
        _parts = a.get("prompt_parts") or {}
        if not _parts.get("fixed"):
            _raw_fb = a.get("prompt_raw") or summarize_asset_prompt(
                a, _scope_parsed(p, ep, scope), cfg,
                _styles2.project_style(p, ep),
                characters=_scope_characters(p, ep, scope)[0])[0]
            _parts = _prompt_parts(a["kind"], _raw_fb,
                                   _styles2.project_style(p, ep))
        _variable = None
        if a["file"] in (prompt_variable_overrides or {}):
            _variable = str(
                prompt_variable_overrides[a["file"]] or "").strip()
        elif (prompt_overrides or {}).get(a["file"]):
            _legacy = str(prompt_overrides[a["file"]]).strip()
            _extracted = _legacy_full_variable(_legacy, a["kind"])
            _variable = _extracted if _extracted is not None else _legacy
        if _variable is None:
            prompt = _parts.get("full") or a.get("prompt") or ""
            summary_raw = a.get("prompt_raw") or prompt
        else:
            if _variable == (_parts.get("system_variable") or ""):
                _clear_manual_prompt(p, ep, a["file"], scope)
                a = {**a, "prompt_manual_locked": False}
            elif _variable:
                _set_manual_prompt(p, ep, a["file"], _variable, scope)
                a = {**a, "prompt_manual_locked": True,
                     "prompt_variable": _variable}
            prompt = _assemble_asset_prompt(_parts.get("fixed") or "",
                                            _variable)
            summary_raw = _assemble_asset_prompt(
                _parts.get("fixed_body") or "", _variable)
        refs = []
        if a["kind"] == "product_use":
            imgs = media.product_images(p.root)
            if imgs:
                refs = [{"path": imgs[0], "role": "reference_image",
                         "label": "商品原图（包装以此为准）"}]
        elif a["kind"] == "character":
            # 后套造型强制以首套人物图为参考保脸只换服装；批量顺序
            # 首套在前，API 落盘后可用，Muse 后套 blocked_by 首套
            from . import pd_looks as _looks
            gen_ref = _looks.generation_reference(a, home, p.root)
            if gen_ref and gen_ref["exists"]:
                refs = [{"path": gen_ref["path"], "role": "reference_image",
                         "label": gen_ref["label"]}]
                if "【同脸参考" not in prompt:
                    prompt = prompt.rstrip("。") + "。" + \
                        _same_face_ref_instruction(gen_ref["file"])
            elif gen_ref:
                _first_task = next(
                    (r.get("task_id") for r in results
                     if r.get("file") == gen_ref["file"]
                     and r.get("status") == "muse_task"), "")
                _first_in_list = any(
                    x.get("file") == gen_ref["file"]
                    for x in _status_all_assets(status))
                if suite == "muse" and _first_task:
                    refs = [{"path": gen_ref["path"],
                             "role": "reference_image",
                             "label": gen_ref["label"]}]
                    if "【同脸参考" not in prompt:
                        prompt = prompt.rstrip("。") + "。" + \
                            _same_face_ref_instruction(gen_ref["file"])
                    a = {**a, "_blocked_by_task": _first_task}
                elif _first_in_list:
                    # 首套还没生成/刚失败：后套不无参考硬生成另一张脸
                    results.append({**a, "status": "waiting_reference",
                                    "error": f"保脸参考图 {gen_ref['file']} "
                                             "还没生成，本套未生成未计费；"
                                             "先生成首套再生成本套",
                                    "note": "等待首套造型图，未生成未计费"})
                    continue
                else:
                    a = {**a, "_no_first_look_note":
                         f"清单无首套造型图 {gen_ref['file']}，"
                         "本套靠提示词同脸约束生成"}
            if refs and suite != "muse" and not \
                    _image_channel_supports_reference(provider, model):
                results.append({**a, "status": "failed",
                                "error": f"通道 {provider}/{model} 不支持"
                                         "参考图，无法保同一张脸，未生成"
                                         "未计费；请换火山 Seedream 或 "
                                         "Muse ¥0 通道"})
                continue
        if suite == "muse":
            _muse_ep = (scope or {}).get("muse_ep") or ep
            out = nodes.generate(p, ep=_muse_ep, suite="muse", kind="image",
                                 mode="image_to_image" if refs else "text_to_image",
                                 prompt=prompt, node_type="asset",
                                 node_id=Path(a["file"]).stem, label=a["name"],
                                 params={"target_file": a["file"],
                                         "asset_kind": a["kind"],
                                         "style_already_applied": True},
                                 references=refs,
                                 category={"character": "character", "scene": "scene",
                                           "prop": "prop", "product_use": "product"}[a["kind"]],
                                 name=a["name"],
                                 slot=(a.get("asset_role") or "sheet")
                                 if a["kind"] == "character" else "")
            # 任务目标改指设定图文件名，巡检回写即落位
            task = out["task"]
            task["target"] = {"path": (home / a["file"]).relative_to(p.root).as_posix(),
                              "version": 1}
            task["baseline"] = nodes._target_baseline(
                p, task["target"]["path"])
            if a.get("_blocked_by_task"):
                # 后套等首套回写落盘后再认领，巡检不乱序无参考生成
                task["blocked_by"] = a["_blocked_by_task"]
            nodes._save_task(p, _muse_ep, task)
            _record_asset_prompt(
                p, ep, a["file"], prompt, pending=True,
                summary_raw=summary_raw or prompt,
                image_mtime=(home / a["file"]).stat().st_mtime
                if (home / a["file"]).is_file() else 0, scope=scope)
            results.append({**a, "status": "muse_task",
                            "task_id": task["task_id"],
                            "submitted_prompt": prompt,
                            **({"note": a["_no_first_look_note"]}
                               if a.get("_no_first_look_note") else {})})
        else:
            if not confirm:
                raise ValueError("A 套设定图生成需 confirm=true（计费闸门）")
            from . import styles as _styles
            try:
                # prompt 已是双框拼接全文（含画风硬约束头），
                # 直接提交与确认框预览逐字一致，不再二次注入
                res = media.run_image(prompt,
                                      pid=p.root.name,
                                      ep=(scope or {}).get("ledger_ep") or ep,
                                      provider=provider, image_model=model,
                                      aspect_ratio=(_character_aspect(
                                          _styles.project_style(p, ep),
                                          a.get("asset_role") or "sheet")
                                          if a["kind"] == "character"
                                          else nodes.project_aspect(p)),
                                      anchor_label=Path(a["file"]).stem,
                                      out_dir=home, node_type="asset",
                                      reference_image=refs[0]["path"] if refs else None)
            except Exception as e:  # noqa: BLE001 欠费立即停批，不逐张重复报错
                if getattr(e, "balance", False) or \
                        provider_errors.is_balance_error(str(e)):
                    results.append({**a, "status": "failed_balance",
                                    "error": str(e)})
                    done_n = sum(1 for x in results
                                 if x["status"] in ("generated",
                                                    "copied_original",
                                                    "kept_existing"))
                    stopped = {
                        "reason": "balance", "error": str(e),
                        "generated": done_n,
                        "not_generated": len(todo) - done_n,
                        "note": "余额不足已停止后续生成；已生成的保留，"
                                "失败与未生成的未计费；充值后重试，或在确认框换 Muse ¥0 / 其他生图模型继续"}
                    break
                if getattr(e, "download_failed", False):
                    # 已生成已扣费只是下载失败：URL已保存，卡片点
                    # 「重新下载」找回，绝不能重试生成重复扣费
                    results.append({**a, "status": "download_failed",
                                    "error": str(e),
                                    "job_id": getattr(e, "job_id", ""),
                                    "note": "已生成待下载：点重新下载"
                                            "不重新生成不重复扣费"})
                    continue
                # 单张失败不中断整批：记失败原因继续下一张，失败卡可单独重试。
                # 网络异常状态不明：可能已提交已扣费，明示先看卡片
                # 「重新下载」入口/平台流水，不要直接重试生成重复扣费
                _err = str(e)
                _note = ("网络异常状态不明：若卡片出现「重新下载」"
                         "先点它找回（不重复扣费）；没有入口再查平台"
                         "流水确认未扣费后重试生成"
                         if any(w in _err for w in (
                             "网络", "连接", "超时", "timeout",
                             "Connection", "URLError", "502", "503"))
                         else "生成失败未落图，可单独重试生成")
                results.append({**a, "status": "failed", "error": _err,
                                "note": _note})
                continue
            src = Path(res["output_path"])
            dst = home / a["file"]
            if src.resolve() != dst.resolve():
                shutil.copyfile(src, dst)
            entry = nodes.register_asset(
                p, category={"character": "character", "scene": "scene",
                             "prop": "prop", "product_use": "product"}[a["kind"]],
                name=a["name"], file_path=dst, version=res.get("version", 1),
                source="api", slot=(a.get("asset_role") or "sheet")
                if a["kind"] == "character" else "")
            _record_asset_prompt(p, ep, a["file"], prompt,
                                 summary_raw=summary_raw or prompt,
                                 image_mtime=dst.stat().st_mtime, scope=scope)
            results.append({**a, "status": "generated", "job": res,
                            "asset": entry, "submitted_prompt": prompt})
    out = {"suite": suite, "character_prompts_auto": cp_auto,
           "provider": provider if suite != "muse" else "muse",
           "model": model if suite != "muse" else "", "results": results,
           "remaining_missing": [a["file"] for a in
                                 assets_status(p, ep, **({"scope": scope} if scope else {}))["missing"]]}
    if stopped:
        out["stopped"] = stopped
    return out


# ------------------------------------------------------------ 节点页独立操作
_ASSET_KINDS = ("character", "scene", "prop", "product", "product_use")
_KIND_CATEGORY = {"character": "character", "scene": "scene", "prop": "prop",
                  "product": "product", "product_use": "product"}


def _safe_asset_file(file_id: str, name: str = "") -> str:
    """素材ID/文件名清洗：只留文件名，默认 .png，禁路径穿越。"""
    raw = Path(str(file_id or "").strip()).name
    if not raw:
        raw = re.sub(r"[^\w\-\u4e00-\u9fff]+", "_", str(name or "asset").strip()) or "asset"
    if Path(raw).suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
        raw = Path(raw).stem + ".png"
    return raw


def _backup_asset_file(home: Path, fname: str) -> str:
    """已有设定图被替换/重生前备份到 设定图/历史/，版本不丢。"""
    src = home / fname
    if not src.is_file():
        return ""
    hist = home / "历史"
    hist.mkdir(parents=True, exist_ok=True)
    n = len(list(hist.glob(src.stem + "_v*" + src.suffix))) + 1
    dst = hist / f"{src.stem}_v{n}{src.suffix}"
    shutil.copyfile(src, dst)
    return dst.name


def _next_asset_version(p, category: str, name: str) -> int:
    from . import nodes
    cur = next((a for a in nodes.list_assets(p)
                if a.get("category") == category and a.get("name") == name), None)
    return int((cur or {}).get("version") or 0) + 1


def custom_asset(p, ep: str = "EP001", *, kind: str, name: str, file_id: str = "",
                 prompt: str = "", prompt_variable: str | None = None,
                 instruction: str = "",
                 suite: str | None = None, confirm: bool = False,
                 provider: str | None = None, model: str | None = None,
                 aspect: str = "", reference_path: str = "",
                 preview: bool = False,
                 allow_incomplete: bool = False, scope=None) -> dict:
    """节点页④独立传提示词生成设定图：落 设定图/<素材ID> 并登记资产表，
    与工作室④同源。产品图复制上传原图不重画；Muse 建任务 ¥0；
    API 需 confirm，preview 只估价不生成。"""
    from . import media, nodes
    if kind not in _ASSET_KINDS:
        raise ValueError(f"未知设定图类别: {kind}（可用: {', '.join(_ASSET_KINDS)}）")
    _check_kind_allowed(kind, scope)
    name = str(name or "").strip()
    if not name:
        raise ValueError("设定图名称不能为空")
    fname = _safe_asset_file(file_id, name)
    home = _scope_home(p, ep, scope)
    home.mkdir(parents=True, exist_ok=True)
    dst = home / fname
    category = _KIND_CATEGORY[kind]
    suite = nodes.effective_suite(p, ep, suite)
    if kind == "product":
        if preview:
            return {"suite": suite, "preview": True, "estimated_cost": 0,
                    "note": "产品图复制上传原图，不 AI 重画、不计费", "file": fname}
        imgs = media.product_images(p.root)
        if not imgs:
            raise ValueError("还没有上传商品图：产品图必须用上传原图，先上传商品图")
        _backup_asset_file(home, fname)
        shutil.copyfile(p.root / imgs[0], dst)
        entry = nodes.register_asset(p, category=category, name=name, file_path=dst,
                                     version=_next_asset_version(p, category, name),
                                     source="upload", locked=True)
        return {"suite": suite, "status": "copied_original", "file": fname,
                "path": dst.relative_to(p.root).as_posix(), "asset": entry}
    # 未传提示词：若是③清单里的素材，从引用段总结专属提示词
    # （场景空镜/人物外貌），不要只按文件名套模板生成错图
    prompt_note = ""
    from . import pd_looks as _looks
    characters = _scope_characters(p, ep, scope)[0]
    hit = {"file": fname, "name": name, "kind": kind}
    if kind == "character":
        # 单张生成造型资产：从清单展开命中（含造型/角色），提示词与
        # 保脸参考都按本套造型走，不再套默认第一套
        parsed0 = _scope_parsed(p, ep, scope)
        for x in extract_assets(parsed0):
            if x["kind"] != "character":
                continue
            for ex in _looks.expand_character_asset(x, characters):
                if ex["file"] == fname:
                    hit = ex
    if not str(prompt or "").strip():
        parsed = _scope_parsed(p, ep, scope)
        if hit["file"] != fname or "asset_role" not in hit:
            hit = next((x for x in extract_assets(parsed)
                        if x["file"] == fname), hit)
        from . import styles as _styles3
        prompt, prompt_note = summarize_asset_prompt(
            hit, parsed, _scope_cfg(p, scope),
            _styles3.project_style(p, ep), characters=characters)
    # 双框单张：prompt_variable=差异框内容，后端按固定框+差异框
    # (+修改意见) 拼接，预览=提交逐字一致；改过差异手动锁定
    # （preview 不锁定）。旧全文 prompt 含固定标记时抽差异段
    # 迁移锁定，防固定段拼两遍；自由提示词保持旧口径。
    _assembled = False
    _dual_summary = None
    _dual_incomplete = None
    _pending_lock = None
    _cur_asset = None
    try:
        _cur_asset = next((x for x in _status_all_assets(
            assets_status(p, ep, **({"scope": scope} if scope else {}))) if x["file"] == fname), None)
    except Exception:  # noqa: BLE001 状态读不出走总结兜底
        _cur_asset = None
    if prompt_variable is not None or (
            _cur_asset and str(prompt or "").strip()):
        from . import styles as _styles5
        _parts = (_cur_asset or {}).get("prompt_parts") or {}
        if not _parts.get("fixed"):
            _parts = _prompt_parts(
                kind, prompt, _styles5.project_style(p, ep),
                _load_manual_prompts(p.root, ep, scope).get(fname))
        _variable = None
        if prompt_variable is not None:
            _variable = str(prompt_variable or "").strip()
        elif str(prompt or "").strip() == (_cur_asset.get("prompt_full")
                                           or ""):
            _variable = _parts.get("variable") or ""
        else:
            _extracted = _legacy_full_variable(str(prompt or ""), kind)
            if _extracted is not None:
                _variable = _extracted
        if _variable is not None:
            prompt = _assemble_asset_prompt(
                _parts.get("fixed") or "", _variable, instruction)
            _dual_summary = _assemble_asset_prompt(
                _parts.get("fixed_body") or "", _variable)
            _assembled = True
            _pending_lock = (_variable,
                             _parts.get("system_variable") or "")
            if _cur_asset:
                prompt_note = prompt_note or \
                    (_cur_asset.get("prompt_note") or "")
                _dual_incomplete = bool(
                    _cur_asset.get("prompt_incomplete")
                    and not (len(_variable) >= 4
                             and not _prompt_template_only(_variable)))
    if not _assembled and str(instruction or "").strip() \
            and "【修改意见" not in str(prompt or ""):
        prompt = str(prompt or "").rstrip() + \
            "\n【修改意见·最高优先级，必须遵守】" + instruction.strip()
    # 指纹按当前③总结记（双框按拼接正文含手动差异记）
    summary_raw = _dual_summary if _dual_summary is not None else prompt
    try:
        # 与 assets_status 完全同口径（含差异化三层/风格色调），
        # 否则重生后指纹与当前汇总永远对不上、过期标记不消
        cur = _cur_asset
        if _dual_summary is not None:
            pass
        elif cur and cur.get("prompt_raw"):
            summary_raw = cur["prompt_raw"]
        else:
            parsed_s = _scope_parsed(p, ep, scope)
            hit_s = hit
            for x in extract_assets(parsed_s):
                cands = (_looks.expand_character_asset(x, characters)
                         if x["kind"] == "character" else [x])
                for ex in cands:
                    if ex["file"] == fname:
                        hit_s = ex
            from . import styles as _styles4
            summary_raw = _current_asset_raw(
                hit_s, parsed_s, _scope_cfg(p, scope),
                _styles4.project_style(p, ep), characters,
                character_prompt_cache(p, ep, scope))[0] or prompt
    except Exception:  # noqa: BLE001 指纹总结失败退回生成提示词
        summary_raw = _dual_summary if _dual_summary is not None else prompt
    refs = []
    if reference_path:
        ref = (p.root / reference_path).resolve()
        if p.root.resolve() not in ref.parents or not ref.is_file():
            raise ValueError(f"参考图不存在或越界: {reference_path}")
        refs = [{"path": reference_path, "role": "reference_image",
                 "label": "节点页上传/选定的参考图"}]
    elif kind == "product_use":
        imgs = media.product_images(p.root)
        if imgs:
            refs = [{"path": imgs[0], "role": "reference_image",
                     "label": "商品原图（包装以此为准）"}]
    elif kind == "character":
        gen_ref = _looks.generation_reference(hit, home, p.root)
        if gen_ref and gen_ref["exists"]:
            refs = [{"path": gen_ref["path"], "role": "reference_image",
                     "label": gen_ref["label"]}]
            if "【同脸参考" not in prompt:
                prompt = prompt.rstrip("。") + "。" + \
                    _same_face_ref_instruction(gen_ref["file"])
            prompt_note = (prompt_note + "；" if prompt_note else "") + \
                "生成参考：" + gen_ref["label"]
        elif gen_ref:
            _first_in_list = any(
                x.get("file") == gen_ref["file"]
                for x in _status_all_assets(
                    assets_status(p, ep, **({"scope": scope} if scope else {}))))
            if _first_in_list and not preview:
                raise ValueError(
                    f"保脸参考图 {gen_ref['file']} 还没生成：后套造型"
                    "必须参考首套保同一张脸，未生成未计费；"
                    "先生成首套再生成本套")
            prompt_note = (prompt_note + "；" if prompt_note else "") + (
                f"保脸参考图 {gen_ref['file']} 还没生成，先生成首套"
                "再生成本套保同一张脸" if _first_in_list else
                f"清单无首套造型图 {gen_ref['file']}，"
                "本套靠提示词同脸约束生成")
    # 空提示词拦截：只剩模板空句时预览明示、生成需二次确认
    # allow_incomplete，防扣费出自由发挥图
    incomplete = _dual_incomplete if _dual_incomplete is not None else (
        _prompt_template_only(prompt) or bool(
            prompt_note.startswith("提示词不完整")
            and _prompt_template_only(summary_raw)))
    if incomplete and not preview and not allow_incomplete:
        raise ValueError(
            "提示词不完整已拦截未生成未计费：提示词只剩模板空句，"
            "没有主体描述，生成会自由发挥。请在差异框补充画面描述，"
            "或确认仍要生成后再提交")
    mode = "image_to_image" if refs else "text_to_image"
    # 确认框选的通道在此校验（注册清单外模型直接拒绝，不静默换通道）
    provider, model = media.validate_image_channel(provider, model)
    if refs and suite != "muse" and not \
            _image_channel_supports_reference(provider, model):
        raise ValueError(
            f"通道 {provider}/{model} 不支持参考图，无法保同一张脸/"
            "保包装，未生成未计费；请换火山 Seedream 或 Muse ¥0 通道")
    params = {"provider": provider, "model": model,
              "aspect_ratio": aspect or None, "target_file": fname,
              "asset_kind": kind,
              **({"style_already_applied": True} if _assembled else {})}
    _muse_ep = (scope or {}).get("muse_ep") or ep
    if preview:
        out = nodes.generate(p, ep=_muse_ep, suite=suite, kind="image", mode=mode,
                             prompt=prompt, node_type="asset",
                             node_id=Path(fname).stem, label=name, params=params,
                             references=refs, category=category, name=name,
                             preview=True,
                             slot=(hit.get("asset_role") or "sheet")
                             if kind == "character" else "")
        from . import styles as _styles
        return {**out, "file": fname, "prompt_note": prompt_note,
                "prompt_incomplete": incomplete,
                "reference_label": refs[0]["label"] if refs else "",
                "final_prompt": prompt if _assembled else
                _styles.apply_style_to_prompt(
                    prompt, _styles.project_style(p, ep)),
                "submitted_prompt": prompt if _assembled else None,
                "prompt_manual_locked": bool(
                    _pending_lock and _pending_lock[0]
                    and _pending_lock[0] != _pending_lock[1])}
    if _pending_lock is not None:
        _var_lock, _sys_var = _pending_lock
        if _var_lock == _sys_var:
            _clear_manual_prompt(p, ep, fname, scope)
        elif _var_lock:
            _set_manual_prompt(p, ep, fname, _var_lock, scope)
    if suite == "muse":
        _backup_asset_file(home, fname)
        out = nodes.generate(p, ep=_muse_ep, suite="muse", kind="image", mode=mode,
                             prompt=prompt, node_type="asset",
                             node_id=Path(fname).stem, label=name, params=params,
                             references=refs, category=category, name=name,
                             slot=(hit.get("asset_role") or "sheet")
                             if kind == "character" else "")
        task = out["task"]
        task["target"] = {"path": dst.relative_to(p.root).as_posix(),
                          "version": _next_asset_version(p, category, name)}
        # 改指正图后重记基线：旧图还在时同步不误报待确认，
        # 巡检真正回写新图（内容变化）才转 awaiting_confirm
        task["baseline"] = nodes._target_baseline(
            p, task["target"]["path"])
        nodes._save_task(p, _muse_ep, task)
        _record_asset_prompt(
            p, ep, fname, prompt, pending=True, summary_raw=summary_raw,
            image_mtime=dst.stat().st_mtime if dst.is_file() else 0,
            scope=scope)
        return {"suite": "muse", "status": "muse_task", "file": fname,
                "task_id": task["task_id"], "task": task,
                "submitted_prompt": prompt,
                "prompt_manual_locked": bool(
                    _pending_lock and _pending_lock[0]
                    and _pending_lock[0] != _pending_lock[1])}
    if not confirm:
        raise ValueError("A 套设定图生成需 confirm=true（计费闸门）；先 preview 看估价")
    from . import styles as _styles
    try:
        res = media.run_image(
            prompt if _assembled else _styles.apply_style_to_prompt(
                prompt, _styles.project_style(p, ep)),
                          pid=p.root.name,
                          ep=(scope or {}).get("ledger_ep") or ep,
                              aspect_ratio=(aspect if aspect and aspect != "3:2"
                                            else _character_aspect(
                                                _styles.project_style(p, ep),
                                                hit.get("asset_role") or "sheet")
                                            if kind == "character"
                                            else aspect or nodes.project_aspect(p)),
                              image_model=model, provider=provider,
                              anchor_label=Path(fname).stem, out_dir=home,
                              node_type="asset",
                              reference_image=refs[0]["path"] if refs else None)
    except Exception as e:  # noqa: BLE001
        if getattr(e, "download_failed", False):
            return {"suite": "api", "status": "download_failed",
                    "file": fname, "error": str(e),
                    "job_id": getattr(e, "job_id", ""),
                    "note": "已生成待下载：点「重新下载」找回，"
                            "不重新生成不重复扣费"}
        raise
    src = Path(res["output_path"])
    _backup_asset_file(home, fname)
    if src.resolve() != dst.resolve():
        shutil.copyfile(src, dst)
    entry = nodes.register_asset(p, category=category, name=name, file_path=dst,
                                 version=_next_asset_version(p, category, name),
                                 source="api",
                                 slot=(hit.get("asset_role") or "sheet")
                                 if kind == "character" else "")
    _record_asset_prompt(p, ep, fname, prompt, summary_raw=summary_raw,
                         image_mtime=dst.stat().st_mtime, scope=scope)
    return {"suite": "api", "status": "generated", "file": fname,
            "path": dst.relative_to(p.root).as_posix(), "job": res,
            "asset": entry, "submitted_prompt": prompt,
            "prompt_manual_locked": bool(
                _pending_lock and _pending_lock[0]
                and _pending_lock[0] != _pending_lock[1])}


def redownload_asset(p, ep: str = "EP001", *, kind: str, name: str,
                     file_id: str = "", scope=None) -> dict:
    """重新下载已生成但下载失败的设定图：按 media_jobs 保存的
    URL 下载落位登记，零生成调用、不重复扣费（URL 约24h有效）。"""
    from . import media, nodes
    if kind not in _ASSET_KINDS:
        raise ValueError(f"未知设定图类别: {kind}")
    _check_kind_allowed(kind, scope)
    fname = _safe_asset_file(file_id, name)
    stem = Path(fname).stem
    failed = {}
    for _lep in ((scope or {}).get("ledger_eps") or [ep]):
        failed.update(media.latest_download_failed(p.root.name, _lep))
    job = failed.get(stem)
    if not job:
        raise ValueError(f"{fname} 没有已生成待下载的记录（可能已下载"
                         "成功或URL已过期）；如需新图再重新生成")
    res = media.redownload_image_job(job["id"])
    home = _scope_home(p, ep, scope)
    home.mkdir(parents=True, exist_ok=True)
    dst = home / fname
    src = Path(res["output_path"])
    _backup_asset_file(home, fname)
    if src.resolve() != dst.resolve():
        shutil.copyfile(src, dst)
    entry = nodes.register_asset(
        p, category=_KIND_CATEGORY[kind], name=name, file_path=dst,
        version=_next_asset_version(p, _KIND_CATEGORY[kind], name),
        source="api")
    try:
        cur = next((x for x in _status_all_assets(
            assets_status(p, ep, **({"scope": scope} if scope else {}))) if x["file"] == fname), None)
        if cur:
            _record_asset_prompt(p, ep, fname, cur.get("prompt_raw") or "",
                                 image_mtime=dst.stat().st_mtime, scope=scope)
    except Exception:  # noqa: BLE001 指纹失败不阻断落位
        pass
    return {"status": "redownloaded", "file": fname,
            "path": dst.relative_to(p.root).as_posix(),
            "job": res, "asset": entry,
            "note": "已重新下载落位，未重新生成、未重复扣费"}


def upload_custom_asset(p, ep: str, data: bytes, filename: str, *, kind: str,
                        name: str, file_id: str = "", scope=None) -> dict:
    """④上传/替换设定图：任意文件名都按③资产名落盘对应。

    file_id 是提示词里的资产文件名，用户选的图片叫什么都行，
    系统自动存为资产名（扩展名按实际图片），卡片即就绪、
    ⑤按 stem 挂图；同名旧图（任意扩展名）先备份历史再覆盖。
    """
    from . import nodes
    if kind not in _ASSET_KINDS:
        raise ValueError(f"未知设定图类别: {kind}")
    _check_kind_allowed(kind, scope)
    if Path(filename or "").suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
        raise ValueError(f"不支持的图片格式: {filename}")
    if len(data) > 30 * 1024 * 1024:
        raise ValueError("文件过大（单张上限 30MB）")
    name = str(name or "").strip() or Path(filename).stem
    stem = Path(_safe_asset_file(file_id or filename, name)).stem
    fname = stem + Path(filename).suffix.lower()
    home = _scope_home(p, ep, scope)
    home.mkdir(parents=True, exist_ok=True)
    for ext in _IMG_EXTS:
        old = home / (stem + ext)
        if old.is_file():
            _backup_asset_file(home, old.name)
            if old.name != fname:
                old.unlink()
    dst = home / fname
    dst.write_bytes(data)
    category = _KIND_CATEGORY[kind]
    entry = nodes.register_asset(p, category=category, name=name, file_path=dst,
                                 version=_next_asset_version(p, category, name),
                                 source="upload", locked=(kind == "product"))
    # 用户上传图视为按当前造型确认，记录当前提示词指纹消过期标记
    try:
        cur = next((x for x in _status_all_assets(
            assets_status(p, ep, **({"scope": scope} if scope else {}))) if x["file"] == fname), None)
        if cur:
            _record_asset_prompt(p, ep, fname, cur.get("prompt_raw") or "",
                                 image_mtime=dst.stat().st_mtime, scope=scope)
    except Exception:  # noqa: BLE001 指纹失败不阻断上传
        pass
    return {"status": "uploaded", "file": fname,
            "path": dst.relative_to(p.root).as_posix(), "asset": entry}


def pick_asset_from_library(p, ep: str, *, kind: str, name: str,
                            file_id: str = "",
                            source_path: str = "", scope=None) -> dict:
    """④从素材库选择：把本项目素材库图片用作该设定图。

    等同上传替换：复制落盘为资产文件（扩展名按源图）、旧图备份
    历史、登记资产表、刷新提示词指纹消过期；源文件保留不动。
    源路径必须在本项目内且是图片，越界/不存在明确报错不落盘。"""
    src = (p.root / str(source_path or "")).resolve()
    if p.root.resolve() not in src.parents or not src.is_file():
        raise ValueError(f"素材不存在或越界: {source_path}")
    if src.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
        raise ValueError(f"素材不是图片: {source_path}")
    out = upload_custom_asset(p, ep, src.read_bytes(), src.name,
                              kind=kind, name=name, file_id=file_id,
                              scope=scope)
    return {**out, "status": "picked_from_library",
            "source_path": src.relative_to(p.root).as_posix()}


# ------------------------------------------------------------ ③ 资产提取（7b 自 product_drama 搬入）
def extract_assets(parsed: dict) -> list[dict]:
    """从全部段的上传素材提取唯一设定图清单（文件名=素材ID），记录出现段。"""
    by_file: dict[str, dict] = {}
    for s in parsed.get("segments") or []:
        for u in s["uploads"]:
            a = by_file.setdefault(u["file"], {
                "file": u["file"],
                "name": _asset_display_name(u["file"], u["name"]),
                "kind": asset_kind(u.get("source") or u["file"],
                                   u["name"]),
                "source": u.get("source") or "", "segments": [],
                "character": u.get("character") or "",
                "look_tag": u.get("look_tag") or ""})
            # 首现名字是编码/通用名、后段给了真名时以后者为准
            if a["name"] in ("", Path(u["file"]).stem,
                             _stem_descriptive(u["file"])) and u["name"] \
                    and u["name"] not in _GENERIC_ASSET_NAMES:
                a["name"] = u["name"]
            if u.get("character") and not a.get("character"):
                a["character"] = u["character"]
                a["look_tag"] = u.get("look_tag") or ""
            if a["kind"] == "character":
                from . import pd_looks as _looks
                base, tag = _looks.normalize_character_name(
                    a.get("character") or a["name"], a["file"])
                if base:
                    a["character"] = base
                    a["look_tag"] = a.get("look_tag") or tag
                    a["name"] = base + (tag or "")
            if s["index"] not in a["segments"]:
                a["segments"].append(s["index"])
    order = {"character": 0, "scene": 1, "prop": 2, "product": 3, "product_use": 4}
    return sorted(by_file.values(), key=lambda a: (order.get(a["kind"], 9), a["file"]))
