"""商品短剧五步「一键自动化」：按序推进到指定步，进度持久化，可取消/续跑。

复用现有生成逻辑，不另起炉灶：
- ①②③文本阶段：Muse 套建阶段任务等巡检回写后自动确认（用户在自动化
  确认框中明确授权自动确认推进）；API 套同步跑阶段引擎（可取消、不回写）。
- ④设定图：pd_assets.generate_assets（Muse 建任务等回写自动确认 /
  API confirm 后生图）。
- ⑤视频：逐段 Muse 建任务等回写自动确认登记选版 / API 逐段生成，
  全部选定后 splice_segments 拼接成片。

状态持久化在 剧集/<EP>/自动化运行.json，刷新/重启后可恢复显示与续跑。
同一项目同一集同时只跑一个自动化。计费闸门：启动必须 confirm=true，
确认框展示总预估（文本 token 无法精确预估、图片/视频按预览估算）。
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

from . import nodes, pd_assets, pd_duration, pd_script, pd_segments, pd_video, pd_common as pd, provider_errors, video_concurrency  # 拆分7a/7b直引，pd=pd_common（load_segments）
from .config import settings

STEPS = [
    {"step": 1, "label": "①原剧本", "stage": "script-source", "doc": "原剧本.md"},
    {"step": 2, "label": "②植入版剧本", "stage": "product-implant", "doc": "剧本.md"},
    {"step": 3, "label": "③段提示词", "stage": "segment-prompts", "doc": "视频提示词.md"},
    {"step": 4, "label": "④设定图", "stage": "", "doc": ""},
    {"step": 5, "label": "⑤视频生成（含拼接成片）", "stage": "", "doc": ""},
]
POLL_SEC = 3.0
# main.py 注入的 API 文本阶段运行器（带项目锁/JOBS/快照）；缺省走本模块实现
STAGE_API_RUNNER = None

_RUNNING: dict[str, dict] = {}   # key -> {thread, cancel_event}
_META_LOCK = threading.Lock()
_SAVE_LOCK = threading.Lock()


class AutoError(ValueError):
    pass



def _resolution(p, model: str) -> str:
    """⑤自动化固定 480P（商品短剧只留 Seedance 2.5 480P，旧 720P 回退）。"""
    return "480P"


def _key(p, ep: str) -> str:
    return f"{p.root.resolve()}|{ep}"


def _state_path(p, ep: str) -> Path:
    return p.ep_dir(ep) / "自动化运行.json"


def load_state(p, ep: str = "EP001") -> dict | None:
    f = _state_path(p, ep)
    if not f.is_file():
        return None
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _save_state(p, ep: str, state: dict) -> dict:
    state["updated_at"] = time.time()
    f = _state_path(p, ep)
    f.parent.mkdir(parents=True, exist_ok=True)
    with _SAVE_LOCK:
        tmp = f.with_name(f.name + f".{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        for _ in range(20):
            try:
                tmp.replace(f)
                break
            except PermissionError:
                time.sleep(0.05)
        else:
            tmp.replace(f)
    return state


def _doc_done(p, ep: str, doc: str) -> bool:
    f = p.ep_dir(ep) / doc
    return f.is_file() and len(f.read_text(encoding="utf-8", errors="replace").strip()) > 10


def splice_path(p, ep: str) -> Path:
    return p.ep_dir(ep) / "制作成果" / "成片" / f"{p.root.name}_{ep}_成片.mp4"


def step_done(p, ep: str, step: int) -> bool:
    # 完成判定走完整性闸门，不只看文档存在：截断的②（只写到场5）
    # 或缺台词的③不得被自动化当已完成跳过（山珍海味事故）
    if step in (1, 2):
        doc = STEPS[step - 1]["doc"]
        if not _doc_done(p, ep, doc):
            return False
        cfg = p.product_drama() or {}
        if not cfg:
            return True
        orig_f = p.ep_dir(ep) / "原剧本.md"
        orig = (orig_f.read_text(encoding="utf-8", errors="replace")
                if step == 2 and orig_f.is_file() else None)
        target = float(pd_duration.effective_target_seconds(
            cfg, orig or pd_segments.load_script_text(p.root, ep))["seconds"])
        text = (p.ep_dir(ep) / doc).read_text(
            encoding="utf-8", errors="replace")
        # ②时长实测闸门与付费/Muse同口径：888s正文页眉自报660
        # 不算完成，自动化预览会明示将重跑②（确认后才跑，不静默
        # 改写旧项目）
        return not pd_script.script_structure_errors(
            text, target, orig_text=orig,
            enforce_duration=(step == 2))
    if step == 3:
        parsed = pd.load_segments(p.root, ep)
        if not parsed["segments"]:
            return False
        cfg = p.product_drama() or {}
        target = float(pd_duration.effective_target_seconds(
            cfg, pd_segments.load_script_text(p.root, ep))["seconds"]) \
            if cfg else pd_duration.DEFAULT_TARGET_SECONDS
        comp = pd_segments.segment_completeness(
            parsed, target, "seedance-2.5",
            characters=pd_script.load_character_table(p.root, ep)["characters"],
            script_text=pd_segments.load_script_text(p.root, ep))
        return bool(comp["complete"])
    if step == 4:
        return bool(pd_assets.assets_status(p, ep)["ready"])
    if step == 5:
        # 轻量判定：段版本登记 selected+成片文件存在，不跑
        # segments_status 逐视频 ffprobe（列表/计划判定都走这里）
        return pd_video.segments_selected_done(p, ep) \
            and splice_path(p, ep).is_file()
    return False


def step_stale_reason(p, ep: str, step: int, _assets_status=None) -> str:
    """已完成但已过期的原因（空=未过期）；步骤条/自动化共用同一口径。

    ①②③与步骤条 ●过期 同源（nodes.stage_stale_map，按文档 mtime，
    上游文档比本步产物新才标，本步重生/确认后产物更新即消）。
    ④按内容判，不按文件时间：当前③引用的设定图全部就绪、且每张
    与生成时③总结指纹一致、无旧画风/人物表变更标记，即未过期——
    ③只是被重新保存/清理占位行touch、或设定图目录里有未引用旧图，
    都不再误标。真过期逐张点名：哪张、为什么；逐张重新生成或
    上传替换后该张指纹刷新，过期随之解除。
    ⑤段提示词/画风比成片新才过期。
    """
    if step <= 3:
        stage = STEPS[step - 1]["stage"]
        info = nodes.stage_stale_map(p, ep).get(stage) or {}
        if info.get("stale"):
            return (f"上游「{info.get('upstream_label') or '上游'}」已变更，"
                    "本步仍是旧版本")
        return ""
    if step == 4:
        st = _assets_status or pd_assets.assets_status(p, ep)
        assets = [a for a in st["assets"] if not a.get("unreferenced")]
        if not st.get("segment_count") or not assets or st["missing"]:
            return ""  # 还没有③/图未齐：是未完成，不是过期
        bad = []
        for a in assets:
            if not a["exists"]:
                continue
            why = []
            if a.get("style_stale"):
                why.append("旧画风")
            if a.get("prompt_stale"):
                why.append("③/人物表内容已变更，与生成时不一致")
            elif a.get("character_table_stale"):
                why.append("人物表已更新")
            if why:
                bad.append(f"{a['file']}（{'、'.join(why)}）")
        return "；".join(bad)
    if step == 5:
        prompts = p.ep_dir(ep) / "视频提示词.md"
        sp = splice_path(p, ep)
        if not prompts.is_file() or not sp.is_file():
            return ""
        from . import styles as _styles
        style_at = _styles.style_changed_at(p)
        if style_at > sp.stat().st_mtime + 1:
            return "画风已切换，成片是旧画风产物"
        if prompts.stat().st_mtime > sp.stat().st_mtime + 1:
            return "③段提示词比成片新，成片仍是旧提示词版本"
        return ""
    return ""


def step_stale(p, ep: str, step: int) -> bool:
    """已完成但已过期：自动化必须重生而非跳过（原因见 step_stale_reason）。"""
    return bool(step_stale_reason(p, ep, step))


def _plan(p, ep: str, target_step: int) -> list[dict]:
    """自动化计划：已完成且未过期才跳过；过期步及其下游全部重生。

    文本步（①②③）只要重跑，下游产物即基于旧上游，一并强制重生；
    ④仅缺图补图不强制⑤已选定视频重生，④过期重生则强制⑤。
    """
    out, forced = [], False
    for s in STEPS:
        step = s["step"]
        done = step_done(p, ep, step)
        reason = step_stale_reason(p, ep, step) if done else ""
        stale = bool(reason)
        will = step <= target_step and (not done or stale or forced)
        rerun = bool(will and done)
        out.append({**s, "done": done, "stale": stale,
                    "stale_reason": reason, "will_run": will,
                    "rerun": rerun, "beyond_target": step > target_step})
        if will and (step <= 3 or stale or forced):
            forced = True
    return out


def _product_image_blocker(p, ep: str) -> str:
    """④需要产品图但①还没上传商品图时的拦截文案（有图/已有产品图则空）。

    与页面缩略图、④生成同源：都看 输入/商品图/（media.product_images）。
    """
    from . import media
    if media.product_images(p.root):
        return ""
    status = pd_assets.assets_status(p, ep)
    prod = [a for a in status["assets"] if a["kind"] == "product"]
    if prod and all(a["exists"] for a in prod):
        return ""
    return ("④设定图需要商品图：先在①上传商品图（产品图用上传原图不 AI 重画），"
            "上传后再启动自动化")


def _model_blockers(model: str, account: str = "") -> list[str]:
    """⑤付费模型未配置提前拦截（不读 .env，只看 settings 就绪标记）。"""
    if model == "happywan":
        out = []
        if not settings.wan3_configured:
            out.append("HappyWan 未配置：DASHSCOPE_API_KEY 未填（app/.env 填后重启）")
        if not settings.dashscope_workspace_id:
            out.append("HappyWan 未配置：需在 app/.env 填 DASHSCOPE_WORKSPACE_ID"
                       "（百炼业务空间 ID）后重启")
        return out
    if model == "wan3" and not settings.wan3_configured:
        return ["Wan3 未配置：DASHSCOPE_API_KEY 未填（app/.env 填后重启）"]
    if model == "seedance-2.5":
        from . import key_pool
        if not key_pool.configured(account, "ciyuan",
                                   settings.ciyuanart_api_key):
            return ["Seedance 2.5（Ciyuan）key 不可用：全局 CIYUANART_API_KEY "
                    "未填且该账号未指派次元 key（或全局回落已关闭），"
                    "请联系管理员指派"]
    if model == "seedance" and not settings.ark_api_key:
        return [f"{pd_video.VIDEO_MODELS[model]['label']} 未开通/未配置："
                "ARK_API_KEY 未填（火山方舟开通后填 app/.env 重启）"]
    if model == "h3" and not settings.minimax_configured:
        return ["MiniMax H3 未配置：MINIMAX_API_KEY 未填（app/.env 填后重启）"]
    return []


def preview(p, ep: str = "EP001", target_step: int = 5) -> dict:
    """选择框数据源：当前完成步、将执行步、套/模型、费用预估、拦截项。"""
    cfg = p.product_drama() or {}
    if cfg.get("flow") != "drama10":
        raise AutoError("一键自动化仅商品短剧五步（drama10）项目可用")
    target_step = max(1, min(5, int(target_step or 5)))
    suite = nodes.effective_suite(p, ep)
    model = "seedance-2.5"  # 旧 target 自动回退
    steps = _plan(p, ep, target_step)
    blockers, notes = [], []
    est_image = est_video = 0.0
    will_steps = [s["step"] for s in steps if s["will_run"]]
    stale_steps = [s for s in steps if s["stale"] and s["step"] <= target_step]
    if stale_steps:
        notes.append("已过期步将重新生成（及其下游）："
                     + "；".join(s["label"] + ("：" + s["stale_reason"]
                                               if s.get("stale_reason") else "")
                                  for s in stale_steps)
                     + "，不会按已完成跳过")
    if 4 in will_steps:
        blocker = _product_image_blocker(p, ep)
        if blocker:
            blockers.append(blocker)
    if 1 in will_steps:
        ref = p.input_dir() / "参考视频" / "解析.json"
        if not (cfg.get("inspiration") or "").strip() and not ref.is_file():
            blockers.append("①还没有灵感/参考视频：先在①填灵感或上传参考视频")
    if 2 in will_steps:
        prod = cfg.get("product") if isinstance(cfg.get("product"), dict) else {}
        if not (prod.get("name") or "").strip():
            blockers.append("②还没有产品名：先在②填产品名/卖点/价格")
        _orig_f = p.ep_dir(ep) / "原剧本.md"
        _script_f = p.ep_dir(ep) / "剧本.md"
        _dur_plan = pd_script.implant_duration_plan(
            cfg,
            _orig_f.read_text(encoding="utf-8", errors="replace")
            if _orig_f.is_file() else "",
            _script_f.read_text(encoding="utf-8", errors="replace")
            if _script_f.is_file() else "")
        _cur = _dur_plan.get("current") or {}
        notes.append(
            f"②时长预算：①原剧本约{_dur_plan['original_seconds']:.0f}s → "
            f"目标{_dur_plan['target_seconds']:.0f}s"
            f"（{_dur_plan['duration_source']['label']}）"
            + (f"，压缩改写约{_dur_plan['compression_ratio']:.0%}"
               + ("（>30%，质量风险，确认启动即确认压缩）"
                  if _dur_plan["needs_confirm"] else "")
               if _dur_plan["compression_ratio"] > 0 else "")
            + (f"；现有②正文实测约{_cur['estimated_seconds']:g}s"
               f"（页眉自报{_cur['header_claimed_seconds']:g}s），"
               "未达预算将重新生成②并只打回超支场"
               if _cur and not _cur["complete"] else ""))
    if suite == "api":
        if any(s in will_steps for s in (1, 2, 3)):
            notes.append(f"①②③文本走 {settings.text_model_label()} API，按 token 计费"
                         "（无法精确预估，不是视频费用）")
            if not settings.text_configured():
                blockers.append("文本 API 未配置：ARK_API_KEY / LLM_API_KEY 均未填（app/.env 填后重启），"
                                "或切 Muse 套 ¥0")
        if 4 in will_steps:
            from .media import IMAGE_PRICE
            status4 = pd_assets.assets_status(p, ep)
            rerun4 = next(s["rerun"] for s in steps if s["step"] == 4)
            pool = status4["assets"] if rerun4 else status4["missing"]
            todo_assets = [a for a in pool if a["kind"] != "product"]
            # ③未跑时清单未知，按规划段数粗估设定图张数
            n = len(todo_assets) if todo_assets else 8
            unit = max(IMAGE_PRICE.values()) if IMAGE_PRICE else 0.12
            est_image = round(n * unit, 2)
            notes.append(f"④设定图约 {n} 张，图片预估约 ¥{est_image}（按最高单价估）")
        if 5 in will_steps:
            blockers += _model_blockers(model, p.owner())
            res = _resolution(p, model)
            st = pd_video.segments_status(p, ep, model=model, resolution=res)
            rerun5 = next(s["rerun"] for s in steps if s["step"] == 5)
            todo = st["segments"] if rerun5 else \
                [s for s in st["segments"] if not s["selected"]]
            if todo:
                est_video = round(sum(s["price"]["cost"] for s in todo), 2)
            else:
                plan = pd_duration.plan_segments(
                    float(cfg.get("target_seconds") or pd_duration.DEFAULT_TARGET_SECONDS), model)
                est_video = round(plan["total_seconds"]
                                  * pd_video.segment_price(model, 1, res)["unit_price_per_second"], 2)
            notes.append(f"⑤视频 {pd_video.VIDEO_MODELS[model]['label']} {res} 预估 "
                         f"¥{est_video}{'（估算）' if pd_video.VIDEO_MODELS[model]['price_estimated'] else ''}")
    else:
        notes.append("Muse 套 ¥0：各步建任务等巡检生成回写，自动化将自动确认回写并推进"
                     "（你在确认框确认即授权自动确认）")
    state = load_state(p, ep)
    return {"target_step": target_step, "suite": suite, "model": model,
            "model_label": pd_video.VIDEO_MODELS[model]["label"],
            "llm_model": settings.text_model_label(), "steps": steps,
            "will_run": will_steps, "blockers": blockers, "notes": notes,
            "estimate": {"image": est_image, "video": est_video,
                         "total": round(est_image + est_video, 2)},
            "running": bool(state and state.get("status") == "running"
                            and _key(p, ep) in _RUNNING),
            "state": public_state(p, ep)}


def public_state(p, ep: str = "EP001") -> dict | None:
    state = load_state(p, ep)
    if not state:
        return None
    out = dict(state)
    alive = _key(p, ep) in _RUNNING
    out["alive"] = alive
    if out.get("status") == "running" and not alive:
        out["interrupted"] = True
        out["detail"] = "自动化线程已中断（后端重启？），点「继续自动化」续跑（已完成步跳过）"
    if out.get("started_at"):
        end = out.get("finished_at") or time.time()
        out["elapsed"] = round(end - out["started_at"], 1)
    return out


def start(p, ep: str = "EP001", target_step: int = 5, *, confirm: bool = False,
          owner: str = "") -> dict:
    if not confirm:
        raise AutoError("一键自动化需在选择框确认后启动（confirm=true，含费用预估确认）")
    pv = preview(p, ep, target_step)
    if pv["blockers"]:
        raise AutoError("；".join(pv["blockers"]))
    key = _key(p, ep)
    with _META_LOCK:
        if key in _RUNNING:
            raise AutoError("该项目已有自动化在运行，先等它完成或取消后再启动")
        cancel_event = threading.Event()
        state = {
            "id": "AUTO-" + uuid.uuid4().hex[:10], "ep": ep,
            "target_step": pv["target_step"], "suite": pv["suite"],
            "model": pv["model"], "owner": owner, "status": "running",
            "cancel_requested": False, "started_at": time.time(),
            "finished_at": None, "detail": "自动化启动", "error": "",
            "estimate": pv["estimate"],
            "steps": [{"step": s["step"], "label": s["label"],
                       "status": ("pending" if s["step"] <= pv["target_step"]
                                  else "beyond_target"),
                       "stale": s["stale"], "rerun": s["rerun"],
                       "detail": ("已过期·将重新生成" if s["stale"] else ""),
                       "error": "",
                       "started_at": None, "finished_at": None}
                      for s in pv["steps"]],
            "task_ids": [],
        }
        _save_state(p, ep, state)
        thread = threading.Thread(target=_run, args=(p, ep, state["id"], cancel_event),
                                  daemon=True)
        _RUNNING[key] = {"thread": thread, "cancel_event": cancel_event,
                         "id": state["id"]}
    thread.start()
    return public_state(p, ep)


def cancel(p, ep: str = "EP001") -> dict:
    state = load_state(p, ep)
    if not state or state.get("status") != "running":
        return {"cancelled": False, "state": public_state(p, ep)}
    state["cancel_requested"] = True
    state["detail"] = "已请求取消：停止推进后续步，当前步按既有取消语义收尾"
    _save_state(p, ep, state)
    run = _RUNNING.get(_key(p, ep))
    if run:
        run["cancel_event"].set()
    else:
        # 线程已不在（重启中断）：直接落取消态
        state["status"] = "cancelled"
        state["finished_at"] = time.time()
        for s in state["steps"]:
            if s["status"] in ("pending", "running", "waiting"):
                s["status"] = "cancelled"
        _save_state(p, ep, state)
    # Muse 未回写任务一并取消（已回写的不动，产物保留）
    for tid in state.get("task_ids") or []:
        try:
            nodes.muse_task_action(p, ep, tid, "cancel")
        except Exception:
            pass
    return {"cancelled": True, "state": public_state(p, ep)}


# ---------------------------------------------------------------- 执行
def _set_step(p, ep, state, step, status, detail="", error=""):
    for s in state["steps"]:
        if s["step"] == step:
            s["status"] = status
            if detail:
                s["detail"] = detail
            if error:
                s["error"] = error
            if status == "running" and not s["started_at"]:
                s["started_at"] = time.time()
            if status in ("done", "skipped", "failed", "cancelled"):
                s["finished_at"] = time.time()
    state["detail"] = detail or state.get("detail", "")
    _save_state(p, ep, state)


def _cancelled(p, ep, cancel_event) -> bool:
    if cancel_event.is_set():
        return True
    state = load_state(p, ep) or {}
    return bool(state.get("cancel_requested"))


def _wait_muse_tasks(p, ep, state, step, task_ids, cancel_event,
                     label="Muse 任务") -> None:
    """等 Muse 任务回写并自动确认（用户已在自动化确认框授权自动确认）。"""
    while True:
        if _cancelled(p, ep, cancel_event):
            raise _Cancelled()
        tasks = {t["task_id"]: t for t in nodes.sync_muse_tasks(p, ep)}
        pending, failed = [], []
        for tid in task_ids:
            t = tasks.get(tid)
            if not t:
                failed.append(f"{tid} 任务不存在")
                continue
            st = t.get("status")
            if st in ("awaiting_confirm", "written_back"):
                # 自动确认：checker 不过抛错 → 自动化停在该步说明，不硬闯
                nodes.muse_task_action(p, ep, tid, "confirm",
                                       regen_downstream=False)
            elif st == "done":
                continue
            elif st in ("failed", "cancelled"):
                failed.append(f"{tid} {st}：{t.get('error') or ''}")
            else:
                pending.append(f"{tid} {st}")
        if failed:
            raise AutoError(f"{label}失败：" + "；".join(failed))
        if not pending:
            return
        _set_step(p, ep, state, step, "waiting",
                  f"等待{label}回写（巡检生成中）：{'、'.join(pending)}")
        time.sleep(POLL_SEC)


class _Cancelled(Exception):
    pass


def _run_text_stage_api(p, ep, stage, cancel_event) -> dict:
    """API 套文本阶段同步运行：取消不回写、恢复快照、checker 不过报错。"""
    if STAGE_API_RUNNER is not None:
        return STAGE_API_RUNNER(p, ep, stage, cancel_event)
    from .engine import run_stage
    from .skills import STAGES
    st = STAGES[stage]
    target = p.ep_dir(ep) / st.target
    snapshot = target.read_bytes() if target.is_file() else None
    brief_file = p.resolve("输入/卖点.md")
    brief = brief_file.read_text(encoding="utf-8") if brief_file.exists() else ""
    from .config import settings as _s
    from .llm import LLMClient as _LLM
    _prefer = (p.product_drama() or {}).get("text_provider") or None
    r = run_stage(p, ep, stage, brief, marketing=True, cancel_event=cancel_event,
                  client=_LLM.from_settings(_s, prefer=_prefer,
                                            account=p.owner()))
    if cancel_event.is_set() or getattr(r, "cancelled", False):
        try:
            if snapshot is None:
                target.unlink(missing_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(snapshot)
        except OSError:
            pass
        raise _Cancelled()
    if not r.ok:
        raise AutoError("checker 校验未通过：" + (r.check_output or "")[-400:])
    return {"turns": r.turns, "tokens": r.usage}


def _run_step(p, ep, state, step, cancel_event, force: bool = False) -> None:
    suite, model = state["suite"], "seedance-2.5"  # 旧状态模型回退
    if step <= 3:
        stage = STEPS[step - 1]["stage"]
        if suite == "muse":
            brief_file = p.resolve("输入/卖点.md")
            brief = brief_file.read_text(encoding="utf-8") if brief_file.exists() else ""
            out = nodes.create_stage_task(p, ep=ep, stage=stage, brief=brief,
                                          auto_next=False)
            tid = out["task"]["task_id"]
            state["task_ids"] = [tid]
            _save_state(p, ep, state)
            _wait_muse_tasks(p, ep, state, step, [tid], cancel_event,
                             label=f"{STEPS[step-1]['label']} Muse 任务")
        else:
            _run_text_stage_api(p, ep, stage, cancel_event)
        if not step_done(p, ep, step):
            raise AutoError(f"{STEPS[step-1]['label']}生成后产物仍为空，停住检查")
        return
    if step == 4:
        # 先预检商品图再建任何任务，避免失败时留下一批孤儿设定图任务
        blocker = _product_image_blocker(p, ep)
        if blocker:
            raise AutoError(blocker)
        out = pd_assets.generate_assets(p, ep, suite=suite, confirm=(suite != "muse"),
                                 force=force)
        bad = [r for r in out["results"] if r["status"] == "missing_product_image"]
        if bad:
            raise AutoError("产品图缺失：先在①上传商品图（产品图用原图不 AI 重画）")
        task_ids = [r["task_id"] for r in out["results"] if r.get("task_id")]
        if task_ids:
            state["task_ids"] = task_ids
            _save_state(p, ep, state)
            _wait_muse_tasks(p, ep, state, step, task_ids, cancel_event,
                             label="设定图 Muse 任务")
        if _cancelled(p, ep, cancel_event):
            raise _Cancelled()
        if not step_done(p, ep, 4):
            missing = [a["file"] for a in pd_assets.assets_status(p, ep)["missing"]]
            raise AutoError(f"设定图仍缺：{'、'.join(missing)}")
        return
    # ⑤ 视频生成 + 拼接
    res = _resolution(p, model)
    st = pd_video.segments_status(p, ep, model=model, resolution=res)
    if not st["segments"]:
        raise AutoError("还没有段提示词，无法生成视频")
    if st["errors"]:
        raise AutoError("段提示词格式校验未通过：" + "；".join(st["errors"][:5]))
    missing = [f"段{s['index']}缺{','.join(s['missing'])}"
               for s in st["segments"] if s["missing"]]
    if missing:
        raise AutoError("设定图未齐：" + "；".join(missing))
    # 过期/上游重生强制时全部段重新生成，不只补未选定段
    todo = list(st["segments"]) if force else \
        [s for s in st["segments"] if not s["selected"]]
    total = len(st["segments"])
    if suite == "muse":
        task_ids = []
        for s in todo:
            if _cancelled(p, ep, cancel_event):
                raise _Cancelled()
            out = pd_video.create_segment_muse_task(p, ep, s["index"])
            task_ids.append(out["task"]["task_id"])
        state["task_ids"] = task_ids
        _save_state(p, ep, state)
        if task_ids:
            _wait_muse_tasks(p, ep, state, step, task_ids, cancel_event,
                             label="段视频 Muse 任务")
        # Muse 确认只登记节点视频树；段版本表再登记选版，拼接才认
        tasks = {t["task_id"]: t for t in nodes.sync_muse_tasks(p, ep)}
        for s in todo:
            tid = next((t for t in task_ids
                        if (tasks.get(t, {}).get("node") or {}).get("id")
                        == f"SEG-{s['index']:02d}"), None)
            t = tasks.get(tid or "")
            target = (t or {}).get("target", {}).get("path", "")
            if target and (p.root / target).is_file():
                pd_video.register_segment_version(p, ep, s["index"], p.root / target,
                                            model="muse", cost=0.0, source="muse")
    else:
        # 并发10（与一键生成同口径）：完成一个补一个，提交错峰；
        # 取消/余额/熔断只停新提交，在途段完成登记后停住汇报。
        done_count = {"n": 0}
        first_error: list[str] = []
        progress_lock = threading.Lock()

        def _seg_worker(seg):
            with progress_lock:
                _set_step(p, ep, state, step, "running",
                          f"段 {seg['index']} 生成中（{model}，并发"
                          f"{video_concurrency.VIDEO_CONCURRENCY}，已完成 "
                          f"{total - len(todo) + done_count['n']}/{total}）")
            try:
                pd_video.run_segment_api(p, ep, seg["index"], model=model,
                                   resolution=res)
                return {"ok": True}
            except Exception as e:  # noqa: BLE001 汇总后停住汇报
                return {"ok": False, "error": str(e),
                        "transient": bool(getattr(e, "transient_submit", False)),
                        "balance": bool(getattr(e, "balance", False))
                        or provider_errors.is_balance_error(str(e))}

        def _seg_outcome(seg, outcome):
            done_count["n"] += 1
            if not outcome.get("ok"):
                if not first_error:
                    first_error.append(
                        f"段{seg['index']} 生成失败：{outcome.get('error', '')}")
                if not outcome.get("transient") and not outcome.get("balance"):
                    return "failed"  # 非瞬时失败停新提交（旧顺序口径）
            return ""

        result = video_concurrency.run_batch(
            todo, _seg_worker,
            should_stop=lambda: "cancelled"
            if _cancelled(p, ep, cancel_event) else "",
            on_outcome=_seg_outcome)
        if result["stopped_reason"] == "cancelled":
            raise _Cancelled()
        if first_error:
            raise AutoError(first_error[0] + (
                f"；剩余 {len(result['not_started'])} 段未提交未计费"
                if result["not_started"] else ""))
    st = pd_video.segments_status(p, ep, model=model, resolution=res)
    unselected = [s["index"] for s in st["segments"] if not s["selected"]]
    if unselected:
        raise AutoError(f"段 {unselected} 还没有选定版视频，停住检查")
    if _cancelled(p, ep, cancel_event):
        raise _Cancelled()
    _set_step(p, ep, state, step, "running", "全部段已选定，拼接成片中…")
    out = pd_video.splice_segments(p, ep)
    state["splice"] = out
    _save_state(p, ep, state)


def _run(p, ep, run_id, cancel_event) -> None:
    key = _key(p, ep)
    try:
        state = load_state(p, ep)
        if not state or state.get("id") != run_id:
            return
        forced = False
        for s in STEPS:
            step = s["step"]
            if step > state["target_step"]:
                continue
            if _cancelled(p, ep, cancel_event):
                raise _Cancelled()
            done = step_done(p, ep, step)
            stale = bool(done and step_stale(p, ep, step))
            if done and not stale and not forced:
                _set_step(p, ep, state, step, "skipped",
                          f"{s['label']}已完成且未过期，跳过")
                continue
            rerun = bool(done)
            for entry in state["steps"]:
                if entry["step"] == step:
                    entry["stale"] = stale
                    entry["rerun"] = rerun
            _set_step(p, ep, state, step, "running",
                      f"{s['label']}{'已过期，重新生成中…' if rerun else '生成中…'}")
            _run_step(p, ep, state, step, cancel_event,
                      force=bool(rerun or forced))
            _set_step(p, ep, state, step, "done",
                      f"{s['label']}{'已重新生成' if rerun else '完成'}")
            if step <= 3 or stale or forced:
                forced = True
        state["status"] = "done"
        state["finished_at"] = time.time()
        state["detail"] = (f"一键自动化完成：已跑到"
                           f"{STEPS[state['target_step']-1]['label']}"
                           + (f"，成片 {state['splice']['path']}"
                              if state.get("splice") else ""))
        _save_state(p, ep, state)
    except _Cancelled:
        state = load_state(p, ep) or {}
        state["status"] = "cancelled"
        state["finished_at"] = time.time()
        state["detail"] = "自动化已取消：后续步未推进，已完成步产物保留，可重新一键续跑"
        for s in state.get("steps", []):
            if s["status"] in ("pending", "running", "waiting"):
                s["status"] = "cancelled"
        _save_state(p, ep, state)
    except Exception as e:  # noqa: BLE001 失败落状态供面板显示与重试
        state = load_state(p, ep) or {}
        state["status"] = "failed"
        state["finished_at"] = time.time()
        state["error"] = f"{type(e).__name__}: {e}"
        state["detail"] = f"自动化停住：{e}（修正后点「继续自动化」重试该步）"
        for s in state.get("steps", []):
            if s["status"] in ("running", "waiting"):
                s["status"] = "failed"
                s["error"] = str(e)
        _save_state(p, ep, state)
    finally:
        with _META_LOCK:
            if (_RUNNING.get(key) or {}).get("id") == run_id:
                _RUNNING.pop(key, None)
