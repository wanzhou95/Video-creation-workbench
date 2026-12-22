"""节点 Muse 队列层（架构拆分第5e步自 nodes.py 逐字搬入）：Muse 任务建单/
场景自动填写/画风识别/资产重生选版/队列状态机与认领动作/阶段任务链与确认。

nodes.py 保留转发层（38名）。本模块对 nodes 残余（core/assets_chars/
generate 入口/video_tree 及 materials 转发名等16名）只用函数内延迟 import
回引，顶层不互引、无循环；effective_suite/register_asset 经延迟 import
取 nodes 当前属性，monkeypatch nodes.* 仍有效。巡检认领/开关/批量上限等
队列语义零改动，generate 入口留 nodes 残余。
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import media
from . import styles
from .config import settings
from .project import Project, parse_scene_registry, scene_registry_brief
from .skills import MANJU_CHECKLIST, MANJU_STAGE_RULES, STAGES


def _create_muse_task(p: Project, *, ep: str, kind: str, mode: str, prompt: str, node_type: str,
                      node_id: str, label: str, params: dict, references: list[dict],
                      category: str, name: str, character: str, look: str, slot: str = "",
                      unit_dir=None) -> dict:
    # 广告单元 unit_dir=广告/<AD>：任务/成片落广告目录，不建剧集/<AD>
    _unit = Path(unit_dir) if unit_dir else p.ep_dir(ep)
    from .nodes import _REF_PREFIX, _apply_first_frame_policy, _video_reference_instruction, asset_dir, list_assets, project_aspect
    references = [dict(r) if isinstance(r, dict) else {"path": str(r)} for r in (references or [])]
    generation_instruction = ""
    first_frame_source = ""
    blocked_by = ""
    if kind == "video":
        references, first_frame_source, blocked_by, mode = _apply_first_frame_policy(
            p, ep, references, params, mode)
        params["first_frame_source"] = first_frame_source
        params["continuous_with_prev"] = bool(params.get("chain_prev"))
        generation_instruction = _video_reference_instruction(
            references, str(params.get("chain_prev") or ""), first_frame_source)
        # 画幅硬约束：Muse 生成画幅跟随首帧照片方向，登记照片有竖有横时各镜宽高不一致、
        # 拼接要靠转码归一化兜底；生成侧先把首帧处理到项目画幅，从源头减少不一致。
        ratio = str(params.get("ratio") or project_aspect(p))
        params["ratio"] = ratio
        params["aspect_ratio"] = ratio
        # Muse 套默认扩图补边（outpaint）：模糊填充会让成片两边带模糊边，用户已选
        # 扩图。pad_blur/crop 保留为可选字段值，显式传入时仍走本地预处理。
        fit_mode = str(params.get("first_frame_aspect_fit") or "outpaint")
        if fit_mode not in ("outpaint", "pad_blur", "crop"):
            fit_mode = "outpaint"
        params["first_frame_aspect_fit"] = fit_mode
        outpaint_steps: list[str] = []
        for ref in references:
            if ref.get("role") != "first_frame" or not ref.get("path"):
                continue
            label = node_id or "first"
            if fit_mode == "outpaint":
                if not media.image_aspect_mismatch(p.root / ref["path"], ratio):
                    continue
                cached = media.cached_outpaint_first_frame(
                    p, ep, ref["path"], ratio, label)
                if cached:
                    # 扩图首帧已存在：直接以它为首帧，不再要求巡检扩图
                    ref["source_path"] = ref["path"]
                    ref["path"] = cached
                    ref["aspect_fit"] = "outpaint_cached"
                    continue
                target = media.outpaint_first_frame_relpath(p, ep, ratio, label)
                ref["aspect_fit"] = "outpaint"
                ref["outpaint_target"] = target
                params.setdefault("first_frame_outpaint_target", target)
                outpaint_steps.append(
                    f"参考图 {ref['path']} 与项目画幅 {ratio} 不一致，扩图目标 {target}")
            else:
                fitted = media.fitted_first_frame(p, ep, ref["path"], ratio,
                                                  label, fit_mode)
                if fitted:
                    ref["source_path"] = ref["path"]
                    ref["path"] = fitted
                    ref["aspect_fit"] = fit_mode
        aspect_instruction = (
            f"【画幅硬约束】成片必须为项目画幅 {ratio}，禁止输出与项目画幅不一致的"
            "方向或比例（不要让生成画幅跟随首帧照片的竖横方向），"
            "禁止用模糊填充/黑边凑画幅。")
        if outpaint_steps:
            aspect_instruction += (
                "\n【首帧扩图补边·两步流程】" + "；".join(outpaint_steps) + "。"
                f"①先用图片编辑把参考图扩图补边到项目画幅 {ratio}：原图内容/构图/文字"
                "保持不变居中，只向两侧（或上下）自然延伸原场景（墙面/海景/天空延续），"
                "不加人物、不加新文字/招牌、不改原图主体；扩图结果保存到上述扩图目标路径，"
                "随视频一起回写保留。②再以扩图结果为首帧图生视频，输出项目画幅 "
                f"{ratio}。不得跳过扩图直接用原图或模糊填充图生成。")
        generation_instruction = (generation_instruction + "\n" + aspect_instruction
                                  if generation_instruction else aspect_instruction)
        if generation_instruction and generation_instruction not in prompt:
            if prompt.startswith("# 【最高优先级】用户修改意见") and "\n\n" in prompt:
                # 修改意见必须在 prompt 最顶部：首帧指令插到意见块之后
                head, rest = prompt.split("\n\n", 1)
                prompt = head + "\n\n" + generation_instruction + "\n\n" + rest
            else:
                prompt = generation_instruction + "\n\n" + prompt
    task_id = f"MT-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:6]}"
    ext = {"video": ".mp4", "image": ".png", "voice": ".mp3", "text": ".md"}.get(kind, ".bin")
    if kind == "image" and name:
        d = asset_dir(p, category, name, character, look)
        assets = list_assets(p)
        existing = next((a for a in assets if a["category"] == category and a["name"] == name
                         and a.get("character", "") == character and a.get("look", "") == look
                         and a.get("slot", "") == slot), None)
        nid = existing["ref"] if existing else f"{_REF_PREFIX[category]}-{sum(1 for a in assets if a['category'] == category) + 1:02d}"
        # 锚点任务以 IMG 标签命名，避免同人物多槽位（三视图/表情/特写）目标文件互相覆盖
        base = node_id if node_id.startswith("IMG-") else nid
        target, version = media.versioned_output_path(d, base, ext)
        used = {(t.get("target") or {}).get("path")
                for t in list_muse_tasks(p, ep, unit_dir=unit_dir)
                if t.get("status") not in ("cancelled", "failed")}
        while target.relative_to(p.root).as_posix() in used:
            version += 1
            target = d / f"{base}_v{version}{ext}"
        target_rel, node_id = target.relative_to(p.root).as_posix(), node_id or nid
    else:
        sub = {"video": "制作成果/视频", "image": "制作成果/图片", "voice": "制作成果/语音"}.get(kind, "制作成果")
        d = _unit / sub
        base = node_id or task_id
        target, version = media.versioned_output_path(d, base, ext)
        # 进行中任务的目标文件尚未落盘，版本递增避开已占用目标，防重生覆盖/串版
        used = {(t.get("target") or {}).get("path")
                for t in list_muse_tasks(p, ep, unit_dir=unit_dir)
                if t.get("status") not in ("cancelled", "failed")}
        while target.relative_to(p.root).as_posix() in used:
            version += 1
            target = d / f"{base}_v{version}{ext}"
        target_rel = target.relative_to(p.root).as_posix()
    task_dir = _unit / ".muse-tasks"
    task_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "task_id": task_id, "suite": "muse", "kind": kind, "mode": mode,
        "project": p.root.name, "episode": ep,
        "node": {"type": node_type, "id": node_id, "label": label or name},
        "asset": {"category": category, "name": name, "character": character, "look": look,
                  "slot": slot} if name else None,
        "prompt": prompt, "generation_instruction": generation_instruction,
        "aspect_ratio": params.get("aspect_ratio") or params.get("ratio") or "",
        "negative_prompt": params.pop("negative_prompt", ""),
        "style": params.pop("style", None) or styles.project_style(p, ep),
        "params": params, "references": references,
        "dialogue_voice": params.get("dialogue_voice", True),
        "chain_prev": params.get("chain_prev", ""),
        "continuous_with_prev": bool(params.get("chain_prev")),
        "first_frame_source": first_frame_source,
        "blocked_by": blocked_by,
        "stale": False, "history": [],
        "target": {"path": target_rel, "version": version},
        # 建任务时目标文件基线：重生设定图目标正图已存在，同步靠基线
        # 变化判回写，不能一建任务就误报待确认（巡检还没生成）
        "baseline": _target_baseline(p, target_rel),
        "status": "pending",
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "result": None,
    }
    task_file = task_dir / f"{task_id}.json"
    task_file.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    media._record_job(id=task_id, pid=p.root.name, ep=ep, shot=node_id or task_id,
                      provider="muse", model=f"muse-{kind}", seconds=0, price=0, cost=0,
                      status="pending", suite="muse", version=version, node_type=node_type,
                      node_id=node_id, task_file=task_file.relative_to(p.root).as_posix(),
                      params_json=json.dumps(params, ensure_ascii=False),
                      output_path=str(p.root / target_rel), created_at=time.time())
    return {"suite": "muse", "task": manifest}


def _is_scene_autofill(t: dict) -> bool:
    return t.get("mode") == "scene_autofill" or bool((t.get("params") or {}).get("scene_autofill"))


def _is_style_detect(t: dict) -> bool:
    return t.get("mode") == "style_detect" or bool((t.get("params") or {}).get("style_detect"))


def _is_autofill_like(t: dict) -> bool:
    """回写即完成、无需队列确认的看图任务（场景自动填写/画风识别）。"""
    return _is_scene_autofill(t) or _is_style_detect(t)


def list_muse_tasks(p: Project, ep: str = "EP001", unit_dir=None) -> list[dict]:
    d = (Path(unit_dir) if unit_dir else p.ep_dir(ep)) / ".muse-tasks"
    if not d.exists():
        return []
    out = []
    for f in sorted(d.glob("*.json")):
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except (ValueError, OSError):
            continue
    # 按创建时间稳定排序（新→旧，task_id 兜底）：确认只改状态，列表不重排跳动
    out.sort(key=lambda t: (str(t.get("created_at") or ""), str(t.get("task_id") or "")),
             reverse=True)
    return out


# ---- 场景登记自动填写：看实景照片 → 地点/描述/锚点建议（不自动登记） ----

def _scene_autofill_result_path(p: Project, file: str) -> Path:
    return p.root / "输入" / "场景自动填写" / (Path(file).stem + ".json")


def _parse_scene_autofill(raw: str) -> dict | None:
    """解析巡检回写的 JSON（容忍代码围栏/前后杂文）；三字段齐全才算就绪。"""
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return None
    out = {k: str(data.get(k) or "").strip() for k in ("place", "desc", "anchor")}
    return out if all(out.values()) else None


def scene_autofill_status(p: Project, file: str) -> dict:
    """查某张实景照片的自动填写状态：ready 带三字段，pending 带任务，none 未建。"""
    from .nodes import NodeError
    file = Path(file or "").name
    if not file:
        raise NodeError("请选择一张实景照片")
    result = _scene_autofill_result_path(p, file)
    if result.is_file():
        parsed = _parse_scene_autofill(result.read_text(encoding="utf-8", errors="ignore"))
        if parsed:
            return {"status": "ready", "file": file, **parsed}
    for t in list_muse_tasks(p, "EP001"):  # 已按创建时间新→旧
        if (t.get("params") or {}).get("scene_autofill") and \
                (t.get("params") or {}).get("file") == file and \
                t.get("status") in ("pending", "claimed", "generating", "written_back",
                                    "awaiting_confirm", "failed"):
            return {"status": "failed" if t["status"] == "failed" else "pending",
                    "file": file, "task_id": t["task_id"], "task_status": t["status"],
                    "error": (t.get("result") or {}).get("error", "") if t["status"] == "failed" else ""}
    return {"status": "none", "file": file}


def create_scene_autofill(p: Project, file: str) -> dict:
    """建看图填写任务。Muse 套巡检看图回写 JSON；原配置无视觉模型，明确提示切 Muse。"""
    from .nodes import NodeError, _IMG_EXT, project_suite
    file = Path(file or "").name
    photo = p.root / "输入" / "实景" / file
    if not file or photo.suffix.lower() not in _IMG_EXT or not photo.is_file():
        raise NodeError(f"实景照片不存在: 输入/实景/{file}")
    if project_suite(p) != "muse":
        raise NodeError("原配置套暂无可用的视觉（看图）模型：请把顶部生成套切到 Muse，"
                        "再点自动填写（¥0，巡检看图回写）；或照示例手动填写")
    cur = scene_autofill_status(p, file)
    if cur["status"] in ("ready", "pending"):
        return cur
    task_id = f"MT-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:6]}"
    target = _scene_autofill_result_path(p, file)
    target.parent.mkdir(parents=True, exist_ok=True)
    prompt = (
        "看这张实景照片，为场景登记填写三项，只输出 JSON，不要解释、不要代码围栏：\n"
        '{"place":"地点建议","desc":"描述","anchor":"锚点"}\n'
        "- place：具体位置（朝向/机位）式说法，如「二层 201 大床房（落地窗）」"
        "「海边沙滩（面朝日落）」；看不出房号/地名不要编，用空间类型+朝向。\n"
        "- desc：照照片真实样子写空间：大小/布局、主要家具或景物位置、窗/光线方向与时段，"
        "2-3 句；照片里没有的不要写。\n"
        "- anchor：3-5 个跨镜不能变的特征，顿号分隔，如「白色矮墙、深灰防腐木地板、右侧藤编双人椅」。\n"
        f"照片路径：输入/实景/{file}（见 references，先看图再写）。")
    manifest = {
        "task_id": task_id, "suite": "muse", "kind": "text", "mode": "scene_autofill",
        "project": p.root.name, "episode": "EP001",
        "node": {"type": "scene", "id": file, "label": f"场景自动填写 · {file}"},
        "asset": None, "prompt": prompt, "negative_prompt": "",
        "params": {"scene_autofill": True, "file": file},
        "references": [{"path": f"输入/实景/{file}", "role": "scene_photo",
                        "label": "待登记实景照片（看图填写地点/描述/锚点）"}],
        "dialogue_voice": True, "chain_prev": "", "blocked_by": "", "stale": False,
        "history": [], "target": {"path": target.relative_to(p.root).as_posix(), "version": 1},
        "status": "pending",
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "result": None,
    }
    task_dir = p.ep_dir("EP001") / ".muse-tasks"
    task_dir.mkdir(parents=True, exist_ok=True)
    (task_dir / f"{task_id}.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"status": "pending", "file": file, "task_id": task_id, "task_status": "pending"}


# ---- 画风参考图识别：看参考图 → 风格名/提示词块/负面/色彩光影/线条质感 ----
# 与场景自动填写同模式：Muse 巡检看图回写 JSON，回写即完成；页面预览确认后
# 才调 set_project_style 定版为自定义画风（不自动定版）。关弹窗不取消。

def _style_detect_result_path(p: Project, file: str) -> Path:
    return p.root / "输入" / "画风识别" / (Path(file).stem + ".json")


def _parse_style_detect(raw: str) -> dict | None:
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return None
    out = {k: str(data.get(k) or "").strip() for k in
           ("name", "prompt", "negative", "color_light", "line_texture", "desc")}
    return out if out["name"] and out["prompt"] else None


def style_detect_status(p: Project, file: str) -> dict:
    """查画风识别状态：ready 带识别结果，pending 生成中，failed 带原因。"""
    from .nodes import NodeError
    rel = (file or "").replace("\\", "/").lstrip("/")
    if not rel:
        raise NodeError("请先上传一张画风参考图")
    result = _style_detect_result_path(p, rel)
    if result.is_file():
        parsed = _parse_style_detect(result.read_text(encoding="utf-8", errors="ignore"))
        if parsed:
            return {"status": "ready", "file": rel, "ref": rel, **parsed}
    for t in list_muse_tasks(p, "EP001"):
        if (t.get("params") or {}).get("style_detect") and \
                (t.get("params") or {}).get("file") == rel and \
                t.get("status") in ("pending", "claimed", "generating", "written_back",
                                    "awaiting_confirm", "failed"):
            return {"status": "failed" if t["status"] == "failed" else "pending",
                    "file": rel, "task_id": t["task_id"], "task_status": t["status"],
                    "error": (t.get("result") or {}).get("error", "") if t["status"] == "failed" else ""}
    return {"status": "none", "file": rel}


def create_style_detect(p: Project, file: str) -> dict:
    """建画风识别看图任务。原配置无视觉模型，明确提示切 Muse。"""
    from .nodes import NodeError, _IMG_EXT, project_suite
    rel = (file or "").replace("\\", "/").lstrip("/")
    try:
        photo = p.resolve(rel)
    except PermissionError:
        raise NodeError(f"画风参考图路径越界: {rel}")
    if not rel or photo.suffix.lower() not in _IMG_EXT or not photo.is_file():
        raise NodeError(f"画风参考图不存在: {rel}")
    if project_suite(p) != "muse":
        raise NodeError("原配置套暂无可用的视觉（看图）模型：请把顶部生成套切到 Muse，"
                        "再上传参考图识别画风（¥0，巡检看图回写）；或直接选预设画风定版")
    cur = style_detect_status(p, rel)
    if cur["status"] in ("ready", "pending"):
        return cur
    task_id = f"MT-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:6]}"
    target = _style_detect_result_path(p, rel)
    target.parent.mkdir(parents=True, exist_ok=True)
    prompt = (
        "看这张画风参考图，识别它的视觉风格，只输出 JSON，不要解释、不要代码围栏：\n"
        '{"name":"风格名","prompt":"英文风格提示词块","negative":"英文负面词",'
        '"color_light":"色彩光影","line_texture":"线条质感","desc":"适用说明"}\n'
        "- name：中文风格名，如「国漫3D半写实仿真人」「超写实真人」「水墨国风」。\n"
        "- prompt：可直接拼进文生图/文生视频的英文风格块（媒介/渲染方式/人物比例/"
        "材质/光影/色彩），不要写图中具体人物、服装、场景内容。\n"
        "- negative：与该画风冲突、生成时要避免的英文词，逗号分隔。\n"
        "- color_light / line_texture：中文简述色彩光影与线条/质感特征。\n"
        f"参考图路径：{rel}（见 references，先看图再写）。")
    manifest = {
        "task_id": task_id, "suite": "muse", "kind": "text", "mode": "style_detect",
        "project": p.root.name, "episode": "EP001",
        "node": {"type": "style", "id": rel, "label": f"画风识别 · {Path(rel).name}"},
        "asset": None, "prompt": prompt, "negative_prompt": "",
        "params": {"style_detect": True, "file": rel},
        "references": [{"path": rel, "role": "style_reference",
                        "label": "画风参考图（看图识别风格，勿照搬人物/构图）"}],
        "dialogue_voice": True, "chain_prev": "", "blocked_by": "", "stale": False,
        "history": [], "target": {"path": target.relative_to(p.root).as_posix(), "version": 1},
        "status": "pending",
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "result": None,
    }
    task_dir = p.ep_dir("EP001") / ".muse-tasks"
    task_dir.mkdir(parents=True, exist_ok=True)
    (task_dir / f"{task_id}.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"status": "pending", "file": rel, "task_id": task_id, "task_status": "pending"}



def regenerate_asset(p: Project, ep: str, ref: str, *, prompt: str = "", note: str = "",
                     confirm: bool = False, provider: str | None = None,
                     model: str | None = None) -> dict:
    """参考图资产单张重新生成（人物保存区/图片创作卡）：新版本不覆盖旧版。

    Muse 套建队列任务（巡检回写、队列预览确认后登记新版，旧版保留可回退）；
    原配置套 confirm=true 才计费出图登记。prompt 留空用资产名/槽位默认提示词。
    """
    from .nodes import NodeError, anchor_aspect, effective_suite, generate, list_assets, project_aspect
    entry = next((a for a in list_assets(p) if a["ref"] == ref), None)
    if not entry:
        raise NodeError(f"资产不存在: {ref}")
    suite = effective_suite(p, ep)
    if suite != "muse" and not confirm:
        raise NodeError("原配置套重新生成需 confirm=true（计费闸门）")
    for t in sync_muse_tasks(p, ep):
        ta = t.get("asset") or {}
        if (t.get("kind") == "image" and ta.get("category") == entry["category"]
                and ta.get("name") == entry["name"] and ta.get("look", "") == entry.get("look", "")
                and ta.get("slot", "") == entry.get("slot", "")
                and t.get("status") in ("pending", "claimed", "generating",
                                        "written_back", "awaiting_confirm")):
            raise NodeError(f"该图已有进行中的生成任务 {t['task_id']}，等它回写确认后再重生")
    slot_label = {"turnaround": "三视图+4表情设定图", "expression": "表情组",
                  "closeup": "面部特写", "identity": "身份图", "look": "造型图"}.get(
                      entry.get("slot", ""), "参考图")
    text = (prompt or "").strip() or (
        f"{entry['name']}" + (f" {entry['look']}" if entry.get("look") else "")
        + f" {slot_label}，画风跟随视觉设定，识别标记与既有设定一致，干净背景，"
          "画面文字后期叠加，图内不生成可读文字/水印。")
    if note.strip():
        text += "\n修改意见：" + note.strip()
    stem = re.sub(r"_v\d+$", "", Path(entry.get("path", "")).stem)
    node_id = stem if stem.startswith("IMG-") else ref
    aspect = anchor_aspect({"category": entry["category"], "slot": entry.get("slot", "")},
                           project_aspect(p), styles.project_style(p))
    r = generate(p, ep=ep, suite=suite, kind="image", mode="text_to_image", prompt=text,
                 node_type="anchor" if node_id.startswith("IMG-") else entry["category"],
                 node_id=node_id, label=f"{entry['name']} {slot_label}（重新生成）",
                 params={"aspect_ratio": aspect, "provider": provider, "model": model,
                         "regenerate": True, "note": note.strip(), "asset_ref": ref,
                         "previous_version": entry.get("version", 0),
                         "previous_path": entry.get("path", "")},
                 confirm=confirm, category=entry["category"], name=entry["name"],
                 character=entry.get("character", ""), look=entry.get("look", ""),
                 slot=entry.get("slot", ""))
    return {**r, "ref": ref, "previous_version": entry.get("version", 0)}


def select_version(p: Project, ref: str, version: int) -> dict:
    """选定/回退资产版本：登记路径切到该版本文件并锁定，旧版文件不删。"""
    from .nodes import NodeError, _save_registry, list_assets
    assets = list_assets(p)
    entry = next((a for a in assets if a["ref"] == ref), None)
    if not entry:
        raise NodeError(f"资产不存在: {ref}")
    hist = entry.get("versions") or []
    ver = next((v for v in hist if v.get("version") == version), None)
    if ver is None and entry.get("version") == version:
        ver = {"version": version, "path": entry.get("path", ""), "source": entry.get("source", "")}
    if ver is None or not (p.root / ver.get("path", "")).is_file():
        raise NodeError(f"版本不存在或文件已缺失: {ref} v{version}")
    entry["path"] = ver["path"]
    entry["version"] = version
    entry["selected_version"] = version
    entry["locked"] = True
    _save_registry(p, assets)
    return entry


# ---- Muse 队列闭环（第二期）：状态机 + 链依赖 + 回写同步 + 选定 ----

TASK_STATES = ("pending", "claimed", "generating", "written_back",
               "awaiting_confirm", "done", "failed", "cancelled")


def _task_file(p: Project, ep: str, task_id: str, unit_dir=None) -> Path:
    base = Path(unit_dir) if unit_dir else p.ep_dir(ep)
    return base / ".muse-tasks" / f"{task_id}.json"


def _save_task(p: Project, ep: str, task: dict, unit_dir=None) -> dict:
    f = _task_file(p, ep, task["task_id"], unit_dir)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(task, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return task


def _blocked_by(p: Project, ep: str, chain_prev: str, unit_dir=None) -> str:
    """链依赖：上一镜有未 done 的 Muse 任务时，本任务 blocked_by 它（串行）。"""
    if not chain_prev:
        return ""
    for t in list_muse_tasks(p, ep, unit_dir=unit_dir):
        if (t.get("node") or {}).get("id") == chain_prev and t.get("status") not in ("done", "cancelled"):
            return t["task_id"]
    return ""


def sync_muse_tasks(p: Project, ep: str = "EP001", unit_dir=None) -> list[dict]:
    """扫描任务清单同步状态：目标文件已回写 → awaiting_confirm（视频抽尾帧）。

    claimable 计算：pending 且 blocked_by 任务已 done（或无依赖）。
    """
    from .nodes import _selected_tail_frame, _video_reference_instruction
    tasks = list_muse_tasks(p, ep, unit_dir=unit_dir)
    by_id = {t["task_id"]: t for t in tasks}
    for t in tasks:
        target = (t.get("target") or {}).get("path", "")
        # 文本阶段任务：目标文档建任务前可能已存在（重跑），只有内容相对基线变了才算回写，
        # 否则一建任务就误报 awaiting_confirm。媒体任务目标是版本化新文件，存在即回写。
        written = bool(target and (p.root / target).is_file()
                       and (p.root / target).stat().st_size > 0)
        # 重生类任务目标建任务前已存在（设定图正图/文本阶段文档）：
        # 只有内容相对基线变了才算回写。根因（2026-12-16 实测）：
        # ④重生人物图目标正图是旧图，同步一建任务就误报
        # awaiting_confirm，巡检不认领、用户确认的是旧图，Muse
        # 根本没生成。旧任务无 baseline 时，带 target_file 的
        # 设定图任务同样只认显式 written_back 标记。
        if written and ((t.get("kind") == "text"
                         and (t.get("params") or {}).get("stage"))
                        or "baseline" in t
                        or (t.get("params") or {}).get("target_file")):
            # pending/claimed 靠基线变化自动识别回写（防目标预存时一建任务误报待确认）；
            # 已显式标记 written_back/awaiting_confirm 的，状态即回写证据——重生结果与
            # 基线完全相同说明已对齐，不因哈希没变误判未回写。
            written = (_stage_target_changed(p, t)
                       or t.get("status") in ("written_back", "awaiting_confirm"))
        # 场景自动填写回写即完成，无需页面确认（存量 awaiting 一并自动收尾）
        if _is_autofill_like(t) and written and t.get("status") in (
                "pending", "claimed", "generating", "written_back", "awaiting_confirm"):
            t.setdefault("history", []).append(
                {"from": t["status"], "to": "done",
                 "at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
                 "note": "看图任务回写即完成，无需确认"})
            t["status"] = "done"
            t["result"] = {"path": target, "version": (t.get("target") or {}).get("version")}
            _save_task(p, ep, t, unit_dir)
        elif t.get("status") in ("pending", "claimed", "generating", "written_back") and written:
            t["status"] = "awaiting_confirm"
            t["result"] = {"path": target, "version": (t.get("target") or {}).get("version")}
            if t.get("kind") == "video":
                tail = media.extract_tail_frame(p.root / target)
                if tail:
                    t["result"]["tail_frame"] = tail.relative_to(p.root).as_posix()
            _save_task(p, ep, t, unit_dir)
            try:
                media._update_job(t["task_id"], status="awaiting_confirm",
                                  output_path=str(p.root / target))
            except Exception:  # noqa: BLE001 任务行缺失不阻断同步
                pass
        # 连贯任务等待尾帧：上一段选定后自动注入尾帧首帧并解阻塞（场景图不冒充）
        if t.get("kind") == "video" and t.get("status") == "pending" and t.get("chain_prev"):
            tail = _selected_tail_frame(p, ep, t["chain_prev"])
            has_tail = any(r.get("role") == "first_frame" and r.get("source") == "tail_frame"
                           for r in (t.get("references") or []))
            if tail and not has_tail:
                refs = [dict(r) for r in (t.get("references") or []) if r.get("path") != tail]
                for r in refs:
                    if r.get("role") == "first_frame":
                        r["role"] = "scene_reference"
                refs.insert(0, {"path": tail, "role": "first_frame", "ref": "",
                                "name": f"{t['chain_prev']} 选定版尾帧", "source": "tail_frame"})
                t["references"] = refs
                t["first_frame_source"] = "tail_frame"
                t["blocked_by"] = ""
                instr = _video_reference_instruction(refs, t["chain_prev"], "tail_frame")
                t["generation_instruction"] = instr
                if instr not in (t.get("prompt") or ""):
                    t["prompt"] = instr + "\n\n" + (t.get("prompt") or "")
                _save_task(p, ep, t, unit_dir)
        dep = by_id.get(t.get("blocked_by") or "")
        t["claimable"] = (t.get("status") == "pending"
                          and not str(t.get("blocked_by") or "").startswith("chain:")
                          and (dep is None or dep.get("status") == "done"))
        # 队列预览：目标文件是否已回写（前端据此显示图/视频/文档预览或占位，不落盘）
        t["preview"] = {"exists": bool(target and (p.root / target).is_file()), "path": target}
    return tasks


def _restore_missing_media_target(p: Project, t: dict) -> bool:
    """确认前目标正图缺失时，从同目录最高版 _vN 版本文件恢复。

    生成产物先落版本文件再复制正图，复制/回写中断会只剩版本
    文件；确认不能把无图任务标 done 让④继续缺图。"""
    import shutil as _sh
    target = (t.get("target") or {}).get("path", "")
    if not target:
        return False
    dst = p.root / target
    if dst.is_file() and dst.stat().st_size > 0:
        return True
    cands = []
    if dst.parent.is_dir():
        for f in dst.parent.glob(dst.stem + "_v*.*"):
            m = re.fullmatch(re.escape(dst.stem) + r"_v(\d+)", f.stem)
            if m and f.is_file() and f.stat().st_size > 0:
                cands.append((int(m.group(1)), f))
    if not cands:
        return False
    _sh.copyfile(max(cands)[1], dst)
    return dst.is_file()


def muse_task_action(p: Project, ep: str, task_id: str, action: str,
                     regen_downstream: bool | None = None,
                     unit_dir=None) -> dict:
    """队列动作：claim/release/retry/cancel/fail/confirm（选定版本+下游 stale）。"""
    from .nodes import NodeError, _register_muse_video, effective_suite, register_asset
    tasks = {t["task_id"]: t for t in sync_muse_tasks(p, ep, unit_dir=unit_dir)}
    t = tasks.get(task_id)
    if not t:
        raise NodeError(f"Muse 任务不存在: {task_id}")
    st = t.get("status")
    def move(new):
        t.setdefault("history", []).append(
            {"from": st, "to": new, "at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")})
        t["status"] = new
        return _save_task(p, ep, t, unit_dir)
    if action == "claim":
        if st != "pending":
            raise NodeError(f"任务状态 {st} 不可认领")
        if not t.get("claimable"):
            raise NodeError(f"任务被 {t.get('blocked_by')} 阻塞（尾帧接力链串行），等上一镜完成")
        return move("claimed")
    if action == "generating":
        if st != "claimed":
            raise NodeError(f"任务状态 {st} 不可转 generating")
        return move("generating")
    if action == "release":
        if st not in ("claimed", "generating"):
            raise NodeError(f"任务状态 {st} 不可释放")
        return move("pending")
    if action == "written_back":
        # 旁聊 agent 写完产物后可显式标记；同步可能已先转 awaiting_confirm，此时直接返回
        if st == "awaiting_confirm" or (st == "done" and _is_autofill_like(t)):
            return t
        if st not in ("claimed", "generating", "pending"):
            raise NodeError(f"任务状态 {st} 不可标记回写")
        target = (t.get("target") or {}).get("path", "")
        if not target or not (p.root / target).is_file() \
                or (p.root / target).stat().st_size == 0:
            raise NodeError(f"目标产物尚不存在或为空: {target}，先写回再标记")
        # 显式标记即回写证据：重生内容与建任务基线完全相同（已对齐）也允许标记，
        # 不再以哈希必须变化判未回写。
        t["result"] = {"path": target, "version": (t.get("target") or {}).get("version")}
        # 场景自动填写回写即完成，不进待确认
        return move("done" if _is_autofill_like(t) else "written_back")
    if action == "retry":
        if st not in ("failed", "cancelled"):
            raise NodeError(f"任务状态 {st} 不可重试")
        if t.get("kind") == "text" and (t.get("params") or {}).get("stage"):
            t["baseline"] = _target_baseline(p, (t.get("target") or {}).get("path", ""))
        return move("pending")
    if action == "cancel":
        if st in ("written_back", "awaiting_confirm"):
            raise NodeError("任务已回写，不可取消（内容已落盘，取消撤不回）；"
                            "请在页面确认回写，或重新生成覆盖")
        if st not in ("pending", "claimed", "generating"):
            raise NodeError(f"任务状态 {st} 不可取消")
        return move("cancelled")
    if action == "fail":
        return move("failed")
    if action == "confirm":
        if st not in ("awaiting_confirm", "written_back"):
            raise NodeError(f"任务尚未回写（状态 {st}），不能确认；等生成回写后再确认")
        if t.get("kind") in ("image", "video") \
                and not _restore_missing_media_target(p, t):
            raise NodeError(
                f"目标产物不存在：{(t.get('target') or {}).get('path', '')}，"
                "不能确认完成；请重新生成")
        stage_id = (t.get("params") or {}).get("stage", "")
        if t.get("kind") == "text" and stage_id:
            _confirm_stage_task(p, ep, t)   # 文档存在/非空 + checker 软门禁，不过抛错不标 done
            # 上游变更联动：已有下游产物全部标记过期（按文档时间判定，见 stage_stale_map），
            # 供前端横幅/步骤条提示；是否重生由用户在确认弹窗选择（regen_downstream）。
            t["downstream_stale"] = downstream_stages(p, ep, stage_id)
            t["regen_downstream"] = regen_downstream
        move("done")
        if (t.get("kind") == "text" and (t.get("params") or {}).get("auto_next")
                and regen_downstream is not False):
            nxt = _next_stage_id(p, (t.get("params") or {}).get("stage", ""))
            if nxt and effective_suite(p, ep) == "muse":
                created = create_stage_task(p, ep=ep, stage=nxt, auto_next=True,
                                            user_instruction=((t.get("params") or {}).get("user_instruction") or ""))
                t["next_task"] = {"stage": nxt, "stage_label": STAGE_LABELS.get(nxt, nxt),
                                  "task_id": created["task"]["task_id"],
                                  "created": created["created"]}
                _save_task(p, ep, t, unit_dir)
        try:
            media._update_job(task_id, status="succeeded", selected=1)
        except Exception:  # noqa: BLE001
            pass
        if t.get("kind") == "video":
            if not (t.get("params") or {}).get("manju_ad"):
                _register_muse_video(p, ep, t)
            # 五步（商品/漫剧）段视频确认后登记进段版本表，段卡/
            # 选版/拼接/批量下载才认 Muse 版（节点视频树登记不够）；
            # register 按路径去重，重复确认幂等。
            _nid = str((t.get("node") or {}).get("id") or "")
            _m = re.match(r"SEG-(\d+)$", _nid)
            _five = ((p.manju_drama() or {}).get("flow") == "manju10"
                     or (p.product_drama() or {}).get("flow") == "drama10")
            _sv_path = (t.get("segment_version") or {}).get("path") or \
                (t.get("target") or {}).get("path") or ""
            if _m and _five and _sv_path and (p.root / _sv_path).is_file():
                from . import pd_video as _pdv
                _path = p.root / _sv_path
                _tail = _path.with_name(_path.stem + "_尾帧.png")
                _pdv.register_segment_version(
                    p, ep, int(_m.group(1)), _path, model="muse",
                    cost=0, source="muse",
                    tail_frame=(_tail.relative_to(p.root).as_posix()
                                if _tail.is_file() else ""),
                    scope=({"unit_dir": str(unit_dir)}
                           if unit_dir else None))
        asset = t.get("asset")
        if asset and t.get("kind") == "image":
            register_asset(p, category=asset["category"], name=asset["name"],
                           file_path=p.root / t["target"]["path"],
                           version=t["target"].get("version", 1),
                           character=asset.get("character", ""), look=asset.get("look", ""),
                           source="muse", slot=asset.get("slot", ""))
        # 版本联动：下游链任务首帧过期标记（不自动连锁重生）
        node_id = (t.get("node") or {}).get("id")
        for other in tasks.values():
            if other.get("chain_prev") == node_id and other.get("status") not in ("done", "cancelled"):
                other["stale"] = True
                _save_task(p, ep, other, unit_dir)
        return t
    raise NodeError(f"未知队列动作: {action}")


def next_muse_batch(p: Project, ep: str = "EP001", limit: int = 6) -> list[dict]:
    """下一批可认领任务（链内串行由 blocked_by 保证，链间并行凑满一批）。"""
    return [t for t in sync_muse_tasks(p, ep) if t.get("claimable")][:limit]


# ---- 全流程 Muse 半自动：文本阶段任务（不调 LLM，旁聊生成回写） ----

STAGE_LABELS = {"product-analyze": "商品剧情分析", "novel-analyze": "原著分析",
                "develop": "分集大纲", "write": "剧本", "assets": "视觉设定",
                "storyboard": "分镜", "image-prompts": "图片提示词",
                "video-prompts": "视频提示词",
                "script-source": "剧本来源", "product-implant": "商品植入",
                "segment-prompts": "段视频提示词",
                "manju-adapt": "改编剧本", "manju-segments": "段提示词"}
# 各工作室阶段链：确认后 auto_next 按此建下一阶段任务
_STAGE_CHAINS = {
    "product": ("product-analyze", "develop", "write", "assets", "storyboard",
                "image-prompts", "video-prompts"),
    # 商品短剧重构新流程（product_drama.flow="drama10" 的项目）
    "product_drama": ("script-source", "product-implant", "segment-prompts"),
    "manju": ("novel-analyze", "develop", "write", "assets", "storyboard",
              "image-prompts", "video-prompts"),
    # 漫剧新流程（manju10）：②③已开放，④⑤后续步接入再延长链
    "manju10": ("manju-adapt", "manju-segments"),
    "minsu": ("write", "assets", "storyboard", "image-prompts", "video-prompts"),
}


def _stage_chain(p: Project) -> tuple[str, ...]:
    try:
        if (p.manju_drama() or {}).get("flow") == "manju10":
            return _STAGE_CHAINS["manju10"]
    except Exception:  # noqa: BLE001 配置异常走 form 判定
        pass
    form = ""
    try:
        form = p.form()
    except Exception:  # noqa: BLE001 配置异常按漫剧链兜底
        pass
    if any(k in form for k in ("商品", "电商", "product", "ad_short")):
        try:
            if (p.product_drama() or {}).get("flow") == "drama10":
                return _STAGE_CHAINS["product_drama"]
        except Exception:  # noqa: BLE001 配置异常按旧商品链兜底
            pass
        return _STAGE_CHAINS["product"]
    if any(k in form for k in ("漫", "comic", "guoman", "anime", "chibi", "ink")):
        return _STAGE_CHAINS["manju"]
    return _STAGE_CHAINS["minsu"]


def _next_stage_id(p: Project, stage: str) -> str:
    chain = _stage_chain(p)
    if stage in chain:
        i = chain.index(stage)
        return chain[i + 1] if i + 1 < len(chain) else ""
    order = tuple(STAGES.keys())
    return order[order.index(stage) + 1] if stage in order and order.index(stage) + 1 < len(order) else ""


def downstream_stages(p: Project, ep: str, stage: str) -> list[dict]:
    """stage 之后链上已有产物的下游阶段（改上游后这些都需要重生）。"""
    chain = _stage_chain(p)
    if stage not in chain:
        return []
    out = []
    for nxt in chain[chain.index(stage) + 1:]:
        f = p.root / stage_target_rel(ep, nxt)
        if f.is_file() and f.stat().st_size > 0:
            out.append({"stage": nxt, "stage_label": STAGE_LABELS.get(nxt, nxt)})
    return out


def stage_stale_map(p: Project, ep: str = "EP001") -> dict:
    """下游过期判定：下游产物存在且任一上游文档比它新（>1s）→ 已过期需重生。

    覆盖确认上游、一句话改稿、节点工作台手改、重新打开项目等所有变更路径，
    不依赖任务状态。返回 {stage: {stale, stage_label, upstream_label}}。
    """
    chain = _stage_chain(p)
    mtimes = {}
    for st in chain:
        f = p.root / stage_target_rel(ep, st)
        mtimes[st] = f.stat().st_mtime if f.is_file() and f.stat().st_size > 0 else 0
    out = {}
    style_at = styles.style_changed_at(p)
    for i, st in enumerate(chain):
        stale_by = ""
        if mtimes[st]:
            for up in chain[:i]:
                if mtimes[up] > mtimes[st] + 1:
                    stale_by = up
            # 切换画风后③段提示词是旧画风产物：标记过期提示重生（①②不标）
            if st in ("segment-prompts", "manju-segments") \
                    and style_at > mtimes[st] + 1:
                stale_by = "style"
        out[st] = {"stale": bool(stale_by), "stage_label": STAGE_LABELS.get(st, st),
                   "upstream": stale_by,
                   "upstream_label": "画风切换" if stale_by == "style"
                   else STAGE_LABELS.get(stale_by, stale_by)}
    return out


def regen_downstream(p: Project, ep: str, stage: str) -> dict:
    """一键重生下游：Muse 套按顺序建第一下游任务（auto_next 链式推进，逐个确认）；
    原配置套不建 Muse 任务，返回下游清单由前端走原阶段运行流程。"""
    from .nodes import NodeError, effective_suite
    down = downstream_stages(p, ep, stage)
    nxt = _next_stage_id(p, stage)
    if not nxt:
        raise NodeError("已是最后阶段，没有下游可重生")
    if effective_suite(p, ep) == "muse":
        created = create_stage_task(p, ep=ep, stage=nxt, auto_next=True)
        return {"suite": "muse", "downstream": down,
                "next_task": {"stage": nxt, "stage_label": STAGE_LABELS.get(nxt, nxt),
                              "task_id": created["task"]["task_id"],
                              "created": created["created"]}}
    return {"suite": "api", "downstream": down,
            "next_stage": nxt, "next_stage_label": STAGE_LABELS.get(nxt, nxt)}


def stage_target_rel(ep: str, stage: str) -> str:
    st = STAGES[stage]
    return st.target if getattr(st, "target_scope", "ep") == "root" else f"剧集/{ep}/{st.target}"


def _target_baseline(p: Project, rel: str) -> dict:
    f = p.root / rel if rel else None
    if not f or not f.is_file():
        return {"exists": False, "size": 0, "sha256": ""}
    data = f.read_bytes()
    return {"exists": True, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def _stage_target_changed(p: Project, t: dict) -> bool:
    rel = (t.get("target") or {}).get("path", "")
    cur = _target_baseline(p, rel)
    if not cur["exists"] or cur["size"] == 0:
        return False
    base = t.get("baseline") or {}
    return not base.get("exists") or cur["sha256"] != base.get("sha256")


def _stage_inputs(p: Project, ep: str, stage: str) -> list[dict]:
    """展开阶段 inputs 白名单：路径 + 大小 + 内容摘要（旁聊据此读原文，不靠摘要生成）。"""
    out, seen = [], set()
    for pattern in STAGES[stage].inputs:
        paths = sorted(p.root.glob(pattern)) if "*" in pattern else [p.root / pattern]
        for f in paths:
            if not f.is_file():
                continue
            rel = f.relative_to(p.root).as_posix()
            if stage.startswith("manju-") and rel.startswith("剧集/") \
                    and not rel.startswith(f"剧集/{ep}/"):
                continue  # 漫剧逐集独立：其它集文档不进本集任务清单
            if rel in seen or ".muse-tasks" in rel:
                continue
            seen.add(rel)
            summary = ""
            if f.suffix.lower() in (".md", ".txt", ".json"):
                try:
                    summary = f.read_text(encoding="utf-8", errors="replace")[:600]
                except OSError:
                    summary = ""
            out.append({"path": rel, "size": f.stat().st_size, "summary": summary})
    # 上一阶段产物显式标注（页面/清单都能看到承接关系）
    chain = _stage_chain(p)
    prev = chain[chain.index(stage) - 1] if stage in chain and chain.index(stage) > 0 else ""
    if prev:
        prev_rel = stage_target_rel(ep, prev)
        for item in out:
            if item["path"] == prev_rel:
                item["prev_stage"] = prev
    return out


def _product_drama_brief(p: Project, stage: str) -> str:
    from . import pd_script, pd_segments  # 拆分7a直引（原经product_drama转发）
    try:
        cfg = p.product_drama() or {}
    except Exception:  # noqa: BLE001 配置异常不阻断建任务
        cfg = {}
    orig_f = p.ep_dir("EP001") / "原剧本.md"
    return pd_script.product_brief(
        cfg, stage, pd_segments.load_script_text(p.root, "EP001"),
        orig_text=(orig_f.read_text(encoding="utf-8", errors="replace")
                   if orig_f.is_file() else None))


def create_stage_task(p: Project, *, ep: str = "EP001", stage: str,
                      brief: str = "", auto_next: bool = True,
                      user_instruction: str = "") -> dict:
    """Muse 套文本阶段：只建任务清单进统一队列，不调任何 LLM/API（¥0）。

    同阶段已有未终态任务时返回既有任务（created=False），防重复点击建一堆。
    清单自包含：输入路径/摘要、阶段任务卡、SKILL 规则要点、期望输出、checker 规则，
    旁聊 agent 读清单即可生成并写回 target.path，再走 written_back/confirm。
    """
    from .nodes import NodeError
    if stage not in STAGES:
        raise NodeError(f"未知阶段: {stage}（可用: {', '.join(STAGES.keys())}）")
    user_instruction = (user_instruction or "").strip()
    for t in sync_muse_tasks(p, ep):
        if t.get("kind") == "text" and (t.get("params") or {}).get("stage") == stage \
                and t.get("status") in ("pending", "claimed", "generating",
                                        "written_back", "awaiting_confirm"):
            old_instr = ((t.get("params") or {}).get("user_instruction") or "").strip()
            if not user_instruction or user_instruction == old_instr:
                return {"suite": "muse", "created": False, "task": t}
            # 带新指令重生：旧任务作废（不删文件），新任务带指令原话重建，
            # 否则去重会把「不要有人物」吞掉、巡检仍按旧任务生成。
            t.setdefault("history", []).append(
                {"from": t["status"], "to": "cancelled",
                 "at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
                 "note": f"被带新指令的重生任务取代：{user_instruction}"})
            t["status"] = "cancelled"
            _save_task(p, ep, t)
    st = STAGES[stage]
    target_rel = stage_target_rel(ep, stage)
    inputs = _stage_inputs(p, ep, stage)
    try:
        from .engine import _NO_CHECK_STAGES, _STAGE_TASKS
        task_card = _STAGE_TASKS.get(stage, "")
        no_check = stage in _NO_CHECK_STAGES
    except Exception:  # noqa: BLE001 引擎不可用时清单仍可建，规则要点留空
        task_card, no_check = "", True
    try:
        skill_rules = st.skill.system_prompt()
    except Exception:  # noqa: BLE001 技能文件缺失不阻断建任务，清单里如实标注
        skill_rules = f"（技能 {st.skill.name} 的 SKILL.md 读取失败，生成前先核对技能文件）"
    label = STAGE_LABELS.get(stage, stage)
    # 场景登记以实景照片为准：登记条目进 references（照片路径供旁聊看图），
    # 简报进 prompt 硬约束（只能用已登记地点、描写贴合照片描述/锚点）
    scene_entries = (parse_scene_registry(p) if stage in
                     ("write", "assets", "storyboard", "image-prompts", "video-prompts") else [])
    scene_refs = [{"path": e["file"], "ref": e["ref"], "place": e["place"],
                   "kind": "scene_photo", "desc_missing": e["desc_missing"]}
                  for e in scene_entries if e["file"]]
    scene_brief = scene_registry_brief(p) if scene_entries else ""
    # 画风定版注入：视觉设定/分镜/图片·视频提示词带风格块；未定版提示先定版
    style = styles.project_style(p, ep)
    style_brief = styles.style_brief(style) if stage in styles.STYLE_STAGES else ""
    continuity_rule = ""
    if stage in ("storyboard", "video-prompts"):
        continuity_rule = (
            "# 场景绑定与连贯标注（硬规则）\n"
            "不是所有分镜都要用场景登记图：只有脚本明确涉及已登记场景的镜头才绑定对应 "
            "REF-SCENE 场景登记图；未涉及已登记场景的镜头不要强行套图，可文生或只带人物/道具参考。\n"
            "每镜必须标注连贯性：与上一镜同场景连续动作写 `- continuous_with_prev: true`"
            "（生成时首帧用上一段选定版尾帧接力，优先于场景登记图；上一段未选定时任务等待，"
            "不用场景图冒充首帧）；换场景/非连贯写 `- continuous_with_prev: false`"
            "（涉及登记场景时用场景登记图作首帧）。\n")
    from .checker import instruction_hard_block, split_user_instructions
    product_brief = _product_drama_brief(p, stage)
    if stage == "manju-adapt":
        from . import manju_adapt as _ma
        product_brief = _ma.build_brief(p, ep)
    if stage == "manju-segments":
        from . import manju_segments as _ms
        product_brief = _ms.build_brief(p, ep)
    prompt = (
        instruction_hard_block(user_instruction)
        + f"你是 aivideo 的 Muse 半自动执行者。阶段：{stage}（{label}），项目 {p.root.name}，集 {ep}。\n"
        f"{task_card}\n"
        + (product_brief + "\n" if product_brief else "")
        + continuity_rule
        + (style_brief + "\n" if style_brief else "")
        + (scene_brief + "\n" if scene_brief else "")
        + f"先逐个读 inputs 里的输入文档（路径相对项目根），再按 skill_rules 的阶段规则生成，"
        f"把完整产物写到期望输出 {target_rel}（只能写这一份，覆盖写入）。\n"
        + ("" if no_check else
           "写完后必须自检：跑 checker 且只看本阶段相关 ERROR（如分镜的 REF 完整语法、"
           "出场设定语法、首帧提示词 > 引用块），逐条自动修正后复检，ERROR=0 才可回写；"
           "旧下游文档的跨文档错误（如旧视频提示词时长与新分镜不一致）属下游过期，"
           "不要为迁就旧下游改本阶段产物，也不要把格式报错留给用户确认时。\n")
        + f"写完把本任务状态置 written_back（或等页面同步为 awaiting_confirm），不要自行确认；"
        f"用户在页面确认后才算阶段完成。")
    task_id = f"MT-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:6]}"
    manifest = {
        "task_id": task_id, "suite": "muse", "kind": "text", "mode": "stage",
        "stage": stage, "stage_label": label,
        "project": p.root.name, "episode": ep,
        "node": {"type": "stage", "id": stage, "label": label},
        "asset": None, "prompt": prompt, "negative_prompt": "",
        "params": {"stage": stage, "auto_next": bool(auto_next), "brief": brief,
                   "user_instruction": user_instruction,
                   "user_instructions": split_user_instructions(user_instruction)},
        "references": scene_refs, "style": style,
        "dialogue_voice": True, "chain_prev": "", "blocked_by": "",
        "stale": False, "history": [],
        "inputs": inputs,
        "skill": {"name": st.skill.name, "refs": list(st.skill.refs), "rules": skill_rules},
        "expected_output": {"path": target_rel,
                            "format": "Markdown，格式与原流水线该阶段产物一致；ID 跨文档对齐"
                                      "（SHOT-*/MOTION-*/REF-*/LOCK-*/GROUP-*/IMG-*）"},
        "manju_rules": (MANJU_STAGE_RULES.get(st.skill.name, "")
                        if _stage_chain(p) == _STAGE_CHAINS["manju"] else ""),
        "manju_checklist": MANJU_CHECKLIST if _stage_chain(p) == _STAGE_CHAINS["manju"] else "",
        "checker": {"partial": st.partial_check, "no_check_stage": no_check,
                    "user_instruction": user_instruction,
                    "rules": "确认时校验目标文档存在且非空"
                             + ("；本阶段无 run_check 软门禁" if no_check else
                                "；并跑 checker 只校验本阶段文档，相关 ERROR 必须为 0 才可确认")},
        "baseline": _target_baseline(p, target_rel),
        "target": {"path": target_rel, "version": 1},
        "status": "pending",
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "result": None,
    }
    _save_task(p, ep, manifest)
    try:
        media._record_job(id=task_id, pid=p.root.name, ep=ep, shot=stage,
                          provider="muse", model=f"muse-stage-{stage}", seconds=0, price=0,
                          cost=0, status="pending", suite="muse", version=1,
                          node_type="stage", node_id=stage,
                          task_file=f"剧集/{ep}/.muse-tasks/{task_id}.json",
                          params_json=json.dumps(manifest["params"], ensure_ascii=False),
                          output_path=str(p.root / target_rel), created_at=time.time())
    except Exception:  # noqa: BLE001 流水落库失败不阻断任务清单（队列以清单为准）
        pass
    return {"suite": "muse", "created": True, "task": manifest}


def _confirm_stage_task(p: Project, ep: str, t: dict) -> None:
    """文本阶段确认门禁：目标存在/非空 + checker 软门禁（有则 ERROR=0）。

    不要求内容相对建任务基线有变化：调用方已限定状态 written_back/
    awaiting_confirm，回写证据靠状态；重生结果与基线相同即已对齐，
    哈希没变不是未回写。未回写（pending/claimed）在动作层拦截。
    """
    from .nodes import NodeError
    rel = (t.get("target") or {}).get("path", "")
    f = p.root / rel
    if not f.is_file() or f.stat().st_size == 0:
        raise NodeError(f"目标文档不存在或为空: {rel}，回写后再确认")
    from .checker import instruction_errors, run_stage_check
    stage = (t.get("params") or {}).get("stage") or t.get("stage") or ""
    instr = ((t.get("params") or {}).get("user_instruction")
             or (t.get("checker") or {}).get("user_instruction") or "")
    if (t.get("checker") or {}).get("no_check_stage"):
        errs = instruction_errors(stage, p.ep_dir(ep), instr)
        if stage in ("script-source", "product-implant"):
            # Muse 回写确认同口径完整性闸门：正文覆盖不足、②时长
            # 实测偏差>10%/页眉自报不一致/关键剧情点缺失不得确认
            # 标完成（付费套引擎同口径，山珍海味888s页眉自报660）
            from . import pd_duration, pd_script, pd_segments  # 拆分7a直引（原经product_drama转发）
            _cfg2 = p.product_drama() or {}
            if _cfg2:
                _orig_f = p.ep_dir(ep) / "原剧本.md"
                _orig = (_orig_f.read_text(encoding="utf-8",
                                           errors="replace")
                         if stage == "product-implant"
                         and _orig_f.is_file() else None)
                _tgt = float(pd_duration.effective_target_seconds(
                    _cfg2, _orig or pd_segments.load_script_text(
                        p.root, ep))["seconds"])
                _text2 = f.read_text(encoding="utf-8", errors="replace")
                _errs2 = pd_script.script_structure_errors(
                    _text2, _tgt, orig_text=_orig,
                    enforce_duration=(stage == "product-implant"))
                errs = errs + _errs2
                if stage == "product-implant" and not _errs2 and not errs:
                    # 达标后页眉由系统实测生成再确认
                    _new2, _rep2 = pd_script.apply_system_duration_header(
                        _text2, _tgt, _orig)
                    if _new2 != _text2:
                        f.write_text(_new2, encoding="utf-8")
        if stage == "manju-adapt":
            from . import manju_adapt as _ma
            _sf = p.ep_dir(ep) / _ma.SLICE_NAME
            _src = _sf.read_text(encoding="utf-8", errors="replace") \
                if _sf.is_file() else ""
            _src = _src.split("\n---\n", 1)[-1] \
                if "\n---\n" in _src else _src
            errs = errs + _ma.validate_adapted(
                _src, f.read_text(encoding="utf-8",
                                  errors="replace"))["errors"]
            if not errs:
                _episode = int(re.sub(r"\D", "", ep) or 0)
                if _episode:
                    _ma.sync_shared_character_table(p, _episode)
        if stage == "segment-prompts":
            from . import pd_common as _pd  # 拆分7b直引 IO 助手
            from . import pd_script, pd_segments  # 拆分7a直引（原经product_drama转发）
            _model = "seedance-2.5"  # 商品短剧固定，旧 target 回退
            # Muse 回写确认前同生成闭环：超限拆分/乱序排序/上传
            # 去重确定性修复后才校验（台词不变才写回，旧版备份）；
            # 单段5–28s恒严格，续写也不放行29/30s段
            _text = f.read_text(encoding="utf-8", errors="replace")
            _fixed, _plan = pd_segments.repair_segment_format_text(
                _text, renumber=False)
            if _plan["changed"] and not _plan["blocked"] and (
                    _plan["splits"] or _plan["order_sorted"]
                    or _plan["deduped_uploads"] or _plan["renumbered"]):
                _pd._backup_doc_version(p, f)
                f.write_text(_fixed, encoding="utf-8")
                _text = _fixed
            _parsed = pd_segments.parse_segment_prompts(_text)
            _chars = pd_script.load_character_table(p.root, ep)["characters"]
            _strict = not (instr or "").lstrip().startswith("续写补齐")
            errs = errs + pd_segments.validate_segments(
                _parsed, _model, require_mounts=_strict,
                require_segment_negative=_strict,
                strict_duration_range=True, characters=_chars,
                script_text=pd_segments.load_script_text(p.root, ep))
        if stage == "manju-segments":
            # Muse 回写确认与付费引擎同闸门：确定性修复落盘后校验
            # （台词逐句覆盖/重复/语速/出镜必挂/参考上限），缺句不确认
            from . import manju_segments as _ms
            _strict = not (instr or "").lstrip().startswith("续写补齐")
            errs = errs + _ms.completeness_errors(p, ep, strict=_strict)
        if errs:
            raise NodeError("checker 软门禁未通过，修正回写后再确认：" + "；".join(errs))
        return
    # 只校验本阶段文档：旧分镜/旧提示词的跨文档错误不拦剧本/视觉设定确认
    r = run_stage_check(stage, p.ep_dir(ep), p.root,
                        duration_range=(settings.video_duration_min,
                                        settings.video_duration_max),
                        user_instruction=instr)
    t["check_output"] = r.output
    if not r.ok:
        errs = "；".join(r.errors) or "校验未通过"
        raise NodeError(f"checker 软门禁未通过，修正回写后再确认：{errs}")


def stage_task_status(p: Project, ep: str, stage: str) -> dict | None:
    """某阶段最新 Muse 文本任务（页面状态条用）；无则 None。"""
    tasks = [t for t in sync_muse_tasks(p, ep)
             if t.get("kind") == "text" and (t.get("params") or {}).get("stage") == stage]
    if not tasks:
        return None
    # 最新任务：created_at 只有秒级精度，同秒建的两个任务靠任务文件 mtime 兜底。
    # 曾误取最旧任务（往往已 done），导致重生任务待确认时阶段页状态条不显示。
    d = p.ep_dir(ep) / ".muse-tasks"
    def _mtime(t):
        try:
            return (d / f"{t.get('task_id')}.json").stat().st_mtime
        except OSError:
            return 0
    return max(tasks, key=lambda t: (str(t.get("created_at") or ""), _mtime(t)))
