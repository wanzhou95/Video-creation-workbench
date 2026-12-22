"""漫剧剧内独立广告单元：不改主线剧本/分集/已制作集。

广告作为独立段组存在于项目级 ``广告/<AD001>/``（不进剧集/、
不进分集清单、不冒充五步步骤）：广告.json 元数据、文案.md、
视频提示词.md（与③同格式）、段版本.json、产品图/（上传原图
绝不 AI 重绘）、制作成果/。人物挂共享人物表+共享设定图保同脸，
段校验复用 pd_segments（台词逐句覆盖文案/语速/重复/挂载/
图≤10·视频≤5·音频≤5/段长 5–28s），段生成复用 pd_video
scope（unit_dir 参数化，商品/正剧默认零变化）：Muse ¥0 /
Seedance 2.5 480P、确认闸门/task 持久化/下载恢复/保留段
全部同⑤。费用账本以 source=manju_ad+ad_id 区分广告来源，
项目成本板分开标注「广告」vs「正剧」。插入点只记录，拼接
含广告版单独成片不覆盖正剧成片。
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

from . import manju_assets as _massets
from . import manju_segments as _ms
from . import pd_segments, pd_video, styles
from .pd_common import _backup_doc_version, shared_asset_home

AD_ROOT = "广告"
META_NAME = "广告.json"
COPY_NAME = "文案.md"
SEG_NAME = "视频提示词.md"
PRODUCT_DIR = "产品图"
MODEL = "seedance-2.5"
_IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")
_AD_ID_RE = re.compile(r"^AD\d{3,}$")


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(
        timespec="seconds")


def ad_dir(p, ad_id: str) -> Path:
    if not _AD_ID_RE.match(str(ad_id or "")):
        raise ValueError(f"广告单元 ID 不合法: {ad_id}")
    return p.root / AD_ROOT / ad_id


def _meta_path(p, ad_id: str) -> Path:
    return ad_dir(p, ad_id) / META_NAME


def load_meta(p, ad_id: str) -> dict:
    f = _meta_path(p, ad_id)
    if not f.is_file():
        raise ValueError(f"广告单元 {ad_id} 不存在")
    try:
        meta = json.loads(f.read_text(encoding="utf-8"))
    except Exception as e:
        raise ValueError(f"广告单元 {ad_id} 元数据损坏: {e}")
    if not isinstance(meta, dict) or meta.get("id") != ad_id:
        raise ValueError(f"广告单元 {ad_id} 元数据与目录不一致")
    return meta


def _save_meta(p, meta: dict) -> dict:
    meta = dict(meta)
    meta["updated_at"] = _now()
    d = ad_dir(p, meta["id"])
    d.mkdir(parents=True, exist_ok=True)
    _meta_path(p, meta["id"]).write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    return meta


def list_ads(p) -> list[dict]:
    root = p.root / AD_ROOT
    if not root.is_dir():
        return []
    out = []
    for d in sorted(root.iterdir()):
        if not d.is_dir() or not _AD_ID_RE.match(d.name):
            continue
        try:
            out.append(load_meta(p, d.name))
        except ValueError:
            continue
    return out


def _next_id(p) -> str:
    nums = [int(m["id"][2:]) for m in list_ads(p)]
    # 目录残留（元数据损坏）也占号，避免覆盖
    root = p.root / AD_ROOT
    if root.is_dir():
        nums += [int(d.name[2:]) for d in root.iterdir()
                 if d.is_dir() and _AD_ID_RE.match(d.name)]
    return f"AD{(max(nums) + 1) if nums else 1:03d}"


def _clean_characters(p, characters) -> list[dict]:
    """出镜人物选择校验：必须在共享人物表内，造型可选且须存在。"""
    chars, _ct, _view = _massets.shared_characters(
        p, _massets.selected_episodes(p))
    from . import pd_looks as _looks
    out = []
    for item in characters or []:
        if isinstance(item, str):
            item = {"name": item}
        name = str((item or {}).get("name") or "").strip()
        look = str((item or {}).get("look") or "").strip()
        if not name:
            continue
        if name not in chars:
            raise ValueError(
                f"出镜人物「{name}」不在共享人物表：先在②补人物表"
                "并合并共享表，再选出镜人物（不静默替代）")
        looks = _looks.character_looks(chars[name])
        tags = [_looks.look_tag(x.get("label") or "") for x in looks]
        if look and look not in tags:
            raise ValueError(
                f"人物「{name}」没有造型「{look}」（可选："
                f"{'、'.join(t or '默认' for t in tags)}）")
        if not look and len([t for t in tags if t]) > 1:
            look = next(t for t in tags if t)
        if not any(x["name"] == name for x in out):
            out.append({"name": name, "look": look})
    return out


def create_ad(p, *, name: str = "", product: str = "",
              selling_points: str = "", price_text: str = "",
              target_seconds=None, characters=None) -> dict:
    ad_id = _next_id(p)
    meta = {
        "id": ad_id,
        "name": (name or "").strip() or f"广告{int(ad_id[2:])}",
        "product": (product or "").strip(),
        "selling_points": (selling_points or "").strip(),
        "price_text": (price_text or "").strip(),
        # 目标时长默认空：留空按文案台词实际估算并标注来源
        "target_seconds": (float(target_seconds)
                           if target_seconds not in (None, "") else None),
        "characters": _clean_characters(p, characters),
        "product_image": None,
        "scene_image": None,
        "insert": None,
        "copy_source": "",
        "instruction": "",
        "created_at": _now(),
    }
    if meta["target_seconds"] is not None and meta["target_seconds"] <= 0:
        raise ValueError("目标时长须为正数秒，或留空按文案实际")
    return _save_meta(p, meta)


def update_ad(p, ad_id: str, updates: dict) -> dict:
    meta = load_meta(p, ad_id)
    for key in ("name", "product", "selling_points", "price_text",
                "instruction"):
        if key in updates and updates[key] is not None:
            meta[key] = str(updates[key]).strip()
    if "target_seconds" in updates:
        v = updates["target_seconds"]
        meta["target_seconds"] = (float(v) if v not in (None, "")
                                  else None)
        if meta["target_seconds"] is not None \
                and meta["target_seconds"] <= 0:
            raise ValueError("目标时长须为正数秒，或留空按文案实际")
    if "characters" in updates and updates["characters"] is not None:
        meta["characters"] = _clean_characters(p, updates["characters"])
    return _save_meta(p, meta)


# ------------------------------------------------------------ 产品/场景图
def upload_image(p, ad_id: str, data: bytes, filename: str, *,
                 kind: str = "product", confirm_overwrite: bool = False
                 ) -> dict:
    """产品图上传原图落广告目录作挂载锚点，绝不 AI 重绘。

    覆盖同名先提醒备份：未 confirm_overwrite 回冲突信息不落盘；
    确认后旧图移入 产品图/历史/ 再落新图。
    """
    meta = load_meta(p, ad_id)
    if kind not in ("product", "scene"):
        raise ValueError(f"未知图片类型: {kind}")
    ext = Path(filename or "").suffix.lower()
    if ext not in _IMG_EXTS:
        raise ValueError("只支持 png/jpg/jpeg/webp 图片")
    if not data:
        raise ValueError("图片文件为空")
    if len(data) > 20 * 1024 * 1024:
        raise ValueError("图片超过 20MB 上限")
    stem = "产品原图" if kind == "product" else "s1_广告场景"
    fname = f"{stem}{ext}"
    d = ad_dir(p, ad_id) / PRODUCT_DIR
    d.mkdir(parents=True, exist_ok=True)
    # 同 stem 不同扩展名的旧图也算覆盖
    existing = [f for f in d.iterdir()
                if f.is_file() and f.stem == stem]
    backup = ""
    if existing and not confirm_overwrite:
        raise ValueError(
            f"已有{'产品原图' if kind == 'product' else '广告场景图'}"
            f"（{existing[0].name}）：覆盖将先备份旧图到 "
            f"{PRODUCT_DIR}/历史/，确认后带 confirm_overwrite 重发")
    for f in existing:
        hist = d / "历史"
        hist.mkdir(parents=True, exist_ok=True)
        dst = hist / f"{f.stem}_{int(time.time())}{f.suffix}"
        shutil.move(str(f), str(dst))
        backup = dst.relative_to(p.root).as_posix()
    target = d / fname
    target.write_bytes(data)
    info = {"file": fname,
            "path": target.relative_to(p.root).as_posix(),
            "original_filename": Path(filename or "").name,
            "sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data), "uploaded_at": _now(),
            "note": "上传原图，包装不 AI 重绘" if kind == "product"
                    else "广告场景图（上传）"}
    meta["product_image" if kind == "product" else "scene_image"] = info
    _save_meta(p, meta)
    return {**info, "backup": backup,
            "message": f"{'产品原图' if kind == 'product' else '广告场景图'}"
                       f"已落 {info['path']}（原图挂载，不重绘）"
                       + (f"；旧图已备份 {backup}" if backup else "")}


def product_file(meta: dict) -> str:
    return ((meta.get("product_image") or {}).get("file") or "")


def scene_file(meta: dict) -> str:
    return ((meta.get("scene_image") or {}).get("file")
            or "s1_广告场景.jpg")


# ------------------------------------------------------------ 人物/设定图
def character_options(p) -> list[dict]:
    """共享人物表出镜候选：造型清单 + 设定图就绪状态（缺图明示）。"""
    chars, _ct, _view = _massets.shared_characters(
        p, _massets.selected_episodes(p))
    from . import pd_looks as _looks
    home = shared_asset_home(p.root)
    seen, out = set(), []
    for name, info in chars.items():
        if id(info) in seen or (info or {}).get("name") != name:
            # parse_character_table 别名同对象只出一行
            if name in [x["name"] for x in out]:
                continue
        seen.add(id(info))
        looks = []
        for lk in _looks.character_looks(info):
            tag = _looks.look_tag(lk.get("label") or "")
            fname = _looks.look_asset_file(f"01_{name}.jpg", tag)
            f = home / fname
            if not f.is_file() and home.is_dir():
                for ext in _IMG_EXTS:
                    if (home / (Path(fname).stem + ext)).is_file():
                        f = home / (Path(fname).stem + ext)
                        fname = f.name
                        break
            looks.append({"look": tag, "desc": lk.get("desc") or "",
                          "file": fname, "exists": f.is_file(),
                          "path": f.relative_to(p.root).as_posix()
                          if f.is_file() else ""})
        out.append({"name": name, "age": (info or {}).get("age") or "",
                    "identity": (info or {}).get("identity") or "",
                    "looks": looks})
    return out


def character_asset_file(p, name: str, look: str = "") -> tuple[str, bool]:
    for opt in character_options(p):
        if opt["name"] != name:
            continue
        for lk in opt["looks"]:
            if lk["look"] == (look or ""):
                return lk["file"], lk["exists"]
        if opt["looks"]:
            return opt["looks"][0]["file"], opt["looks"][0]["exists"]
    return f"01_{name}.jpg", False


# ------------------------------------------------------------ 文案
def copy_text(p, ad_id: str) -> str:
    f = ad_dir(p, ad_id) / COPY_NAME
    return f.read_text(encoding="utf-8", errors="replace") \
        if f.is_file() else ""


def copy_preview(text: str) -> dict:
    """广告文案解析预览（不落盘）：场次/台词/说话人/估算时长。"""
    lines = pd_segments.extract_script_dialogues(text or "")
    scenes = sorted({x["scene"] for x in lines if x.get("scene")})
    plan = pd_segments.plan_segment_dialogues(text or "", 0) \
        if lines else {"segment_count": 0, "total_budget_seconds": 0}
    blockers = []
    if not (text or "").strip():
        blockers.append("文案为空：粘贴/上传广告文案，或用灵感生成")
    elif not lines:
        blockers.append(
            "解析不到台词：文案须含场标题与对白行，格式如"
            "「#### 第1场｜场景名」+「**人物名**：（语气）台词」"
            "或「**旁白**：口播台词」")
    return {"ok": not blockers, "dialogue_count": len(lines),
            "scene_count": len(scenes), "errors": blockers,
            "warnings": [], "dialogue_lines": len(lines),
            "dialogue_chars": sum(len(x["normalized"]) for x in lines),
            "speakers": list(dict.fromkeys(x["speaker"] for x in lines)),
            "scenes": scenes,
            "estimated_seconds": float(plan["total_budget_seconds"] or 0),
            "planned_segments": plan["segment_count"],
            "blockers": blockers, "can_save": not blockers}


def save_copy(p, ad_id: str, text: str, *, source: str = "手动编辑",
              expected_mtime: int | None = None) -> dict:
    """保存文案：解析不到台词拒绝不落盘；覆盖前备份；不清空已生成段。"""
    meta = load_meta(p, ad_id)
    preview = copy_preview(text)
    if not preview["can_save"]:
        raise ValueError("解析预览不合格，未保存："
                         + "；".join(preview["blockers"]))
    f = ad_dir(p, ad_id) / COPY_NAME
    if expected_mtime is not None and f.is_file() \
            and int(f.stat().st_mtime) != int(expected_mtime):
        raise ValueError("文案已被其它窗口/生成更新，请刷新后再保存（未覆盖）")
    f.parent.mkdir(parents=True, exist_ok=True)
    if f.is_file():
        _backup_doc_version(p, f)
    f.write_text(text if text.endswith("\n") else text + "\n",
                 encoding="utf-8")
    meta["copy_source"] = source
    _save_meta(p, meta)
    return {"preview": preview,
            "message": f"广告文案已保存（{source}）：台词 "
                       f"{preview['dialogue_lines']} 句、预估 "
                       f"{preview['estimated_seconds']:g} 秒；"
                       "已生成广告段保留不清空，段提示词需核对覆盖"}


def duration_state(p, meta: dict) -> dict:
    """目标时长：默认空按文案实际并标注来源；手动覆盖不一致警告。"""
    preview = copy_preview(copy_text(p, meta["id"]))
    actual = preview["estimated_seconds"]
    manual = meta.get("target_seconds")
    if manual is None:
        return {"manual_seconds": None, "actual_seconds": actual,
                "effective_seconds": actual,
                "source": "copy" if actual else "none",
                "source_label": ("按文案实际（台词量+情绪语速估算）"
                                 if actual else "尚无文案"),
                "warning": ""}
    warning = ""
    if actual and abs(float(manual) - actual) > max(3.0, actual * 0.2):
        warning = (f"手动目标 {float(manual):g} 秒与文案台词实际估算 "
                   f"{actual:g} 秒不一致：段长跟台词量+情绪语速走，"
                   "不为凑目标拖慢/压缩语速，请改文案或改目标")
    return {"manual_seconds": float(manual), "actual_seconds": actual,
            "effective_seconds": float(manual),
            "source": "manual", "source_label": "手动覆盖",
            "warning": warning}


def _estimate(prompt_chars: int, completion_chars: int) -> dict:
    prompt_tokens = int(prompt_chars * 1.1) + 1500
    completion = int(completion_chars * 1.1)
    cost_min = round(prompt_tokens * 0.02 / 1e6 + completion * 4 / 1e6, 2)
    cost_max = round(prompt_tokens / 1e6 + completion * 4 / 1e6, 2)
    return {"prompt_tokens": prompt_tokens,
            "completion_tokens": completion,
            "cost_min_yuan": cost_min, "cost_max_yuan": cost_max,
            "fuse_warning": cost_max > 5 or prompt_tokens > 200_000,
            "note": "估算口径：缓存命中下限/全未命中上限（方舟闲时价），"
                    "实际扣费平台流水为准；单阶段估算超¥5或单次输入"
                    "超20万token费用熔断暂停明示"}


def _characters_note(p, meta: dict) -> str:
    opts = {o["name"]: o for o in character_options(p)}
    bits = []
    for c in meta.get("characters") or []:
        o = opts.get(c["name"]) or {}
        lk = next((x for x in o.get("looks") or []
                   if x["look"] == c.get("look")), None)
        bits.append(f"{c['name']}（{o.get('age') or ''}，"
                    f"{o.get('identity') or ''}，造型："
                    f"{c.get('look') or '默认'}"
                    f"{'：' + lk['desc'] if lk and lk.get('desc') else ''}）")
    return "；".join(bits)


def build_copy_prompt(p, meta: dict, inspiration: str = "") -> str:
    dur = duration_state(p, meta)
    target = dur["manual_seconds"]
    style = styles.project_style(p, "EP001")
    return "\n\n".join(x for x in [
        "你是漫剧剧内广告文案作者。只输出广告文案正文，不要解释、"
        "不要前言。广告与主线剧情无关、独立插入，不要求剧情铺垫回收。",
        f"产品：{meta.get('product') or '（未填）'}\n"
        f"卖点：{meta.get('selling_points') or '（未填）'}\n"
        f"价格口径：{meta.get('price_text') or '（未填，禁止编造价格）'}",
        f"出镜人物（剧里人物，造型以共享人物表为准）："
        f"{_characters_note(p, meta) or '旁白口播（无出镜人物）'}",
        (f"目标时长约 {target:g} 秒（手动目标，台词量按口播语速"
         "约6字/秒估算，不拖慢不压缩）" if target else
         "目标时长未设：按卖点自然写成 15–40 秒广告，台词量决定时长"),
        (f"画风定版「{style['name']}」，文案画面描写与全剧统一"
         if style else ""),
        (f"灵感/要求：{inspiration.strip()}" if inspiration.strip()
         else ""),
        (f"修改意见（最高优先级硬约束）：{meta['instruction']}"
         if meta.get("instruction") else ""),
        "硬格式：第一行场标题「#### 第1场｜<场景名>」，其后"
        "**场景**/**人物** 两行，再逐句对白「**人物名**：（语气）"
        "台词」或「**旁白**：（口播）台词」。台词口语化、卖点与"
        "价格口径逐字落实（价格只用给定口径），结尾一句行动号召。"
        "产品包装以上传原图为准，文案不描写包装文字细节。",
    ] if x)


def copy_estimate(p, meta: dict, inspiration: str = "") -> dict:
    prompt = build_copy_prompt(p, meta, inspiration)
    target = duration_state(p, meta)["manual_seconds"] or 30
    return {**_estimate(len(prompt), int(target * 8) + 400),
            "input_chars": len(prompt),
            "inputs": ["产品/卖点/价格口径", "出镜人物与造型",
                       "画风定版", "灵感/修改意见"]}


def _llm_client_factory(prefer: str | None):
    from .config import settings
    from .llm import LLMClient
    return LLMClient.from_settings(settings, prefer=prefer)


def _paid_text(p, meta: dict, *, provider: str, prompt: str,
               stage: str, system: str, client=None) -> str:
    if client is None:
        client = _llm_client_factory(provider)
    try:
        client.cost_context = (p.root.name, meta["id"], stage)
    except Exception:  # noqa: BLE001
        pass
    reply = client.chat(
        [{"role": "system", "content": system},
         {"role": "user", "content": prompt}], tools=[])
    text = re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "",
                  (reply.text or "").strip()).strip()
    if not text:
        raise ValueError("文本模型返回为空，未落盘，可重试")
    return text


def generate_copy_paid(p, ad_id: str, *, provider: str,
                       inspiration: str = "", client=None) -> dict:
    """灵感生成文案（付费直调）：只回草稿+解析预览，确认后才保存。"""
    meta = load_meta(p, ad_id)
    prompt = build_copy_prompt(p, meta, inspiration)
    text = _paid_text(p, meta, provider=provider, prompt=prompt,
                      stage="manju-ad-copy",
                      system="你是漫剧剧内广告文案作者，只输出文案正文。",
                      client=client)
    return {"suite": "api", "provider": provider, "draft_text": text,
            "preview": copy_preview(text),
            "estimate": copy_estimate(p, meta, inspiration)}


# ------------------------------------------------------------ Muse 文本任务
def _create_text_task(p, meta: dict, *, mode: str, prompt: str,
                      target_rel: str, label: str) -> dict:
    """Muse ¥0 文本任务落广告目录 .muse-tasks，巡检回写草稿不自确认。"""
    d = ad_dir(p, meta["id"]) / ".muse-tasks"
    if d.is_dir():
        for f in sorted(d.glob("*.json"), reverse=True):
            try:
                t = json.loads(f.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            if t.get("mode") == mode and t.get("status") in (
                    "pending", "claimed", "generating", "written_back",
                    "awaiting_confirm"):
                return {"suite": "muse", "status": "muse_task",
                        "task_id": t.get("task_id"), "created": False}
    task_id = f"MT-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:6]}"
    target = p.root / target_rel
    baseline = {"exists": target.is_file(),
                "size": target.stat().st_size if target.is_file() else 0,
                "sha256": hashlib.sha256(target.read_bytes()).hexdigest()
                if target.is_file() else ""}
    manifest = {
        "task_id": task_id, "suite": "muse", "kind": "text",
        "mode": mode, "project": p.root.name, "episode": meta["id"],
        "node": {"type": mode, "id": meta["id"], "label": label},
        "asset": None,
        "prompt": ("你是 aivideo 的 Muse 半自动执行者。任务："
                   f"{label}（广告单元 {meta['id']}，与主线剧情无关，"
                   "不改主线剧本/分集/已制作集）。\n" + prompt
                   + f"\n\n把完整产物写到 {target_rel}（覆盖写入）。"
                     "写完把本任务状态置 written_back，不要自行确认；"
                     "用户回广告区预览确认后系统才保存生效。"),
        "negative_prompt": "",
        "params": {"manju_ad": True, "ad_id": meta["id"],
                   "source": "manju_ad"},
        "inputs": [], "references": [], "dialogue_voice": True,
        "chain_prev": "", "blocked_by": "", "stale": False,
        "history": [], "baseline": baseline,
        "target": {"path": target_rel, "version": 1},
        "status": "pending", "created_at": _now(), "result": None}
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{task_id}.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    return {"suite": "muse", "status": "muse_task", "task_id": task_id,
            "created": True}


def create_copy_task(p, ad_id: str, inspiration: str = "") -> dict:
    meta = load_meta(p, ad_id)
    return _create_text_task(
        p, meta, mode="manju_ad_copy",
        prompt=build_copy_prompt(p, meta, inspiration),
        target_rel=f"{AD_ROOT}/{ad_id}/文案草稿.md",
        label=f"广告文案灵感生成·{meta['name']}")


def draft_state(p, ad_id: str, kind: str) -> dict:
    fname = "文案草稿.md" if kind == "copy" else "段提示词草稿.md"
    f = ad_dir(p, ad_id) / fname
    text = f.read_text(encoding="utf-8", errors="replace") \
        if f.is_file() else ""
    return {"exists": bool(text.strip()), "text": text,
            "preview": copy_preview(text) if kind == "copy" and text
            else None}


# ------------------------------------------------------------ 段提示词
def segment_plan(p, meta: dict) -> dict:
    """系统规划：文案台词量+情绪语速分配，上传清单含人物造型+产品原图。"""
    text = copy_text(p, meta["id"])
    if not text.strip():
        return {"segments": [], "segment_count": 0,
                "total_budget_seconds": 0, "dialogue_lines": 0,
                "dialogue_chars": 0, "mode": "full"}
    plan = pd_segments.plan_segment_dialogues(text, 0)
    char_files = []
    for c in meta.get("characters") or []:
        fname, _exists = character_asset_file(p, c["name"], c.get("look"))
        char_files.append({"file": fname,
                           "name": c["name"] + (c.get("look") or "")})
    for seg in plan["segments"]:
        uploads = [{"n": 1, "file": scene_file(meta), "name": "广告场景"}]
        for cf in char_files:
            if cf["file"] not in [u["file"] for u in uploads]:
                uploads.append({"n": len(uploads) + 1, **cf})
        pf = product_file(meta)
        if pf and pf not in [u["file"] for u in uploads]:
            uploads.append({"n": len(uploads) + 1, "file": pf,
                            "name": "产品原图（包装）"})
        seg["uploads"] = uploads
    return plan


def seg_text(p, ad_id: str) -> str:
    f = ad_dir(p, ad_id) / SEG_NAME
    return f.read_text(encoding="utf-8", errors="replace") \
        if f.is_file() else ""


def characters_dict(p) -> dict:
    chars, _ct, _view = _massets.shared_characters(
        p, _massets.selected_episodes(p))
    return chars


def validate_segments(p, meta: dict, text: str) -> dict:
    """广告段校验：③同闸门 + 每段必挂出镜人物造型与产品原图。"""
    copy = copy_text(p, meta["id"])
    val = _ms.validate_doc(copy, text or "", characters_dict(p))
    errors = list(val["errors"])
    warnings = list(val["warnings"])
    pf = product_file(meta)
    char_files = [character_asset_file(p, c["name"], c.get("look"))[0]
                  for c in meta.get("characters") or []]
    for seg in val["parsed"].get("segments") or []:
        files = [u["file"] for u in seg.get("uploads") or []]
        stems = {Path(f).stem for f in files}
        if pf and Path(pf).stem not in stems:
            errors.append(
                f"段{seg['index']} 未挂产品原图 {pf}：广告段每段必挂"
                "上传原图（包装不重绘），补挂后再生成")
        for cf in char_files:
            if Path(cf).stem not in stems:
                errors.append(
                    f"段{seg['index']} 未挂出镜人物设定图 {cf}："
                    "出镜必挂对应造型保同脸，补挂后再生成")
    if not pf:
        warnings.append("尚未上传产品图：段提示词无法挂产品原图，"
                        "生成前先上传产品原图并补挂每段")
    return {**val, "ok": bool(val["segment_count"]) and not errors,
            "errors": list(dict.fromkeys(errors)),
            "warnings": list(dict.fromkeys(warnings))}


def segments_preview(p, ad_id: str, text: str) -> dict:
    meta = load_meta(p, ad_id)
    val = validate_segments(p, meta, text or "")
    errors = list(val["errors"])
    existing = len(pd_segments.parse_segment_prompts(
        seg_text(p, ad_id))["segments"])
    can_save = val["segment_count"] > 0
    if not can_save:
        errors.insert(0, "解析不到段落，未保存："
                      + (val["diagnosis"]
                         or pd_segments.SEGMENT_FORMAT_HINT))
    elif existing and val["segment_count"] * 2 < existing:
        can_save = False
        errors.insert(
            0, f"新文档只有 {val['segment_count']} 段、不足现有 "
               f"{existing} 段半数，疑似粘贴不全，未保存")
    return {"segment_count": val["segment_count"],
            "total_seconds": val["total_seconds"],
            "dialogue": val["dialogue"],
            "warnings": val["warnings"], "errors": errors,
            "can_save": can_save,
            "diagnosis": val["diagnosis"]
            if not val["segment_count"] else ""}


def save_segments(p, ad_id: str, text: str, *,
                  expected_mtime: int | None = None) -> dict:
    """手动保存段提示词：0 段/不足半数拒绝；不清空已生成广告段。"""
    preview = segments_preview(p, ad_id, text)
    if not preview["can_save"]:
        raise ValueError("解析预览不合格，未保存："
                         + "；".join(preview["errors"][:3]))
    f = ad_dir(p, ad_id) / SEG_NAME
    if expected_mtime is not None and f.is_file() \
            and int(f.stat().st_mtime) != int(expected_mtime):
        raise ValueError("段提示词已被其它窗口/生成更新，请刷新后再保存"
                         "（未覆盖）")
    f.parent.mkdir(parents=True, exist_ok=True)
    if f.is_file():
        _backup_doc_version(p, f)
    f.write_text(text if text.endswith("\n") else text + "\n",
                 encoding="utf-8")
    return preview


def build_segments_prompt(p, meta: dict) -> str:
    plan = segment_plan(p, meta)
    style = styles.project_style(p, "EP001")
    from .pd_video import UNIVERSAL_NEGATIVE, ref_limits
    limits = ref_limits(MODEL)
    return "\n\n".join(x for x in [
        f"【漫剧广告段提示词 · {meta['id']} {meta['name']}】"
        "广告与主线剧情无关、独立插入；不改主线剧本/分集。",
        f"产品：{meta.get('product') or ''}；卖点："
        f"{meta.get('selling_points') or ''}；价格口径："
        f"{meta.get('price_text') or '（未填，禁止编造）'}",
        f"出镜人物：{_characters_note(p, meta) or '旁白口播'}；"
        "人物设定图挂共享设定图保同脸，造型与任务卡清单一致。",
        "产品包装用上传原图绝不 AI 重绘：每段必挂产品原图，"
        "画面里包装与原图一致，不生成新包装文字。",
        (f"画风定版「{style['name']}」全段统一" if style else ""),
        (f"修改意见（最高优先级硬约束）：{meta['instruction']}"
         if meta.get("instruction") else ""),
        f"系统规划共 {plan['segment_count']} 段、总时长约 "
        f"{float(plan['total_budget_seconds'] or 0):g} 秒（文案台词量"
        "+情绪语速自然结果）；单段严格 5–28 秒，禁止默认12s锚定、"
        "禁止为凑时长拖慢/压缩语速。台词逐句全覆盖文案对白原文"
        "不删不改，长句只在自然停顿拆相邻分镜。",
        pd_segments.DIALOGUE_RULE_BLOCK,
        f"硬格式（与③同结构）：文件头通用负向词代码块"
        f"（{UNIVERSAL_NEGATIVE}）；逐段「## 段 N｜场 1｜广告场景 · "
        "标题｜起止｜Xs｜N分镜」+「**上传素材**：图片 1 = "
        "`s1_广告场景.jpg`（广告场景）、图片 2 = `01_<人物>_<造型>.jpg`"
        "（人物三视图+人脸）、图片 3 = `产品原图.png`（产品原图包装）」"
        "（照任务卡系统清单逐字抄，图号接续；参考上限图片≤"
        f"{limits['image']}、视频≤{limits['video']}、音频≤"
        f"{limits['audio']}）+ 代码块（整体描述/引用图片N/分镜时间戳"
        "台词/音效/风格/负向行）。出镜必挂：每段出镜人物挂对应造型"
        "设定图、产品实物出镜必挂产品原图、场景图必挂；画面内不生成"
        "字幕水印，包装文字以原图为准。",
        pd_segments.segment_plan_brief(plan),
        "广告文案全文：\n" + copy_text(p, meta["id"]),
    ] if x)


def segments_estimate(p, meta: dict) -> dict:
    prompt = build_segments_prompt(p, meta)
    plan = segment_plan(p, meta)
    return {**_estimate(len(prompt),
                        int(plan["segment_count"]) * 900 + 600),
            "input_chars": len(prompt),
            "planned_segments": plan["segment_count"],
            "planned_seconds": float(plan["total_budget_seconds"] or 0),
            "inputs": ["广告文案全文", "系统分段规划任务卡",
                       "出镜人物/造型", "产品/卖点/价格口径", "画风定版"]}


def _segments_gate(p, meta: dict) -> None:
    if not copy_text(p, meta["id"]).strip():
        raise ValueError("还缺广告文案：先灵感生成或粘贴/上传文案并保存，"
                         "再生成段提示词")
    preview = copy_preview(copy_text(p, meta["id"]))
    if preview["blockers"]:
        raise ValueError("广告文案未就绪：" + "；".join(preview["blockers"]))


def generate_segments_paid(p, ad_id: str, *, provider: str,
                           client=None) -> dict:
    """付费生成段提示词：只回草稿+校验预览，确认后保存生效。"""
    meta = load_meta(p, ad_id)
    _segments_gate(p, meta)
    text = _paid_text(p, meta, provider=provider,
                      prompt=build_segments_prompt(p, meta),
                      stage="manju-ad-segments",
                      system="你是漫剧广告段提示词作者，只输出段提示词文档。",
                      client=client)
    fixed, _plan = _ms.repair_text(text, copy_text(p, ad_id),
                                   characters_dict(p))
    return {"suite": "api", "provider": provider, "draft_text": fixed,
            "preview": segments_preview(p, ad_id, fixed),
            "estimate": segments_estimate(p, meta)}


def create_segments_task(p, ad_id: str) -> dict:
    meta = load_meta(p, ad_id)
    _segments_gate(p, meta)
    return _create_text_task(
        p, meta, mode="manju_ad_segments",
        prompt=build_segments_prompt(p, meta),
        target_rel=f"{AD_ROOT}/{ad_id}/段提示词草稿.md",
        label=f"广告段提示词·{meta['name']}")


# ------------------------------------------------------------ 段生成 scope
def build_scope(p, ad_id: str) -> dict:
    meta = load_meta(p, ad_id)
    unit = ad_dir(p, ad_id)
    parsed = pd_segments.parse_segment_prompts(seg_text(p, ad_id))
    return {
        "unit_dir": str(unit),
        "home": shared_asset_home(p.root),
        "extra_homes": [unit / PRODUCT_DIR],
        "characters": characters_dict(p),
        "script_text": copy_text(p, ad_id),
        "cfg": {},
        "target_seconds": float(parsed.get("total_seconds") or 0),
        "assets_scope": {"state_dir": str(unit)},
        "exclude_kinds": (),
        "studio_label": "漫剧广告",
        "tail_frame": True,
        "ledger": {"source": "manju_ad", "ad_id": ad_id,
                   "manju_ad": True},
        "splice_name": f"{p.root.name}_{ad_id}_广告成片.mp4",
        "splice_download_name": f"{meta['name']}_{ad_id}_广告成片.mp4",
    }


def segments_status(p, ad_id: str) -> dict:
    meta = load_meta(p, ad_id)
    out = pd_video.segments_status(p, ad_id, scope=build_scope(p, ad_id))
    out["ad_id"] = ad_id
    out["asset_home"] = "设定图"
    warnings = []
    copy_f = ad_dir(p, ad_id) / COPY_NAME
    seg_f = ad_dir(p, ad_id) / SEG_NAME
    if seg_f.is_file() and copy_f.is_file() \
            and copy_f.stat().st_mtime > seg_f.stat().st_mtime + 1:
        warnings.append(
            "广告文案在段提示词之后更新：段提示词可能与文案对不上，"
            "已生成广告段保留不清空，请核对覆盖后重新生成段提示词")
    if out.get("orphan_warning"):
        warnings.append(out["orphan_warning"].replace(
            "③已变更", "广告段提示词已变更"))
    if out.get("tail_waiting_segments"):
        warnings.append(
            "段" + "、".join(str(i) for i in out["tail_waiting_segments"])
            + " 与上一段同场连续，尾帧衔接等待上一段选定版")
    out["warnings"] = warnings
    if not out["segments"] and not out.get("orphan_segments"):
        out["empty_reason"] = (
            "还没有广告段提示词：先保存文案，再生成/保存段提示词，"
            "最后逐段生成广告段")
    else:
        out["empty_reason"] = ""
    return out


# ------------------------------------------------------------ 插入/导出/删除
def _mainline_status(p, episode: int) -> dict:
    """只读正剧段状态（插入校验/含广告拼接）：不触发 auto-repair
    写主线③文档，主线文件哈希不变。"""
    from . import manju_video as _mv
    scope = dict(_mv.build_scope(p, episode))
    scope["no_auto_repair"] = True
    return pd_video.segments_status(
        p, _massets.ep_id(episode), scope=scope)


def set_insert(p, ad_id: str, episode, after_segment) -> dict:
    """记录插入点（某集某段之后）；集/段不存在明确报错不静默。"""
    meta = load_meta(p, ad_id)
    if episode is None:
        meta["insert"] = None
        _save_meta(p, meta)
        return {"insert": None, "message": "已清除插入点（广告可单独导出）"}
    episode = int(episode)
    after_segment = int(after_segment or 0)
    plan_f = p.resolve("输入/分集规划.json")
    plan = {}
    if plan_f.is_file():
        try:
            plan = json.loads(plan_f.read_text(encoding="utf-8"))
        except Exception:
            plan = {}
    eps = [e.get("episode") for e in plan.get("episodes") or []]
    if eps and episode not in eps:
        raise ValueError(f"分集清单里没有第 {episode} 集，插入点未保存")
    # 未勾选集也可记录插入点，但须该集③段存在可核对（只读不写主线）
    status = _mainline_status(p, episode)
    seg_idx = [s["index"] for s in status["segments"]]
    if after_segment not in seg_idx:
        raise ValueError(
            f"{_massets.ep_id(episode)} 没有段{after_segment}"
            f"（现有段 {seg_idx or '无'}），插入点未保存")
    meta["insert"] = {"episode": episode, "after_segment": after_segment}
    _save_meta(p, meta)
    return {"insert": meta["insert"],
            "message": f"插入点已记录：{_massets.ep_id(episode)} "
                       f"段{after_segment} 之后（只记录，拼接含广告版"
                       "时按序拼入，不改正剧成片）"}


def _selected_clips(status: dict, label: str) -> list[Path]:
    clips = []
    for s in status["segments"]:
        sel = next((v for v in s["versions"]
                    if v["version"] == s["selected"]), None)
        if not sel or not sel.get("path"):
            raise ValueError(
                f"{label}段{s['index']} 还没有选定版视频："
                "先生成并选版，再拼接")
        clips.append((s["index"], sel["path"]))
    return clips


def splice_with_ad(p, ad_id: str, *, runner=None) -> dict:
    """含广告成片：正剧选定版按插入点拼入广告段，单独文件明示含广告。"""
    meta = load_meta(p, ad_id)
    insert = meta.get("insert")
    if not insert:
        raise ValueError("还没有插入点：先指定插入到某集某段之后，"
                         "或用单独导出广告成片")
    episode, after = int(insert["episode"]), int(insert["after_segment"])
    from . import manju_video as _mv
    main = pd_video.segments_status(
        p, _massets.ep_id(episode), scope=_mv.build_scope(p, episode))
    if after not in [s["index"] for s in main["segments"]]:
        raise ValueError(
            f"插入点 {_massets.ep_id(episode)} 段{after} 已不存在"
            "（③已变更），含广告拼接未执行，请重新指定插入点")
    main_clips = _selected_clips(main, f"{_massets.ep_id(episode)}正剧")
    ad_status = segments_status(p, ad_id)
    if not ad_status["segments"]:
        raise ValueError("广告还没有段提示词/选定版：先生成广告段并选版")
    ad_clips = _selected_clips(ad_status, "广告")
    ordered = []
    for idx, rel in main_clips:
        f = p.root / rel
        if not f.is_file():
            raise ValueError(f"正剧段{idx} 选定版文件不存在: {rel}")
        ordered.append(f)
        if idx == after:
            for aidx, arel in ad_clips:
                af = p.root / arel
                if not af.is_file():
                    raise ValueError(f"广告段{aidx} 选定版文件不存在: {arel}")
                ordered.append(af)
    out = (ad_dir(p, ad_id) / "制作成果" / "成片"
           / f"{p.root.name}_{_massets.ep_id(episode)}_含广告_{ad_id}_成片.mp4")
    result = pd_video.splice_clips(p, ordered, out, runner=runner)
    result.update({
        "with_ad": True, "ad_id": ad_id, "episode": episode,
        "after_segment": after,
        "main_segments": len(main_clips), "ad_segments": len(ad_clips),
        "order": ([f"{_massets.ep_id(episode)}段{idx}"
                   for idx, _ in main_clips[:after]]
                  + [f"广告{ad_id}段{idx}" for idx, _ in ad_clips]
                  + [f"{_massets.ep_id(episode)}段{idx}"
                     for idx, _ in main_clips[after:]]),
        "download_name": f"{meta['name']}_{_massets.ep_id(episode)}"
                         "_含广告成片.mp4",
        "message": f"含广告成片已生成（正剧 {len(main_clips)} 段 + "
                   f"广告 {len(ad_clips)} 段插在段{after} 后），"
                   "单独文件，正剧成片未覆盖"})
    meta["with_ad_splice"] = {"path": result["path"],
                              "episode": episode,
                              "after_segment": after,
                              "created_at": _now()}
    _save_meta(p, meta)
    return result


def delete_impact(p, ad_id: str) -> dict:
    meta = load_meta(p, ad_id)
    status = segments_status(p, ad_id)
    versions = sum(len(s.get("versions") or [])
                   for s in status["segments"])
    versions += sum(len(s.get("versions") or [])
                    for s in status.get("orphan_segments") or [])
    insert = meta.get("insert")
    return {"ad_id": ad_id, "name": meta["name"],
            "segment_count": len(status["segments"]),
            "version_count": versions,
            "insert": insert,
            "message": f"删除广告「{meta['name']}」（{ad_id}）将删除"
                       f"其文案/段提示词/{len(status['segments'])} 段/"
                       f"{versions} 个已生成版本/产品图"
                       + (f"/插入点（第{insert['episode']}集"
                          f"段{insert['after_segment']}后）"
                          if insert else "")
                       + "；正剧剧本/分集/已制作集不受影响"}


def delete_ad(p, ad_id: str, *, confirm: bool = False) -> dict:
    impact = delete_impact(p, ad_id)
    if not confirm:
        raise ValueError("删除闸门：先看影响并显式 confirm=true，"
                         "未删除。" + impact["message"])
    shutil.rmtree(ad_dir(p, ad_id))
    return {"deleted": ad_id, "impact": impact,
            "message": impact["message"] + "。已删除"}


# ------------------------------------------------------------ 状态汇总
def _image_state(p, meta: dict, kind: str) -> dict:
    f = (product_file(meta) or "产品原图.png") if kind == "product" else scene_file(meta)
    full = ad_dir(p, meta["id"]) / PRODUCT_DIR / f
    info = (meta.get("product_image") if kind == "product"
            else meta.get("scene_image")) or {}
    return {"file": f, "exists": full.is_file(),
            "sha256": info.get("sha256") or "",
            "path": f"{AD_ROOT}/{meta['id']}/{PRODUCT_DIR}/{f}"}


def ad_state(p, meta: dict) -> dict:
    ad_id = meta["id"]
    copy = copy_text(p, ad_id)
    seg = seg_text(p, ad_id)
    preview = copy_preview(copy) if copy.strip() else None
    plan = segment_plan(p, meta) if copy.strip() else {
        "segment_count": 0, "total_budget_seconds": 0}
    val = validate_segments(p, meta, seg) if seg.strip() else None
    opts = {o["name"]: o for o in character_options(p)}
    char_state = []
    for c in meta.get("characters") or []:
        fname, exists = character_asset_file(p, c["name"], c.get("look"))
        char_state.append({**c, "file": fname, "exists": exists,
                           "guide": "" if exists else
                           "缺设定图：去④设定图生成/上传该造型图"
                           "（共享设定图保同脸，不静默替代）"})
    seg_f = ad_dir(p, ad_id) / SEG_NAME
    copy_f = ad_dir(p, ad_id) / COPY_NAME
    return {
        **meta,
        "copy_text": copy, "copy_preview": preview,
        "copy_mtime": int(copy_f.stat().st_mtime) if copy_f.is_file() else 0,
        "segments_text": seg,
        "segments_mtime": int(seg_f.stat().st_mtime)
        if seg_f.is_file() else 0,
        "segments_state": {
            "status": ("not_started" if not seg.strip()
                       else "complete" if val and val["ok"]
                       else "incomplete"),
            "segment_count": val["segment_count"] if val else 0,
            "total_seconds": val["total_seconds"] if val else 0,
            "dialogue": val["dialogue"] if val else None,
            "errors": val["errors"] if val else [],
            "warnings": val["warnings"] if val else []},
        "plan": {"segment_count": plan["segment_count"],
                 "total_seconds": float(plan["total_budget_seconds"] or 0)},
        "duration": duration_state(p, meta),
        "characters_state": char_state,
        "character_state": char_state,
        "copy_draft": draft_state(p, ad_id, "copy"),
        "segments_draft": draft_state(p, ad_id, "segments"),
        "copy": {"exists": bool(copy.strip()), "text": copy,
                 "preview": preview or copy_preview(""),
                 "source": meta.get("copy_source") or "",
                 "mtime": int(copy_f.stat().st_mtime)
                 if copy_f.is_file() else 0},
        "segments": {"exists": bool(seg.strip()), "text": seg,
                     "segment_count": val["segment_count"] if val else 0,
                     "total_seconds": val["total_seconds"] if val else 0,
                     "errors": val["errors"] if val else [],
                     "warnings": val["warnings"] if val else [],
                     "mtime": int(seg_f.stat().st_mtime)
                     if seg_f.is_file() else 0},
        "product_image": _image_state(p, meta, "product"),
        "scene_image": _image_state(p, meta, "scene"),
        "drafts": {"copy": draft_state(p, ad_id, "copy"),
                   "segments": draft_state(p, ad_id, "segments")},
    }


def ads_payload(p, request=None) -> dict:
    from .config import settings as _settings
    cfg = p.manju_drama() or {}
    suite = ""
    try:
        from . import nodes as _nodes
        suite = _nodes.effective_suite(p, "EP001")
    except Exception:  # noqa: BLE001
        pass
    return {
        "ads": [ad_state(p, m) for m in list_ads(p)],
        "character_options": character_options(p),
        "selected_episodes": cfg.get("selected_episodes") or [],
        "text_models": _settings.text_channel_options(),
        "text_providers": [
            {"value": "ark", "label": "Ark"},
            {"value": "zhipu", "label": "智谱"},
            {"value": "muse", "label": "Muse · ¥0"}],
        "text_model_label": _settings.text_model_label(
            prefer=cfg.get("text_provider") or None),
        "text_provider": cfg.get("text_provider") or "ark",
        "suite": suite,
        "llm_model": _settings.text_model_label(
            prefer=cfg.get("text_provider") or None),
        "empty_reason": "还没有广告单元：新建一个广告（产品/卖点/"
                        "价格口径/出镜人物），上传产品原图，再写文案",
    }
