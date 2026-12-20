"""商品短剧时长口径层（架构拆分第 1 步自 product_drama.py 搬出，只搬不改）。

目标时长来源判定、段长范围/规划、平台秒数取整、段头时长不一致判定、
情绪语速基础、剧本逐场实测与预算分配。顶层只 import math/re；
model_spec / extract_script_dialogues 两处回引保留函数内延迟 import
防循环，分别待第 5 步 pd_video / 第 2 步 pd_segments 改指新模块。
product_drama.py 保留转发层 re-export 全部名字，调用方零改动。
"""
from __future__ import annotations

import math
import re


DEFAULT_TARGET_SECONDS = 600          # 默认目标时长 10 分钟
AD_WINDOW = (0.60, 0.70)              # 广告段落在全片 60%–70%


# ③段时长口径（2026-12-18 用户定版）：段时长由台词量+情绪语速+
# 动作反应决定，单段严格 5–28 秒内自由拉长/缩短，禁止默认12s锚定
# （API 上限 4–30 秒，留余量；模型上限更低时取交集）。
# SEGMENT_DEFAULT_SECONDS 仅作无逐镜时长旧文档的解析兜底与规划
# 估算中位值，不是生成指标；段数/总时长是台词的自然结果。
SEGMENT_DEFAULT_SECONDS = 12.0
SEGMENT_DURATION_MIN = 5.0
SEGMENT_DURATION_MAX = 28.0


def segment_duration_range(model: str) -> tuple[float, float]:
    """新生成单段时长范围：5–28 秒与模型 API 范围取交集。"""
    from .product_drama import model_spec  # 延迟 import 防循环（拆分第1步）
    spec = model_spec(model)
    return (max(SEGMENT_DURATION_MIN, float(spec["duration_min"])),
            min(SEGMENT_DURATION_MAX, float(spec["duration_max"])))


def plan_segments(target_seconds: float, model: str = "wan3",
                  segment_seconds: float | None = None) -> dict:
    """目标时长 → 段数估算区间（仅规划参考，不是生成硬指标）。

    段时长由台词量+情绪语速决定（5–28s 自由拉长/缩短，禁止
    默认12s锚定）；count 用中位段长估算并给出 count_range，
    完整性按台词全覆盖+无重复+段号完整判定，不按段数/总时长。
    """
    lo, hi = segment_duration_range(model)
    avg = float(segment_seconds or SEGMENT_DEFAULT_SECONDS)
    avg = min(max(avg, lo), hi)
    target = max(float(target_seconds or DEFAULT_TARGET_SECONDS), lo)
    count = max(1, math.ceil(target / avg))
    while target / count > hi:
        count += 1
    while count > 1 and target / count < lo:
        count -= 1
    base = round(target / count, 1)
    durations = [base] * count
    durations[-1] = round(target - base * (count - 1), 1)
    ad_start = math.floor(count * AD_WINDOW[0]) + 1
    ad_end = max(ad_start, math.ceil(count * AD_WINDOW[1]))
    return {"model": model, "target_seconds": target, "segment_seconds": avg,
            "count_range": [max(1, math.ceil(target / hi)),
                            max(1, math.ceil(target / lo))],
            "plan_note": "段数仅估算区间：段时长由台词量+情绪语速决定"
                         "（5–28s），不锚定12s，段数是结果不是指标",
            "average_seconds": round(target / count, 1),
            "duration_min": lo, "duration_max": hi,
            "count": count, "durations": durations,
            "ad_segment_range": [ad_start, ad_end],
            "total_seconds": round(sum(durations), 1)}


def platform_seconds(model: str, duration: float) -> float:
    """平台生成秒数：Ciyuan 实测向上取整到整秒成片（11.8→12.04s、
    14.5→15.04s，2026-12-16 两段真任务）；用户定口径小数一律向上
    取整作为生成与计费秒（13.5→14），提交 seconds 同步取整，
    不再出现标 13.5 生成 15 的错位。百炼/方舟 payload int(round)。"""
    from .product_drama import model_spec  # 延迟 import 防循环（拆分第1步）
    spec = model_spec(model)
    d = float(duration or 0)
    if spec["provider"] == "ciyuan":
        return float(math.ceil(d - 1e-9))
    if spec["provider"] in ("dashscope", "ark", "minimax"):
        return float(int(round(d)))
    return d


# 2026-12-19 用户实测：段头 1:05-1:20｜15s，用户把正文分镜改到
# 25-28s，⑤确认框仍按段头 15s 提交，后半分镜被压缩/丢弃。段头
# 秒数是提交参数，分镜最大结束秒是正文实际时长，两者必须比对：
# 分镜超时（>段头+0.5s）/段头起止跨度不符 = 硬拦不提交不扣费；
# 分镜未填满段头只警告（尾部无分镜，不丢内容）可人工放行。
# 恢复入口：一键同步段头（sync_segment_durations）按分镜最大
# 结束秒改段头秒数+起止、后续段顺延，正文台词不动。
DURATION_MISMATCH_TOLERANCE = 0.5
_HEADER_RANGE_TOKEN = re.compile(
    r"(\d+):(\d{1,2}(?:\.\d+)?)\s*[-–~]\s*(\d+):(\d{1,2}(?:\.\d+)?)")
_HEADER_PLACEHOLDER_RANGE = re.compile(
    r"(?:\d+|[xX]+):(?:\d{1,2}(?:\.\d+)?|[xX]+)\s*[-–~]\s*"
    r"(?:\d+|[xX]+):(?:\d{1,2}(?:\.\d+)?|[xX]+)")
_HEADER_DUR_TOKEN = re.compile(r"(?:约\s*)?(\d+(?:\.\d+)?)\s*s")


def _header_clock_parts(raw_title: str) -> tuple:
    """段头标题里的起止时间码与标注秒数（按｜分段整段匹配，
    防标题正文里的时间/秒数误认；整段匹配不到再回退旧正则）。"""
    start = end = header_dur = None
    for tok in re.split(r"[｜|]", raw_title or ""):
        tok = tok.strip()
        m = _HEADER_RANGE_TOKEN.fullmatch(tok)
        if m and start is None:
            start = int(m.group(1)) * 60 + float(m.group(2))
            end = int(m.group(3)) * 60 + float(m.group(4))
            continue
        m = _HEADER_DUR_TOKEN.fullmatch(tok)
        if m and header_dur is None:
            header_dur = float(m.group(1))
    if header_dur is None:
        m = re.search(r"[｜|]\s*(?:约\s*)?(\d+(?:\.\d+)?)\s*s\s*(?:[｜|]|$)",
                      raw_title or "")
        if m:
            header_dur = float(m.group(1))
    if start is None and header_dur is not None:
        m = _HEADER_RANGE_TOKEN.search(raw_title or "")
        if m:
            start = int(m.group(1)) * 60 + float(m.group(2))
            end = int(m.group(3)) * 60 + float(m.group(4))
    return start, end, header_dur


def segment_duration_mismatch(seg: dict) -> dict | None:
    """单段段头秒数/起止跨度 vs 分镜最大结束秒比对（容差 0.5s）。

    返回 None=一致或无段头标注（时长随分镜走，提交即分镜秒数）；
    否则 {kinds: overtime/span/underfill, blocking, header_seconds,
    shot_seconds, span_seconds, message}。message 明示段号+段头
    秒数+分镜最大秒数+恢复入口，③横幅/上传预览/⑤拦截共用。"""
    header = seg.get("header_duration")
    shot = float(seg.get("shot_max_end") or 0)
    span = seg.get("header_span")
    if not shot or (header is None and span is None):
        return None
    if header is None:
        # 段头只有起止跨度无秒数：跨度即段头标注时长口径，
        # 与分镜不符同样拦截，同步时补秒数 token
        header = float(span)
        kinds = ["span"] if abs(shot - header) \
            > DURATION_MISMATCH_TOLERANCE else []
    else:
        header = float(header)
        kinds = []
        if shot > header + DURATION_MISMATCH_TOLERANCE:
            kinds.append("overtime")
        elif shot < header - DURATION_MISMATCH_TOLERANCE:
            kinds.append("underfill")
        if span is not None and abs(float(span) - header) \
                > DURATION_MISMATCH_TOLERANCE:
            kinds.append("span")
    if not kinds:
        return None
    label = seg.get("label") or f"段{seg.get('index')}"
    blocking = "overtime" in kinds or "span" in kinds
    parts = [f"{label} 分镜时长与段头不一致：段头{header:g}s、"
             f"分镜最大结束{shot:g}s"]
    if span is not None:
        parts.append(f"段头起止跨度{float(span):g}s")
    msg = "、".join(parts) + "。"
    if "overtime" in kinds:
        msg += (f"分镜超时{shot - header:g}s：按段头{header:g}s提交会"
                "压缩/丢弃后半分镜，⑤已拦截不提交不扣费；")
        if shot > SEGMENT_DURATION_MAX:
            msg += (f"分镜已超单段上限{SEGMENT_DURATION_MAX:g}s，"
                    "同步段头也不能截断，请回③拆段后再生成")
        else:
            msg += ("回③点「一键同步段头」按分镜秒数改段头"
                    "（后续段起止顺延、正文不动），或改短分镜后再生成")
    elif "span" in kinds:
        msg += ("段头起止跨度与段头秒数不符，⑤已拦截不提交不扣费；"
                "回③点「一键同步段头」按分镜秒数重排起止后再生成")
    else:
        msg += (f"分镜未填满段头（尾部约{header - shot:g}s无分镜），"
                "仅警告不拦生成；可回③一键同步段头缩到分镜秒数，"
                "或补尾镜填满")
    return {"index": seg.get("index"), "label": label, "kinds": kinds,
            "blocking": blocking, "header_seconds": header,
            "shot_seconds": shot,
            "span_seconds": float(span) if span is not None else None,
            "message": msg}


def duration_mismatch_report(parsed: dict) -> list[dict]:
    """全文档段头/分镜时长不一致清单（③横幅/上传预览/⑤共用）。"""
    out = []
    for s in parsed.get("segments") or []:
        mm = s.get("duration_mismatch") or segment_duration_mismatch(s)
        if mm:
            out.append(mm)
    return out


def _seg_mismatch_of(segments: list, index: int) -> dict | None:
    seg = next((s for s in segments
                if s.get("declared_index") == index), None) \
        or next((s for s in segments if s.get("index") == index), None)
    return (seg or {}).get("duration_mismatch")


def _duration_block_reason(seg: dict) -> str:
    """⑤硬拦文案：分镜超时/跨度不符才拦，未填满警告放行。"""
    mm = (seg or {}).get("duration_mismatch") \
        or segment_duration_mismatch(seg or {})
    return mm["message"] if mm and mm["blocking"] else ""


# ------------------------------------------------------------ 台词完整/语速/重复校验
# 2026-12-18 用户定版：③台词必须逐句完整、时长由台词量+情绪语速决定，
# 禁止为凑总时长拖慢/压缩语速、禁止复制已有段凑数、禁止默认12s锚定。
# 语速分档（字/秒，含句内自然换气；句末停顿另加）：
SPEECH_RATES = {
    "平静叙事": 5.6, "喜悦轻快": 6.2, "急促怒斥": 6.0,
    "悲伤哽咽": 4.6, "迟疑沉思": 4.8, "口播带货": 6.0,
}
_EMOTION_KEYWORDS = [
    ("悲伤哽咽", ("悲伤", "哽咽", "哭", "含泪", "眼眶红", "声音发抖",
                  "发颤", "低语", "轻声", "压低声音", "声音放轻", "哽")),
    ("急促怒斥", ("怒", "喊", "吼", "急促", "催促", "厉声", "呵斥",
                  "质问", "激动地喊")),
    ("喜悦轻快", ("喜悦", "笑着", "笑", "高兴", "轻快", "兴奋", "开心")),
    ("迟疑沉思", ("迟疑", "沉思", "犹豫", "停顿", "沉默", "想了想",
                  "缓缓", "慢慢说")),
    ("口播带货", ("口播", "对镜头", "家人们", "朋友们", "赶紧拍",
                  "左下角")),
]


def dialogue_emotion(text: str) -> str:
    """情绪标注/语气词 → 语速档；无标注按平静叙事（校验时明示）。"""
    t = str(text or "")
    m = re.search(r"情绪\s*[:：]\s*([^\s，。；;）)]+)", t)
    if m:
        for name in SPEECH_RATES:
            if name[:2] in m.group(1) or m.group(1)[:2] in name:
                return name
    for name, kws in _EMOTION_KEYWORDS:
        if any(k in t for k in kws):
            return name
    return "平静叙事"


def _line_speech_seconds(line: dict) -> float:
    return len(line.get("normalized") or "") / SPEECH_RATES[
        line.get("emotion") or "平静叙事"] + 0.3


def _duration_range_block_reason(seg: dict) -> str:
    """⑤硬拦文案：单段不在 5–28s 不提交不扣费（API 4–30 也不
    放行 29/30s，生成口径就是 5–28，恢复入口回③拆分）。"""
    dur = float((seg or {}).get("duration") or 0)
    if SEGMENT_DURATION_MIN <= dur <= SEGMENT_DURATION_MAX:
        return ""
    label = (seg or {}).get("label") or f"段{(seg or {}).get('index')}"
    return (f"{label} 段时长 {dur:g}s 不在单段 "
            f"{SEGMENT_DURATION_MIN:g}–{SEGMENT_DURATION_MAX:g}s 范围，"
            "⑤已拦截不提交不扣费；回③点「拆分超限段」按分镜边界"
            "拆分（台词逐字保留）后再生成，禁止截断时长/压缩台词")


def _fmt_header_clock(sec: float) -> str:
    """段头起止时间码：整数秒 m:ss，小数秒保留一位（11.8s 段
    累计起止不四舍五入成整秒，防跨度被改出 >0.5s 误差）。"""
    sec = round(max(0.0, float(sec)), 1)
    m, s = int(sec // 60), round(sec - int(sec // 60) * 60, 1)
    return f"{m}:{int(s):02d}" if s == int(s) else f"{m}:{s:04.1f}"


def _script_annotated_seconds(script_text: str) -> float:
    """剧本标注时长：只认本剧标注，不读改编说明里的原作时长。"""
    head = (script_text or "")[:6000]
    m = re.search(r"(\d{1,2})分(\d{2})秒[^\n]{0,24}(?:短剧|剧本)", head)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))
    m = re.search(r"时长压到\s*\*{0,2}(\d{1,2}):(\d{2})", head)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))
    for line in head.splitlines():
        if "总时长" in line and line.strip().startswith("|"):
            times = re.findall(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", line)
            if times:
                h, mi, sec = times[-1]
                return (int(h) * 3600 + int(mi) * 60 + int(sec)) if sec else int(h) * 60 + int(mi)
    for line in head.splitlines():
        if "原作" in line:
            continue
        m = re.search(r"(?:总时长|全剧时长|目标时长)[^0-9]{0,6}(\d{1,2}):(\d{2})(?::(\d{2}))?", line)
        if m:
            if m.group(3):
                return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
            return int(m.group(1)) * 60 + int(m.group(2))
    return 0


def effective_target_seconds(cfg: dict, script_text: str | None = None) -> dict:
    """时长口径：手动填写 > 参考视频实际 > 剧本标注/台词估算 > 系统默认。

    手动值默认空：新建/①留空不存手动值，自动按上传实际时长；
    手动填了才覆盖实际并明示。无手动标记的旧 target_seconds 多为
    旧版默认600（如团2），不算手动填写，不得覆盖上传剧本/参考视频
    实际时长（2026-12-19 用户定：以上传剧本为准）；只有
    target_seconds_manual=True 的明确填写才覆盖。灵感原创未填用
    系统默认约10分钟。
    """
    from .product_drama import extract_script_dialogues  # 延迟 import 防循环（拆分第1步）
    cfg = cfg or {}
    manual = float(cfg.get("target_seconds") or 0)
    has_manual = manual > 0 and cfg.get("target_seconds_manual") is True
    ref = cfg.get("reference") if isinstance(cfg.get("reference"), dict) else {}
    actual, src, label = 0.0, "", ""
    if ref.get("duration"):
        actual = float(ref["duration"])
        src, label = "reference", f"按参考视频实际时长 {actual:.0f}s"
    elif script_text:
        annotated = _script_annotated_seconds(script_text)
        if annotated:
            actual = float(annotated)
            src, label = "script_annotated", f"按上传剧本标注时长 {actual:.0f}s"
        else:
            lines = extract_script_dialogues(script_text)
            chars = sum(len(x["normalized"]) for x in lines)
            if chars >= 200:
                actual = round(chars / SPEECH_RATES["平静叙事"] * 1.35)
                src = "script_estimated"
                label = (f"按剧本台词量估算约{actual:.0f}s"
                         f"（{chars}字÷5.6字/秒×1.35动作反应，估算）")
    if has_manual:
        warn = ""
        if actual and abs(manual - actual) / actual > 0.1:
            warn = (f"手动设定{manual:.0f}s与实际约{actual:.0f}s不一致，"
                    "按手动设定为准（压缩/扩写指令）；清空手动时长即回实际来源")
        return {"seconds": manual, "source": "manual",
                "label": f"按手动设定时长 {manual:.0f}s（创建/页面手动填写，覆盖实际）",
                "configured": manual, "warning": warn}
    # 修改意见明示时长（最高优先级硬约束，如「控制在11分钟左右」）：
    # 手动字段留空时以意见为准，不回落原剧本标注（16分15秒）或默认600，
    # 否则简报/完整性/轮次缩放全按错目标走（2026-12-19 山珍海味）
    _instr = str(cfg.get("instruction") or "")
    _im = re.search(r"(?:控制在|总时长|全片|时长|剧情)[^。；\n]{0,16}?"
                    r"(\d+(?:\.\d+)?)\s*分钟", _instr) or \
        re.search(r"(\d+(?:\.\d+)?)\s*分钟左右", _instr)
    if _im:
        _sec = float(_im.group(1)) * 60
        _warn = ""
        if actual and abs(_sec - actual) / actual > 0.1:
            _warn = (f"修改意见要求约{_sec:.0f}s，与实际/标注约{actual:.0f}s"
                     "不一致，按修改意见压缩/扩写")
        return {"seconds": _sec, "source": "instruction",
                "label": f"按修改意见时长约{_im.group(1)}分钟（{_sec:.0f}s）",
                "configured": 0, "warning": _warn}
    if actual:
        return {"seconds": float(actual), "source": src, "label": label,
                "configured": 0, "warning": ""}
    return {"seconds": float(DEFAULT_TARGET_SECONDS), "source": "default",
            "label": (f"未填手动时长且无上传实际时长，"
                      f"按系统默认约10分钟 {DEFAULT_TARGET_SECONDS}s（灵感原创）"),
            "configured": 0, "warning": ""}


def _fmt_clock(sec: float) -> str:
    sec = max(0, int(round(sec)))
    return f"{sec // 60:02d}:{sec % 60:02d}"


SCRIPT_DURATION_TOLERANCE = 0.10
COMPRESSION_CONFIRM_RATIO = 0.30
_SCENE_HEAD_FULL = re.compile(
    r"(?m)^#{1,4}\s*(?:第\s*(\d+)\s*场|场\s*(\d+))\b[^\n]*")
_CLOCK_RANGE = re.compile(
    r"(\d+)[:：](\d{2}(?:\.\d+)?)\s*[–—-]\s*(\d+)[:：](\d{2}(?:\.\d+)?)")


def _clock_seconds(minutes: str, seconds: str) -> float:
    return int(minutes) * 60 + float(seconds)


def script_scene_blocks(text: str) -> list[dict]:
    """正文逐场实测：标题/起止跨度/段落秒数/台词字数与语速估算。

    只认场标题之后的正文块——页眉/梗概/植入说明里的自报时长与
    规划时间码不进实测（模型自报不能冒充系统校验结果）。
    估算时长/场 = max(段落秒数合计, 场标题跨度,
    台词说话时长×1.2动作反应)；无段落无跨度时台词×1.35。
    台词说话时长 = Σ(字数/情绪语速 + 句末停顿0.3s)。
    """
    from .product_drama import extract_script_dialogues  # 延迟 import 防循环（拆分第1步）
    text = text or ""
    heads = list(_SCENE_HEAD_FULL.finditer(text))
    out = []
    for i, m in enumerate(heads):
        block = text[m.start():(heads[i + 1].start()
                                if i + 1 < len(heads) else len(text))]
        title = m.group(0).strip().lstrip("#").strip()
        rng = _CLOCK_RANGE.search(title)
        start = _clock_seconds(rng.group(1), rng.group(2)) if rng else None
        end = _clock_seconds(rng.group(3), rng.group(4)) if rng else None
        span = round(end - start, 1) if start is not None \
            and end is not None and end > start else 0.0
        paras = re.findall(r"【段落\s*\d+\s*[｜|]\s*([\d.]+)\s*s", block)
        paras += re.findall(r"【段落\s*([\d.]+)\s*s", block)
        para_s = round(sum(float(x) for x in paras), 1)
        dialogues = extract_script_dialogues(block)
        chars = sum(len(d["normalized"]) for d in dialogues)
        speak = round(sum(len(d["normalized"])
                          / SPEECH_RATES[d["emotion"]] + 0.3
                          for d in dialogues), 1)
        if para_s or span:
            est = max(para_s, span, round(speak * 1.2, 1))
        else:
            est = round(speak * 1.35, 1)
        out.append({
            "scene": int(m.group(1) or m.group(2)), "title": title,
            "start": start, "end": end, "span_seconds": span,
            "paragraph_count": len(paras), "paragraph_seconds": para_s,
            "dialogue_lines": len(dialogues), "dialogue_chars": chars,
            "speak_seconds": speak,
            "action_seconds": round(max(0.0, est - speak), 1),
            "estimated_seconds": round(est, 1),
            "has_ad": "【广告植入】" in block,
            "has_setup": "【铺垫】" in block,
        })
    return out


def script_header_claimed_seconds(text: str) -> float:
    """页眉模型自报时长（目标时长行/全片合计），无自报返回0。

    只用于与正文实测对照打回，永不作为完成判定依据。
    """
    head = (text or "")[:4000]
    for line in head.splitlines():
        if "目标时长" not in line:
            continue
        m = re.search(r"全场合计\s*(\d+(?:\.\d+)?)\s*s", line) or \
            re.search(r"目标时长\**\s*[：:]\s*(\d+(?:\.\d+)?)\s*秒", line)
        if m:
            return float(m.group(1))
        rng = _CLOCK_RANGE.search(line)
        if rng:
            return _clock_seconds(rng.group(3), rng.group(4)) - \
                _clock_seconds(rng.group(1), rng.group(2))
    return 0.0


def original_script_seconds(orig_text: str) -> float:
    """①原剧本时长：标注 > 场标题末时间码 > 正文估算。"""
    annotated = _script_annotated_seconds(orig_text or "")
    if annotated:
        return float(annotated)
    blocks = script_scene_blocks(orig_text or "")
    ends = [b["end"] for b in blocks if b["end"]]
    if ends:
        return float(max(ends))
    return round(sum(b["estimated_seconds"] for b in blocks), 1)


def allocate_scene_budgets(orig_text: str, target_seconds: float) -> dict:
    """按①各场时长权重把目标时长分配到每场，合计严格=目标。

    广告场：①含【广告植入】的场优先；没有则取预算时间轴上跨过
    65%位置的场为广告场（指令要求广告落60%–70%）。权重取①场跨度
    （无跨度取估算），等比缩放保持相对位置；取整余数落末场。
    """
    target = float(target_seconds or 0)
    blocks = script_scene_blocks(orig_text or "")
    window = [round(target * AD_WINDOW[0], 1),
              round(target * AD_WINDOW[1], 1)]
    if not blocks or target <= 0:
        return {"target_seconds": target, "scenes": [],
                "total_budget": 0.0, "ad_scene": None,
                "ad_window_seconds": window}
    weights = [b["span_seconds"] or b["estimated_seconds"] or 1.0
               for b in blocks]
    total_w = sum(weights) or 1.0
    budgets = [round(target * w / total_w) for w in weights]
    budgets[-1] += int(round(target)) - sum(budgets)
    scenes, cursor = [], 0.0
    for b, budget in zip(blocks, budgets):
        clean = _CLOCK_RANGE.sub("", re.sub(
            r"^(?:第\s*\d+\s*场|场\s*\d+)\s*[｜|:：]?\s*", "",
            b["title"])).strip(" ｜|")
        scenes.append({
            "scene": b["scene"], "title": clean,
            "original_seconds": round(
                b["span_seconds"] or b["estimated_seconds"], 1),
            "budget_seconds": float(budget),
            "budget_start": round(cursor, 1),
            "budget_end": round(cursor + budget, 1),
            "has_ad": b["has_ad"]})
        cursor += budget
    ad_scene = next((s["scene"] for s in scenes if s["has_ad"]), None)
    if ad_scene is None:
        # 广告场取预算起点最接近65%且落在55%–70%的场（长场跨过
        # 65%点不算广告场起点，如山珍海味场8跨点但广告在场9，
        # 预算起点432s=65%正落60%–70%窗口）
        cand = [s for s in scenes
                if 0.55 <= s["budget_start"] / target <= 0.70]
        if cand:
            ad_scene = min(cand, key=lambda s: abs(
                s["budget_start"] / target - 0.65))["scene"]
        else:
            mid = target * 0.65
            ad_scene = next((s["scene"] for s in scenes
                             if s["budget_start"] <= mid < s["budget_end"]),
                            scenes[-1]["scene"])
    return {"target_seconds": target, "scenes": scenes,
            "total_budget": float(sum(budgets)), "ad_scene": ad_scene,
            "ad_window_seconds": window}
