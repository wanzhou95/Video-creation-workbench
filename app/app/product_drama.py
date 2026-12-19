"""商品短剧工作室（2026-12-14 重构）：约 10 分钟故事性短剧 + 产品广告植入。

五步流程：①剧本来源（参考视频解析/灵感）→ ②商品植入改剧本 →
③按目标模型生成段提示词 → ④设定图 → ⑤逐段视频生成。

本模块是纯逻辑层：模型注册表、段提示词解析/校验、素材提取、段数规划、
参考视频解析（ffprobe/ffmpeg）、段生产 payload 与价格预览。
计费纪律与全站一致：预览不扣费，真实调用必须 confirm=true；
密钥只从 settings（.env）读，绝不落盘/进日志。
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import re
import shutil
import subprocess
import threading
import tempfile
import time
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from . import provider_errors, video_concurrency

# ---------------------------------------------------------------- 模型注册表
# 参数/计价来源：2026-12-14 官方文档核实（百炼 Wan3/HappyWan、火山方舟 Seedance）。
# Seedance 按 token 计费，price_per_second 为官方公式换算估算值（16:9、输入不含视频），
# 预览时必须标注「估算」。
VIDEO_MODELS: dict[str, dict] = {
    "wan3": {
        "label": "Wan3.0（万相）", "provider": "dashscope",
        "model_id": "wan3.0-video", "prime_model_id": "wan3.0-video-prime",
        "duration_min": 2, "duration_max": 30, "segment_seconds": 12,
        "ref_image_max": 10, "ref_video_max": 5, "ref_audio_max": 5,
        "ref_word": "图", "native_audio": True,
        "resolutions": ["480P", "720P", "1080P"],
        "price_per_second": {"480P": 0.3, "720P": 0.6, "1080P": 1.2},
        "price_estimated": False, "return_last_frame": False,
    },
    "happywan": {
        "label": "HappyWan", "provider": "dashscope",
        "model_id": "happywan", "prime_model_id": "happywan-prime",
        "duration_min": 2, "duration_max": 45, "segment_seconds": 12,
        "ref_image_max": 50, "ref_video_max": 5, "ref_audio_max": 5, "ref_word": "图", "native_audio": True,
        "resolutions": ["480P", "720P", "1080P"],
        "price_per_second": {"480P": 0.3, "720P": 0.6, "1080P": 1.2},
        "price_estimated": False, "return_last_frame": True,
    },
    "seedance": {
        "label": "Seedance 2.0（火山方舟）", "provider": "ark",
        "model_id": "doubao-seedance-2-0-260128", "prime_model_id": "",
        "duration_min": 4, "duration_max": 15, "segment_seconds": 12,
        "ref_image_max": 9, "ref_video_max": 5, "ref_audio_max": 5, "ref_word": "图片", "native_audio": True,
        "resolutions": ["480P", "720P", "1080P"],
        "price_per_second": {"480P": 0.46, "720P": 0.99, "1080P": 2.48},
        "price_estimated": True, "return_last_frame": True,
    },
    "h3": {
        "label": "MiniMax H3", "provider": "minimax",
        "model_id": "MiniMax-H3", "prime_model_id": "",
        "duration_min": 4, "duration_max": 15, "segment_seconds": 12,
        "ref_image_max": 1, "ref_video_max": 0, "ref_audio_max": 0, "ref_word": "图", "native_audio": True,
        "resolutions": ["480P", "720P", "1080P"],
        # H3 仅文生/首帧（能力矩阵已确认），段生产只挂图1场景首帧；
        # 单价按 media 登记值（Lite 480P 0.16 / H3 0.50）估算，预览标注估算。
        "price_per_second": {"480P": 0.16, "720P": 0.5, "1080P": 0.5},
        "price_estimated": True, "return_last_frame": False,
    },
    # Seedance 2.5 来源=Ciyuan 平台 FY-seedance2.5-flash（2026-12-15 用户决定，
    # 方舟账号未开通）：4–30s、仅 480p/720p、参考图≤10、积分/秒 0.18/0.31
    # （1 积分≈1 元；小数时长向上取整秒生成/计费，失败自动退）。
    "seedance-2.5": {
        "label": "Seedance 2.5（Ciyuan）", "provider": "ciyuan",
        "model_id": "FY-seedance2.5-flash", "prime_model_id": "",
        "duration_min": 4, "duration_max": 30, "segment_seconds": 12,
        "ref_image_max": 10, "ref_video_max": 5, "ref_audio_max": 5, "ref_word": "图片", "native_audio": True,
        "resolutions": ["480P", "720P"], "default_resolution": "480P",
        "price_per_second": {"480P": 0.18, "720P": 0.31},
        "price_estimated": False, "return_last_frame": False,
        "price_note": "Ciyuan 积分≈元，按秒扣积分（失败自动退）",
    },
}

DEFAULT_TARGET_SECONDS = 600          # 默认目标时长 10 分钟
AD_WINDOW = (0.60, 0.70)              # 广告段落在全片 60%–70%
UNIVERSAL_NEGATIVE = (
    "No face distortion, no face swapping, no extra fingers, no twisted limbs, "
    "no clipping artifacts, no subtitles, no watermark, no brand logos, "
    "no text in frame, no low clarity, no noise, no childish cartoon look, "
    "no game-CG look, no exaggerated expressions, no slow motion, "
    "no character position changes, no costume changes, no scale drift, "
    "no modern objects in period scenes, no wrong-era props"
)

# ③段时长口径（2026-12-18 用户定版）：段时长由台词量+情绪语速+
# 动作反应决定，单段严格 5–28 秒内自由拉长/缩短，禁止默认12s锚定
# （API 上限 4–30 秒，留余量；模型上限更低时取交集）。
# SEGMENT_DEFAULT_SECONDS 仅作无逐镜时长旧文档的解析兜底与规划
# 估算中位值，不是生成指标；段数/总时长是台词的自然结果。
SEGMENT_DEFAULT_SECONDS = 12.0
SEGMENT_DURATION_MIN = 5.0
SEGMENT_DURATION_MAX = 28.0
SEGMENT_NEGATIVE_CN = (
    "不要字幕、水印、logo、品牌字样、变脸、多指、肢体扭曲、"
    "人物换装、场景跳变、慢动作、多余文字"
)
# ③参考素材硬上限（2026-12-17 用户按接口截图定）：单段图片≤10、
# 视频≤5、音频≤5，生成时就限制，不能等视频接口报错。模型上限
# 更低时取交集（Seedance 2.0 图片 9、H3 首帧 1）；HappyWan 接口
# 虽支持 50 张，③口径仍封顶 10 张保生成稳定。
REF_IMAGE_HARD_MAX = 10
REF_VIDEO_HARD_MAX = 5
REF_AUDIO_HARD_MAX = 5
LOOK_TAGS = ("童年", "少年", "青年", "中年", "老年", "伪装",
             "前期", "后期", "初期", "中期", "末期",
             "十年前", "多年后", "长大后", "现在", "过去", "当年")


def ref_limits(model: str) -> dict:
    """单段参考素材上限：③硬上限与模型接口上限取交集。"""
    spec = model_spec(model)
    return {"image": min(REF_IMAGE_HARD_MAX, int(spec["ref_image_max"])),
            "video": min(REF_VIDEO_HARD_MAX,
                         int(spec.get("ref_video_max", REF_VIDEO_HARD_MAX))),
            "audio": min(REF_AUDIO_HARD_MAX,
                         int(spec.get("ref_audio_max", REF_AUDIO_HARD_MAX)))}


def prompt_with_negatives(prompt: str, universal: str = "") -> str:
    """⑤提交提示词必带负向：段内已有「负向：」行原样保留；
    缺失（旧文档）自动补中文每段负向，再拼文首英文通用负向。"""
    full = (prompt or "").strip()
    if not re.search(r"(?m)^\s*负向(?:清单)?\s*[:：]", full):
        full += f"\n负向：{SEGMENT_NEGATIVE_CN}"
    if universal and universal not in full:
        full += f"\n负向清单：{universal}"
    return full


def model_spec(model: str) -> dict:
    spec = VIDEO_MODELS.get((model or "").strip().lower())
    if not spec:
        raise ValueError(f"未知目标视频模型: {model}（可用: {', '.join(VIDEO_MODELS)}）")
    return spec


def segment_duration_range(model: str) -> tuple[float, float]:
    """新生成单段时长范围：5–28 秒与模型 API 范围取交集。"""
    spec = model_spec(model)
    return (max(SEGMENT_DURATION_MIN, float(spec["duration_min"])),
            min(SEGMENT_DURATION_MAX, float(spec["duration_max"])))


def default_resolution(model: str) -> str:
    """模型默认分辨率：Seedance 2.5 默认 480P 省积分，其余 720P。"""
    spec = model_spec(model)
    res = str(spec.get("default_resolution") or "720P").upper()
    return res if res in spec["resolutions"] else spec["resolutions"][0]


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
    spec = model_spec(model)
    d = float(duration or 0)
    if spec["provider"] == "ciyuan":
        return float(math.ceil(d - 1e-9))
    if spec["provider"] in ("dashscope", "ark", "minimax"):
        return float(int(round(d)))
    return d


def segment_price(model: str, duration: float,
                  resolution: str | None = None) -> dict:
    spec = model_spec(model)
    res = (resolution or default_resolution(model)).upper()
    unit = spec["price_per_second"].get(res)
    if unit is None:
        raise ValueError(f"{spec['label']} 不支持分辨率 {resolution}（可用: {spec['resolutions']}）")
    plat = platform_seconds(model, duration)
    billed = plat if spec["provider"] == "ciyuan" else float(duration)
    raw = unit * billed
    # Ciyuan 按秒×单价向上取整到 0.01 积分；其余模型四舍五入到分
    cost = math.ceil(raw * 100 - 1e-9) / 100 if spec["provider"] == "ciyuan" \
        else round(raw, 2)
    note = ""
    if spec["provider"] == "ciyuan" and plat != float(duration):
        note = f"原{duration}s→按{plat:g}s生成/计费"
    return {"model": model, "resolution": res, "duration": duration,
            "platform_seconds": plat, "billed_seconds": billed,
            "duration_note": note,
            "unit_price_per_second": unit, "cost": cost,
            "estimated": spec["price_estimated"],
            "price_note": spec.get("price_note", "")}


# ------------------------------------------------------------ 段提示词格式
# 两种标题格式都兼容：
# ① 生成格式：## 段 1｜场 1｜场景名 · 本段标题
# ② 场/段层级格式（用户外部文件，如《掀桌》订婚宴规格版）：
#    ## 场 1｜麻将室（场标题=场景上下文，场号可不连续）
#    ### 段 1｜掀桌 / ### 段 16 上｜唯一继承人 / ### 段 16 下｜…
# ③ 纯文本粘贴格式（2026-12-16 用户实测）：无 Markdown 井号，
# 「场 1｜麻将室」+「段 1｜掀桌」/「段 6：护母」，上传素材无星号
# 无反引号「上传素材：图 1 = S01、图 2 = C01」，正文无代码块，
# 带网页复制残留的 TEXT/复制 标记行。井号与分隔符都可选，
# 但段号后必须跟分隔符+标题，避免误认正文里的「段 18、26…」。
# 段号后可带括号备注（续写模型常写「段31（补写场11结尾·…）｜
# 场11｜…｜11:xx–11:xx｜22s」）：旧正则要求段号后紧跟分隔符，
# 整行不认、段被静默并入上一段，横幅只报未解析标题
# （2026-12-19 山珍海味段31/32）。括号备注可选，组号不变。
_SEG_HEAD = re.compile(
    r"^(?:#{2,3}\s*)?段\s*(\d+)\s*(上|下)?"
    r"(?:\s*[（(][^）)]*[）)])?\s*[｜|:：]\s*"
    r"(?:场\s*(\d+)\s*[｜|:：]\s*)?(.+?)\s*$", re.M)
_PD_SCENE_HEAD = re.compile(
    r"^(?:##\s*)?场\s*(\d+)\s*[｜|:：]\s*(.+?)\s*$", re.M)
# 上传行兼容外部文件写法「**上传素材（按顺序）**：@图片1 = …」
# （2026-12-18 丝瓜抹布上传③：括号限定语让整行匹配失败，56 段
# uploads 全空、④清单为零、165 处假漏挂）。括号限定语可选，
# 「上传素材清单」同认；冒号仍必需，防正文提及误认。
_UPLOAD_LINE = re.compile(
    r"^\**上传素材(?:清单)?(?:\s*[（(][^）)]*[）)])?\**\s*[:：]\s*(.+)$",
    re.M)
# 上传素材两种写法：图1=`01_小林.jpg`（小林）/ 图 1 = `S01`（编码素材，
# 无括号名无扩展名，名字从代码块「图2（张佳琳）」引用里取）
_UPLOAD_ITEM = re.compile(
    r"(?:图|图片)\s*(\d+)\s*=\s*`?([^\s`、，,（(]+)`?"
    r"\s*(?:[（(]([^）)]*)[）)])?")
_SHOT_LINE = re.compile(r"分镜\s*(\d+)\s*[（(]\s*([\d.]+)\s*[-–~]\s*([\d.]+)\s*(?:s|秒)\s*[）)]\s*[:：]\s*(.*)")
# ④ 裸段标题格式（2026-12-16 用户实测）：单独一行「段1」，随后
# 「场景：…」「人物：…」「站位：…」「参考图：场景【04_店堂】｜
# 角色【林挽清_果坊、林父】」「镜号1（2.5s）：…」共 N 镜。
# 整行仅段号±上/下才算标题，防正文「段1里他说…」误匹配。
_SEG_HEAD_BARE = re.compile(r"^段\s*(\d+)\s*(上|下)?\s*$", re.M)
# ⑤ 小节标题格式（2026-12-16 用户实测）：「小节32　（约13.5s ·
# 4:53–7:29）」全角空格+约时长+时间范围，随后同裸段的场景/人物/
# 站位/参考图/镜号行；小节号可从任意号起（节选文档 32–52）。
_SEG_HEAD_XIAOJIE = re.compile(
    r"^(?:#{2,3}\s*)?小节\s*(\d+)\s*(上|下)?"
    r"(?:\s*[｜|:：]\s*([^（(\n]+?))?"
    r"(?:\s*[（(]\s*约?\s*([\d.]+)\s*s[^）)]*[）)])?\s*$", re.M)
_MIRROR_SHOT = re.compile(
    r"镜号\s*(\d+)\s*[（(]\s*([\d.]+)\s*s\s*[）)]\s*[:：]\s*(.*)")
_REF_LINE = re.compile(r"^参考图\s*[:：]\s*(.+)$", re.M)
_REF_GROUP = re.compile(r"(场景|角色|人物|道具|产品)\s*【([^】]+)】")
_CODE_BLOCK = re.compile(r"```[^\n]*\n(.*?)```", re.S)
_IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")
_LOOK_SUFFIX = LOOK_TAGS
SEGMENT_FORMAT_HINT = (
    "支持段标题格式：「## 段 N｜场 M｜场景 · 标题」、"
    "「## 场 M｜场景名」+「### 段 N｜标题」，或纯文本粘贴格式"
    "「场 M｜场景名」+「段 N｜标题」（段 N 上/下亦可），或单独一行"
    "「段N」+场景/人物/参考图/镜号行，或「小节N（约Xs）」+"
    "场景/人物/参考图/镜号行")


def _segment_parse_diagnosis(text: str) -> str:
    """0 段时指出最接近的段标记行与缺什么，不只列格式模板。"""
    near = []
    for no, line in enumerate((text or "").splitlines(), 1):
        t = line.strip()
        if t and re.search(r"段\s*\d+|第\s*\d+\s*段|小节\s*\d+|场\s*\d+|"
                           r"上传素材|分镜\s*\d+|镜号\s*\d+", t):
            near.append(f"第{no}行「{t[:50]}」")
        if len(near) >= 3:
            break
    if not near:
        return ("全文没找到段/场/上传素材/分镜标记，缺段标题行，"
                "如单独一行「段 1｜本段标题」")
    return ("最接近的标记：" + "；".join(near) +
            "。段标题需单独一行且段号后跟分隔符与标题，"
            "如「段 1｜掀桌」「## 段 1｜场 1｜场景 · 标题」，"
            "或单独一行「段N」「小节N（约Xs）」后跟场景/镜号行")


def _clean_upload_name(name: str) -> str:
    """上传清单括号名清洗：外部文件常写嵌套括号描述
    「（沈知夏（十年前：…））」「（周记面馆（十年前，雨夜））」，
    括号正则只能截到第一个右括号，名字会带一串描述、匹配不到
    人物表。取第一个括号/分号/逗号/冒号前的本体名。"""
    t = re.split(r"[（(；;，,：:]", str(name or ""), maxsplit=1)[0]
    return t.strip(" *、")


def _upload_name_from_prompt(prompt: str, n: int) -> str:
    """编码素材无括号名时，从代码块「图N（名字）」引用取素材名。"""
    m = re.search(r"(?:图|图片)\s*" + str(n) + r"\s*[（(]([^）)]+)[）)]",
                  prompt or "")
    return _clean_upload_name(m.group(1)) if m else ""


# ------------------------------------------------------------ 段头/分镜时长一致性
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


_PRICE_PITCH_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:元|块钱|块|包|袋|盒|瓶|斤)"
    r"|\d+\.\d+|包邮|下单|链接|六包|整整十|到手价|原价")


def _is_price_pitch_scene(file: str, name: str = "") -> bool:
    """场景文件名/名把产品价格话术当场景名（s9_山珍海味_9.9六包）。

    广告场场景图应是环境空镜，产品包装关联上传原图
    _ref_product.png，不 AI 生成带价格文字的场景图。"""
    stem = Path(str(file or "")).stem
    if not re.match(r"[sS]\d+[a-zA-Z]?_", stem):
        return False
    return bool(_PRICE_PITCH_RE.search(stem)
                or _PRICE_PITCH_RE.search(str(name or "")))


def _canonicalize_price_scenes(segments: list) -> None:
    """存量③价格话术场景归一：同场合并为 s<场>_场景首帧 一张
    环境空镜，段挂载同步改名去重；广告段补挂产品原图
    _ref_product.png（包装不 AI 重绘）。④清单/批量/⑤同口径，
    刷新即合并，批量不再生成价格场景图。"""
    for s in segments:
        scene_no = s.get("scene_no")
        changed = False
        uploads = []
        seen = set()
        for u in s.get("uploads") or []:
            _was_price = _is_price_pitch_scene(u.get("file") or "",
                                              u.get("name") or "")
            if _was_price:
                m = re.match(r"[sS](\d+)", Path(u["file"]).stem)
                num = scene_no or (int(m.group(1)) if m else 0)
                u = {**u, "file": f"s{num}_场景首帧.jpg",
                     "name": "场景首帧", "code": f"s{num}_场景首帧.jpg"}
                changed = True
            if u["file"] in seen and _was_price:
                # 只合并价格场景重复；普通重复挂载保留给格式校验/
                # 一键修复明示，不在解析层静默吞掉
                changed = True
                continue
            seen.add(u["file"])
            uploads.append(u)
        # 只在价格场景归一/明确广告标记时补挂产品原图：普通段台词
        # 提到价格不等于产品出镜，避免误挂+提示词未引用图号报错
        is_ad = changed or "【广告植入】" in (s.get("prompt") or "")
        if is_ad and "_ref_product.png" not in seen:
            uploads.append({"n": len(uploads) + 1,
                            "file": "_ref_product.png",
                            "code": "_ref_product.png",
                            "source": "", "name": "产品包装原图"})
            changed = True
        if changed:
            for i, u in enumerate(uploads, 1):
                u["n"] = i
            s["uploads"] = uploads
            s["ref_counts"] = {**(s.get("ref_counts") or {}),
                               "image": len(uploads)}
            # 补挂的产品原图要在提示词里有图号引用（校验/模型同口径）
            _pn = next((u["n"] for u in uploads
                        if u["file"] == "_ref_product.png"), None)
            if _pn and f"图{_pn}" not in (s.get("prompt") or "") \
                    and f"图 {_pn}" not in (s.get("prompt") or ""):
                s["prompt"] = (s.get("prompt") or "").rstrip() + \
                    f"\n产品包装参考图{_pn}（产品包装原图），" \
                    "包装外观与文字以原图为准，不重绘价格文字。"


def parse_segment_prompts(text: str) -> dict:
    """解析《视频提示词.md》：通用负向词 + 逐段（上传素材/代码块/分镜时间戳）。

    兼容生成格式（## 段 N｜场 M｜场景 · 标题）与场/段层级格式
    （## 场 M｜场景名 + ### 段 N｜标题，含段 N 上/下拆段）。
    内部 index 按文档顺序顺延（上/下不撞号），label 保留「段16上」
    显示；场号/场景名取所属场标题，场号不连续不报错。
    """
    text = text or ""
    negative = ""
    m = re.search(r"通用负向词.*?\n\s*```[^\n]*\n(.*?)```", text, re.S)
    if m:
        negative = " ".join(m.group(1).split())
    else:
        # 纯文本格式：通用负向词后是 TEXT/复制 标记 + 裸文本，
        # 截到第一个场/段标题为止
        nm = re.search(
            r"通用负向词[^\n]*\n(.*?)(?=^(?:##\s*)?场\s*\d+\s*[｜|:：]"
            r"|^(?:#{2,3}\s*)?段\s*\d+\s*(?:上|下)?\s*[｜|:：]|\Z)",
            text, re.S | re.M)
        if nm:
            keep = [ln.strip() for ln in nm.group(1).splitlines()
                    if ln.strip() and ln.strip() not in ("TEXT", "复制")
                    and not ln.strip().startswith("```")]
            negative = " ".join(" ".join(keep).split())
    # 场标题与段标题按出现顺序扫描：场标题给后续段提供场景上下文，
    # 段正文截到下一个场/段标题为止（场标题不混进上一段正文）
    events = [(h.start(), "scene", h) for h in _PD_SCENE_HEAD.finditer(text)]
    events += [(h.start(), "seg", h) for h in _SEG_HEAD.finditer(text)]
    events += [(h.start(), "seg_bare", h)
               for h in _SEG_HEAD_BARE.finditer(text)]
    events += [(h.start(), "seg_xiaojie", h)
               for h in _SEG_HEAD_XIAOJIE.finditer(text)]
    events.sort(key=lambda x: x[0])
    segments = []
    _ref_files: dict[str, dict] = {}   # 参考图行资产名→文件/编码（跨段稳定）
    _ref_counters = {"scene": 0, "character": 0, "prop": 0}
    cur_scene_no: int | None = None
    cur_scene = ""
    for i, (pos, kind, h) in enumerate(events):
        if kind == "scene":
            cur_scene_no = int(h.group(1))
            cur_scene = h.group(2).strip()
            continue
        body = text[h.end(): events[i + 1][0]
                    if i + 1 < len(events) else len(text)]
        cm = _CODE_BLOCK.search(body)
        if cm:
            prompt = cm.group(1).strip()
        else:
            # 纯文本格式无代码块：正文即提示词，去上传素材行与
            # 网页复制残留的 TEXT/复制 标记行
            keep = []
            for ln in body.splitlines():
                t = ln.strip()
                if not t or t in ("TEXT", "复制", "Copy", "copy"):
                    continue
                if _UPLOAD_LINE.match(t):
                    continue
                keep.append(ln.rstrip())
            prompt = "\n".join(keep).strip()
        declared = int(h.group(1))
        part = h.group(2) or ""
        if kind in ("seg_bare", "seg_xiaojie"):
            seg_scene_no = cur_scene_no
            sm = re.search(r"^场景\s*[:：]\s*(.+)$", body, re.M)
            scene_line = sm.group(1).strip() if sm else ""
            # 场景行「白天｜小店·店堂（试吃）｜小店：木格窗…」取中段
            # 作标题/场景名，不把整行描述塞进段卡标题
            parts = [x.strip() for x in scene_line.split("｜") if x.strip()]
            scene_title = parts[1] if len(parts) >= 2 else scene_line
            head_title = (h.group(3) or "").strip() \
                if kind == "seg_xiaojie" else ""
            raw_title = head_title or scene_title or \
                f"{'小节' if kind == 'seg_xiaojie' else '段'}{declared}{part}"
        else:
            seg_scene_no = int(h.group(3)) if h.group(3) else cur_scene_no
            raw_title = h.group(4).strip()
        if kind in ("seg_bare", "seg_xiaojie"):
            scene = raw_title
            title = raw_title
        elif cur_scene:
            # 场/段层级：场景取场标题，段标题里的「·」是标题本身
            scene = cur_scene
            title = f"{cur_scene} · {raw_title}"
        elif "·" in raw_title:
            scene = raw_title.split("·")[0].strip()
            title = raw_title
        else:
            scene = raw_title
            title = raw_title
        uploads = []
        um = _UPLOAD_LINE.search(body)
        if um:
            for n, fn, name in _UPLOAD_ITEM.findall(um.group(1)):
                code = fn.strip()
                # 外部资产包写法带目录（慢火_蛋糕粉版_资产/产品参考/
                # 产品参考_….png）：资产文件名只取最后一段，目录只作
                # 来源/类别线索。旧口径把整条路径当文件名，④上传按
                # basename 落盘、⑤按整条路径找图，永远对不上缺图。
                # 编码素材（C01/S01/P00）无扩展名：落盘文件名补 .jpg。
                fname = Path(code).name if Path(code).suffix.lower() \
                    in _IMG_EXTS else f"{Path(code).stem}.jpg"
                uname = _clean_upload_name(name) \
                    or _upload_name_from_prompt(prompt, int(n))
                if not uname:
                    if re.match(r"S\d+$", code):
                        uname = scene
                    elif code == "P00":
                        uname = "产品包装"
                    else:
                        uname = code
                uploads.append({"n": int(n), "file": fname, "code": code,
                                "source": code if "/" in code else "",
                                "name": uname})
        ref_declared = False
        if not uploads:
            rm = _REF_LINE.search(body)
            groups = _REF_GROUP.findall(rm.group(1)) if rm else []
            if not groups:
                pm = re.search(r"^人物\s*[:：]\s*(.+)$", body, re.M)
                if pm:
                    groups = [("角色", pm.group(1))]
            kind_map = {"场景": "scene", "角色": "character",
                        "人物": "character", "道具": "prop",
                        "产品": "product"}
            for gname, names in groups:
                for raw_name in re.split(r"[、，,]", names):
                    nm = raw_name.strip().strip("【】")
                    if not nm:
                        continue
                    ref_declared = True
                    if nm in _ref_files:
                        ent = dict(_ref_files[nm])
                    else:
                        k = kind_map[gname]
                        dm = re.match(r"^(\d+)[_-](.+)$", nm)
                        if k == "scene":
                            num = int(dm.group(1)) if dm else \
                                _ref_counters["scene"] + 1
                            _ref_counters["scene"] = max(
                                _ref_counters["scene"], num)
                            base = dm.group(2) if dm else nm
                            ent = {"file": f"s{num:02d}_{base}.jpg",
                                   "code": f"S{num:02d}", "name": base}
                        elif k == "product":
                            ent = {"file": "P00.jpg", "code": "P00",
                                   "name": nm}
                        elif k == "character":
                            _ref_counters["character"] += 1
                            code = f"C{_ref_counters['character']:02d}"
                            ent = {"file": f"{code}_{nm}.jpg",
                                   "code": code, "name": nm}
                        else:
                            _ref_counters["prop"] += 1
                            code = f"P{_ref_counters['prop']:02d}"
                            ent = {"file": f"{code}_{nm}.jpg",
                                   "code": code, "name": nm}
                        _ref_files[nm] = ent
                    uploads.append({"n": len(uploads) + 1, **ent})
        shots = [{"n": int(n), "start": float(a), "end": float(b),
                  "text": t.strip()}
                 for n, a, b, t in _SHOT_LINE.findall(prompt)]
        if not shots:
            # 镜号N（Xs）：单镜时长，累加成起止时间轴
            acc = 0.0
            for n, dur, t in _MIRROR_SHOT.findall(prompt):
                d = float(dur)
                shots.append({"n": int(n), "start": round(acc, 1),
                              "end": round(acc + d, 1), "text": t.strip()})
                acc += d
        shot_max_end = round(max((s["end"] for s in shots), default=0.0), 1)
        duration = shot_max_end
        # DeepSeek 模板段头带生成秒数（段1｜场1｜标题｜0:00–0:12｜
        # 12s｜6分镜）：段头秒数是生成参数，优先于分镜时间预算求和；
        # 但必须与分镜最大结束秒比对（duration_mismatch），用户改
        # 正文分镜后段头没跟上时⑤硬拦+一键同步，不静默按段头提交
        header_start = header_end = header_duration = None
        if kind == "seg":
            header_start, header_end, header_duration = \
                _header_clock_parts(raw_title)
        if header_duration is not None:
            duration = header_duration
        if not duration and kind in ("seg_bare", "seg_xiaojie"):
            # 无镜号时长：小节标题「约Xs」优先，否则回退默认段长
            duration = float(h.group(4)) if kind == "seg_xiaojie" \
                and h.group(4) else SEGMENT_DEFAULT_SECONDS
        _up_text = um.group(1) if um else ""
        _ref_counts = {
            "image": len(uploads),
            "video": len(re.findall(r"(?:视频|Video)\s*\d+\s*=", _up_text))
                     + len(re.findall(r"\.(?:mp4|mov|webm)\b", _up_text, re.I)),
            "audio": len(re.findall(r"(?:音频|Audio)\s*\d+\s*=", _up_text))
                     + len(re.findall(r"\.(?:wav|mp3|m4a)\b", _up_text, re.I)),
        }
        _neg_m = re.search(r"(?m)^\s*负向(?:清单)?\s*[:：]\s*(.+)$", prompt)
        seg_negative = _neg_m.group(1).strip() if _neg_m else ""
        segments.append({
            "index": len(segments) + 1, "declared_index": declared,
            "part": part,
            "label": f"{'小节' if kind == 'seg_xiaojie' else '段'}"
                     f"{declared}{part}",
            "scene_no": seg_scene_no,
            "title": title, "scene": scene, "uploads": uploads,
            "prompt": prompt, "shots": shots, "duration": duration,
            "head_kind": kind, "shot_max_end": shot_max_end,
            "header_duration": header_duration,
            "header_start": header_start, "header_end": header_end,
            # 11:xx–11:xx 类占位起止：模型不知道全片累计秒数时
            # 自创占位，系统修复按累计时长回填（见 repair）
            "header_placeholder": bool(
                _HEADER_PLACEHOLDER_RANGE.search(raw_title or "")
                and re.search(r"[xX]", raw_title or "")),
            "header_span": (round(header_end - header_start, 1)
                            if header_start is not None
                            and header_end is not None else None),
            # 每段负向：文档写了用文档的；缺失（旧文档）标记出来，
            # ⑤提交时 prompt_with_negatives 自动补齐，不阻断生成
            "negative": seg_negative or SEGMENT_NEGATIVE_CN,
            "negative_missing": not seg_negative,
            "ref_declared": ref_declared, "ref_counts": _ref_counts,
        })
        segments[-1]["duration_mismatch"] = \
            segment_duration_mismatch(segments[-1])
    # 人物名归一化 + 造型变体：清单括号名常带描述后缀（「张佳琳
    # 前期人物图，三视图+人脸同图」「万鑫人物图」），不剥掉就匹配
    # 不到人物表、造型一个没用上（2026-12-16 用户截图：三人全生成
    # 黑色西装）。统一剥序号/人物图/三视图后缀与造型段，标注
    # character/look_tag；同文档有「张佳琳后期」时无后缀的
    # 「张佳琳」(C01) 即前期造型，④不二次展开、⑤不挂错造型图。
    from . import pd_looks as _looks
    variant_bases = {}
    for s in segments:
        for u in s["uploads"]:
            if asset_kind(u.get("source") or u["file"], u["name"]) != "character":
                continue
            base, tag = _looks.normalize_character_name(u["name"], u["file"])
            u["character"] = base
            u["_explicit_look_tag"] = tag
            if tag:
                u["look_tag"] = tag
                variant_bases[base] = tag
    for s in segments:
        for u in s["uploads"]:
            if asset_kind(u.get("source") or u["file"], u["name"]) != "character":
                continue
            base = u.get("character") or ""
            if not u.get("look_tag") and base in variant_bases:
                u["look_tag"] = "前期" if variant_bases[base] == "后期" \
                    else "造型1"
            if base:
                # 显示名只带显式造型段；推断的前期（C01）不改名
                u["name"] = base + (u.pop("_explicit_look_tag", "") or "")
    # 未识别标题明示（不得静默合并进上一段）：代码块外的段/场/
    # 小节/【段落N】标题行若没被任一标题正则认出，逐行报出，
    # ③横幅与⑤格式问题同口径提示改标题格式（2026-12-19 用户
    # 疑解析漏认标题——本例山珍海味原始标题与解析序列一致，
    # 乱序在文档本身；此警告防未来变体被静默吞段）
    _canonicalize_price_scenes(segments)
    _event_starts = {pos for pos, _k, _h in events}
    unparsed_headings = []
    _in_code = False
    _off = 0
    for _ln, _line in enumerate(text.splitlines(keepends=True), 1):
        _s = _line.strip()
        if _s.startswith("```"):
            _in_code = not _in_code
        elif not _in_code and re.match(
                r"(?:#{1,4}\s*)?(?:段|场|小节)\s*\d+"
                r"|【段落\s*\d+[^】]*】", _s):
            _line_start = _off + (len(_line) - len(_line.lstrip()))
            if not any(abs(_line_start - _p) <= 4
                       for _p in _event_starts):
                unparsed_headings.append(
                    {"line": _ln, "text": _s[:120]})
        _off += len(_line)
    return {"negative": negative, "segments": segments,
            "unparsed_headings": unparsed_headings,
            "diagnosis": "" if segments else _segment_parse_diagnosis(text),
            "placeholder_count": len(PLACEHOLDER_RE.findall(text or "")),
            "total_seconds": round(sum(s["duration"] for s in segments), 1)}


# ------------------------------------------------------------ 出镜必挂校验
# 根因（2026-12-17 用户核查）：③规则从未写死「分镜出镜人物必须挂
# 设定图」，也无自动核对——铜鱼旧版 54 段漏挂 5 段（段52 许助理
# 主出镜、段2 童年小满、段28/42 宋屿反应镜头、段3 秀英背景），
# 反应镜头/段尾入场人物最容易漏，生成时脸靠模型猜必换脸。
# 口径：分镜里每个出镜具名人物（含反应/背景/段尾入场）必须挂对应
# 造型阶段设定图；台词引文里仅提及不出镜不挂；无名群演不在人物
# 表/资产名册里天然不挂；错造型阶段算漏挂。场景/关键道具实物
# 出镜同理。单段参考图≤10（视频/音频≤5）与必挂冲突时优先主出镜
# 人物+场景+产品，反应/背景/小道具取舍并在报告明示。
_GENERIC_ASSET_NAMES = {"产品", "产品包装", "包装", "场景首帧", "场景",
                        "人物", "角色", "道具", "产品图", "使用图",
                        "关键道具", "主要道具", "核心道具", "关键人物",
                        "道具图", "场景图", "人物图", "设定图", "参考图"}
_FILE_DOC_WORDS = ("协议", "合同", "报告", "通知书", "证明", "证书",
                   "账本", "收据", "发票", "单据", "文件", "文书")


def _stem_descriptive(file: str) -> str:
    """文件名词干里的描述部分：s4b_医院缴费窗口→医院缴费窗口。"""
    stem = Path(str(file or "")).stem
    stem = re.sub(r"^[sS]\d+[a-zA-Z]?[_-]", "", stem)
    stem = re.sub(r"^\d+[_-]", "", stem)
    stem = re.sub(r"^[CP]\d+[_-]?", "", stem)
    return stem.strip("_- ")


def _asset_display_name(file: str, name: str = "") -> str:
    """资产显示名：③给的是通用名（场景首帧/道具等）或编码本身时，
    改用文件名词干描述，防多张卡同名、提示词主体丢失。"""
    name = str(name or "").strip()
    stem = Path(str(file or "")).stem
    if name and name not in _GENERIC_ASSET_NAMES and name != stem:
        return name
    return _stem_descriptive(file) or name or stem


def _is_file_doc(name: str, file: str = "") -> bool:
    text = f"{name} {_stem_descriptive(file)}"
    return any(w in text for w in _FILE_DOC_WORDS)


def _prompt_template_only(raw: str) -> bool:
    """提示词是否只剩模板空句（无主体描述），生成必然自由发挥。"""
    body = str(raw or "")
    body = re.sub(r"【画风硬约束[^】]*】.*?避免：[^\n]*", "", body, flags=re.S)
    body = re.sub(r"【修改意见[^】]*】.*", "", body, flags=re.S)
    body = body.strip(" \n。")
    if not body:
        return True
    m = re.match(r"^(?:道具图|场景首帧空镜图|场景首帧图|场景图)"
                 r"[:：]\s*([^，。；;]+)[，。]?(.*)$", body, re.S)
    if not m:
        return False
    subject, rest = m.group(1).strip(), m.group(2)
    if subject in _GENERIC_ASSET_NAMES:
        return True
    rest_clean = re.sub(
        r"干净(浅灰)?背景|主体完整(居中)?|无人物|无人脸|无人影|"
        r"无文字无水印|无文字|无水印|严格空镜|画面中没有任何人物|"
        r"不要出现任何角色|光线色调与剧本一致|"
        r"机位[:：]广角全景建立镜头，交代空间布局与纵深|"
        r"[，。；;、\s]", "", rest)
    return len(rest_clean) < 4


def _visible_shot_text(seg: dict) -> list[str]:
    """每镜可见画面文本：去台词引文（仅提及不算出镜）。"""
    texts = [s.get("text") or "" for s in seg.get("shots") or []]
    if not texts:
        keep = []
        for ln in (seg.get("prompt") or "").splitlines():
            t = ln.strip()
            if not t or re.match(r"(负向|音效|风格|上传素材|参考图|素材职责)",
                                 t):
                continue
            keep.append(t)
        texts = keep
    out = []
    for t in texts:
        t = re.sub(r"[“「『{][^”」』}]*[”」』}]", "", t)
        t = re.sub(r'"[^"]*"', "", t)
        out.append(t)
    return out


def _alias_visible(text: str, alias: str) -> bool:
    """别名在画面文本里真出镜（排除提到/想起/名字/档案等提及）。"""
    if not alias or alias not in text:
        return False
    t = re.sub(r"(?:提到|想起|听说|念起|关于|提起)\s*" + re.escape(alias),
               "", text)
    t = re.sub(re.escape(alias) + r"\s*的(?:名字|档案|招牌|传闻|故事|照片)",
               "", t)
    return alias in t


def segment_mount_report(parsed: dict, characters: dict | None = None,
                         model: str = "wan3") -> dict:
    """逐段核对出镜必挂 + 参考素材上限。纯逻辑不改文档。

    characters=人物表 {名: info}（可空，名册再并入全片人物资产）；
    返回逐段 missing/over_limit 与汇总清单。旧文档只报告不阻断，
    是否拦截由调用方按新生成/⑤提交口径决定。
    """
    from . import pd_looks as _looks
    limits = ref_limits(model)
    segs = parsed.get("segments") or []
    # 人物名册：人物表 + 全片人物资产（别名=全名+末两字简称，唯一才用）
    roster: dict[str, dict] = {}
    for name in (characters or {}):
        if name:
            roster[name] = {"name": name, "looks": set(), "assets": {}}
    asset_by_key: dict[tuple, dict] = {}
    prop_assets: dict[str, dict] = {}
    for s in segs:
        for u in s.get("uploads") or []:
            kind = asset_kind(u.get("source") or u["file"], u["name"])
            if kind == "character":
                base = u.get("character") or _looks.normalize_character_name(
                    u["name"], u["file"])[0]
                if not base:
                    continue
                ent = roster.setdefault(
                    base, {"name": base, "looks": set(), "assets": {}})
                tag = u.get("look_tag") or ""
                if tag:
                    ent["looks"].add(tag)
                ent["assets"].setdefault(tag, u)
                asset_by_key[(base, tag)] = u
            elif kind in ("prop", "product", "product_use"):
                nm = re.sub(r"(使用图|设定图|参考图|图)$", "",
                            (u.get("name") or "").strip())
                if len(nm) >= 2 and nm not in _GENERIC_ASSET_NAMES:
                    prop_assets.setdefault(nm, {**u, "kind": kind})
    for name, info in (characters or {}).items():
        if name in roster:
            for lk in (info or {}).get("looks") or []:
                tag = _looks.look_tag(lk.get("label") or "")
                if tag:
                    roster[name]["looks"].add(tag)
    alias_owner: dict[str, str] = {}
    _title_words = {"助理", "老师", "医生", "护士", "经理", "老板",
                    "师傅", "先生", "小姐", "阿姨", "叔叔", "哥哥",
                    "姐姐", "弟弟", "妹妹", "妈妈", "爸爸"}
    for name in roster:
        cands = [name] + ([name[-2:]] if len(name) >= 3
                          and name[-2:] not in _title_words else [])
        for a in cands:
            if a in alias_owner and alias_owner[a] != name:
                alias_owner[a] = ""      # 简称撞名不用，防误报
            else:
                alias_owner.setdefault(a, name)
    per_seg: dict[int, dict] = {}
    flat: list[dict] = []
    over_segs: list[dict] = []
    for s in segs:
        label = s.get("label") or f"段{s['index']}"
        uploads = s.get("uploads") or []
        counts = dict(s.get("ref_counts") or {"image": len(uploads),
                                              "video": 0, "audio": 0})
        counts["image"] = len(uploads)
        over = {k: {"count": counts.get(k, 0), "limit": limits[k]}
                for k in limits if counts.get(k, 0) > limits[k]}
        mounted_chars: dict[str, list[str]] = {}
        mounted_files = set()
        has_scene = False
        scene_names: list[str] = []
        for u in uploads:
            mounted_files.add(u["file"])
            kind = asset_kind(u.get("source") or u["file"], u["name"])
            if kind == "scene":
                has_scene = True
                scene_names += [u.get("name") or "",
                                _stem_descriptive(u["file"])]
            elif kind == "character":
                # 文件名是资产ID：01_村婶甲.jpg 即村婶甲，括号名带
                # 「试吃反应/成年主」后缀不能让已挂人物被判漏挂，
                # 否则补挂把同一文件再挂一次（段22/38/39重复根因）
                _stem = re.sub(r"^\d+_", "", Path(u["file"]).stem)
                base = _stem if _stem in roster else (
                    u.get("character") or _looks.normalize_character_name(
                        u["name"], u["file"])[0])
                mounted_chars.setdefault(base, []).append(
                    u.get("look_tag") or "")
        texts = _visible_shot_text(s)
        # 场景名里含人物简称时不算出镜（永福日用品厂≠周永福出镜，
        # 2026-12-18 丝瓜抹布 19 处假漏挂源于此）：校验前剔除
        # 本段场景名，人物真被叫简称出镜仍能命中
        for _sn in sorted(set(scene_names + [s.get("scene") or ""]),
                          key=len, reverse=True):
            if len(_sn) >= 3:
                texts = [t.replace(_sn, "") for t in texts]
        joined = "\n".join(texts)
        missing: list[dict] = []
        for name, ent in roster.items():
            aliases = [a for a, o in alias_owner.items()
                       if o == name and a]
            hit_shots = [i for i, t in enumerate(texts)
                         if any(_alias_visible(t, a) for a in aliases)]
            if not hit_shots:
                continue
            # 造型阶段：别名+阶段词 / 阶段词+别名 / 「名造型：阶段」
            required = ""
            for tag in LOOK_TAGS:
                if any(re.search(re.escape(a) + r"\s*" + tag, joined)
                       or re.search(tag + r"\s*" + re.escape(a), joined)
                       or re.search(re.escape(a) + r"造型\s*[:：]\s*" + tag,
                                    joined) for a in aliases):
                    required = tag
                    break
            mounted_tags = mounted_chars.get(name)
            if mounted_tags is None and name.endswith("们") \
                    and len(name) >= 3:
                # 群像名（村婶们）由成员（村婶甲/村婶乙）挂载覆盖：
                # ①人物表写群像、②拆成甲/乙时，段里挂了甲/乙却报
                # 「村婶们漏挂」是误报（2026-12-19 山珍海味段15-17）
                _base = name[:-1]
                if any(mn.startswith(_base) and mn != name
                       for mn in mounted_chars):
                    continue
            if mounted_tags is not None and (
                    not required or required in mounted_tags
                    or (not any(mounted_tags) and len(ent["looks"]) <= 1)):
                continue
            speaking = any(re.search(re.escape(a) + r"\s*(?:说|喊|问|答|道)",
                                     joined) for a in aliases)
            main = (speaking or len(hit_shots) >= 2 or hit_shots[0] <= 1
                    or "特写" in joined)
            known = (asset_by_key.get((name, required))
                     or next(iter(ent["assets"].values()), None))
            missing.append({
                "segment": s["index"], "label": label, "kind": "character",
                "name": name, "look": required,
                "priority": "main" if main else "reaction",
                "reason": ("错造型阶段：出镜需「%s」造型，挂的是「%s」"
                           % (required, "、".join(t or "无阶段"
                                                  for t in mounted_tags))
                           if mounted_tags is not None
                           else "出镜未挂设定图"
                           + ("（反应/背景镜头）" if not main else "")),
                "wrong_look": mounted_tags is not None,
                "asset_file": (known or {}).get("file", ""),
                "asset_name": (known or {}).get("name", name + required),
                "tradeoff": len(uploads) >= limits["image"] and not main,
            })
        if not has_scene and uploads:
            missing.append({
                "segment": s["index"], "label": label, "kind": "scene",
                "name": s.get("scene") or "场景", "look": "",
                "priority": "main", "reason": "未挂场景首帧图",
                "wrong_look": False, "asset_file": "",
                "asset_name": s.get("scene") or "场景",
                "tradeoff": False})
        for nm, u in prop_assets.items():
            if u["file"] in mounted_files or nm not in joined:
                continue
            if not _alias_visible(joined, nm):
                continue
            is_product = u["kind"] in ("product", "product_use")
            missing.append({
                "segment": s["index"], "label": label,
                "kind": u["kind"], "name": nm, "look": "",
                "priority": "main" if is_product else "prop",
                "reason": "实物出镜未挂图" + ("（小物）" if not is_product
                                             else ""),
                "wrong_look": False, "asset_file": u["file"],
                "asset_name": u.get("name") or nm,
                "tradeoff": len(uploads) >= limits["image"]
                            and not is_product})
        order = {"main": 0, "reaction": 1, "prop": 2}
        missing.sort(key=lambda x: order.get(x["priority"], 9))
        per_seg[s["index"]] = {"missing": missing,
                               "over_limit": over or None,
                               "ref_counts": counts,
                               "ref_limits": limits}
        flat += missing
        if over:
            over_segs.append({"segment": s["index"], "label": label,
                              "over_limit": over, "ref_counts": counts})
    return {"segments": per_seg, "missing_items": flat,
            "missing_count": len({x["segment"] for x in flat}),
            "missing_item_count": len(flat),
            "over_limit_segments": over_segs,
            "tradeoff_items": [x for x in flat if x.get("tradeoff")],
            "ref_limits": limits}


def fix_segment_mounts(p, ep: str = "EP001",
                       model: str | None = None) -> dict:
    """一键补挂（用户点击才执行）：把漏挂的已知资产追加进对应段
    上传素材清单并补引用句；错造型换成正确造型资产。旧版先备份
    历史/；超 10 张上限的低优先级项不补、列入取舍清单明示；
    资产全片无先例（不知文件名）的不编造、列入 skipped。"""
    cfg = p.product_drama() or {}
    model = "seedance-2.5"  # 商品短剧固定，旧 target 回退

    f = _prompts_path(p.root, ep)
    if not f.is_file():
        raise ValueError("还没有视频提示词.md，无可补挂")
    text = f.read_text(encoding="utf-8", errors="replace")
    parsed = parse_segment_prompts(text)
    characters = load_character_table(p.root, ep)["characters"]
    report = segment_mount_report(parsed, characters, model)
    if not report["missing_items"]:
        return {"fixed": [], "skipped": [], "tradeoff": [],
                "backup": "", "report": report}
    limits = report["ref_limits"]
    events = [(h.start(), "scene", h) for h in _PD_SCENE_HEAD.finditer(text)]
    events += [(h.start(), "seg", h) for h in _SEG_HEAD.finditer(text)]
    events += [(h.start(), "seg", h) for h in _SEG_HEAD_BARE.finditer(text)]
    events += [(h.start(), "seg", h)
               for h in _SEG_HEAD_XIAOJIE.finditer(text)]
    events.sort(key=lambda x: x[0])
    seg_events = [(i, pos, h) for i, (pos, kind, h) in enumerate(events)
                  if kind == "seg"]
    fixed, skipped, tradeoff = [], [], []
    # 倒序改段块，前面段的偏移不受影响
    for order_idx in range(len(seg_events) - 1, -1, -1):
        i, pos, h = seg_events[order_idx]
        seg = parsed["segments"][order_idx] \
            if order_idx < len(parsed["segments"]) else None
        if not seg:
            continue
        items = report["segments"].get(seg["index"], {}).get("missing") or []
        if not items:
            continue
        end = events[i + 1][0] if i + 1 < len(events) else len(text)
        block = text[pos:end]
        um = _UPLOAD_LINE.search(block)
        if not um:
            skipped += [{**x, "skip_reason": "本段无上传素材清单行，"
                         "请在③编辑里手动补挂"} for x in items]
            continue
        word = "图片" if "图片" in um.group(1) else "图"
        cur = len(seg.get("uploads") or [])
        adds, refs = [], []
        for x in items:
            if not x.get("asset_file"):
                skipped.append({**x, "skip_reason":
                                "全片无此资产先例，不知文件名，"
                                "请在③编辑里手动补挂"})
                continue
            if x.get("wrong_look"):
                wrong = next((u for u in seg["uploads"]
                              if (u.get("character") or "") == x["name"]),
                             None)
                if wrong and wrong["file"] != x["asset_file"]:
                    block = block.replace(f"`{wrong['file']}`",
                                          f"`{x['asset_file']}`", 1)
                    block = block.replace(f"（{wrong['name']}）",
                                          f"（{x['asset_name']}）", 1)
                    fixed.append(x)
                else:
                    skipped.append({**x, "skip_reason":
                                    "正确造型资产与已挂相同，"
                                    "请核对造型阶段"})
                continue
            if cur + len(adds) >= limits["image"]:
                tradeoff.append({**x, "skip_reason":
                                 f"本段已挂 {cur + len(adds)} 张达上限 "
                                 f"{limits['image']}，优先主出镜人物+场景"
                                 "+产品，此项取舍不补（拆段或减挂后可补）"})
                continue
            if x.get("asset_file") in {u["file"] for u in seg.get("uploads") or []}:
                continue  # 已挂同文件不重复补挂/堆参考行
            n = cur + len(adds) + 1
            adds.append(f"{word} {n} = `{x['asset_file']}`"
                        f"（{x['asset_name']}）")
            kind_txt = {"character": "人物形象", "scene": "场景"}.get(
                x["kind"], "道具")
            refs.append(f"{kind_txt}参考{word}{n}（{x['asset_name']}）。")
            fixed.append(x)
        if adds:
            line = um.group(0).rstrip()
            block = block.replace(um.group(0),
                                  line + "、" + "、".join(adds), 1)
            ref_txt = "".join(refs)
            shot_m = re.search(r"(?m)^分镜\s*1\s*[（(]|^镜号\s*1\s*[（(]",
                               block)
            if shot_m:
                block = (block[:shot_m.start()] + ref_txt + "\n"
                         + block[shot_m.start():])
            else:
                um2 = _UPLOAD_LINE.search(block)
                at = um2.end() if um2 else 0
                block = block[:at] + "\n" + ref_txt + block[at:]
        text = text[:pos] + block + text[end:]
    backup = ""
    if fixed:
        backup = _backup_doc_version(p, f)
        f.write_text(text, encoding="utf-8")
    after = segment_mount_report(parse_segment_prompts(text),
                                 characters, model)
    return {"fixed": fixed, "skipped": skipped, "tradeoff": tradeoff,
            "backup": backup, "report": after}


# 生成占位行两种措辞都认：旧「[N 字符已写入…不要重复重写]」与
# 引擎历史压缩的「（历史参数已省略 N 字符…禁止抄入文件）」。
# 2026-12-16 实测后者不在旧正则里，模型整批抄回 14 行且清理/校验全漏。
PLACEHOLDER_RE = re.compile(
    r"(?:\[\d+\s*字符已写入[^\]]*不要重复重写\]"
    r"|[（(]历史参数已省略\s*\d+\s*字符[^\n）)]*[）)]"
    r"|〈系统占位·本批\d+字正文已落盘[^〉]*〉)")


def strip_placeholder_lines(text: str) -> tuple[str, int]:
    """剔除占位行（整行删除），其余正文逐字保留。
    返回 (新文本, 剔除行数)。已有段正文绝不改动——续写补齐只靠它
    清占位、只 append 缺失段。"""
    out, removed = [], 0
    for ln in (text or "").splitlines(keepends=True):
        cleaned, n = PLACEHOLDER_RE.subn("", ln)
        removed += n
        if n and not cleaned.strip():
            continue
        out.append(cleaned)
    return "".join(out), removed


def cleanup_placeholder_doc(p, ep: str, filename: str) -> dict:
    """①②文档占位行自动清理：旧版备份到 历史/，只删占位行、
    正文原样保留。无占位时不写文件。"""
    f = p.ep_dir(ep) / filename
    if not f.is_file():
        return {"placeholder_removed": 0, "backup": ""}
    text = f.read_text(encoding="utf-8", errors="replace")
    cleaned, removed = strip_placeholder_lines(text)
    if not removed:
        return {"placeholder_removed": 0, "backup": ""}
    backup = _backup_doc_version(p, f)
    f.write_text(cleaned, encoding="utf-8")
    return {"placeholder_removed": removed, "backup": backup}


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
_DIALOGUE_SKIP_SPEAKERS = {
    "场景", "人物", "画面", "台词", "音效", "风格", "负向", "时间",
    "地点", "镜头", "分镜", "旁白说明", "备注", "说明", "目标",
    "产品", "卖点", "价格", "人物表", "场景表", "梗概", "植入说明",
    # 页眉字段行不是台词（山珍海味②页眉目标时长/画风/③拆段口径
    # 曾被误提716字台词，污染覆盖与时长估算）
    "剧名", "目标时长", "画风", "③拆段口径", "拆段口径",
    "原产品整体替换", "广告植入段所在场次与时间点",
    # 植入说明/规划区标签（2026-12-19 山珍海味：- **广告植入场**：
    # 说明行被当成一句115字台词，③永远覆盖不了、完整性永不通过）
    "广告植入场", "铺垫点清单", "产品卖点/价格落点", "产品卖点",
    "价格落点", "压缩口径", "核心台词", "剧本修改意见落实",
    "①关键剧情点去向", "关键剧情点去向",
}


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


def normalize_dialogue(text: str) -> str:
    """台词归一化：只留文字/字母/数字，去标点空白引号，供逐字覆盖匹配。"""
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "", str(text or ""))


def _clean_dialogue_line(text: str) -> str:
    t = str(text or "").strip().strip("*_`> ")
    t = re.sub(r"^【(?:广告植入|铺垫)】\s*", "", t)
    t = re.sub(r"^[“「『\"']|[”」』\"']$", "", t.strip())
    return t.strip()


def extract_script_dialogues(script_text: str) -> list[dict]:
    """从②剧本提取对白行（宁可少报，不把舞台指示当台词）。

    认：- **人物**（动作/语气）：台词 / **人物**：台词 /
    人物：（语气）台词 / 旁白：… / 口播：…（旁白口播计入覆盖）。
    不认：表格行、场标题、**场景**/**人物**/**画面**/**台词** 行、
    【…】舞台指示行、无说话人的散文段落。
    """
    out: list[dict] = []
    scene_no = None
    in_table = False
    # 有场标题的剧本：台词只在正文场内。文件头/植入说明/人物表/
    # 场景表区的「**标签**：说明」不是台词（广告植入场说明行曾被
    # 当台词计入覆盖分母，③逐字覆盖永远差这一句）。无场标题的
    # 纯对白稿保持旧口径全文提取。
    _has_scenes = bool(re.search(
        r"(?m)^#{1,4}\s*(?:第\s*\d+\s*场|场\s*\d+)\b",
        script_text or ""))
    for raw in (script_text or "").splitlines():
        line = raw.strip()
        sm = re.match(r"^#{1,4}\s*(?:第\s*(\d+)\s*场|场\s*(\d+))\b", line)
        if sm:
            scene_no = int(sm.group(1) or sm.group(2))
            continue
        if _has_scenes and scene_no is None:
            continue
        if line.startswith("|"):
            continue
        if not line or line.startswith("#") or line.startswith(">"):
            continue
        if re.match(r"^\*\*(场景|人物|画面|台词|音效|风格)\*\*", line):
            continue
        if re.match(r"^【[^】]+】\s*$", line):
            continue
        body = re.sub(r"^[-*+]\s+", "", line)
        body = re.sub(r"^【(?:广告植入|铺垫)】\s*", "", body)
        m = re.match(
            r"^\*\*([^*：:（）()]{1,12})\*\*\s*"
            r"(?:[（(]([^）)]*)[）)])?\s*[:：]\s*(.+)$", body)
        if not m:
            m = re.match(
                r"^([\u4e00-\u9fffA-Za-z]{2,8})\s*"
                r"(?:[（(]([^）)]*)[）)])?\s*[:：]\s*(.+)$", body)
            # 无星号写法只认已知说话人形态：旁白/口播/画外音或
            # 括号语气存在，避免把「时间：夜」等字段当台词
            if m and not (m.group(2) or m.group(1) in
                          ("旁白", "口播", "画外音", "内心独白")):
                m = None
        if not m:
            continue
        speaker = m.group(1).strip()
        if speaker in _DIALOGUE_SKIP_SPEAKERS:
            continue
        tone = (m.group(2) or "").strip()
        raw_text = m.group(3)
        if not tone:
            # ②标准格式「**人物**：（语气/动作）台词」语气在冒号后：
            # 不剥离则语气混进台词归一化（覆盖对账错位）且情绪语速
            # 恒按平静档（悲伤/急促台词估算偏短）
            tm = re.match(r"^[（(]([^）)]{1,30})[）)]\s*(.+)$", raw_text)
            if tm:
                tone, raw_text = tm.group(1).strip(), tm.group(2)
        text = _clean_dialogue_line(raw_text)
        # 纯省略号/舞台指示不是台词（如「周永福：……」）
        if len(normalize_dialogue(text)) < 2:
            continue
        if re.match(r"^\[[^\]]+\]$", text):
            continue
        out.append({"scene": scene_no, "speaker": speaker,
                    "text": text, "normalized": normalize_dialogue(text),
                    "emotion": dialogue_emotion(f"{tone} {speaker}"),
                    "tone": tone})
    return out


def extract_segment_dialogues(seg: dict) -> list[dict]:
    """③单段台词：分镜引文（人物说："…"）优先，无引文认台词行。"""
    out = []
    shots = seg.get("shots") or []
    texts = [(s.get("n"), s.get("text") or "") for s in shots]
    if not texts:
        texts = [(None, ln) for ln in (seg.get("prompt") or "").splitlines()]
    for shot_no, text in texts:
        quotes = re.findall(r"[“「『\"]([^”」』\"]{2,})[”」』\"]", text)
        if not quotes:
            # 无引文的明确台词行也认（旁白：…/口播：…/画外音：…/
            # 台词：…/人物说：…），否则整段台词拼接会漏掉旁白口播；
            # 只在该镜无引文时兜底，避免与引文重复计数。
            m = re.search(
                r"(?:旁白|口播|画外音|内心独白|台词|"
                r"[\u4e00-\u9fffA-Za-z]{1,8}(?:说|喊|问|答|道))"
                r"\s*[:：]\s*(.+)$", text)
            if m:
                q = re.split(r"[；;]\s*(?:音效|风格|负向)\s*[:：]",
                             m.group(1).strip())[0].strip()
                if len(normalize_dialogue(q)) >= 2:
                    out.append({"shot": shot_no, "text": q,
                                "normalized": normalize_dialogue(q),
                                "emotion": dialogue_emotion(text),
                                "emotion_labeled": bool(re.search(
                                    r"情绪\s*[:：]|悲伤|哽咽|怒|喊|笑着|迟疑|"
                                    r"轻声|低语|口播|对镜头", text))})
            continue
        for q in quotes:
            q = q.strip()
            if len(normalize_dialogue(q)) < 2:
                continue
            out.append({"shot": shot_no, "text": q,
                        "normalized": normalize_dialogue(q),
                        "emotion": dialogue_emotion(text),
                        "emotion_labeled": bool(re.search(
                            r"情绪\s*[:：]|悲伤|哽咽|怒|喊|笑着|迟疑|"
                            r"轻声|低语|口播|对镜头", text))})
    return out


def dialogue_coverage(script_text: str, parsed: dict) -> dict:
    """②台词 → ③逐句覆盖：按顺序在③台词拼接串里逐句匹配。

    长句拆到相邻分镜时拼接后仍可匹配；重复台词按出现次数消费；
    缺失清单定位到场/说话人/原句。无②或提取不到台词时
    known=False，不误判缺失。
    """
    script_lines = extract_script_dialogues(script_text or "")
    if not script_lines:
        return {"known": False, "total_lines": 0, "covered_lines": 0,
                "coverage": None, "missing": [], "missing_count": 0,
                "script_chars": 0, "covered_chars": 0,
                "note": "②无可提取对白行（格式未认或无剧本），"
                        "台词覆盖无法校验，不误判缺失"}
    joined = "".join(d["normalized"]
                     for s in parsed.get("segments") or []
                     for d in extract_segment_dialogues(s))
    pos = 0
    missing, covered_chars = [], 0
    for ln in script_lines:
        idx = joined.find(ln["normalized"], pos)
        if idx >= 0:
            pos = idx + len(ln["normalized"])
            covered_chars += len(ln["normalized"])
        else:
            missing.append({"scene": ln["scene"],
                            "speaker": ln["speaker"],
                            "text": ln["text"],
                            "emotion": ln["emotion"]})
    total_chars = sum(len(x["normalized"]) for x in script_lines)
    return {"known": True, "total_lines": len(script_lines),
            "covered_lines": len(script_lines) - len(missing),
            "coverage": round((len(script_lines) - len(missing))
                              / len(script_lines), 4),
            "missing": missing, "missing_count": len(missing),
            "script_chars": total_chars, "covered_chars": covered_chars,
            "note": "旁白/口播计入覆盖；舞台指示/画面描写不计"}


# -------------------------------------------------- ②→③ 确定性分段规划
# 2026-12-19 山珍海味：③让模型自己决定段数/段号/台词分配，结果
# 跳过场3、段8空正文、21段只覆盖56/130句后空调用早停，完整性
# 校验在生成结束后才发现缺74句。规划式生成：系统先按②场次与
# 台词清单确定性分配每段（段号/场次/台词原文/秒数预算/出镜
# 说话人），模型只按任务卡逐段填充画面与分镜；每批落盘前按
# 规划校验（本段台词逐字齐全、不串段），不合格当场打回只重写
# 本批，不等整篇写完。规划分配保证台词全覆盖、无重叠、顺序不乱。

def _line_speech_seconds(line: dict) -> float:
    return len(line.get("normalized") or "") / SPEECH_RATES[
        line.get("emotion") or "平静叙事"] + 0.3


def _plan_segment_uploads(scene, speakers, scene_name: str = "") -> list:
    """规划段上传清单（系统确定性生成，模型只逐字抄+引用图N）。

    旧口径清单由模型手写：同一人物在分镜里多次出场就重复挂
    （山珍海味段21 村婶甲/乙各重复一次）。系统按规划出镜
    说话人去重生成：图1=场景首帧，其后说话人各一张。反应
    人物/道具模型确需新增时接续图号，文件名不得与清单重复，
    落盘重复自动去重同步引用（repair_segment_format_text）。
    """
    uploads = []
    seen = set()
    scene_file = (f"s{scene}_{scene_name}.jpg" if scene and scene_name
                  else f"s{scene}_场景首帧.jpg" if scene
                  else "s0_场景首帧.jpg")
    uploads.append({"n": 1, "file": scene_file, "name": "场景首帧"})
    seen.add(scene_file)
    for name in speakers or []:
        f = f"01_{name}.jpg"
        if f in seen:
            continue
        seen.add(f)
        uploads.append({"n": len(uploads) + 1, "file": f, "name": name})
    return uploads


def _scene_name_from_block(block: dict) -> str:
    title = str((block or {}).get("title") or "")
    title = re.sub(r"\d+:\d{1,2}\s*[-–~]\s*\d+:\d{1,2}", "", title)
    parts = [x.strip(" #") for x in re.split(r"[｜|]", title) if x.strip()]
    for part in reversed(parts):
        if re.fullmatch(r"(?:第?\s*\d+\s*场|场\s*\d+)", part):
            continue
        subs = [x.strip() for x in re.split(r"[·・]", part) if x.strip()]
        # 地点优先：末段是价格话术（山珍海味9.9六包）时取地点段，
        # 不把台词价格当场景名
        subs.sort(key=lambda x: bool(_PRICE_PITCH_RE.search(x)))
        for sub in subs:
            name = re.sub(r"[\s/\\:：*?\"<>|]+", "", sub)
            name = _PRICE_PITCH_RE.sub("", name).strip("_-")
            if name and not _PRICE_PITCH_RE.search(name):
                return name[:20]
    return ""


def plan_segment_dialogues(script_text: str,
                           target_seconds: float = 0,
                           *, start_index: int = 1,
                           only_lines: list | None = None) -> dict:
    """②台词 → ③分段规划（纯确定性，不调模型）。

    全量模式（only_lines=None）：按②逐场分配，场时长取场标题
    跨度（无跨度取台词说话×1.75动作反应），每场段数=
    ceil(场时长/26) 与台词量下限取大，台词按说话时长均衡顺序
    切分到各段（不跨场、不重叠、不遗漏）；无台词场按动作段规划。
    续写模式（only_lines=缺失台词清单）：只规划缺失台词，段号从
    start_index 起，每段预算=说话×1.5 封顶26s 顺序装箱。
    每段预算秒数=场时长/段数（5–28s），台词镜秒数逐句标注
    （字数÷情绪语速+0.3停顿），剩余预算是无台词动作/反应镜，
    不许拉长台词镜凑预算（拖延镜源头）。
    """
    import math as _math
    if only_lines is not None:
        lines = [dict(x, normalized=normalize_dialogue(x["text"]),
                      emotion=x.get("emotion") or "平静叙事")
                 for x in only_lines]
        bins: list[list[dict]] = []
        cur, cur_speech = [], 0.0
        for ln in lines:
            sp = _line_speech_seconds(ln)
            if cur and (cur_speech + sp) * 1.5 > 26:
                bins.append(cur)
                cur, cur_speech = [], 0.0
            cur.append(ln)
            cur_speech += sp
        if cur:
            bins.append(cur)
        segments = []
        for i, blines in enumerate(bins):
            speech = round(sum(_line_speech_seconds(x) for x in blines), 1)
            budget = float(min(28, max(5, round(speech * 1.5))))
            segments.append({
                "index": start_index + i,
                "scene": blines[0].get("scene"),
                "budget_seconds": budget,
                "speech_seconds": speech,
                "action_seconds": round(max(0.0, budget - speech), 1),
                "lines": blines,
                "speakers": list(dict.fromkeys(
                    x["speaker"] for x in blines)),
                "uploads": _plan_segment_uploads(
                    blines[0].get("scene"),
                    list(dict.fromkeys(x["speaker"] for x in blines)))})
        return {"segments": segments, "segment_count": len(segments),
                "total_budget_seconds": round(
                    sum(s["budget_seconds"] for s in segments), 1),
                "dialogue_lines": len(lines),
                "dialogue_chars": sum(len(x["normalized"])
                                       for x in lines),
                "mode": "continue"}
    blocks = script_scene_blocks(script_text or "")
    all_lines = extract_script_dialogues(script_text or "")
    by_scene: dict = {}
    for ln in all_lines:
        by_scene.setdefault(ln.get("scene"), []).append(ln)
    segments = []
    idx = start_index
    scene_keys = [b["scene"] for b in blocks] or sorted(
        k for k in by_scene if k is not None)
    for scene in scene_keys:
        block = next((b for b in blocks if b["scene"] == scene), {})
        lines = by_scene.get(scene) or []
        speech_total = sum(_line_speech_seconds(x) for x in lines)
        scene_seconds = float(block.get("span_seconds") or 0) or \
            round(speech_total * 1.75, 1) or 12.0
        # 台词密场：说话×1.35 动作反应下限优先于场跨度（场7跨度
        # 37s 但说话32.8s，2段预算18.5s 才装得下不压缩语速）
        scene_seconds = max(scene_seconds, speech_total * 1.35)
        n_seg = max(1, _math.ceil(scene_seconds / 26))
        # 台词按说话时长均衡顺序切 n_seg 份（贪心：累计达到均分点切）
        bins = [[] for _ in range(n_seg)]
        if lines:
            per = speech_total / n_seg
            bi, acc = 0, 0.0
            for ln in lines:
                if bi < n_seg - 1 and bins[bi] and acc >= per:
                    bi += 1
                    acc = 0.0
                bins[bi].append(ln)
                acc += _line_speech_seconds(ln)
        budget_each = float(min(28, max(5, round(scene_seconds / n_seg))))
        for blines in bins:
            speech = round(sum(_line_speech_seconds(x) for x in blines), 1)
            segments.append({
                "index": idx, "scene": scene,
                "budget_seconds": budget_each,
                "speech_seconds": speech,
                "action_seconds": round(
                    max(0.0, budget_each - speech), 1),
                "lines": blines,
                "speakers": list(dict.fromkeys(
                    x["speaker"] for x in blines)),
                "uploads": _plan_segment_uploads(
                    scene,
                    list(dict.fromkeys(x["speaker"] for x in blines)),
                    _scene_name_from_block(block))})
            idx += 1
    # 无场号台词（纯对白稿）兜底装箱，不静默丢句
    orphan = by_scene.get(None) or []
    if orphan and not blocks:
        sub = plan_segment_dialogues("", target_seconds,
                                     start_index=idx,
                                     only_lines=orphan)
        segments += sub["segments"]
    # 累计起止由系统按预算确定性生成，任务卡明示确切时间码，
    # 模型不自算全片累计（自算必写 11:xx 占位）
    _cursor = 0.0
    for _seg in segments:
        _seg["start_seconds"] = round(_cursor, 1)
        _cursor += float(_seg["budget_seconds"])
        _seg["end_seconds"] = round(_cursor, 1)
    return {"segments": segments, "segment_count": len(segments),
            "total_budget_seconds": round(
                sum(s["budget_seconds"] for s in segments), 1),
            "dialogue_lines": len(all_lines),
            "dialogue_chars": sum(len(x["normalized"])
                                   for x in all_lines),
            "mode": "full"}


def segment_plan_brief(plan: dict, *, max_segments: int = 60) -> str:
    """分段规划任务卡（注入③简报/续写指令，模型照卡填充）。

    每段明示：段号/场次/预算秒数（台词镜+动作镜拆分）/出镜
    说话人/台词原文逐句（字数÷情绪语速=镜秒数）。负向行由系统
    落盘自动补齐、段头起止由系统按分镜累计同步，模型不用默写
    负向模板、不用自己算全片累计时间码——只写段头秒数=分镜
    最大结束秒，起止写本段预算占位即可系统会重排。
    """
    segs = (plan or {}).get("segments") or []
    if not segs:
        return ""
    mode = plan.get("mode")
    head = (
        f"# 【系统分段规划·硬约束】共 {len(segs)} 段、台词 "
        f"{plan.get('dialogue_lines')} 句已由系统逐段分配完毕"
        + ("（续写规划：只补以下缺失台词段，已有段禁止重写）"
           if mode == "continue" else
           "（段数/段号/台词分配由系统定，模型不增删段、不调换"
           "台词顺序、不跨段挪句）")
        + "。逐段照任务卡填充画面/分镜：本段台词逐字写进分镜引文"
          "（人物说：\"原文\"），台词镜时长=字数÷情绪语速+0.3s停顿"
          "（任务卡已逐句算好），预算剩余秒数用无台词动作/反应/"
          "空镜补，禁止拉长台词镜凑预算、禁止均分镜时长；段头"
          "秒数=分镜最大结束秒，段头起止照任务卡累计时间码写"
          "（续写段写 0:00–0:00 由系统按已有累计回填）；"
          "禁止写 11:xx–11:xx 类占位时间码，禁止段号后加括号"
          "备注；上传素材清单照任务卡系统清单逐字抄、只引用图N，"
          "同一文件只挂一次，反应人物/道具确需新增时接续图号且"
          "文件名不得与清单重复；每段负向行系统落盘自动补齐"
          "通用负向，模型可只写本段时代/画风补充负向或不写；"
          "出镜人物按任务卡说话人+画面反应人物逐个挂设定图"
          "（场景首帧图1必挂）。每批最多6段，落盘前系统按规划"
          "校验本批台词，缺句/串段当场打回只重写本批。\n"
          "分镜时间戳写法示例（台词镜紧凑、动作镜补预算、累计"
          "相接）：分镜1（0-3s）动作建立（无台词）；分镜2（3-6s）"
          "情绪：平静叙事，人物说：\"台词原文\"（15字÷5.6+0.3≈3s）；"
          "分镜3（6-9s）对方反应（无台词）。段头18s=分镜最大结束9s"
          "时禁止标18s，段头必须等于9s或补动作镜到18s。")
    rows = []
    for s in segs[:max_segments]:
        lines_txt = "；".join(
            f"{j + 1}){ln['speaker']}「{ln['text']}」"
            f"（{len(ln['normalized'])}字/{ln['emotion']}"
            f"≈{_line_speech_seconds(ln):.1f}s）"
            for j, ln in enumerate(s["lines"])) or "（无台词动作段）"
        _up = "、".join(
            f"图片{u['n']}={u['file']}（{u['name']}）"
            for u in s.get("uploads") or [])
        _range = ""
        if s.get("start_seconds") is not None:
            _range = (f"｜起止{_fmt_header_clock(s['start_seconds'])}"
                      f"–{_fmt_header_clock(s['end_seconds'])}")
        rows.append(
            f"- 段{s['index']}｜场{s['scene']}｜预算"
            f"{s['budget_seconds']:g}s（台词镜约{s['speech_seconds']:g}s"
            f"+动作/反应约{s['action_seconds']:g}s）{_range}"
            f"｜出镜说话人：{'、'.join(s['speakers']) or '无'}"
            f"｜上传清单（系统定，逐字抄）：{_up}｜台词：{lines_txt}")
    if len(segs) > max_segments:
        rows.append(f"- ……其余 {len(segs) - max_segments} 段规划"
                    "同口径，续写时系统逐批下发任务卡")
    return head + "\n" + "\n".join(rows)


def validate_segment_batch_plan(batch_text: str, plan: dict) -> list[str]:
    """批落盘前规划校验：本批每段台词逐字齐全、不串段、正文非空。

    返回错误列表（空=合格）。只校验规划内段号；规划外段号由
    段号连续校验拦截。台词匹配用归一化拼接（长句拆相邻分镜
    仍可匹配），串段只查≥6字句防短句误报。
    """
    segs = (plan or {}).get("segments") or []
    if not segs:
        return []
    by_index = {s["index"]: s for s in segs}
    parsed = parse_segment_prompts(batch_text or "")
    errs: list[str] = []
    for _u in parsed.get("unparsed_headings") or []:
        errs.append(
            f"第{_u['line']}行段标题未被解析识别、未落盘："
            f"「{_u['text']}」请按「## 段N｜场M｜标题｜起止｜Xs｜"
            "N分镜」重写本批标题（段号后不要加括号备注、起止照"
            "任务卡累计时间码、禁止 xx 占位）")
    for seg in parsed.get("segments") or []:
        declared = seg.get("declared_index") or seg["index"]
        card = by_index.get(declared)
        if card is None:
            continue
        label = seg.get("label") or f"段{declared}"
        if not (seg.get("prompt") or "").strip() \
                or not (seg.get("shots") or []):
            errs.append(
                f"{label} 正文为空/无分镜时间戳，未落盘：按任务卡"
                f"补齐本段{len(card['lines'])}句台词与分镜后重写本批"
                "（空段落盘会造成台词缺失与段号空占）")
            continue
        if card.get("scene") and seg.get("scene_no") \
                and seg["scene_no"] != card["scene"]:
            errs.append(
                f"{label} 场次与规划不符：规划场{card['scene']}，"
                f"本段写场{seg['scene_no']}，未落盘，请按任务卡改场号")
        joined = "".join(d["normalized"]
                          for d in extract_segment_dialogues(seg))
        if not joined:
            joined = normalize_dialogue(seg.get("prompt") or "")
        for ln in card["lines"]:
            if ln["normalized"] not in joined:
                errs.append(
                    f"{label} 缺规划台词：{ln['speaker']}「{ln['text']}」"
                    "须逐字写进本段分镜引文，未落盘，只重写本批补齐"
                    "（禁止改字/合并/挪到其它段）")
        own = {ln["normalized"] for ln in card["lines"]}
        for other in segs:
            if other["index"] == declared:
                continue
            for ln in other["lines"]:
                if len(ln["normalized"]) >= 6 \
                        and ln["normalized"] not in own \
                        and ln["normalized"] in joined:
                    errs.append(
                        f"{label} 串段台词：「{ln['text']}」是段"
                        f"{other['index']}规划台词，禁止提前写进本段，"
                        "未落盘，只重写本批")
                    break
    return errs


def speech_rate_report(parsed: dict) -> dict:
    """逐镜语速校验：台词字数/情绪档估算应有时长 vs 标注镜时长。

    应有时长 = 字数/档位语速 + 句末停顿0.3s（多句另加句间0.2s/句）。
    容差取 ±25% 与绝对秒数更宽者：压缩判定容差 max(25%, 1.0s)，
    拖延判定更宽（镜内常含动作/反应）max(60%, 2.5s)。
    解析不到逐镜时长的段明示 unverifiable，不静默通过。
    """
    issues, per_seg, unverifiable = [], {}, []
    for s in parsed.get("segments") or []:
        label = s.get("label") or f"段{s['index']}"
        shots = s.get("shots") or []
        if not shots:
            unverifiable.append(label)
            per_seg[s["index"]] = {"label": label, "chars": 0,
                                   "unverifiable": True}
            continue
        seg_chars = 0
        speak_seconds = 0.0
        expected_total = 0.0
        for sh in shots:
            dur = round(float(sh["end"]) - float(sh["start"]), 2)
            ds = extract_segment_dialogues(
                {"shots": [sh], "prompt": ""})
            chars = sum(len(d["normalized"]) for d in ds)
            if not chars:
                expected_total += dur
                continue
            emotion = ds[0]["emotion"]
            rate = SPEECH_RATES[emotion]
            pauses = 0.3 + 0.2 * max(0, len(ds) - 1)
            expected = chars / rate + pauses
            expected_total += expected
            seg_chars += chars
            speak_seconds += dur
            implied = round(chars / dur, 2) if dur > 0 else 0
            kind = ""
            if dur < expected - max(expected * 0.25, 1.0):
                kind = "compressed"
            elif dur > expected + max(expected * 0.6, 2.5):
                kind = "dragged"
            if kind:
                issues.append({
                    "segment": s["index"], "label": label,
                    "shot": sh.get("n"), "kind": kind,
                    "emotion": emotion,
                    "emotion_labeled": ds[0]["emotion_labeled"],
                    "chars": chars, "shot_seconds": dur,
                    "expected_seconds": round(expected, 1),
                    "implied_rate": implied, "rate": rate,
                    "text": "；".join(d["text"] for d in ds)[:80],
                    "message": (
                        f"{label}分镜{sh.get('n')}：台词{chars}字"
                        f"（{emotion}约{rate}字/秒）应约"
                        f"{expected:.1f}s，标注{dur:g}s，"
                        f"隐含语速{implied}字/秒，"
                        + ("疑似压缩台词（讲太快），拉长本镜/段时长"
                           if kind == "compressed" else
                           "疑似拖延台词（讲太慢），缩短本镜或加动作反应"))})
        suggested = round(min(SEGMENT_DURATION_MAX,
                              max(SEGMENT_DURATION_MIN, expected_total)), 1)
        per_seg[s["index"]] = {
            "label": label, "chars": seg_chars,
            "duration": s.get("duration"),
            "speak_seconds": round(speak_seconds, 1),
            "implied_rate": (round(seg_chars / speak_seconds, 2)
                             if speak_seconds else None),
            "expected_seconds": round(expected_total, 1),
            "suggested_seconds": suggested,
            "needs_split": expected_total > SEGMENT_DURATION_MAX,
            "unverifiable": False}
    # 12s 锚定分布异常：多数段卡 11–13s 但台词量差异大
    segs = [s for s in parsed.get("segments") or []
            if per_seg.get(s["index"], {}).get("chars")]
    anchor = None
    if len(segs) >= 10:
        in_band = [s for s in segs
                   if 11 <= float(s.get("duration") or 0) <= 13]
        chars_list = [per_seg[s["index"]]["chars"] for s in in_band]
        if len(in_band) / len(segs) >= 0.7 and chars_list and \
                max(chars_list) >= max(30, min(chars_list) * 1.8):
            anchor = {
                "band_count": len(in_band), "total": len(segs),
                "chars_min": min(chars_list), "chars_max": max(chars_list),
                "message": (
                    f"疑似12s锚定：{len(in_band)}/{len(segs)}段时长卡在"
                    f"11–13s，但台词量{min(chars_list)}–{max(chars_list)}字"
                    "差异大；段时长应由台词量+情绪语速决定，"
                    "密集段拉长（≤28s）、稀疏段缩短（≥5s）")}
    return {"issues": issues,
            "compressed": [x for x in issues if x["kind"] == "compressed"],
            "dragged": [x for x in issues if x["kind"] == "dragged"],
            "per_segment": per_seg, "unverifiable_segments": unverifiable,
            "anchor_warning": anchor, "rates": dict(SPEECH_RATES)}


def _segment_body_normalized(seg: dict) -> str:
    """段正文归一化（去图号引用/时间码/空白标点），供重复哈希。"""
    t = seg.get("prompt") or ""
    t = re.sub(r"分镜\s*\d+\s*[（(][^）)]*[）)]", "", t)
    t = re.sub(r"(?:图片|图)\s*\d+", "", t)
    return normalize_dialogue(t)


def duplicate_body_report(parsed: dict) -> dict:
    """③正文重复检测：归一化哈希完全相同=未完成；高相似=警告可放行。"""
    segs = parsed.get("segments") or []
    bodies = [(s, _segment_body_normalized(s)) for s in segs]
    by_hash: dict[str, list[dict]] = {}
    for s, body in bodies:
        if len(body) >= 50:
            by_hash.setdefault(
                hashlib.sha256(body.encode()).hexdigest(), []).append(s)
    exact = [{"segments": [x.get("label") or f"段{x['index']}"
                           for x in group],
              "indices": [x["index"] for x in group]}
             for group in by_hash.values() if len(group) > 1]
    exact_pairs = {(g["indices"][i], g["indices"][j])
                   for g in exact for i in range(len(g["indices"]))
                   for j in range(i + 1, len(g["indices"]))}
    similar = []
    shingles = []
    for s, body in bodies:
        grams = {body[i:i + 8] for i in range(max(0, len(body) - 7))}
        shingles.append((s, grams))
    for i in range(len(shingles)):
        for j in range(i + 1, len(shingles)):
            a, ga = shingles[i]
            b, gb = shingles[j]
            if (a["index"], b["index"]) in exact_pairs or not ga or not gb:
                continue
            sim = len(ga & gb) / max(1, len(ga | gb))
            if sim > 0.90:
                similar.append({
                    "segments": [a.get("label") or f"段{a['index']}",
                                 b.get("label") or f"段{b['index']}"],
                    "indices": [a["index"], b["index"]],
                    "similarity": round(sim, 3)})
    return {"exact_groups": exact, "similar_pairs": similar,
            "exact_count": sum(len(g["indices"]) for g in exact)}


DIALOGUE_DUP_MIN_CHARS = 20


def _segment_dialogue_concat(seg: dict) -> tuple[str, str]:
    """整段台词拼接（归一化口径与台词覆盖校验一致，含旁白/口播/
    画外音）+ 原文摘要。画面描述被改写不影响台词哈希——2026-12-18
    丝瓜抹布段17=19/18=20 台词逐字相同、正文相似度仅0.29/0.36，
    只查正文漏报，故台词单独成检。"""
    ds = extract_segment_dialogues(seg)
    return ("".join(d["normalized"] for d in ds),
            "；".join(d["text"] for d in ds))


def duplicate_dialogue_report(parsed: dict,
                              script_text: str | None = None) -> dict:
    """③台词级重复检测：整段台词归一化后完全相同且总字数≥20
    =重复判未完成（短句如「嗯」「推了」<20字不误报）；与②对照，
    剧本本身有意重复的台词按②出现次数放行，超出次数的后出现段
    才报（indices=超出段，⑤只拦超出段，首现段照常生成）；台词
    高度相似（>0.90）不完全相同只警告可人工放行，不判未完成、
    不拦生成（与既有正文高相似警告同口径）。无②时放行次数=1。"""
    segs = parsed.get("segments") or []
    items = []
    for seg in segs:
        norm, preview = _segment_dialogue_concat(seg)
        items.append((seg, norm, preview))
    script_joined = "".join(
        d["normalized"] for d in extract_script_dialogues(script_text or ""))
    by_hash: dict[str, list[tuple]] = {}
    for seg, norm, preview in items:
        if len(norm) >= DIALOGUE_DUP_MIN_CHARS:
            by_hash.setdefault(
                hashlib.sha256(norm.encode()).hexdigest(),
                []).append((seg, norm, preview))
    exact = []
    for group in by_hash.values():
        if len(group) < 2:
            continue
        norm = group[0][1]
        allowance = 1
        if script_joined:
            # ②里整段台词序列出现几次就放行几段（有意重复如口播
            # 复述/回声台词）；非连续拼接查不到时按1次，不误放行
            allowance = max(1, script_joined.count(norm))
        if len(group) <= allowance:
            continue
        excess = group[allowance:]
        exact.append({
            "segments": [x[0].get("label") or f"段{x[0]['index']}"
                         for x in group],
            "indices": [x[0]["index"] for x in excess],
            "all_indices": [x[0]["index"] for x in group],
            "excess_segments": [x[0].get("label") or f"段{x[0]['index']}"
                                for x in excess],
            "chars": len(norm), "script_allowance": allowance,
            "preview": group[0][2][:60]})
    exact.sort(key=lambda g: g["all_indices"][0])
    exact_pairs = {(g["all_indices"][i], g["all_indices"][j])
                   for g in exact
                   for i in range(len(g["all_indices"]))
                   for j in range(i + 1, len(g["all_indices"]))}
    similar = []
    shingles = []
    for seg, norm, preview in items:
        if len(norm) < DIALOGUE_DUP_MIN_CHARS:
            continue
        grams = {norm[i:i + 8] for i in range(max(0, len(norm) - 7))}
        shingles.append((seg, norm, preview, grams))
    for i in range(len(shingles)):
        for j in range(i + 1, len(shingles)):
            a, na, pa, ga = shingles[i]
            b, nb, pb, gb = shingles[j]
            if na == nb or not ga or not gb:
                continue
            if (a["index"], b["index"]) in exact_pairs:
                continue
            sim = len(ga & gb) / max(1, len(ga | gb))
            if sim > 0.90:
                similar.append({
                    "segments": [a.get("label") or f"段{a['index']}",
                                 b.get("label") or f"段{b['index']}"],
                    "indices": [a["index"], b["index"]],
                    "similarity": round(sim, 3),
                    "preview": pa[:60]})
    return {"exact_groups": exact, "similar_pairs": similar,
            "exact_count": sum(len(g["indices"]) for g in exact),
            "min_chars": DIALOGUE_DUP_MIN_CHARS}


def load_script_text(project_root: Path, ep: str = "EP001") -> str:
    f = Path(project_root) / "剧集" / ep / "剧本.md"
    return f.read_text(encoding="utf-8", errors="replace") \
        if f.is_file() else ""


DIALOGUE_RULE_BLOCK = """【台词完整+语速·硬规则】
1. 台词完整：逐句覆盖②剧本全部对白（含旁白/口播），原文不删字、
   不改字、不合并改写、不新增；长句只能在自然停顿处拆到相邻分镜，
   拼接后与原句逐字一致。写完逐场核对台词清单，缺一句即未完成。
2. 语速分档（字/秒）：平静/叙事约5.6、喜悦轻快约6.2、急促/怒斥
   约6.0、口播带货约6.0、悲伤/哽咽/低语约4.6、迟疑/沉思约4.8；
   喜怒哀乐时长不一，禁止全剧统一语速。每镜标注情绪与台词，
   分镜时长=台词字数/该情绪语速+句末停顿约0.3s+无台词动作/反应时间。
3. 禁止默认12s锚定：段时长由台词量+情绪语速+动作反应决定，
   在5–28s内自由拉长/缩短；台词密集段优先拉长到18–28s，
   仍装不下才拆段；台词稀疏段可短至5–8s，不拉长空镜凑12s。
   段数与总时长是台词和剧情的自然结果，不是生成指标。
4. 禁止为达到目标总时长拖慢语速、为塞进段长压缩语速、把无台词
   空镜时间算进台词时长、复制已有段正文/台词凑时长。
   与目标时长偏差时如实呈现实际总时长；调整只能拆分/合并分镜、
   增删无台词动作镜或回②改剧本。"""


def segment_completeness(parsed: dict, target_seconds: float,
                         model: str = "wan3",
                         characters: dict | None = None,
                         script_text: str | None = None,
                         duration_source: dict | None = None) -> dict:
    """③完整性对照（2026-12-18 新口径）。

    完成条件 = 台词全覆盖（有②可提取对白时）+ 无正文完全重复 +
    无台词完全重复（整段台词≥20字相同、超出②出现次数）+
    段号无缺口/无重复条目 + 无占位行。总时长与目标偏差只警告
    （超目标同样报警），不再以「总时长≥目标」判完成、不自动续写
    凑时长；续写只补缺失台词/缺失场次/段号缺口。语速异常、
    高相似段、12s锚定分布只警告可人工放行。
    script_text=None 时不查台词覆盖（旧调用兼容），页面/引擎/
    上传预览都应传入②剧本。
    """
    plan = plan_segments(target_seconds, model)
    lo, hi = plan["duration_min"], plan["duration_max"]
    segs = parsed.get("segments") or []
    latest: dict[tuple, dict] = {}
    counts: dict[tuple, int] = {}
    for s in segs:
        key = (s.get("declared_index") or s["index"], s.get("part") or "")
        latest[key] = s
        counts[key] = counts.get(key, 0) + 1
    actual = len(latest)
    dup_keys = sorted(k for k, v in counts.items() if v > 1)
    duplicate_segments = [f"段{n}{part}" for n, part in dup_keys]
    uniq = {"segments": list(latest.values())}
    total = round(sum(float(s.get("duration") or 0)
                      for s in latest.values()), 1)
    placeholders = int(parsed.get("placeholder_count") or 0)
    target = plan["total_seconds"]
    tolerance = min(SEGMENT_DURATION_MIN, max(1.0, target * 0.01))
    remaining = round(max(0.0, target - total), 1)
    deviation = round(total - target, 1)
    declared = sorted({n for n, _ in latest})
    gaps: list[int] = []
    if declared:
        gaps = [n for n in range(declared[0], declared[-1] + 1)
                if n not in declared]
    coverage = dialogue_coverage(script_text or "", uniq) \
        if script_text is not None else {
            "known": False, "total_lines": 0, "covered_lines": 0,
            "coverage": None, "missing": [], "missing_count": 0,
            "script_chars": 0, "covered_chars": 0,
            "note": "未传入②剧本，台词覆盖未校验"}
    # 缺失场次：②场号 vs ③段场号（两边都有场号才判，防误报）
    script_scenes = sorted({x["scene"] for x in
                            extract_script_dialogues(script_text or "")
                            if x["scene"]})
    seg_scenes = sorted({s["scene_no"] for s in latest.values()
                         if s.get("scene_no")})
    missing_scenes = [n for n in script_scenes if n not in seg_scenes] \
        if script_scenes and seg_scenes else []
    dup_body = duplicate_body_report(uniq)
    dup_dialogue = duplicate_dialogue_report(uniq, script_text)
    speech = speech_rate_report(uniq)
    # 续写段号：段号缺口优先；无缺口但缺台词/缺场时按缺失台词
    # 自然时长估算续写段数（每段承载约20s台词+动作，不锚定12s）
    if gaps:
        missing_segments = gaps
    elif coverage["missing_count"] or missing_scenes:
        # 缺失段数与续写规划同口径（横幅报13段、续写规划14段
        # 的口径差曾让用户对不上）：按缺失台词装箱规划计数
        start = (declared[-1] + 1) if declared else 1
        _plan = plan_segment_dialogues(
            script_text or "", target, start_index=start,
            only_lines=coverage["missing"])
        n = max(1, _plan["segment_count"]) if coverage["missing"] \
            else max(1, len(missing_scenes))
        missing_segments = list(range(start, start + n))
    else:
        missing_segments = []
    negative_missing = [s.get("label") or f"段{s['index']}"
                        for s in latest.values()
                        if s.get("negative_missing")]
    out_of_range = [s.get("label") or f"段{s['index']}"
                    for s in latest.values()
                    if not (lo <= float(s.get("duration") or 0) <= hi)]
    # 单段时长/段号顺序/上传文件名重复是硬格式问题：此前只算
    # out_of_range 却不进 complete，42s 段+乱序段号+重复文件名
    # 照样标完成进④⑤（2026-12-19 山珍海味）。现一律判未完成，
    # 恢复入口③「拆分超限段/重排段号」确定性修复。
    _fmt = segment_format_issues(parsed, model)
    unparsed_headings = parsed.get("unparsed_headings") or []
    # 段头/分镜时长不一致：横幅明示+一键同步入口；不改 complete
    # 口径（台词覆盖），否则一键自动化会误判③未完成去重跑文本
    # 阶段付费——拦截点在⑤生成前（validate/run_segment_api）
    duration_mismatches = duration_mismatch_report(uniq)
    complete = (actual > 0 and not dup_keys and not gaps
                and placeholders == 0
                and not dup_body["exact_groups"]
                and not dup_dialogue["exact_groups"]
                and not coverage["missing_count"]
                and not missing_scenes
                and not unparsed_headings
                and not _fmt["out_of_range"]
                and not _fmt["order_errors"]
                and not _fmt["duplicate_uploads"]
                and not _fmt.get("placeholder_timecodes"))
    mount = segment_mount_report(uniq, characters, model)
    target_count = actual + len(missing_segments) if actual else plan["count"]
    duration_warning = ""
    if actual and abs(deviation) > tolerance:
        duration_warning = (
            f"实际总时长{total:g}s，目标{target:g}s"
            + (f"（{(duration_source or {}).get('label')}）"
               if (duration_source or {}).get("label") else "")
            + f"，偏差{deviation:+g}s"
            f"（{'台词量超出/段时长偏长' if deviation > 0 else '台词量不足/段时长偏短'}）；"
            "总时长是台词自然结果，不靠改语速/复制段/拉长空镜凑数，"
            "调整只能拆合分镜、增删无台词动作镜或回②改剧本")
    return {"target_count": target_count, "actual_count": actual,
            "entry_count": len(segs),
            "duplicate_segments": duplicate_segments,
            "duplicate_count": len(segs) - actual,
            "missing_segments": missing_segments,
            "missing_count": len(missing_segments),
            "missing_scenes": missing_scenes,
            "over_count": 0,
            "target_seconds": target, "total_seconds": total,
            "duration_source": duration_source or {},
            "remaining_seconds": remaining,
            "duration_deviation": deviation,
            "duration_warning": duration_warning,
            "duration_min": lo, "duration_max": hi,
            "negative_missing_segments": negative_missing,
            "negative_missing_count": len(negative_missing),
            "duration_out_of_range": out_of_range,
            "duration_out_of_range_detail": _fmt["out_of_range"],
            "segment_order_errors": _fmt["order_errors"],
            "duplicate_upload_files": _fmt["duplicate_uploads"],
            "duplicate_declared": _fmt["duplicate_declared"],
            "format_issue_count": _fmt["issue_count"],
            "format_issue_messages": _fmt["messages"] + [
                f"第{u['line']}行标题未被解析识别：{u['text']}"
                for u in unparsed_headings],
            "unparsed_headings": unparsed_headings,
            "duration_mismatches": duration_mismatches,
            "duration_mismatch_count": len(duration_mismatches),
            "duration_mismatch_blocking_count":
                sum(1 for x in duration_mismatches if x["blocking"]),
            "dialogue_coverage": coverage,
            "duplicate_bodies": dup_body,
            "duplicate_dialogues": dup_dialogue,
            "speech_issues": speech["issues"],
            "speech_compressed_count": len(speech["compressed"]),
            "speech_dragged_count": len(speech["dragged"]),
            "speech_unverifiable_segments":
                speech["unverifiable_segments"],
            "anchor_warning": speech["anchor_warning"],
            "speech_rates": speech["rates"],
            "mount_missing_count": mount["missing_count"],
            "mount_missing_item_count": mount["missing_item_count"],
            "mount_missing_items": mount["missing_items"],
            "mount_tradeoff_items": mount["tradeoff_items"],
            "ref_over_limit_segments": mount["over_limit_segments"],
            "ref_limits": mount["ref_limits"],
            "placeholder_count": placeholders, "complete": complete}

def dedupe_segment_text(text: str) -> tuple[str, dict]:
    """清理③重复段与占位行：每段号保留最新一版（位置不动），占位行删除。
    返回 (新文本, {removed_entries, placeholder_removed, kept_count})。"""
    events = [(h.start(), "scene", h) for h in _PD_SCENE_HEAD.finditer(text)]
    events += [(h.start(), "seg", h) for h in _SEG_HEAD.finditer(text)]
    events += [(h.start(), "seg", h) for h in _SEG_HEAD_BARE.finditer(text)]
    events += [(h.start(), "seg", h)
               for h in _SEG_HEAD_XIAOJIE.finditer(text)]
    events.sort(key=lambda x: x[0])
    seg_events = [(pos, h) for pos, kind, h in events if kind == "seg"]
    # 每段块范围：段标题到下一个段/场标题（场标题不吞进上一段）
    bounds = [pos for pos, _, _ in events]
    blocks = []
    for pos, h in seg_events:
        end = next((b for b in bounds if b > pos), len(text))
        blocks.append((pos, end, (int(h.group(1)), h.group(2) or "")))
    last_pos: dict[tuple, int] = {}
    for pos, _end, key in blocks:
        last_pos[key] = pos
    drop = [(pos, end) for pos, end, key in blocks if last_pos[key] != pos]
    kept = text
    for pos, end in sorted(drop, reverse=True):
        kept = kept[:pos] + kept[end:]
    kept, placeholder_removed = strip_placeholder_lines(kept)
    return kept, {"removed_entries": len(drop),
                  "placeholder_removed": placeholder_removed,
                  "kept_count": len(last_pos)}


def cleanup_duplicate_segments(p, ep: str = "EP001",
                               expected_mtime: int | None = None) -> dict:
    """一键清理③重复段/占位行（页面确认后调用）：旧版备份到 历史/，
    每段号保留最新完整版。无重复无占位时明确报错不写文件。"""
    f = _prompts_path(p.root, ep)
    if not f.is_file():
        raise ValueError("还没有视频提示词.md，无可清理")
    _check_doc_mtime(f, expected_mtime, "视频提示词.md")
    text = f.read_text(encoding="utf-8", errors="replace")
    cleaned, info = dedupe_segment_text(text)
    if not info["removed_entries"] and not info["placeholder_removed"]:
        raise ValueError("没有重复段或占位行，无需清理")
    backup = _backup_doc_version(p, f)
    f.write_text(cleaned, encoding="utf-8")
    parsed = parse_segment_prompts(cleaned)
    return {**info, "backup": backup,
            "segment_count": len(parsed["segments"]),
            "total_seconds": parsed["total_seconds"]}


def validate_segments(parsed: dict, model: str = "wan3", *,
                      require_segment_negative: bool = False,
                      strict_duration_range: bool = False,
                      require_mounts: bool = False,
                      characters: dict | None = None,
                      script_text: str | None = None) -> list[str]:
    """段提示词硬校验：编号连续、上传素材编号连续且不超模型参考图上限、
    分镜时间戳首尾相接、段时长在模型范围内、引用词与模型一致。

    strict_duration_range=True（新生成）单段严格 5–28s 与模型范围
    交集；默认只查模型 API 范围，旧文档（如 11.8s/4s 段）不受影响。
    require_segment_negative=True 时每段代码块必须带「负向：」行；
    默认缺失只在完整性里标记、⑤提交自动补齐，不阻断旧文档。
    require_mounts=True（新生成）出镜漏挂/错造型报错打回修正；
    默认漏挂只进完整性报告提示，旧文档不阻断⑤生成。参考素材
    超限（图片≤10/视频≤5/音频≤5 与模型上限取交集）恒报错：
    ③生成时就限制，⑤提交前拦截，不等接口报错。
    """
    spec = model_spec(model)
    errors: list[str] = []
    segs = parsed.get("segments") or []
    for _u in parsed.get("unparsed_headings") or []:
        errors.append(
            f"第{_u['line']}行标题未被解析识别（未静默合并进上一段）："
            f"{_u['text']}——请改成「### 段N｜场M｜标题｜起止｜Xs｜N分镜」")
    if not segs:
        diag = parsed.get("diagnosis") or ""
        return [f"未解析到任何段。{diag}（{SEGMENT_FORMAT_HINT}）"]
    if parsed.get("placeholder_count"):
        errors.append(f"文档含 {parsed['placeholder_count']} 行生成占位符，"
                      "清理占位行后按缺失段号续写补齐")
    prev_declared, prev_part = 0, ""
    for pos, s in enumerate(segs, 1):
        tag = s.get("label") or f"段{s['index']}"
        # 段号连续按声明段号校验：段16上→段16下→段17 合法，
        # 内部 index 顺延不撞号；跳号/重号仍报错
        declared = s.get("declared_index") or s["index"]
        part = s.get("part") or ""
        if pos == 1:
            pass  # 节选文档可从任意号起（如小节32–52），只查后续连续
        elif declared == prev_declared:
            if not (prev_part == "上" and part == "下"):
                errors.append(f"{tag}: 段号重复（同段拆分请标上/下）")
        elif declared != prev_declared + 1:
            errors.append(f"{tag}: 段号不连续（期望段{prev_declared + 1}）")
        prev_declared, prev_part = declared, part
        if not s["uploads"]:
            errors.append(f"{tag}: 缺上传素材清单")
        ns = [u["n"] for u in s["uploads"]]
        if ns != list(range(1, len(ns) + 1)):
            errors.append(f"{tag}: 上传素材图号不连续 {ns}")
        _limits = ref_limits(model)
        _counts = dict(s.get("ref_counts") or {})
        _counts["image"] = len(s["uploads"])
        for _k, _unit in (("image", "张"), ("video", "条"), ("audio", "条")):
            if _counts.get(_k, 0) > _limits[_k]:
                errors.append(
                    f"{tag}: 参考{'图' if _k == 'image' else '视频' if _k == 'video' else '音频'} "
                    f"{_counts[_k]} {_unit}超上限 {_limits[_k]} {_unit}"
                    f"（{spec['label']}；③单段图片≤10/视频≤5/音频≤5，"
                    "请拆段或减挂：优先主出镜人物+场景+产品，"
                    "反应/背景人物与小道具先取舍）")
        files = [u["file"] for u in s["uploads"]]
        if len(set(files)) != len(files):
            _dupf = sorted({x for x in files if files.count(x) > 1})
            errors.append(f"{tag}: 上传素材文件名重复"
                          f"（{'、'.join(_dupf)}），同一素材只挂一次，"
                          "删重复项后图号顺延、引用同步；"
                          "或回③点「拆分超限段」一并去重")
        if not s["prompt"]:
            errors.append(f"{tag}: 缺提示词正文（代码块或纯文本正文）")
            continue
        if require_segment_negative and s.get("negative_missing", True):
            errors.append(f"{tag}: 缺每段负向行（代码块末尾须带「负向：…」）")
        if not s["shots"]:
            errors.append(f"{tag}: 提示词内无「分镜N（起-止s）」时间戳")
            continue
        prev_end = 0.0
        for sh in s["shots"]:
            if abs(sh["start"] - prev_end) > 0.15:
                errors.append(f"{tag}分镜{sh['n']}: 起始 {sh['start']}s 与上一镜结束 "
                              f"{prev_end}s 不相接")
            if sh["end"] <= sh["start"]:
                errors.append(f"{tag}分镜{sh['n']}: 结束秒必须大于起始秒")
            prev_end = sh["end"]
        _lo, _hi = (segment_duration_range(model) if strict_duration_range
                    else (spec["duration_min"], spec["duration_max"]))
        if not (_lo <= s["duration"] <= _hi):
            _dchars = sum(len(d["normalized"])
                          for d in extract_segment_dialogues(s))
            errors.append(f"{tag}: 段时长 {s['duration']}s 不在 {spec['label']} "
                          f"{_lo:g}–{_hi:g}s 范围"
                          + ("（新生成单段严格 5–28s 按剧情变）"
                             if strict_duration_range else "")
                          + f"，本段台词{_dchars}字/{len(s['shots'])}分镜；"
                          "禁止截断时长或压缩台词凑段长，"
                          "请在分镜边界拆成两段（台词逐字保留）"
                          "或回③点「拆分超限段」确定性拆分")
        # 段头/分镜时长不一致硬拦（分镜超时/跨度不符）：生成自检
        # 打回修正、上传预览明示、⑤ errors 拦截同口径；未填满
        # 只进完整性横幅警告，不在此报错放行
        _mm = s.get("duration_mismatch") or segment_duration_mismatch(s)
        if _mm and _mm["blocking"]:
            errors.append(_mm["message"])
        word = spec["ref_word"]
        if s.get("ref_declared"):
            continue
        for u in s["uploads"]:
            # 引用词写法兼容：图N / 图片N / @图片N 都算引用（模板
            # 导入的③常写图N、目标模型口径是图片N，不误报未引用）
            if not re.search(r"(?:@\s*)?(?:图片|图)\s*" + str(u["n"])
                             + r"(?!\d)", s["prompt"]):
                errors.append(f"{tag}: 提示词未引用{word}{u['n']}（{u['name']}）")
    for group in duplicate_body_report(parsed)["exact_groups"]:
        errors.append(
            "段正文完全重复：" + "、".join(group["segments"])
            + " 正文相同（疑似复制凑时长），判未完成；"
            "请重写指定段覆盖缺失台词/场次，禁止复制已有段")
    for group in duplicate_dialogue_report(
            parsed, script_text)["exact_groups"]:
        errors.append(
            "段台词完全重复：" + "=".join(group["segments"])
            + f" 整段台词{group['chars']}字逐字相同"
            f"（②只出现{group['script_allowance']}次，"
            f"超出段{'、'.join(group['excess_segments'])}），"
            f"台词「{group['preview']}…」，判未完成、⑤拦截超出段；"
            "请删段或重写指定段，禁止复制已有段台词凑时长")
    if script_text:
        cov = dialogue_coverage(script_text, parsed)
        for x in cov["missing"][:20]:
            errors.append(
                f"台词缺失：场{x['scene'] or '?'} {x['speaker']}："
                f"「{x['text'][:60]}」未在③逐字出现，"
                "续写只补缺失台词对应段落")
        if cov["missing_count"] > 20:
            errors.append(f"台词缺失共{cov['missing_count']}句"
                          f"（覆盖率{cov['coverage']:.0%}），逐句补齐")
    if require_mounts:
        mount = segment_mount_report(parsed, characters, model)
        for x in mount["missing_items"]:
            if x.get("tradeoff"):
                continue    # 已达上限的低优先级取舍已明示，不打回
            errors.append(
                f"{x['label']}: 出镜漏挂「{x['name']}"
                f"{x.get('look') or ''}」{x['reason']}，"
                "每段分镜出镜具名人物（含反应/背景/段尾入场）必须挂"
                "对应造型阶段设定图，场景/关键道具实物出镜同理；"
                "台词仅提及不挂、无名群演不挂")
    return errors


# ------------------------------------------------------------ 段格式确定性修复
# 2026-12-19 山珍海味：②→③生成产出段23=42s/段25=32s/段13,14=29s/
# 段39=30s、段号 1–29,37–42,30–36,43 乱序、段28 上传素材文件名
# 重复，完整性却标完成。根因：5–28s 只是生成指令软约束，write_file
# 每批落盘前不校验单段，模型停下后打回话术只让 append 补缺失段
# （修不了已落盘超限段），续写模式又关 strict 只查 API 4–30，
# segment_completeness 的 out_of_range 不进 complete、段号只查缺口
# 集合不查顺序。修复闭环：生成落盘前（engine write_file）与 Muse
# 回写确认前先跑本确定性修复——超限段按分镜边界拆分（台词逐字
# 保留、不截断时长不压缩台词）、乱序段按声明段号排序、重复上传
# 文件名去重并顺延图号引用；修不了的（单镜>28s/整段<5s）明示
# blocked 打回模型重写，校验通过才标完成。存量文档③横幅同入口
# 预览→确认写回（备份+登记映射迁移）。

def fix_segment_mounts_text(text: str, characters: dict | None = None,
                            model: str = "seedance-2.5",
                            only_labels: set | None = None
                            ) -> tuple[str, dict]:
    """漏挂确定性补挂（纯文本版，生成落盘/一键补挂共用）。

    已知资产（全片有先例文件名）追加进段上传清单+补引用句；
    错造型换正确造型文件；超10张上限低优先级不补列 tradeoff；
    无先例不编造列 skipped。群像（村婶们）由成员覆盖不误补。
    """
    parsed = parse_segment_prompts(text)
    report = segment_mount_report(parsed, characters, model)
    if not report["missing_items"]:
        return text, {"fixed": [], "skipped": [], "tradeoff": [],
                      "report": report}
    limits = report["ref_limits"]
    events = [(h.start(), "scene", h)
              for h in _PD_SCENE_HEAD.finditer(text)]
    events += [(h.start(), "seg", h) for h in _SEG_HEAD.finditer(text)]
    events += [(h.start(), "seg", h)
               for h in _SEG_HEAD_BARE.finditer(text)]
    events += [(h.start(), "seg", h)
               for h in _SEG_HEAD_XIAOJIE.finditer(text)]
    events.sort(key=lambda x: x[0])
    seg_events = [(i, pos, h) for i, (pos, kind, h) in enumerate(events)
                  if kind == "seg"]
    fixed, skipped, tradeoff = [], [], []
    for order_idx in range(len(seg_events) - 1, -1, -1):
        i, pos, h = seg_events[order_idx]
        seg = parsed["segments"][order_idx] \
            if order_idx < len(parsed["segments"]) else None
        if not seg:
            continue
        if only_labels is not None and seg["label"] not in only_labels:
            continue  # append 批次只修本批，已有段原样保留
        items = report["segments"].get(seg["index"], {}).get("missing") \
            or []
        if not items:
            continue
        end = events[i + 1][0] if i + 1 < len(events) else len(text)
        block = text[pos:end]
        um = _UPLOAD_LINE.search(block)
        if not um:
            skipped += [{**x, "skip_reason": "本段无上传素材清单行，"
                         "请在③编辑里手动补挂"} for x in items]
            continue
        word = "图片" if "图片" in um.group(1) else "图"
        cur = len(seg.get("uploads") or [])
        adds, refs = [], []
        for x in items:
            if not x.get("asset_file"):
                skipped.append({**x, "skip_reason":
                                "全片无此资产先例，不知文件名，"
                                "请在③编辑里手动补挂"})
                continue
            if x.get("wrong_look"):
                wrong = next((u for u in seg["uploads"]
                              if (u.get("character") or "") == x["name"]),
                             None)
                if wrong and wrong["file"] != x["asset_file"]:
                    block = block.replace(f"`{wrong['file']}`",
                                          f"`{x['asset_file']}`", 1)
                    block = block.replace(f"（{wrong['name']}）",
                                          f"（{x['asset_name']}）", 1)
                    fixed.append(x)
                else:
                    skipped.append({**x, "skip_reason":
                                    "正确造型资产与已挂相同，"
                                    "请核对造型阶段"})
                continue
            if cur + len(adds) >= limits["image"]:
                tradeoff.append({**x, "skip_reason":
                                 f"本段已挂 {cur + len(adds)} 张达上限 "
                                 f"{limits['image']}，优先主出镜人物+场景"
                                 "+产品，此项取舍不补（拆段或减挂后可补）"})
                continue
            n = cur + len(adds) + 1
            adds.append(f"{word} {n} = `{x['asset_file']}`"
                        f"（{x['asset_name']}）")
            kind_txt = {"character": "人物形象", "scene": "场景"}.get(
                x["kind"], "道具")
            refs.append(f"{kind_txt}参考{word}{n}（{x['asset_name']}）。")
            fixed.append(x)
        if adds:
            line = um.group(0).rstrip()
            block = block.replace(um.group(0),
                                  line + "、" + "、".join(adds), 1)
            ref_txt = "".join(refs)
            shot_m = re.search(r"(?m)^分镜\s*1\s*[（(]|^镜号\s*1\s*[（(]",
                               block)
            if shot_m:
                block = (block[:shot_m.start()] + ref_txt + "\n"
                         + block[shot_m.start():])
            else:
                um2 = _UPLOAD_LINE.search(block)
                at = um2.end() if um2 else 0
                block = block[:at] + "\n" + ref_txt + block[at:]
        text = text[:pos] + block + text[end:]
    after = segment_mount_report(parse_segment_prompts(text),
                                 characters, model)
    return text, {"fixed": fixed, "skipped": skipped,
                  "tradeoff": tradeoff, "report": after}


def _repair_shot_speech_timing(block: str, seg: dict) -> tuple[str, list]:
    """单段拖延/压缩镜确定性缩/扩镜并重排时间戳（台词逐字不动）。

    台词镜时长钳回语速容差带：拖延镜缩到 应有+max(60%,2.5s)，
    压缩镜扩到 应有-max(25%,1s)；后续镜时间戳顺延重排。缩后
    整段<5s 补一镜无台词反应停顿到5s（不拉长台词镜）。返回
    (新块, [{shot, from, to, kind}])；分镜行对不齐原样返回。
    """
    shots = seg.get("shots") or []
    if not shots:
        return block, []
    lines = block.splitlines(keepends=True)
    shot_idx = [i for i, ln in enumerate(lines) if _SHOT_LINE.search(ln)]
    if len(shot_idx) != len(shots):
        return block, []
    changes = []
    new_durs = []
    for sh in shots:
        dur = round(float(sh["end"]) - float(sh["start"]), 2)
        ds = extract_segment_dialogues({"shots": [sh], "prompt": ""})
        chars = sum(len(d["normalized"]) for d in ds)
        if not chars:
            new_durs.append(dur)
            continue
        rate = SPEECH_RATES[ds[0]["emotion"]]
        expected = chars / rate + 0.3 + 0.2 * max(0, len(ds) - 1)
        hi = expected + max(expected * 0.6, 2.5)
        lo = expected - max(expected * 0.25, 1.0)
        if dur > hi:
            nd = max(1.0, int(hi * 2) / 2)
            changes.append({"shot": sh.get("n"), "kind": "dragged",
                            "from": dur, "to": nd})
            new_durs.append(nd)
        elif dur < lo:
            nd = -(-int(lo * 2) // 1) / 2 if lo * 2 == int(lo * 2) else (int(lo * 2) + 1) / 2
            changes.append({"shot": sh.get("n"), "kind": "compressed",
                            "from": dur, "to": nd})
            new_durs.append(nd)
        else:
            new_durs.append(dur)
    if not changes:
        return block, []
    total = round(sum(new_durs), 1)
    cursor = 0.0
    for k, li in enumerate(shot_idx):
        start, end = cursor, round(cursor + new_durs[k], 1)
        cursor = end
        lines[li] = _SHOT_LINE.sub(
            lambda mm, k=k, start=start, end=end: (
                f"分镜{k + 1}（{start:g}-{end:g}s）：{mm.group(4)}"),
            lines[li], count=1)
    if total < SEGMENT_DURATION_MIN:
        # 补无台词反应镜到5s，插在末镜之后（负向/音效行之前）
        need = round(SEGMENT_DURATION_MIN - total, 1)
        tail = (f"分镜{len(shots) + 1}（{total:g}-"
                f"{SEGMENT_DURATION_MIN:g}s）：反应停顿，人物神色"
                "变化、环境声延续（无台词）。\n")
        insert_at = shot_idx[-1] + 1
        lines.insert(insert_at, tail)
        changes.append({"shot": len(shots) + 1, "kind": "tail_reaction",
                        "from": 0, "to": need})
    return "".join(lines), changes


def _fill_segment_negative(block: str, seg: dict) -> tuple[str, bool]:
    """缺每段负向自动补通用负向（系统注入，不靠模型默写）。"""
    if not seg.get("negative_missing"):
        return block, False
    if not (seg.get("prompt") or "").strip():
        return block, False  # 空正文段不补负向掩盖，规划校验打回
    line = f"负向：{SEGMENT_NEGATIVE_CN}\n"
    # 插到代码块闭合 ``` 之前；无代码块追加段尾
    closes = [m.start() for m in re.finditer(r"(?m)^```\s*$", block)]
    if len(closes) >= 2:
        at = closes[-1]
        return block[:at] + line + block[at:], True
    return block.rstrip() + "\n" + line, True


def segment_format_issues(parsed: dict, model: str = "seedance-2.5") -> dict:
    """③硬格式问题清单：单段时长超 5–28s（与模型范围交集）、段号
    顺序不连续（按文档顺序查，不只查缺口集合）、上传素材文件名
    重复。完整性/生成打回/③横幅/⑤拦截共用同一口径。"""
    lo, hi = segment_duration_range(model)
    segs = parsed.get("segments") or []
    # 同段号重复条目只认最新一版（与完整性 total 口径一致），
    # 按其在文档中的位置排序
    latest_pos: dict[tuple, int] = {}
    for i, s in enumerate(segs):
        latest_pos[(s.get("declared_index") or s["index"],
                    s.get("part") or "")] = i
    ordered = [segs[i] for i in sorted(latest_pos.values())]
    out_of_range, order_errors, duplicate_uploads = [], [], []
    placeholder_timecodes = []
    prev_declared, prev_part = None, ""
    for s in ordered:
        label = s.get("label") or f"段{s['index']}"
        declared = s.get("declared_index") or s["index"]
        part = s.get("part") or ""
        if prev_declared is not None:
            if declared == prev_declared:
                if not (prev_part == "上" and part == "下"):
                    order_errors.append({
                        "index": s["index"], "label": label,
                        "expected": prev_declared + 1,
                        "message": f"{label}: 段号重复/顺序错乱"
                                   f"（期望段{prev_declared + 1}）"})
            elif declared != prev_declared + 1:
                order_errors.append({
                    "index": s["index"], "label": label,
                    "expected": prev_declared + 1,
                    "message": f"{label}: 段号不连续"
                               f"（期望段{prev_declared + 1}，"
                               "段块顺序与段号不一致）"})
        prev_declared, prev_part = declared, part
        dur = float(s.get("duration") or 0)
        if not (lo <= dur <= hi):
            dchars = sum(len(d["normalized"])
                         for d in extract_segment_dialogues(s))
            out_of_range.append({
                "index": s["index"], "label": label,
                "declared_index": declared, "duration": dur,
                "dialogue_chars": dchars, "shots": len(s.get("shots") or []),
                "message": f"{label}: 段时长 {dur:g}s 不在单段 "
                           f"{lo:g}–{hi:g}s 范围（台词{dchars}字/"
                           f"{len(s.get('shots') or [])}分镜），"
                           "须在分镜边界拆分，禁止截断/压缩台词"})
        if s.get("header_placeholder"):
            placeholder_timecodes.append({
                "index": s["index"], "label": label,
                "message": f"{label}: 段头起止是 xx 占位时间码，"
                           "点「拆分超限段/重排段号」系统按累计"
                           "时长回填，或照任务卡累计时间码改写"})
        files = [u["file"] for u in s.get("uploads") or []]
        dupf = sorted({x for x in files if files.count(x) > 1})
        if dupf:
            duplicate_uploads.append({
                "index": s["index"], "label": label, "files": dupf,
                "message": f"{label}: 上传素材文件名重复"
                           f"（{'、'.join(dupf)}），同一素材只挂一次"})
    # 重复段号明示（解析不聚合：每条段块独立成段、时长不相加，
    # 完整性 total 只认最新版并在横幅明示重复条目数）
    _key_counts: dict[tuple, int] = {}
    for s in segs:
        _k = (s.get("declared_index") or s["index"], s.get("part") or "")
        _key_counts[_k] = _key_counts.get(_k, 0) + 1
    duplicate_declared = [
        {"label": f"段{n}{part}", "count": c,
         "message": f"段{n}{part}: 段号重复{c}条（解析不聚合时长，"
                    "每条独立成段），请清理重复段保留最新版"
                    "或重排段号"}
        for (n, part), c in sorted(_key_counts.items()) if c > 1]
    messages = ([x["message"] for x in duplicate_declared]
                + [x["message"] for x in out_of_range]
                + [x["message"] for x in order_errors]
                + [x["message"] for x in duplicate_uploads]
                + [x["message"] for x in placeholder_timecodes])
    return {"out_of_range": out_of_range, "order_errors": order_errors,
            "duplicate_declared": duplicate_declared,
            "duplicate_uploads": duplicate_uploads,
            "placeholder_timecodes": placeholder_timecodes,
            "issue_count": len(messages), "messages": messages,
            "duration_min": lo, "duration_max": hi}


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


def _partition_shots(shots: list) -> list | None:
    """分镜序列切成每块 5–28s（块时长=末镜结束-首镜起始）：
    先最少块数，再块时长尽量均衡（42s 四镜切 20+22 而非
    10+32 式贴边）；单镜本身超 28s 或怎么切都有块<5s 返回
    None（确定性拆不了，打回模型在自然停顿处拆镜重写）。"""
    n = len(shots)
    if not n:
        return None
    total = float(shots[-1]["end"]) - float(shots[0]["start"])
    best = [None]

    def score(chunks):
        durs = [float(shots[b - 1]["end"]) - float(shots[a]["start"])
                for a, b in chunks]
        avg = total / len(durs)
        return (len(durs), max(durs),
                sum((d - avg) ** 2 for d in durs),
                tuple(-d for d in durs))

    def walk(i, chunks):
        if best[0] is not None and len(chunks) > len(best[0]):
            return
        if i == n:
            if chunks and (best[0] is None
                           or score(chunks) < score(best[0])):
                best[0] = list(chunks)
            return
        for j in range(i + 1, n + 1):
            dur = float(shots[j - 1]["end"]) - float(shots[i]["start"])
            if dur > SEGMENT_DURATION_MAX + 1e-9:
                break
            if dur < SEGMENT_DURATION_MIN - 1e-9:
                continue
            walk(j, chunks + [(i, j)])

    walk(0, [])
    return best[0]


def _dedupe_uploads_in_block(block: str) -> tuple[str, list]:
    """单段上传清单同文件名去重：保留首次出现，后续重复项删除、
    图号顺延，正文「图N/图片N」引用同步改号（重复项引用指向
    保留项）。返回 (新块, 被删文件名列表)。"""
    um = _UPLOAD_LINE.search(block)
    if not um:
        return block, []
    items = list(_UPLOAD_ITEM.finditer(um.group(1)))
    if not items:
        return block, []
    seen: dict[str, int] = {}
    mapping: dict[int, int] = {}
    kept, removed = [], []
    for m in items:
        n, fn, name = int(m.group(1)), m.group(2), m.group(3)
        fname = Path(fn).name if Path(fn).suffix.lower() in _IMG_EXTS \
            else f"{Path(fn).stem}.jpg"
        if fname in seen:
            mapping[n] = seen[fname]
            removed.append(fname)
            continue
        new_n = len(kept) + 1
        seen[fname] = new_n
        mapping[n] = new_n
        word = "图片" if m.group(0).startswith("图片") else "图"
        kept.append(f"{word} {new_n} = `{fn}`"
                    + (f"（{name}）" if name else ""))
    if not removed:
        return block, []
    head = um.group(0)[:um.start(1) - um.start()]
    new_line = head + "、".join(kept)
    block = block[:um.start()] + new_line + block[um.end():]

    def _renum(m):
        old = int(m.group(2))
        return m.group(1) + str(mapping.get(old, old))
    # 只改上传行之后的正文引用；占位符防连环改号
    pos = block.find(new_line) + len(new_line)
    body = re.sub(r"((?:@\s*)?(?:图片|图)\s*)(\d+)(?!\d)",
                  lambda m: m.group(1) + "\x00" + str(
                      mapping.get(int(m.group(2)), int(m.group(2))))
                  + "\x00", block[pos:])
    return block[:pos] + body.replace("\x00", ""), removed


def _dedupe_reference_lines(block: str) -> str:
    """同一参考行重复堆叠去重（每次修复/补挂追加不去重曾堆8次）。"""
    seen, out = set(), []
    for ln in block.splitlines(keepends=True):
        key = ln.strip()
        if key and re.fullmatch(
                r"(?:人物形象|场景|道具)?参考(?:图片|图)\s*\d+"
                r"(?:（[^）]*）)?。?", key):
            if key in seen:
                continue
            seen.add(key)
        out.append(ln)
    return "".join(out)


def _reference_unreferenced_uploads_in_block(block: str) -> tuple[str, list]:
    """上传清单正文未引用图N：补一条参考句（不摘挂载）。

    段35式挂了村婶甲/宁母但分镜没引用图号：补引用后⑤不再报
    未引用，人物一致性保留；已有同参考句不重复追加。
    """
    block = _dedupe_reference_lines(block)
    um = _UPLOAD_LINE.search(block)
    if not um:
        return block, []
    items = list(_UPLOAD_ITEM.finditer(um.group(1)))
    if not items:
        return block, []
    body = block[um.end():]
    referenced = {int(m.group(1)) for m in re.finditer(
        r"(?:@\s*)?(?:图片|图)\s*(\d+)(?!\d)", body)}
    adds, names = [], []
    for m in items:
        n, fn, name = int(m.group(1)), m.group(2), m.group(3)
        if n in referenced:
            continue
        word = "图片" if m.group(0).startswith("图片") else "图"
        label = (name or Path(fn).stem).strip()
        kind_txt = "场景" if "场景" in label else "人物形象"
        line = f"{kind_txt}参考{word}{n}（{label}）。"
        if line not in block:
            adds.append(line)
            names.append(Path(fn).name)
    if not adds:
        return block, []
    # 参考句须进提示词正文（代码块内首镜前），放上传行后代码块外
    # 解析器不认、⑤仍报未引用
    shot_m = re.search(r"(?m)^分镜\s*1\s*[（(]", block)
    if shot_m:
        at = shot_m.start()
        return block[:at] + "".join(adds) + "\n" + block[at:], names
    at = um.end()
    return block[:at] + "\n" + "".join(adds) + block[at:], names


def _rewrite_head_tokens(head: str, *, declared: int, part: str,
                         start: float, dur: float, shots: int) -> str:
    """段头行改段号/起止/秒数/分镜数 token，其余标题逐字保留。"""
    toks = head.split("｜")
    if toks:
        toks[0] = re.sub(
            r"(段|小节)(\s*)\d+\s*(?:上|下)?",
            lambda m: f"{m.group(1)}{m.group(2)}{declared}{part}",
            toks[0], count=1)
    for i, tok in enumerate(toks):
        t = tok.strip()
        if (_HEADER_RANGE_TOKEN.fullmatch(t)
                or _HEADER_PLACEHOLDER_RANGE.fullmatch(t)):
            toks[i] = (f"{_fmt_header_clock(start)}–"
                       f"{_fmt_header_clock(start + dur)}")
        elif re.fullmatch(r"(?:约\s*)?\d+(?:\.\d+)?\s*s(?:——.*)?", t):
            toks[i] = f"{dur:g}s"
        elif re.fullmatch(r"\d+\s*分镜", t):
            toks[i] = f"{shots}分镜"
    return "｜".join(toks)


def repair_segment_format_text(text: str, model: str = "seedance-2.5",
                               *, renumber: bool = True,
                               characters: dict | None = None,
                               only_labels: set | None = None,
                               script_text: str = "",
                               drop_duplicate_dialogue: bool = False,
                               sync_header: bool = True
                               ) -> tuple[str, dict]:
    """确定性修复③硬格式问题（纯文本变换，预览/生成落盘/确认共用）。

    - 上传素材同文件名去重（图号顺延+引用同步）；
    - 超 28s 段按分镜边界拆分，台词/分镜正文逐字保留，镜号与
      时间戳在子段内从 0 重排，段头起止按累计时长重排；
    - 段号乱序按声明段号排序（场标题留在原槽位）；renumber=True
      拆分后全段顺序重排段号（存量修复），False 时两拆用上/下
      保留原段号（生成中途落盘不扰动后续批次段号），三拆以上
      仍须重排并在 plan 明示；
    - 单镜>28s/整段<5s/无分镜时间戳拆不了：原样保留并列 blocked，
      不静默截断。台词拼接修复前后不一致则整体放弃返回原文。
    """
    text = text or ""
    parsed = parse_segment_prompts(text)
    segs = parsed["segments"]
    plan = {"before_count": len(segs), "after_count": len(segs),
            "before_seconds": parsed["total_seconds"],
            "after_seconds": parsed["total_seconds"],
            "splits": [], "deduped_uploads": [], "blocked": [],
            "order_sorted": False, "renumbered": False,
            "negatives_filled": [], "speech_timing_fixed": [],
            "header_synced": [], "mounts_fixed": [], "referenced_unreferenced": [],
            "dropped_duplicate_dialogue": [],
            "declared_mapping": [], "registry_mapping": {},
            "dropped_registry": [],
            "dialogue_chars_before": 0, "dialogue_chars_after": 0,
            "changed": False, "remaining_issues": []}
    if not segs:
        return text, plan
    plan["dialogue_chars_before"] = sum(
        len(d["normalized"]) for s in segs
        for d in extract_segment_dialogues(s))
    # 文档切成 prefix + item 序列（场标题/段块），段块与 parsed 对齐
    events = [(h.start(), "scene", h)
              for h in _PD_SCENE_HEAD.finditer(text)]
    events += [(h.start(), "seg", h) for h in _SEG_HEAD.finditer(text)]
    events += [(h.start(), "seg", h)
               for h in _SEG_HEAD_BARE.finditer(text)]
    events += [(h.start(), "seg", h)
               for h in _SEG_HEAD_XIAOJIE.finditer(text)]
    events.sort(key=lambda x: x[0])
    if not events or sum(1 for _, k, _ in events if k == "seg") != len(segs):
        plan["blocked"].append("段块与解析段数不一致，未自动修复")
        return text, plan
    prefix = text[:events[0][0]]
    items = []          # {kind, block, seg(仅段), origin(内部段序)}
    seg_i = 0
    for i, (pos, kind, _h) in enumerate(events):
        end = events[i + 1][0] if i + 1 < len(events) else len(text)
        if kind == "scene":
            items.append({"kind": "scene", "block": text[pos:end]})
        else:
            items.append({"kind": "seg", "block": text[pos:end],
                          "seg": segs[seg_i], "origin": seg_i + 1})
            seg_i += 1
    if drop_duplicate_dialogue and script_text:
        # 生成落盘前：台词完全重复且超出②出现次数的超出段当场
        # 删除去重再落盘，不打回模型、不带问题进横幅
        _dup = duplicate_dialogue_report(parsed, script_text)
        _excess_idx = {i for g in _dup["exact_groups"]
                       for i in g.get("indices") or []}
        if _excess_idx:
            plan["dropped_duplicate_dialogue"] = sorted(_excess_idx)
            items = [it for it in items if it["kind"] != "seg"
                     or it["seg"]["index"] not in _excess_idx]
            segs = [s for s in segs if s["index"] not in _excess_idx]
    # 1) 上传去重 + 超限拆分（逐段）
    expanded = []
    for it in items:
        if it["kind"] != "seg":
            expanded.append(it)
            continue
        seg, block = it["seg"], it["block"]
        if only_labels is not None and seg["label"] not in only_labels:
            # append 批次已有段正文逐字保留，但确定性格式垃圾
            # （重复上传文件名/xx 占位段头）仍修：旧口径整段跳过，
            # 段21重复挂载、段31/32占位标题在续写后一直留横幅
            block, _removed_old = _dedupe_uploads_in_block(block)
            if _removed_old:
                plan["deduped_uploads"].append(
                    {"label": seg["label"], "files": _removed_old})
            block, _unref_old = _reference_unreferenced_uploads_in_block(block)
            if _unref_old:
                plan["referenced_unreferenced"].append(
                    {"label": seg["label"], "files": _unref_old})
            _dur = float(seg.get("shot_max_end") or 0) or \
                float(seg.get("duration") or 0)
            expanded.append({**it, "block": block, "dur": _dur,
                             "shots": len(seg.get("shots") or []),
                             "keep_head": not seg.get(
                                 "header_placeholder")})
            continue
        block, removed = _dedupe_uploads_in_block(block)
        block, _unref = _reference_unreferenced_uploads_in_block(block)
        if _unref:
            plan["referenced_unreferenced"].append(
                {"label": seg["label"], "files": _unref})
        # 兜底确定性修复（规划式生成后只处理残余）：缺负向系统
        # 补齐、拖延/压缩镜缩扩镜重排时间戳（台词逐字不动）
        block, _neg = _fill_segment_negative(block, seg)
        if _neg:
            plan["negatives_filled"].append(seg["label"])
        # 超28s段先走拆分/单镜拦截口径，不靠缩拖延镜把42s段
        # 缩成18s绕过拆分（台词镜可长，动作占时不判拖延）
        if float(seg.get("shot_max_end") or 0) > SEGMENT_DURATION_MAX:
            _timing = []
        else:
            block, _timing = _repair_shot_speech_timing(block, seg)
        if _timing:
            plan["speech_timing_fixed"].append(
                {"label": seg["label"], "shots": _timing})
            seg = parse_segment_prompts(block)["segments"][0] \
                if parse_segment_prompts(block)["segments"] else seg
            it = {**it, "seg": {**it["seg"],
                                "shots": seg.get("shots") or [],
                                "shot_max_end": seg.get("shot_max_end"),
                                "duration": seg.get("duration")}}
        if removed:
            plan["deduped_uploads"].append(
                {"label": seg["label"], "files": removed})
        shot_end = float(seg.get("shot_max_end") or 0)
        # 段时长以分镜最大结束为准（段头秒数/起止跨度是标注，
        # 0:00–0:00 占位或写错时系统按分镜累计同步段头，
        # 不再报「段头9s/分镜9s不一致」式跨度误报）
        dur = (shot_end or float(seg.get("duration") or 0)) if sync_header \
            else float(seg.get("duration") or 0)
        _mm = seg.get("duration_mismatch") or \
            segment_duration_mismatch(seg)
        if _mm and sync_header:
            plan["header_synced"].append(
                {"label": seg["label"],
                 "header_seconds": _mm["header_seconds"],
                 "shot_seconds": _mm["shot_seconds"],
                 "span_seconds": _mm["span_seconds"]})
        if SEGMENT_DURATION_MIN <= dur <= SEGMENT_DURATION_MAX:
            expanded.append({**it, "block": block, "dur": dur,
                             "shots": len(seg.get("shots") or [])})
            continue
        if dur < SEGMENT_DURATION_MIN and shot_end < SEGMENT_DURATION_MIN:
            plan["blocked"].append(
                f"{seg['label']} 段时长 {dur:g}s 不足 "
                f"{SEGMENT_DURATION_MIN:g}s，确定性拆分解决不了，"
                "请补动作/反应镜或与相邻段合并后重写该段")
            expanded.append({**it, "block": block, "dur": dur,
                             "shots": len(seg.get("shots") or [])})
            continue
        chunks = _partition_shots(seg.get("shots") or [])
        if not chunks:
            plan["blocked"].append(
                f"{seg['label']} 段时长 {dur:g}s 超限且单镜超 "
                f"{SEGMENT_DURATION_MAX:g}s 或无分镜时间戳，"
                "确定性拆分解决不了，请打回模型在自然停顿处"
                "拆镜重写该段（台词逐字保留）")
            expanded.append({**it, "block": block, "dur": dur,
                             "shots": len(seg.get("shots") or [])})
            continue
        if len(chunks) == 1:
            # 段头秒数虚高、分镜本身在范围内：同步段头到分镜秒数
            cdur = float(seg["shots"][chunks[0][1] - 1]["end"]) \
                - float(seg["shots"][chunks[0][0]]["start"])
            expanded.append({**it, "block": block, "dur": cdur,
                             "shots": len(seg["shots"]), "head_sync": True})
            plan["splits"].append({
                "label": seg["label"], "from_seconds": dur,
                "to_seconds": [cdur], "head_sync_only": True,
                "dialogue_chars": sum(
                    len(d["normalized"])
                    for d in extract_segment_dialogues(seg))})
            continue
        # 按分镜行拆块：代码块内首镜前/末镜后行每子段原样带入
        lines = block.splitlines(keepends=True)
        shot_line_idx = [i for i, ln in enumerate(lines)
                         if _SHOT_LINE.search(ln)]
        if len(shot_line_idx) != len(seg.get("shots") or []):
            plan["blocked"].append(
                f"{seg['label']} 分镜行与解析镜数不一致，未自动拆分")
            expanded.append({**it, "block": block, "dur": dur,
                             "shots": len(seg.get("shots") or [])})
            continue
        pre = lines[:shot_line_idx[0]]
        post = lines[shot_line_idx[-1] + 1:]
        shot_lines = []
        for k, li in enumerate(shot_line_idx):
            nxt = shot_line_idx[k + 1] if k + 1 < len(shot_line_idx) \
                else shot_line_idx[-1] + 1
            shot_lines.append(lines[li:nxt])
        head_line = lines[0]
        to_seconds = []
        for ci, (a, b) in enumerate(chunks):
            base = float(seg["shots"][a]["start"])
            cdur = float(seg["shots"][b - 1]["end"]) - base
            to_seconds.append(round(cdur, 1))
            body_lines = list(pre[1:])
            for k in range(a, b):
                for ln in shot_lines[k]:
                    m = _SHOT_LINE.search(ln)
                    if m and ln is shot_lines[k][0]:
                        ln = _SHOT_LINE.sub(
                            lambda mm, k=k, base=base: (
                                f"分镜{k - a + 1}"
                                f"（{float(mm.group(2)) - base:g}-"
                                f"{float(mm.group(3)) - base:g}s）："
                                f"{mm.group(4)}"), ln, count=1)
                    body_lines.append(ln)
            body_lines += post
            part = ""
            if not renumber and len(chunks) == 2 and not seg.get("part"):
                part = "上" if ci == 0 else "下"
            expanded.append({
                "kind": "seg", "seg": seg, "origin": it["origin"],
                "split_part": ci, "part": part,
                "block": head_line + "".join(body_lines),
                "dur": cdur, "shots": b - a})
        plan["splits"].append({
            "label": seg["label"], "from_seconds": dur,
            "to_seconds": to_seconds, "head_sync_only": False,
            "dialogue_chars": sum(
                len(d["normalized"])
                for d in extract_segment_dialogues(seg))})
        plan["dropped_registry"].append(it["origin"])
    items = expanded
    # 2) 段号乱序：声明段号唯一时按声明号排序，场标题留原槽位
    seg_items = [it for it in items if it["kind"] == "seg"]
    declared_keys = [(it["seg"].get("declared_index") or it["seg"]["index"],
                      it.get("part") or it["seg"].get("part") or "")
                     for it in seg_items]
    # 乱序判定按原段（拆分子段同号相邻不算乱序）；原段号唯一
    # 才排序，重复段号不猜哪条是正文（清理重复段入口处理）
    _orig_keys = [(s.get("declared_index") or s["index"],
                   s.get("part") or "") for s in segs]
    order_bad = any(
        _orig_keys[i][0] > _orig_keys[i + 1][0]
        or (_orig_keys[i][0] == _orig_keys[i + 1][0]
            and not (_orig_keys[i][1] == "上"
                     and _orig_keys[i + 1][1] == "下"))
        for i in range(len(_orig_keys) - 1))
    if order_bad and only_labels is None and len(set(_orig_keys)) == len(_orig_keys):
        part_rank = {"上": 0, "": 1, "下": 2}
        sorted_segs = sorted(
            seg_items,
            key=lambda it: (it["seg"].get("declared_index")
                            or it["seg"]["index"],
                            part_rank.get(it.get("part")
                                          or it["seg"].get("part") or "", 1),
                            it.get("split_part") or 0))
        it_iter = iter(sorted_segs)
        items = [next(it_iter) if it["kind"] == "seg" else it
                 for it in items]
        seg_items = [it for it in items if it["kind"] == "seg"]
        plan["order_sorted"] = True
    # 3) 段号重排（存量修复或三拆以上）+ 段头起止累计重排
    need_renumber = renumber and (
        plan["splits"] or plan["order_sorted"]
        or any(declared_keys[i][0] != declared_keys[0][0] + i
               for i in range(len(declared_keys))))
    if not renumber and any(
            s["to_seconds"] and len(s["to_seconds"]) > 2
            for s in plan["splits"]):
        need_renumber = True
    first_declared = min((it["seg"].get("declared_index")
                          or it["seg"]["index"] for it in seg_items),
                         default=1)
    cursor = None
    for it in seg_items:
        if cursor is None:
            hs = it["seg"].get("header_start")
            cursor = float(hs) if hs is not None else 0.0
        it["start"] = cursor
        cursor += float(it["dur"])
    new_declared = first_declared
    registry_mapping = {}
    for pos, it in enumerate(seg_items, 1):
        seg = it["seg"]
        old_declared = seg.get("declared_index") or seg["index"]
        if need_renumber:
            declared, part = new_declared, ""
            new_declared += 1
        else:
            declared = old_declared
            part = it.get("part") or seg.get("part") or ""
        if declared != old_declared or part != (seg.get("part") or ""):
            plan["declared_mapping"].append({
                "from": seg["label"],
                "to": f"段{declared}{part}",
                "title": it["block"].splitlines()[0].strip()[:90]
                if it["block"].splitlines() else ""})
        it["new_declared"], it["new_part"] = declared, part
        if it["origin"] not in plan["dropped_registry"]:
            registry_mapping[it["origin"]] = pos
        head, sep, rest = it["block"].partition("\n")
        if it.get("keep_head") and not need_renumber:
            pass  # 已有段段头逐字保留
        elif seg.get("head_kind") == "seg":
            head = _rewrite_head_tokens(
                head, declared=declared, part=part, start=it["start"],
                dur=float(it["dur"]), shots=int(it["shots"]))
        else:
            head = re.sub(r"(段|小节)(\s*)\d+\s*(?:上|下)?",
                          lambda m: f"{m.group(1)}{m.group(2)}"
                                    f"{declared}{part}", head, count=1)
        it["block"] = head + sep + rest
    plan["renumbered"] = bool(need_renumber and plan["declared_mapping"])
    plan["registry_mapping"] = {str(k): v for k, v in
                                registry_mapping.items() if k != v}
    # 4) 场标题起止/共Xs/N段按修复后段序同步
    out_items = []
    seg_pos = 0
    seg_starts = [(it["start"], float(it["dur"])) for it in seg_items]
    for i, it in enumerate(items):
        if it["kind"] == "seg":
            seg_pos += 1
            out_items.append(it["block"])
            continue
        _scene_m = re.search(r"场\s*(\d+)", it["block"].splitlines()[0]
                             if it["block"].splitlines() else "")
        _scene_no = int(_scene_m.group(1)) if _scene_m else None
        following = []
        for jt in items[i + 1:]:
            if jt["kind"] == "scene":
                break
            if _scene_no is not None and jt["seg"].get("scene_no") \
                    not in (None, _scene_no):
                break
            following.append(jt)
        block = it["block"]
        if following and only_labels is None:
            start = following[0]["start"]
            total = sum(float(x["dur"]) for x in following)
            head, sep, rest = block.partition("\n")
            head = _HEADER_RANGE_TOKEN.sub(
                f"{_fmt_header_clock(start)}–"
                f"{_fmt_header_clock(start + total)}", head, count=1)
            head = re.sub(r"共\s*\d+(?:\.\d+)?\s*s",
                          f"共 {total:g}s", head, count=1)
            head = re.sub(r"\d+\s*段(?=[）)]|$)",
                          f"{len(following)} 段", head, count=1)
            block = head + sep + rest
        out_items.append(block)
    new_text = prefix + "".join(out_items)
    if characters:
        new_text, _mount = fix_segment_mounts_text(
            new_text, characters, model, only_labels=only_labels)
        plan["mounts_fixed"] = [
            {"label": x["label"], "name": x["name"]}
            for x in _mount["fixed"]]
        # 补挂后终局再去重/摘未引用，保证一键修复清零不回潮
        _final = parse_segment_prompts(new_text)
        for _s in _final["segments"]:
            pass
        _blocks = re.split(r"(?m)(?=^#{2,4}\s*段\s*\d+)", new_text)
        _out = []
        for _b in _blocks:
            if re.match(r"#{2,4}\s*段\s*\d+", _b):
                _b, _rm = _dedupe_uploads_in_block(_b)
                _b, _un = _reference_unreferenced_uploads_in_block(_b)
            _out.append(_b)
        new_text = "".join(_out)
    new_parsed = parse_segment_prompts(new_text)
    plan["after_count"] = len(new_parsed["segments"])
    plan["after_seconds"] = new_parsed["total_seconds"]
    plan["dialogue_chars_after"] = sum(
        len(d["normalized"]) for s in new_parsed["segments"]
        for d in extract_segment_dialogues(s))
    if not plan["dropped_duplicate_dialogue"] and \
            plan["dialogue_chars_after"] != plan["dialogue_chars_before"]:
        plan["blocked"].append(
            "修复后台词字数变化（"
            f"{plan['dialogue_chars_before']}→"
            f"{plan['dialogue_chars_after']}），已放弃自动修复保留原文")
        return text, plan
    plan["remaining_issues"] = segment_format_issues(
        new_parsed, model)["messages"]
    plan["changed"] = new_text != text
    return new_text, plan


def repair_segment_format(p, ep: str = "EP001", *, confirm: bool = False,
                          expected_mtime: int | None = None) -> dict:
    """③拆分超限段/重排段号/上传去重：confirm=False 只预览（拆后
    段数/每段秒数/台词覆盖/总时长/段号映射/受影响选定版，不写盘
    不计费）；confirm=True 备份旧③+旧段版本.json 后写回并迁移
    版本登记（被拆段登记解除、视频文件保留）。"""
    f = _prompts_path(p.root, ep)
    if not f.is_file():
        raise ValueError("还没有视频提示词.md，无可修复")
    text = f.read_text(encoding="utf-8", errors="replace")
    new_text, plan = repair_segment_format_text(
        text, renumber=True,
        characters=load_character_table(p.root, ep)["characters"])
    reg = _load_seg_registry(p.root, ep)
    affected = []
    for old_i in plan["dropped_registry"]:
        entry = reg.get(str(old_i)) or {}
        if entry.get("versions"):
            affected.append({"index": old_i,
                             "versions": len(entry["versions"]),
                             "selected": entry.get("selected") or 0,
                             "note": "被拆段原视频与子段不对应，"
                                     "登记解除（文件保留、旧登记备份）"})
    for old_s, new_i in plan["registry_mapping"].items():
        entry = reg.get(old_s) or {}
        if entry.get("selected"):
            affected.append({"from": int(old_s), "to": new_i,
                             "selected": entry["selected"],
                             "note": "选定版随段号映射迁移"})
    plan.update({"confirm": bool(confirm), "backup": "",
                 "registry_backup": "", "affected_selected": affected,
                 "existing_mtime": int(f.stat().st_mtime),
                 "issues_before": segment_format_issues(
                     parse_segment_prompts(text))["messages"]})
    if not confirm:
        return plan
    if not plan["changed"]:
        reasons = "；".join(plan["blocked"])
        raise ValueError("没有可确定性修复的段格式问题"
                         + (f"：{reasons}" if reasons
                            else "（段时长/段号/上传清单已合规）"))
    _check_doc_mtime(f, expected_mtime, "视频提示词.md")
    plan["backup"] = _backup_doc_version(p, f)
    reg_file = _seg_registry_path(p.root, ep)
    if reg_file.is_file() and (plan["registry_mapping"]
                               or plan["dropped_registry"]):
        hist = reg_file.parent / "历史"
        hist.mkdir(parents=True, exist_ok=True)
        n = len(list(hist.glob("段版本_v*.json"))) + 1
        dst = hist / f"段版本_v{n}.json"
        while dst.exists():
            n += 1
            dst = hist / f"段版本_v{n}.json"
        shutil.copyfile(reg_file, dst)
        plan["registry_backup"] = dst.relative_to(p.root).as_posix()
    with _SEG_REGISTRY_LOCK:
        reg = _load_seg_registry(p.root, ep)
        if plan["registry_mapping"] or plan["dropped_registry"]:
            dropped = set(plan["dropped_registry"])
            new_reg = {k: v for k, v in reg.items()
                       if not str(k).isdigit()}
            # 未移位的段登记原样保留
            moved_from = {int(k) for k in plan["registry_mapping"]}
            for k, v in reg.items():
                if str(k).isdigit() and int(k) not in dropped \
                        and int(k) not in moved_from:
                    new_reg[k] = v
            for old_s, new_i in plan["registry_mapping"].items():
                if old_s in reg:
                    new_reg[str(new_i)] = reg[old_s]
            _save_seg_registry(p.root, ep, new_reg)
        f.write_text(new_text, encoding="utf-8")
    plan["mtime"] = int(f.stat().st_mtime)
    return plan


# ------------------------------------------------------------ 一键同步段头
def _fmt_header_clock(sec: float) -> str:
    """段头起止时间码：整数秒 m:ss，小数秒保留一位（11.8s 段
    累计起止不四舍五入成整秒，防跨度被改出 >0.5s 误差）。"""
    sec = round(max(0.0, float(sec)), 1)
    m, s = int(sec // 60), round(sec - int(sec // 60) * 60, 1)
    return f"{m}:{int(s):02d}" if s == int(s) else f"{m}:{s:04.1f}"


def _rewrite_segment_head(line: str, new_start: float, new_dur: float,
                          has_range: bool, has_dur: bool) -> str:
    """只改段头行的起止时间码与秒数 token，标题/分镜数原样保留。"""
    range_txt = f"{_fmt_header_clock(new_start)}–{_fmt_header_clock(new_start + new_dur)}"
    dur_txt = f"{new_dur:g}s"
    if has_range:
        line = _HEADER_RANGE_TOKEN.sub(range_txt, line, count=1)
    if has_dur:
        line = re.sub(r"([｜|]\s*)(?:约\s*)?\d+(?:\.\d+)?\s*s"
                      r"(?=\s*(?:[｜|]|$))",
                      lambda m: m.group(1) + dur_txt, line, count=1)
    if not has_range and has_dur:
        line = re.sub(r"([｜|]\s*)" + re.escape(dur_txt) +
                      r"(?=\s*(?:[｜|]|$))",
                      lambda m: m.group(1) + range_txt + "｜" + dur_txt,
                      line, count=1)
    elif has_range and not has_dur:
        line = line.replace(range_txt, range_txt + "｜" + dur_txt, 1)
    return line


def sync_segment_duration_text(text: str, index: int | None = None) -> tuple:
    """按分镜最大结束秒同步段头（纯文本变换，预览/执行共用）。

    不一致段（超时/跨度不符/未填满）段头秒数改成分镜最大结束秒、
    起止按累计时长重排、后续段起止顺延；正文/台词逐字不动。
    同步后段长须 5–28s：超 28 明示拆段不截断、不足 5 明示补
    动作/合并，该段不改并列入 blocked。index 只同步指定段
    （后续段仍顺延）。返回 (新文本, plan)。"""
    text = text or ""
    parsed = parse_segment_prompts(text)
    heads = iter(_SEG_HEAD.finditer(text))
    changes, shifted, blocked, replacements = [], [], [], []
    cursor: float | None = None
    for seg in parsed["segments"]:
        h = next(heads, None) if seg.get("head_kind") == "seg" else None
        if h is None:
            # 裸段/小节格式无段头秒数可同步，只推进累计时长
            base = cursor if cursor is not None else 0.0
            cursor = base + float(seg.get("duration") or 0)
            continue
        header = seg.get("header_duration")
        shot = float(seg.get("shot_max_end") or 0)
        orig_start = seg.get("header_start")
        base_start = cursor if cursor is not None \
            else float(orig_start or 0)
        new_dur = float(header) if header is not None \
            else float(seg.get("duration") or 0)
        mm = seg.get("duration_mismatch")
        want = bool(mm) and (index is None or seg["index"] == index)
        dur_changed = False
        if want:
            if shot > SEGMENT_DURATION_MAX:
                blocked.append({
                    "index": seg["index"], "label": seg["label"],
                    "header_seconds": header, "shot_seconds": shot,
                    "reason": f"{seg['label']} 分镜最大结束{shot:g}s超单段"
                              f"上限{SEGMENT_DURATION_MAX:g}s，同步不截断，"
                              "请回③拆段后再同步/生成"})
            elif shot < SEGMENT_DURATION_MIN:
                blocked.append({
                    "index": seg["index"], "label": seg["label"],
                    "header_seconds": header, "shot_seconds": shot,
                    "reason": f"{seg['label']} 分镜最大结束{shot:g}s不足单段"
                              f"下限{SEGMENT_DURATION_MIN:g}s，同步不硬缩，"
                              "请补动作/反应镜或与相邻段合并后再同步"})
            else:
                new_dur = shot
                dur_changed = header is None or \
                    abs(new_dur - float(header)) \
                    > DURATION_MISMATCH_TOLERANCE
        # 起止重写条件：本段改时长/跨度不符，或前段改时长使本段
        # 原起止与累计时长错位（顺延）；原有间隔/重叠不擅自抹平
        span_bad = bool(mm and "span" in mm["kinds"])
        start_shifted = orig_start is not None and \
            abs(base_start - float(orig_start)) \
            > DURATION_MISMATCH_TOLERANCE
        if orig_start is not None and (dur_changed or span_bad
                                       or start_shifted):
            new_start = base_start
            new_line = _rewrite_segment_head(
                h.group(0), new_start, new_dur,
                has_range=True, has_dur=header is not None)
            if new_line != h.group(0):
                replacements.append((h.start(), h.end(), new_line))
                entry = {"index": seg["index"], "label": seg["label"],
                         "old_header_seconds": header,
                         "new_seconds": new_dur,
                         "shot_seconds": shot,
                         "old_range": f"{_fmt_header_clock(float(orig_start))}–"
                                      f"{_fmt_header_clock(float(seg['header_end']))}",
                         "new_range": f"{_fmt_header_clock(new_start)}–"
                                      f"{_fmt_header_clock(new_start + new_dur)}"}
                (changes if dur_changed or span_bad
                 else shifted).append(entry)
            cursor = new_start + new_dur
        elif dur_changed:
            # 段头只有秒数无起止：补起止（累计位置）+改秒数
            new_start = base_start
            new_line = _rewrite_segment_head(
                h.group(0), new_start, new_dur,
                has_range=False, has_dur=True)
            replacements.append((h.start(), h.end(), new_line))
            changes.append({"index": seg["index"], "label": seg["label"],
                            "old_header_seconds": header,
                            "new_seconds": new_dur, "shot_seconds": shot,
                            "old_range": "",
                            "new_range": f"{_fmt_header_clock(new_start)}–"
                                         f"{_fmt_header_clock(new_start + new_dur)}"})
            cursor = new_start + new_dur
        else:
            cursor = (float(orig_start) + new_dur
                      if orig_start is not None else base_start + new_dur)
    new_text = text
    for start, end, line in sorted(replacements, reverse=True):
        new_text = new_text[:start] + line + new_text[end:]
    total_before = parsed["total_seconds"]
    total_after = parse_segment_prompts(new_text)["total_seconds"] \
        if replacements else total_before
    plan = {"changes": changes, "shifted": shifted, "blocked": blocked,
            "changed_count": len(changes), "shifted_count": len(shifted),
            "total_before": total_before, "total_after": total_after,
            "total_delta": round(total_after - total_before, 1)}
    return new_text, plan


def sync_segment_durations(p, ep: str = "EP001", *, confirm: bool = False,
                           index: int | None = None,
                           expected_mtime: int | None = None) -> dict:
    """一键同步段头：confirm=False 只预览（改动段数/总时长变化/
    拆段拦截清单，不写盘不计费）；confirm=True 备份旧版到历史/
    后写回（与③其它编辑一致），正文台词不动。"""
    f = _prompts_path(p.root, ep)
    if not f.is_file():
        raise ValueError("还没有视频提示词.md，无可同步")
    text = f.read_text(encoding="utf-8", errors="replace")
    new_text, plan = sync_segment_duration_text(text, index=index)
    plan.update({"confirm": bool(confirm), "backup": "",
                 "existing_mtime": int(f.stat().st_mtime)})
    if not confirm:
        return plan
    if not plan["changes"] and not plan["shifted"]:
        reasons = "；".join(x["reason"] for x in plan["blocked"])
        raise ValueError("没有可同步的段头不一致"
                         + (f"：{reasons}" if reasons else
                            "（段头与分镜已一致）"))
    _check_doc_mtime(f, expected_mtime, "视频提示词.md")
    plan["backup"] = _backup_doc_version(p, f)
    f.write_text(new_text, encoding="utf-8")
    plan["mtime"] = int(f.stat().st_mtime)
    return plan


# ---------------------------------------------------------------- 素材提取
def asset_kind(filename: str, name: str = "") -> str:
    """按文件名约定判素材类别：s<数字><可选字母>_ 场景首帧、<数字>_ 人物、
    _ref_product / 产品|包装 产品图、*_使用 产品使用图、其余道具。"""
    fn = Path(filename).name
    stem = Path(fn).stem
    # 外部资产包目录即类别（…/场景图/01_….jpg、…/道具图/…、
    # …/产品参考/…、…/人物三视图/…）：目录优先于数字前缀，
    # 否则场景/道具的 01_ 前缀全被误判人物三视图
    dirs = "/".join(Path(str(filename)).parts[:-1])
    if "场景" in dirs:
        return "scene"
    if "道具" in dirs:
        return "prop"
    if "产品" in dirs:
        return "product_use" if "使用" in stem or "使用" in name \
            else "product"
    if "人物" in dirs:
        return "character"
    if "使用" in stem or "使用" in name:
        return "product_use"
    if stem.startswith("_ref_product") or "包装" in name or "产品" in name:
        return "product"
    if re.match(r"[sS]\d+[a-zA-Z]?_", stem) \
            or re.match(r"[sS]\d+[a-zA-Z]?$", stem):
        return "scene"
    if re.match(r"\d+_", stem) or re.match(r"C\d+(_|$)", stem):
        return "character"
    if stem == "P00":
        return "product"
    # P01/P02 等编码多为道具/产品相关物件（如羽绒服），按道具生成；
    # 名字带使用/包装/产品时已在上方按 product_use/product 判定
    return "prop"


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


def segment_format_block(model: str, target_seconds: float = DEFAULT_TARGET_SECONDS) -> str:
    """③段提示词生成硬格式（两套共用注入；按目标模型渲染引用词/上限/段长）。"""
    spec = model_spec(model)
    plan = plan_segments(target_seconds, model)
    limits = ref_limits(model)
    word = spec["ref_word"]
    upload_example = (
        f"**上传素材**：{word} 1 = `s1_<场景名>.jpg`（场景首帧；H3 只支持首帧驱动，"
        "每段只挂这一张，人物/产品靠提示词文字描述一致性）"
        if model == "h3" else
        f"**上传素材**：{word} 1 = `s1_<场景名>.jpg`（场景首帧）、"
        f"{word} 2 = `01_<人物名>_前期.jpg`（<人物名>前期人物图，三视图+人脸同图）")
    return f"""# 【硬格式·段提示词】目标模型 {spec['label']}，逐段套用以下结构，写完自检
全片目标总时长约 {plan['total_seconds']} 秒仅作参考，段数是台词量的
自然结果（规划估算区间 {plan['count_range'][0]}–{plan['count_range'][1]} 段，不是生成指标）；
单段时长由台词量+情绪语速+动作反应决定，严格 {plan['duration_min']:g}–{plan['duration_max']:g} 秒内
自由拉长/缩短（台词密集段拉长到 18–28 秒，稀疏段缩短到 5–8 秒，
禁止默认12s锚定；API 上限 4–30 秒，留余量不贴边）。
段头必须标本段秒数与全片起止时间码。
{DIALOGUE_RULE_BLOCK}
广告/产品段落在全片 60%–70% 时长处（约第 {plan['ad_segment_range'][0]}–{plan['ad_segment_range'][1]} 段），
前面至少 2 处铺垫（人物职业/困境/道具伏笔与产品相关），广告段是剧情解法，之后剧情收尾。

文件头先写英文通用负向词（每段生成都带入，模型无独立负向字段）：
## 通用负向词（每段都带）
```
{UNIVERSAL_NEGATIVE}
```

每段格式（段号从 1 连续；段头秒数=本段生成时长=分镜最大结束秒、起止跨度与段头秒数一致，起止时间码按各段时长累加；三者不一致⑤拦截）：
## 段 1｜场 1｜<场景名> · <本段标题>｜0:00–0:18｜18s｜6分镜（秒数按本段台词量定，示例非固定12s）
{upload_example}
（参考素材每段硬上限：图片最多 {limits['image']} 张、视频 {limits['video']} 条、音频 {limits['audio']} 条，生成时就数清、绝不写需要超限的段；{word}1 固定场景首帧，其后按出场顺序排人物/道具/产品；
产品段把产品图排入清单，文件名 `_ref_product.png`（<产品名>包装），包装以用户上传原图为准不重画）

```
<整体描述：写实电影感短剧，场景，时间光线，色调。本段秒数按台词量定，六个分镜，节奏…>
{"人物形象靠文字描述锁定（外貌/服装/发型逐段一致），场景参考" + word + "1。" if model == "h3" else f"人物形象参考{word}2（<人物名>三视图+人脸锁脸锁服装），场景参考{word}1。<人物名>造型：前期（本段当前造型，与人物图文件名造型段一致）。"}
分镜1（0-3s）：<景别，机位，画面动作，情绪：平静叙事，人物说："台词原文">
分镜2（3-6s）：<情绪标注+台词原文，镜时长=字数/情绪语速+停顿+动作>
分镜3（6-9s）：…
分镜4（9-12s）：…
分镜5（12-15s）：…
分镜6（15-18s）：…（以上仅示例排版，每镜时长逐镜按台词算，不均分、不套12s）
音效：<环境声/音效；BGM 说明>
风格：<胶片/色调/景深/情绪>
负向：{SEGMENT_NEGATIVE_CN}；再按本段时代/画风补充（如二十年前场景加「不要现代物件、不要错误年代道具」，
古装加「不要现代服饰」）
```
（分镜时长逐镜按台词字数/情绪语速+停顿+动作反应算，禁止均分段时长；
段时长=各镜之和。长段多承载台词/动作，短段只承载一个节拍，不硬塞台词。
每段代码块末尾必须带上面这行中文「负向：」，复制单段生成也自带约束。）

硬规则：
1. 单段时长严格 {plan['duration_min']:g}–{plan['duration_max']:g} 秒，由台词量+情绪语速决定，
   禁止默认12s锚定，段头标秒数+起止时间码；分镜时间戳首尾相接不重叠、
   覆盖整段，每镜时长逐镜计算不均分；每镜标注情绪，台词写法
   人物说："台词原文"，说话人必须与画面人物一致；长句拆相邻分镜不改字。
2. 出镜必挂：每段分镜里每个出镜具名人物（含反应镜头、背景、段尾新入场）
   必须挂对应造型阶段的人物设定图（童年/前期/后期/伪装等按剧情阶段选，
   错阶段算漏挂）；台词里仅提及不出镜的人不挂，无名群演不挂。场景首帧
   每段必挂，关键道具/产品实物出镜（尤其特写）必挂。写每段前先列本段
   出镜名单逐个对清单，反应镜头里的人最容易漏、逐镜核对。
   参考素材硬上限图片 {limits['image']} 张/视频 {limits['video']} 条/音频 {limits['audio']} 条：
   出镜必挂与上限冲突时优先主出镜人物+场景+产品，反应/背景人物与小道具
   取舍（或拆段），不得生成需要 {limits['image'] + 1} 张图的段。
   上传素材清单里每张图必须在代码块中被引用（{word}N），引用顺序与清单一致；
   同一素材全片文件名不变（场景 s<场号>_<场景名>.jpg、道具 <名>.jpg）。
   人物按造型拆图：每套造型一张人物图，图内三视图全身（锁服装）+人脸近景（锁脸），
   文件名 01_<名>_<造型>.jpg（单造型 01_<名>.jpg）；
   每段清单引用本段当前造型的人物图一张，代码块标注「<人物名>造型：前期/后期」，
   人物换场景换穿着时切到对应造型图，不要拿前期服装图生成后期段落。
3. 首帧/尾帧接力与参考图互斥：本格式一律用参考图模式，不要写首尾帧要求；
   连贯性靠场景首帧图 + 人物图（三视图+人脸同图）+ 提示词写清承接状态与当前造型服装。
4. 产品信息（名称/卖点/价格）逐字来自用户输入，不编造功效与价格；
   画面内不生成字幕/水印/品牌字样（包装文字以原图为准）。
5. 段号唯一连续且由系统校验分配：每批段号必须紧接上一批
   （跳号/重号/乱序批次会被系统拒绝落盘并明示应写段号，不要
   先写结局段再补中间段）；单段超 {plan['duration_max']:g}s 的批次
   系统会按分镜边界确定性拆成上/下两段（台词逐字保留），
   但不要依赖拆分，写时就把台词分到两段；每段上传素材清单
   同一文件名只能出现一次（重复项系统去重并顺延图号）。
   写完自检：段号连续、每段上传素材图号连续、参考图不超 {limits['image']} 张
   （视频≤{limits['video']} 条/音频≤{limits['audio']} 条）、逐段出镜名单与挂载清单
   一一对应无漏挂无错造型、
   分镜时间戳相接、每段时长在 {plan['duration_min']:g}–{plan['duration_max']:g} 秒内、每段代码块末尾有「负向：」行、
   ②台词逐句全覆盖无缺句、无段正文重复、逐镜语速与情绪档匹配；
   总时长与目标偏差如实呈现不凑数；不合格逐段修正后再回写。
6. 长文档分批写：每次 write_file 最多写 6 段，第一批 overwrite、后续 append，
   直到②台词逐句全覆盖、全部场次覆盖才结束（段数/总时长是自然结果）；
   禁止把历史里的省略/占位说明当正文写入，禁止复制已有段凑时长；
   台词缺失/正文重复时系统会打回续写补缺失台词，不会标完成。
"""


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

def product_brief(cfg: dict, stage: str,
                  script_text: str | None = None,
                  orig_text: str | None = None) -> str:
    """商品短剧阶段简报：项目设置（时长/模型/产品/意见）注入两套生成。

    非新流程阶段返回空串，不影响民宿/漫剧/旧商品链。②必须传
    orig_text（①原剧本）：时长来源对照与每场预算按①实测分配，
    不能拿②旧稿自报时长当原时长（山珍海味975s被页眉660掩盖）。
    """
    if stage not in ("script-source", "product-implant", "segment-prompts"):
        return ""
    cfg = cfg or {}
    target = float(cfg.get("target_seconds") or DEFAULT_TARGET_SECONDS)
    model = "seedance-2.5"  # 商品短剧固定，旧 target 回退

    prod = cfg.get("product") if isinstance(cfg.get("product"), dict) else {}
    _dur = effective_target_seconds(
        cfg, orig_text if stage == "product-implant" and orig_text
        else script_text)
    target = _dur["seconds"]
    lines = ["# 商品短剧设置（项目配置，硬约束）",
             f"- 目标时长：{target:.0f} 秒（约 {target / 60:.1f} 分钟；"
             f"{_dur['label']}）"
             + (f"；⚠{_dur['warning']}" if _dur["warning"] else ""),
             "- 图片只列文件名引用，禁止 read_file 读图片/视频/音频等"
             "二进制文件（会爆上下文烧费用）",
             f"- 目标视频模型：{VIDEO_MODELS[model]['label']}（{model}）"]
    ref = cfg.get("reference") if isinstance(cfg.get("reference"), dict) else {}
    if stage == "script-source":
        if ref.get("file"):
            dur = f"，原片时长 {float(ref['duration']):.0f} 秒" if ref.get("duration") else ""
            lines.append(f"- 剧本来源：参考视频 {ref['file']}{dur}；"
                         "解析材料在 输入/参考视频/解析.md；付费套生成时"
                         "另附全部关键帧图片（带时间戳）+ 本地转写台词全文，"
                         "尽量还原原剧本：台词原句保留、场次顺序不调、"
                         "不新增情节，不确定处标注待确认")
        if str(cfg.get("inspiration") or "").strip():
            lines.append(f"- 灵感/想法：{str(cfg['inspiration']).strip()}")
    if prod.get("name") or prod.get("selling_points") or prod.get("price"):
        lines.append("- 产品信息（逐字使用，不编造）："
                     f"名称「{prod.get('name') or ''}」；"
                     f"卖点「{prod.get('selling_points') or ''}」；"
                     f"价格「{prod.get('price') or ''}」；"
                     "包装以 输入/商品图/ 上传原图为准，不 AI 重画")
    if stage in ("script-source", "product-implant"):
        # ③可识别格式硬要求两套同注入：②产物必须能被③直接拆段
        lines.append("- " + SCRIPT_FORMAT_RULE)
        # 人物表硬要求两套同注入：④人物图靠它取年龄/造型/气质
        lines.append("- " + CHARACTER_TABLE_RULE
                     + ("②植入不得删除/删减人物表，涉及人物同步更新。"
                        if stage == "product-implant" else ""))
    if stage == "product-implant":
        # 时长预算硬约束：目标不是页眉宣称，是正文实测预算。旧指令
        # 只有「目标时长660秒」一行+修改意见原话，无原时长对照、
        # 无每场预算、无压缩改写要求，模型遂保留888s正文只在页眉
        # 自报660（2026-12-19 山珍海味）。现逐场分配写死。
        plan = implant_duration_plan(cfg, orig_text or "",
                                     script_text or "")
        orig_s = plan["original_seconds"]
        ratio = plan["compression_ratio"]
        lines.append(
            f"- 【时长预算·硬约束】①原剧本时长约{orig_s:.0f}秒，"
            f"②目标时长{target:.0f}秒（{_dur['label']}）"
            + (f"，需压缩改写约{ratio:.0%}：在②这一步就把剧本改写"
               "到目标时长，不是保留原时长正文再靠页眉/比例宣称达标"
               if ratio > 0 else "：正文实测须对齐目标时长")
            + "。保留剧情骨架/人物关系/关键台词质量，合并场次、"
              "精简重复台词、砍支线与空镜；改写台词仍自然完整，"
              "禁止加速语速凑时长（语速按情绪：平静5.6/喜悦6.2/"
              "急促6.0/口播6.0/悲伤4.6/迟疑4.8字每秒），禁止"
              "「成片按同比例压缩交付」式说法。③台词对账以改写后"
              "的②为准，不要求逐字覆盖①原台词；①关键剧情点"
              "（见下清单）逐条保留或合并，植入说明逐条标注去向。")
        budget = plan["budget"]
        if budget["scenes"]:
            rows = "；".join(
                f"场{s['scene']}「{s['title']}」原{s['original_seconds']:g}s"
                f"→预算{s['budget_seconds']:g}s"
                f"（{s['budget_start']:g}–{s['budget_end']:g}s）"
                for s in budget["scenes"])
            lines.append(
                f"- 每场时长预算（合计{budget['total_budget']:g}s="
                f"目标{target:.0f}s，场标题时间码与段落秒数按预算写，"
                f"单场超预算10%即打回只改该场）：{rows}。"
                f"广告植入场为场{budget['ad_scene']}，须落在全片"
                f"60%–70%（{budget['ad_window_seconds'][0]:g}–"
                f"{budget['ad_window_seconds'][1]:g}s）位置，前面至少"
                "2处铺垫【铺垫】，广告段标【广告植入】。")
        if plan["key_plot_points"]:
            pts = "；".join(
                f"原场{pt['scene']}「{pt['title']}」"
                for pt in plan["key_plot_points"])
            lines.append(f"- ①关键剧情点清单（逐条覆盖，合并场次在"
                         f"植入说明标注「原场N合并到场M」）：{pts}")
        _scene_plan = implant_scene_plan(cfg, orig_text or "", target)
        _plan_brief = implant_plan_brief(_scene_plan)
        if _plan_brief:
            lines.append(_plan_brief)
        lines.append(
            "- 页眉目标时长行不要自报合计：系统按正文实测（场标题"
            "跨度/段落秒数/台词字数÷情绪语速+动作反应）校验，"
            "估算与目标偏差>10%或页眉与实测不一致不标完成、打回"
            "只改超支场（write_file mode=replace_scene 逐场替换，"
            "达标场保留）；达标后页眉由系统实测生成。")
    if stage == "product-implant" and str(cfg.get("instruction") or "").strip():
        lines.append("- 剧本修改意见（最高优先级硬约束，改名全局一致）："
                     f"{str(cfg['instruction']).strip()}")
    if stage == "segment-prompts":
        lines.append("")
        lines.append(segment_format_block(model, target))
        _seg_plan = plan_segment_dialogues(script_text or "", target)
        _seg_brief = segment_plan_brief(_seg_plan)
        if _seg_brief:
            lines.append(_seg_brief)
    return "\n".join(lines)


# ------------------------------------------------------------ 参考视频解析
def _ffmpeg_bin(name: str) -> str:
    """ffmpeg/ffprobe 定位：PATH 优先，其次项目 tools/ 下的 essentials build。"""
    found = shutil.which(name)
    if found:
        return found
    from .config import REPO_DIR, settings
    candidates = []
    if str(settings.ffmpeg_dir):
        candidates.append(Path(settings.ffmpeg_dir) / f"{name}.exe")
        candidates.append(Path(settings.ffmpeg_dir) / name)
    tools = REPO_DIR / "tools" / "ffmpeg"
    if tools.exists():
        candidates += sorted(tools.glob(f"*/bin/{name}.exe"))
        candidates += sorted(tools.glob(f"*/bin/{name}"))
    for c in candidates:
        if c.is_file():
            return str(c)
    return name


def _run(cmd: list[str], timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


def probe_video(path: Path, runner=None) -> dict:
    """ffprobe 读时长/画幅/帧率；失败抛 ValueError（不猜时长）。"""
    run = runner or _run
    r = run([_ffmpeg_bin("ffprobe"), "-v", "error", "-show_entries",
             "format=duration:stream=codec_type,width,height,r_frame_rate",
             "-of", "json", str(path)])
    if r.returncode != 0:
        raise ValueError(f"ffprobe 解析失败: {(r.stderr or '')[-300:]}")
    data = json.loads(r.stdout or "{}")
    duration = float((data.get("format") or {}).get("duration") or 0)
    video = next((s for s in data.get("streams") or []
                  if s.get("codec_type") == "video"), {})
    if duration <= 0:
        raise ValueError("参考视频时长读取失败（文件损坏或格式不支持）")
    return {"duration": round(duration, 1),
            "width": video.get("width"), "height": video.get("height"),
            "has_audio": any(s.get("codec_type") == "audio"
                             for s in data.get("streams") or [])}


def _transcribe(audio: Path) -> tuple[str, str, list[dict]]:
    """音频转写：SenseVoice 本地（见 transcribe.py）；未装如实标注，不编造。"""
    from . import transcribe as _tr
    try:
        segments, note = _tr.transcribe_audio(audio)
    except Exception as e:
        return "", f"未自动转写：{e}", []
    return _tr.format_transcript(segments), note, segments


def _write_reference_outputs(project_root: Path, result: dict) -> None:
    """解析产物落盘：解析.json/md + 转写台词.txt + 时间轴.md（同源）。"""
    out_dir = project_root / "输入" / "参考视频"
    out_dir.mkdir(parents=True, exist_ok=True)
    transcript = str(result.get("transcript") or "")
    if transcript:
        (out_dir / "转写台词.txt").write_text(transcript, encoding="utf-8")
    (out_dir / "解析.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    frame_rels = result.get("frames") or []
    stamps = result.get("frame_timestamps") or []
    md = [f"# 参考视频解析：{Path(str(result.get('file') or '')).name}", "",
          f"- 原片时长：{float(result.get('duration') or 0):.1f} 秒"
          f"（约 {float(result.get('duration') or 0) / 60:.1f} 分钟）",
          f"- 画幅：{result.get('width')}×{result.get('height')}",
          f"- 关键帧：{len(frame_rels)} 张（输入/参考视频/关键帧/，按时间顺序）",
          f"- 音频：{result.get('audio') or '无'}",
          f"- 转写：{result.get('transcript_note') or ''}", "",
          "## 关键帧清单", ""]
    for i, rel in enumerate(frame_rels):
        ts = stamps[i] if i < len(stamps) else None
        md.append(f"- {rel}" + (f"（{_fmt_clock(ts)}）" if ts is not None else ""))
    md += ["", "## 台词转写", "", transcript or
           "（无自动转写；还原剧本时结合关键帧，或先在①点「本地转写台词」/"
           "把字幕文本粘贴到 输入/参考视频/字幕.txt）", ""]
    (out_dir / "解析.md").write_text("\n".join(md), encoding="utf-8")
    # 时间轴：关键帧与台词段按时间交错，供人核对/模型参考
    events: list[tuple[float, str]] = []
    for i, rel in enumerate(frame_rels):
        ts = stamps[i] if i < len(stamps) else 0
        events.append((float(ts or 0),
                       f"[{_fmt_clock(float(ts or 0))}] 画面帧 {Path(rel).name}"))
    for seg in result.get("transcript_segments") or []:
        tags = "，".join(x for x in (seg.get("emotion"), seg.get("event")) if x)
        events.append((float(seg.get("start") or 0),
                       f"[{_fmt_clock(float(seg.get('start') or 0))}] 台词"
                       + (f"（{tags}）" if tags else "")
                       + f"：{seg.get('text') or ''}"))
    events.sort(key=lambda e: e[0])
    (out_dir / "时间轴.md").write_text(
        "# 参考视频时间轴（关键帧 + 台词）\n\n" + "\n".join(e[1] for e in events)
        + "\n", encoding="utf-8")


def _fmt_clock(sec: float) -> str:
    sec = max(0, int(round(sec)))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def transcribe_reference(project_root: Path) -> dict:
    """对已解析参考视频的音频.wav 补跑本地转写并更新落盘（不重抽帧）。"""
    out_dir = Path(project_root) / "输入" / "参考视频"
    meta_file = out_dir / "解析.json"
    if not meta_file.is_file():
        raise ValueError("还没有参考视频解析，先上传参考视频")
    result = json.loads(meta_file.read_text(encoding="utf-8"))
    audio = out_dir / "音频.wav"
    if not audio.is_file():
        raise ValueError("参考视频无音频文件（无音轨或解析不完整），无法转写")
    transcript, note, segments = _transcribe(audio)
    if not transcript:
        raise ValueError(note or "转写失败")
    result.update(transcript=transcript, transcript_note=note,
                  transcript_segments=segments, transcript_edited=False)
    _write_reference_outputs(Path(project_root), result)
    return result


def reference_transcript_text(project_root: Path, meta: dict) -> tuple[str, str]:
    """台词文本来源（优先级）：用户修订转写台词.txt > 解析转写 > 字幕.txt。

    返回 (文本, 来源说明)；无台词返回 ("", "")。
    """
    out_dir = Path(project_root) / "输入" / "参考视频"
    edited = out_dir / "转写台词.txt"
    if meta.get("transcript_edited") and edited.is_file():
        text = edited.read_text(encoding="utf-8", errors="replace").strip()
        if text:
            return text, "用户修订转写台词"
    if str(meta.get("transcript") or "").strip():
        return str(meta["transcript"]).strip(), "SenseVoice 本地转写"
    if edited.is_file():
        text = edited.read_text(encoding="utf-8", errors="replace").strip()
        if text:
            return text, "转写台词文件"
    sub = out_dir / "字幕.txt"
    if sub.is_file():
        text = sub.read_text(encoding="utf-8", errors="replace").strip()
        if text:
            return text, "用户粘贴字幕"
    return "", ""


def analyze_reference_video(project_root: Path, video_rel: str, *,
                            max_frames: int = 300, runner=None) -> dict:
    """参考视频 → 输入/参考视频/解析.md/json + 关键帧/ + 音频.wav + 台词。

    镜头切分用 ffmpeg scene 检测抽关键帧并用 showinfo 记真实时间戳；
    帧太少时按时长均匀补抽（时间戳等比）。音频 SenseVoice 本地转写
    （未装模型时如实标注，页面可一键安装后补转写）。产物供①还原剧本。
    """
    run = runner or _run
    video = (project_root / video_rel).resolve()
    if not video.is_file():
        raise ValueError(f"参考视频不存在: {video_rel}")
    info = probe_video(video, runner=runner)
    out_dir = project_root / "输入" / "参考视频"
    frames_dir = out_dir / "关键帧"
    frames_dir.mkdir(parents=True, exist_ok=True)
    for old in frames_dir.glob("*.jpg"):
        old.unlink()
    ffmpeg = _ffmpeg_bin("ffmpeg")
    # scene 检测抽帧（阈值 0.4）+ showinfo 解析每帧真实 pts 时间
    r = run([ffmpeg, "-y", "-i", str(video), "-vf",
             "select='gt(scene,0.4)',scale=640:-2,showinfo", "-vsync", "vfr",
             "-frames:v", str(max_frames), str(frames_dir / "f_%04d.jpg")])
    frames = sorted(frames_dir.glob("*.jpg"))
    stamps = [round(float(x), 1) for x in
              re.findall(r"pts_time:([0-9.]+)", r.stderr or "")]
    if len(frames) < 8:
        # 镜头变化少：按总时长均匀抽帧兜底，时间戳等比
        for old in frames:
            old.unlink()
        step = max(2.0, info["duration"] / max_frames)
        run([ffmpeg, "-y", "-i", str(video), "-vf",
             f"fps=1/{step:.1f},scale=640:-2",
             "-frames:v", str(max_frames), str(frames_dir / "f_%04d.jpg")])
        frames = sorted(frames_dir.glob("*.jpg"))
        stamps = [round(i * step, 1) for i in range(len(frames))]
    if len(stamps) != len(frames):
        # showinfo 解析数对不上时等比估算（发送时标注「约」）
        stamps = [round(info["duration"] * i / max(1, len(frames) - 1), 1)
                  if len(frames) > 1 else 0.0 for i in range(len(frames))]
        stamps_approx = True
    else:
        stamps_approx = False
    audio_rel = ""
    transcript, transcript_note, segments = "", "无音轨，未转写", []
    if info["has_audio"]:
        audio = out_dir / "音频.wav"
        r = run([ffmpeg, "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000",
                 str(audio)])
        if r.returncode == 0 and audio.is_file():
            audio_rel = audio.relative_to(project_root).as_posix()
            transcript, transcript_note, segments = _transcribe(audio)
    frame_rels = [f.relative_to(project_root).as_posix() for f in frames]
    result = {"file": video_rel, "duration": info["duration"],
              "width": info["width"], "height": info["height"],
              "frames": frame_rels, "frame_timestamps": stamps,
              "frame_timestamps_approx": stamps_approx,
              "audio": audio_rel,
              "transcript": transcript, "transcript_note": transcript_note,
              "transcript_segments": segments, "transcript_edited": False,
              "analyzed_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    _write_reference_outputs(project_root, result)
    return result


# ①付费套真参考：全部关键帧图片 + 本地转写台词一起发 DeepSeek 看图还原。
# 用户定版（2026-12-17）：关键帧全发不采样，尽量还原原剧本。
# 原视频不上传：模型单视频≤50MB 且听不到台词；帧图+台词时间对齐更准。
FRAME_MAX = 300                        # 全发上限，超限明确提示不静默丢帧
FRAME_EST_TOKENS_EACH = 160            # detail=low 实测单图约 150 token，取整估算
FRAME_TOTAL_BYTES_MAX = 24 * 1024 * 1024   # base64 前总字节上限，远低于请求体 64MB


def reference_frame_plan(project_root: Path) -> dict:
    """①生成原剧本将发送计划（确认框与实际发送同源）：全帧+台词。

    无解析返回 exists=False；帧超 FRAME_MAX 时 over_limit=True，
    生成明确拦截请用户处理，不静默采样丢帧。
    """
    out_dir = Path(project_root) / "输入" / "参考视频"
    plan = {"exists": False, "duration": 0, "frames_total": 0, "count": 0,
            "frames": [], "over_limit": False,
            "has_subtitle": False, "has_transcript": False,
            "transcript_chars": 0, "transcript_lines": 0,
            "transcript_source": "",
            "est_image_tokens": 0, "est_text_tokens": 0,
            "est_cost_per_round": 0.0}
    meta_file = out_dir / "解析.json"
    if not meta_file.is_file():
        return plan
    try:
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
    except Exception:
        return plan
    frames = [rel for rel in (meta.get("frames") or [])
              if (Path(project_root) / rel).is_file()]
    if not frames:
        frames_dir = out_dir / "关键帧"
        if frames_dir.is_dir():
            frames = [p.relative_to(project_root).as_posix()
                      for p in sorted(frames_dir.glob("*.jpg"))]
    duration = float(meta.get("duration") or 0)
    stamps = meta.get("frame_timestamps") or []
    approx = bool(meta.get("frame_timestamps_approx")) or len(stamps) != len(frames)
    frame_items = []
    for i, rel in enumerate(frames):
        if i < len(stamps):
            ts = float(stamps[i])
        elif len(frames) > 1 and duration > 0:
            ts = duration * i / (len(frames) - 1)
        else:
            ts = 0.0
        frame_items.append({"path": rel, "timestamp": round(ts, 1),
                            "approx": approx})
    transcript, source = reference_transcript_text(project_root, meta)
    est_image = len(frames) * FRAME_EST_TOKENS_EACH
    est_text = int(len(transcript) * 0.8)
    plan.update(exists=True, duration=duration, frames_total=len(frames),
                count=len(frames), frames=frame_items,
                over_limit=len(frames) > FRAME_MAX,
                has_subtitle=bool(transcript),
                has_transcript=bool(transcript),
                transcript_chars=len(transcript),
                transcript_lines=transcript.count("\n") + 1 if transcript else 0,
                transcript_source=source,
                est_image_tokens=est_image, est_text_tokens=est_text,
                # 高峰输入价 ¥2/百万 token 估算（每轮重发，轮数另计）
                est_cost_per_round=round((est_image + est_text) * 2.0 / 1e6, 4))
    return plan


def _frame_data_url(path: Path) -> tuple[str, int]:
    """关键帧 → data URL。能用 PIL 时缩到宽≤512、JPEG q72 控体积。"""
    raw = path.read_bytes()
    try:
        import io as _io
        from PIL import Image
        img = Image.open(_io.BytesIO(raw)).convert("RGB")
        if img.width > 512:
            img = img.resize((512, max(1, round(img.height * 512 / img.width))))
        buf = _io.BytesIO()
        img.save(buf, format="JPEG", quality=72)
        raw = buf.getvalue()
    except Exception:
        pass    # 无 PIL/坏图：原样发送，下面的总量上限仍兜底
    return ("data:image/jpeg;base64," + base64.b64encode(raw).decode(),
            len(raw))


def reference_frame_content(project_root: Path, *,
                            target_seconds: float | None = None
                            ) -> tuple[list[dict], dict]:
    """拼①真参考消息 content：还原规则 + 台词全文 + [时间戳+图片] 全帧交错。

    无解析返回 ([], plan)。超限/读图失败明确抛 ValueError，不静默降级。
    """
    plan = reference_frame_plan(project_root)
    if not plan["exists"]:
        return [], plan
    if plan["over_limit"]:
        raise ValueError(
            f"参考视频关键帧 {plan['frames_total']} 张超过全发上限 "
            f"{FRAME_MAX} 张，未发送、已中止生成；请重新上传解析"
            "（新解析最多抽 300 帧）或联系管理员调上限，不会静默丢帧")
    meta = json.loads((Path(project_root) / "输入" / "参考视频" / "解析.json")
                      .read_text(encoding="utf-8"))
    transcript, source = reference_transcript_text(project_root, meta)
    duration = plan["duration"]
    if target_seconds and duration and target_seconds < duration * 0.9:
        length_rule = (f"目标时长 {target_seconds:.0f} 秒短于原片 "
                       f"{duration:.0f} 秒（用户主动选择压缩）：按剧情重要性"
                       "删减合并，保留关键台词与反转点，剧本开头注明压缩说明。")
    else:
        length_rule = (f"目标时长与原片一致（约 {duration:.0f} 秒）：按原片"
                       "场次顺序逐场还原，不合并场次、不调整剧情顺序、"
                       "不新增原片没有的情节、不压缩。")
    if transcript:
        dialogue = (f"台词以随附的{source}全文为准：逐句对应到场次和说话人，"
                    "原句保留，不得改写、不得编造转写里没有的台词；"
                    "情绪/事件标签用于标注台词情绪；说话人结合画面人物与"
                    "台词内容推断，不确定时标注「（说话人待确认）」。")
    else:
        dialogue = ("本次没有台词转写/字幕（本地转写未安装或失败）：台词只能"
                    "按画面情境推断，不得声称是原视频原台词，推断处标注"
                    "「（台词待确认）」。")
    parts: list[dict] = [{"type": "text", "text": (
        f"# 参考视频真参考材料（关键帧 {plan['count']} 张全发 + 台词文本）\n"
        f"原片时长约 {duration:.0f} 秒。目标是尽量还原原来的剧本：场景、"
        "人物长相与造型、动作、剧情顺序以关键帧画面为准，人物表造型以"
        f"画面实际穿着为准；{dialogue}{length_rule}"
        "画面/台词看不清听不清的细节不要编造，标注待确认。")}]
    if transcript:
        parts.append({"type": "text", "text":
                      f"# 台词全文（{source}，带时间戳）\n{transcript}"})
    total = 0
    for i, item in enumerate(plan["frames"], 1):
        ts = item["timestamp"]
        parts.append({"type": "text",
                      "text": f"[{_fmt_clock(ts)}{' 约' if item['approx'] else ''}"
                              f" · 第 {i}/{plan['count']} 帧]"})
        try:
            url, size = _frame_data_url(Path(project_root) / item["path"])
        except Exception as e:
            raise ValueError(f"关键帧读取失败（{item['path']}）：{e}，"
                             "未发送图片，已中止生成") from e
        total += size
        if total > FRAME_TOTAL_BYTES_MAX:
            raise ValueError(
                f"关键帧总体积超过 {FRAME_TOTAL_BYTES_MAX // 1024 // 1024}MB "
                "上限，未发送图片，已中止生成（可重新解析参考视频降低帧体积）")
        parts.append({"type": "image_url",
                      "image_url": {"url": url, "detail": "low"}})
    plan["total_bytes"] = total
    return parts, plan


# ------------------------------------------------------------ ④ 设定图
def asset_home(project_root: Path, ep: str = "EP001") -> Path:
    """设定图目录：文件名即素材 ID，与段提示词上传素材清单一一对应。"""
    return project_root / "剧集" / ep / "设定图"


def resolve_asset_path(home: Path, fname: str) -> Path:
    """按资产名找已落盘图：精确名优先，同名不同扩展名也算同一张。

    上传任意文件名图片时按③资产名落盘、扩展名按实际图片
    （提示词写 .png、选的是 .jpg 就存 .jpg），④⑤按 stem 对应，
    不要求用户先改名/转格式。找不到返回精确名路径（缺图口径）。
    """
    exact = home / Path(str(fname)).name
    if exact.is_file():
        return exact
    if home.is_dir():
        for ext in _IMG_EXTS:
            cand = home / (exact.stem + ext)
            if cand.is_file():
                return cand
    return exact


def _prompts_path(project_root: Path, ep: str) -> Path:
    return project_root / "剧集" / ep / "视频提示词.md"


def load_segments(project_root: Path, ep: str = "EP001") -> dict:
    f = _prompts_path(project_root, ep)
    if not f.is_file():
        return {"negative": "", "segments": [], "total_seconds": 0.0}
    return parse_segment_prompts(f.read_text(encoding="utf-8", errors="replace"))


# -------------------------------------------------- ③可识别剧本格式
# 用户 2026-12-18：①生成②时必须产出③可识别的格式。②曾写成 SC 镜头稿，
# ③段解析认不出、4s 又低于段下限，靠模型临场合并易丢结构。
# 故②格式写死 + 生成后结构校验打回。
SCRIPT_FORMAT_RULE = (
    "③可识别格式（硬要求，①②产物必须能被③直接拆段，不丢结构）："
    "文件头含剧名/目标时长/五列人物表/场景表/梗概；正文按幕/场组织——"
    "幕标题「### 第一幕 标题（0:00–2:50）」、场标题必须用"
    "「#### 第1场｜场名 0:00–1:10」或「### 场1｜场名｜0:00–1:10」"
    "（带起止时间码，全片时间码连续、总和对齐目标时长）；"
    "每场紧跟两行「**场景**｜内景/外景·地点·时间·氛围」与"
    "「**人物**｜出场人物（与人物表同名）」；场内按段落/镜头写动作与台词，"
    "每段标注时长（如【段落 12s】或镜头【SC001-1｜4s｜景别】均可），"
    "但必须注明③合并口径：相邻短镜头（<5s）合并成 5–28s 一段、"
    "同场同场景优先合并，合并后单段不超过 28s；"
    "对白统一「**人物名**：（语气/动作）台词」一行一句、台词逐字可取，"
    "旁白/画外音标注（旁白）/（画外音）；广告植入段标注「【广告植入】」、"
    "铺垫处标注「【铺垫】」。禁止只写散文梗概、禁止无场标题无时间码、"
    "禁止人物名与人物表不一致。"
)


def script_scene_numbers(text: str) -> list[int]:
    """正文场号（第N场/场N 标题行），顺序保留、去重。"""
    out: list[int] = []
    for m in re.finditer(r"(?m)^#{1,4}\s*(?:第\s*(\d+)\s*场|场\s*(\d+))\b",
                         text or ""):
        n = int(m.group(1) or m.group(2))
        if n not in out:
            out.append(n)
    return out


def script_body_stats(text: str) -> dict:
    """①②正文覆盖统计：场号/正文末时间码/【段落N｜Xs】段数与总秒。

    时间码只认场标题行——梗概/植入说明里规划的未来场次时间码
    （如写到14:20）不能掩盖正文只写到第5场5:56（山珍海味事故：
    全文扫时间码最大值，截断剧本被误判完整、标完成）。
    """
    text = text or ""
    heads = list(re.finditer(
        r"(?m)^#{1,4}\s*(?:第\s*(\d+)\s*场|场\s*(\d+))\b[^\n]*", text))
    ends = []
    for m in heads:
        tc = re.findall(r"[–—-]\s*(\d+)[:：](\d{2})", m.group(0))
        if tc:
            ends.append(int(tc[-1][0]) * 60 + int(tc[-1][1]))
    paras = re.findall(r"【段落\s*(\d+)\s*[｜|]\s*([\d.]+)\s*s", text)
    bare = re.findall(r"【段落\s*([\d.]+)\s*s", text)
    return {"scenes": script_scene_numbers(text),
            "body_end_seconds": max(ends) if ends else 0,
            "paragraph_count": len(paras) + len(bare),
            "paragraph_seconds": round(
                sum(float(x[1]) for x in paras)
                + sum(float(x) for x in bare), 1),
            "last_paragraph": int(paras[-1][0]) if paras else 0}



# -------------------------------------------------- ②时长预算（2026-12-19）
# 山珍海味事故：①原剧本11场标注975s、手动目标660s，②页眉模型自写
# 「目标660/全片0:00至11:00/合计660s」，正文场标题却到14:48、段落
# 合计888s，植入说明自认「成片按同比例压缩至11:00交付」。旧校验只查
# 覆盖不足（<80%目标），不查超支、不读页眉、不算台词估算，888s照样
# 标完成进③（③再膨胀到920s）。修复口径：②生成前按①各场权重分配
# 每场预算（合计=目标、广告场落60%–70%），指令明示改写压缩；产出
# 按正文实测（场标题跨度/段落秒数/台词字数÷情绪语速+动作反应）校验，
# 偏差>10%不标完成、只打回超支场 replace_scene；页眉由系统按实测
# 生成，模型自报与实测不一致明示打回。③台词对账基准是改写后的②，
# 不要求逐字覆盖①原台词；①完整性改查关键剧情点清单覆盖。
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


def key_plot_points(orig_text: str) -> list[dict]:
    """①关键剧情点清单（确定性提取，不新增付费调用）：逐场标题要点。

    ②改写压缩后以此清单查覆盖，替代逐句覆盖①原台词——台词可以
    改写精简，剧情骨架/关键转折不能丢。
    """
    points = []
    for b in script_scene_blocks(orig_text or ""):
        raw = re.sub(r"^(?:第\s*\d+\s*场|场\s*\d+)\s*[｜|:：]?\s*", "",
                     b["title"])
        raw = _CLOCK_RANGE.sub("", raw).strip(" ｜|")
        keywords = [k.strip() for k in re.split(r"[·・/、，,；;：:｜|]", raw)
                    if len(k.strip()) >= 2]
        points.append({"scene": b["scene"], "title": raw,
                       "keywords": keywords})
    return points


def key_plot_coverage(orig_text: str, script_text: str) -> dict:
    """关键剧情点覆盖：要点关键词出现在②正文，或植入说明清单逐条
    标注该场保留/合并去向，即算覆盖（合并场次不误报）。"""
    points = key_plot_points(orig_text)
    body = normalize_dialogue(script_text or "")
    missing = []
    for pt in points:
        hit = any(normalize_dialogue(k) in body for k in pt["keywords"])
        listed = bool(re.search(
            r"(?:原)?场\s*" + str(pt["scene"]) + r"\b[^；;\n]{0,20}"
            r"(?:保留|合并|→|->)", script_text or ""))
        if not hit and not listed:
            missing.append(pt)
    return {"total": len(points), "covered": len(points) - len(missing),
            "missing": missing, "points": points}


def script_duration_report(text: str, target_seconds: float = 0,
                           orig_text: str | None = None) -> dict:
    """②正文实测报告：逐场预算vs实际、总估算、页眉自报对照。

    complete 只认实测：估算与目标偏差≤10%且页眉自报与实测偏差
    ≤10%（无页眉自报不拦，系统生成页眉时补实测行）。
    """
    blocks = script_scene_blocks(text or "")
    target = float(target_seconds or 0)
    est_total = round(sum(b["estimated_seconds"] for b in blocks), 1)
    para_total = round(sum(b["paragraph_seconds"] for b in blocks), 1)
    span_total = round(sum(b["span_seconds"] for b in blocks), 1)
    # rows 建好后按系统标注口径重算合计（见下方 rows 循环后）
    claimed = script_header_claimed_seconds(text or "")
    budget = allocate_scene_budgets(orig_text or "", target) \
        if orig_text else {"scenes": [], "ad_scene": None,
                           "total_budget": 0.0,
                           "ad_window_seconds": [
                               round(target * AD_WINDOW[0], 1),
                               round(target * AD_WINDOW[1], 1)]}
    budget_by_scene = {s["scene"]: s for s in budget["scenes"]}
    # 段落秒数系统口径：台词字数在规划上限内时，段落/场跨度秒数
    # 由系统按逐场预算标注（模型自报段落合计710 vs 场跨度660
    # 不再判超支）；字数超上限的场保留实测、闸门打回只改该场。
    _caps = {}
    if orig_text:
        _caps = {x["scene"]: x["dialogue_char_cap"] for x in
                 implant_scene_plan({}, orig_text, target)["scenes"]}
    rows, over = [], []
    for b in blocks:
        bud = budget_by_scene.get(b["scene"], {})
        row = {**b, "budget_seconds": bud.get("budget_seconds"),
               "budget_start": bud.get("budget_start"),
               "budget_end": bud.get("budget_end")}
        _cap = _caps.get(b["scene"]) or 0
        if bud.get("budget_seconds") and _cap \
                and b["dialogue_chars"] <= _cap * 1.15:
            row["paragraph_seconds_model"] = b["paragraph_seconds"]
            row["paragraph_seconds"] = float(bud["budget_seconds"])
            row["span_seconds"] = float(bud["budget_seconds"])
            row["estimated_seconds"] = round(max(
                float(bud["budget_seconds"]),
                b["speak_seconds"] * 1.2), 1)
            row["system_normalized"] = True
        if bud.get("budget_seconds") and \
                b["estimated_seconds"] > bud["budget_seconds"] * 1.10:
            row["over_seconds"] = round(
                b["estimated_seconds"] - bud["budget_seconds"], 1)
            over.append(row)
        rows.append(row)
    if rows:
        est_total = round(sum(r["estimated_seconds"] for r in rows), 1)
        para_total = round(sum(r["paragraph_seconds"] for r in rows), 1)
        span_total = round(sum(r["span_seconds"] for r in rows), 1)
    deviation = round(est_total - target, 1) if target else 0.0
    within = bool(target and blocks and
                  abs(deviation) <= target * SCRIPT_DURATION_TOLERANCE)
    header_mismatch = bool(claimed and est_total and
                           abs(claimed - est_total)
                           > max(est_total, claimed)
                           * SCRIPT_DURATION_TOLERANCE)
    ad_start = None
    if est_total:
        cursor = 0.0
        for r in rows:
            if r["has_ad"]:
                ad_start = round(cursor / est_total, 3)
                break
            cursor += r["estimated_seconds"]
    return {
        "target_seconds": target, "estimated_seconds": est_total,
        "paragraph_seconds": para_total, "span_seconds": span_total,
        "dialogue_lines": sum(b["dialogue_lines"] for b in blocks),
        "dialogue_chars": sum(b["dialogue_chars"] for b in blocks),
        "speak_seconds": round(sum(b["speak_seconds"] for b in blocks), 1),
        "header_claimed_seconds": claimed,
        "header_mismatch": header_mismatch,
        "deviation_seconds": deviation,
        "deviation_ratio": round(deviation / target, 4) if target else None,
        "within_tolerance": within,
        "complete": bool(within and not header_mismatch),
        "scenes": rows, "over_scenes": over,
        "budget": budget, "ad_start_ratio": ad_start,
        "tolerance": SCRIPT_DURATION_TOLERANCE,
    }


def implant_duration_plan(cfg: dict, orig_text: str = "",
                          script_text: str = "") -> dict:
    """②确认框/简报同源计划：原时长、目标+来源、压缩比例、每场预算、
    现有②实测。压缩>30% needs_confirm=True（质量风险需用户确认）。"""
    cfg = cfg or {}
    dur = effective_target_seconds(cfg, orig_text or script_text or None)
    target = float(dur["seconds"])
    orig_seconds = original_script_seconds(orig_text) if orig_text else 0.0
    ratio = round(1 - target / orig_seconds, 4) \
        if orig_seconds and target < orig_seconds else 0.0
    plan = {
        "original_seconds": orig_seconds, "target_seconds": target,
        "duration_source": dur, "compression_ratio": ratio,
        "needs_confirm": ratio > COMPRESSION_CONFIRM_RATIO,
        "budget": allocate_scene_budgets(orig_text, target),
        "key_plot_points": key_plot_points(orig_text),
    }
    if script_text:
        plan["current"] = script_duration_report(
            script_text, target, orig_text or None)
    return plan


def implant_scene_plan(cfg: dict, orig_text: str = "",
                       target_seconds: float = 0) -> dict:
    """①→②确定性逐场规划（在807a2e2时长预算上深化）。

    每场：预算秒数/起止窗口、台词字数上限（按①该场台词密度等比
    缩放：原字数×目标/原时长，模型改写台词总量有硬顶、不靠段落
    秒数自报）、关键剧情点、广告/铺垫指定（广告场=预算落60%–70%
    的场，铺垫场=广告前第4/第2场，验证场=广告前一场）、产品
    注入清单。模型逐场照规划改写，段落秒数由系统按预算分配标注
    （normalize_script_paragraph_seconds），自检闸门只兜底。
    """
    cfg = cfg or {}
    dur = effective_target_seconds(cfg, orig_text or None)
    target = float(target_seconds or dur["seconds"])
    budget = allocate_scene_budgets(orig_text or "", target)
    orig_seconds = original_script_seconds(orig_text) if orig_text else 0.0
    ratio = (target / orig_seconds) if orig_seconds else 1.0
    blocks = {b["scene"]: b
              for b in script_scene_blocks(orig_text or "")}
    points = {pt["scene"]: pt for pt in key_plot_points(orig_text or "")}
    ad_scene = budget.get("ad_scene")
    setup_scenes = []
    if ad_scene:
        for back in (4, 2):
            if ad_scene - back >= 1:
                setup_scenes.append(ad_scene - back)
    prod = cfg.get("product") if isinstance(cfg.get("product"), dict) \
        else {}
    scenes = []
    for s in budget.get("scenes") or []:
        b = blocks.get(s["scene"], {})
        orig_chars = int(b.get("dialogue_chars") or 0)
        # 字数上限：等比缩放+15%余量；无原台词场给预算密度兜底
        cap = int(round(orig_chars * ratio * 1.15)) if orig_chars else \
            int(round(s["budget_seconds"] * 3))
        role = ("ad" if s["scene"] == ad_scene else
                "setup" if s["scene"] in setup_scenes else
                "verify" if ad_scene and s["scene"] == ad_scene - 1
                else "")
        scenes.append({**s, "dialogue_char_cap": cap,
                       "original_dialogue_chars": orig_chars,
                       "key_plot_point": (points.get(s["scene"]) or {})
                       .get("title", ""),
                       "role": role})
    return {"target_seconds": target, "original_seconds": orig_seconds,
            "compression_ratio": round(1 - ratio, 4) if ratio < 1 else 0.0,
            "scenes": scenes, "ad_scene": ad_scene,
            "setup_scenes": setup_scenes,
            "ad_window_seconds": budget.get("ad_window_seconds"),
            "product": {"name": prod.get("name") or "",
                        "selling_points": prod.get("selling_points") or "",
                        "price": prod.get("price") or ""},
            "characters": list(parse_character_table(
                orig_text or "").keys())}


def implant_plan_brief(plan: dict) -> str:
    """②逐场任务卡（注入简报）：逐场预算/字数上限/角色/剧情点。"""
    scenes = (plan or {}).get("scenes") or []
    if not scenes:
        return ""
    prod = plan.get("product") or {}
    rows = []
    for s in scenes:
        role_txt = {"ad": "【广告植入场：产品正面演示+口播+下单动作，"
                          "标【广告植入】，产品名/卖点/价格逐字出现】",
                    "setup": "【铺垫场：标【铺垫】，只埋产品相关道具/"
                             "困境/职业伏笔，不报价格不完整亮相】",
                    "verify": "【验证场：广告前验证卖点，可标【铺垫】】",
                    "": ""}[s.get("role") or ""]
        rows.append(
            f"- 场{s['scene']}「{s['title']}」预算{s['budget_seconds']:g}s"
            f"（{s['budget_start']:g}–{s['budget_end']:g}s）台词上限约"
            f"{s['dialogue_char_cap']}字（原{s['original_dialogue_chars']}字）"
            f"剧情点「{s['key_plot_point']}」{role_txt}")
    chars = "、".join(plan.get("characters") or [])
    return (
        "# 【系统逐场规划·硬约束】②逐场照任务卡改写（每批1场，"
        "落盘前系统按规划校验本场台词字数上限/广告铺垫标记，超限"
        "当场打回只重写本场）：段落秒数不用自己算合计——写"
        "【段落N｜Xs】占位即可，系统按本场预算与各段台词量确定性"
        "分配标注段落秒数与场标题起止，模型自报秒数不作达标依据；"
        "台词总量守字数上限（改写精简不加速语速），剧情点逐场保留。"
        + (f"\n产品注入清单（逐字）：名称「{prod.get('name')}」；"
           f"卖点「{prod.get('selling_points')}」；价格"
           f"「{prod.get('price')}」；广告场场{plan.get('ad_scene')}，"
           f"铺垫场{plan.get('setup_scenes')}，包装以商品图原图为准。"
           if prod.get("name") else "")
        + (f"\n人物表由系统汇总①名册：{chars}；②人物表逐人保留"
           "五列（群像可拆成员如村婶们→村婶甲/村婶乙），不得删人。"
           if chars else "")
        + "\n" + "\n".join(rows))


def normalize_script_paragraph_seconds(text: str,
                                       plan: dict) -> tuple[str, dict]:
    """段落秒数/场标题起止由系统按逐场预算确定性标注。

    每场段落秒数按各段权重（段内台词说话秒+2s动作基数）分配
    本场预算，合计严格=预算；场标题起止=预算窗口。台词字数超
    上限115%的场不标注（不掩盖超支，留给闸门打回只改该场）。
    返回 (新文本, {normalized_scenes, skipped_over_cap})。
    """
    scenes = {s["scene"]: s for s in (plan or {}).get("scenes") or []}
    if not scenes:
        return text, {"normalized_scenes": [], "skipped_over_cap": []}
    heads = list(_SCENE_HEAD_FULL.finditer(text or ""))
    if not heads:
        return text, {"normalized_scenes": [], "skipped_over_cap": []}
    out, normalized, skipped = [], [], []
    out.append(text[:heads[0].start()])
    for i, m in enumerate(heads):
        block = text[m.start():(heads[i + 1].start()
                                 if i + 1 < len(heads) else len(text))]
        scene = int(m.group(1) or m.group(2))
        card = scenes.get(scene)
        if not card:
            out.append(block)
            continue
        dialogues = extract_script_dialogues(block)
        chars = sum(len(d["normalized"]) for d in dialogues)
        if chars > card["dialogue_char_cap"] * 1.15 \
                and card["dialogue_char_cap"]:
            skipped.append(scene)
            out.append(block)
            continue
        # 段落权重：段内台词说话秒 + 动作基数2s
        para_re = re.compile(r"【段落\s*(\d+)\s*[｜|]\s*[\d.]+\s*s")
        marks = list(para_re.finditer(block))
        if marks:
            weights = []
            for j, pm in enumerate(marks):
                seg_text = block[pm.start():(marks[j + 1].start()
                                              if j + 1 < len(marks)
                                              else len(block))]
                speak = sum(_line_speech_seconds(d) for d in
                            extract_script_dialogues(seg_text))
                weights.append(speak + 2.0)
            total_w = sum(weights) or 1.0
            budget = float(card["budget_seconds"])
            secs = [max(1, round(budget * w / total_w)) for w in weights]
            secs[-1] += int(round(budget)) - sum(secs)
            if secs[-1] < 1:
                secs[-1] = 1
            it = iter(secs)
            block = para_re.sub(
                lambda pm: f"【段落{pm.group(1)}｜{next(it)}s", block)
        # 场标题起止=预算窗口
        head, sep, rest = block.partition("\n")
        rng = (f"{int(card['budget_start']) // 60}:"
               f"{int(card['budget_start']) % 60:02d}–"
               f"{int(card['budget_end']) // 60}:"
               f"{int(card['budget_end']) % 60:02d}")
        if _CLOCK_RANGE.search(head):
            head = _CLOCK_RANGE.sub(rng, head, count=1)
        else:
            head = head.rstrip() + f"｜{rng}"
        out.append(head + sep + rest)
        normalized.append(scene)
    return "".join(out), {"normalized_scenes": normalized,
                           "skipped_over_cap": skipped}


def validate_implant_batch_plan(batch_text: str, plan: dict) -> list[str]:
    """②批落盘前规划校验：本批场台词字数上限/广告铺垫标记。

    只校验批内出现的规划场；文件头/人物表批（无场标题）放行。
    超限当场打回只重写本场，不等整篇写完再 replace_scene 循环。
    """
    scenes = {s["scene"]: s for s in (plan or {}).get("scenes") or []}
    if not scenes:
        return []
    errs: list[str] = []
    for b in script_scene_blocks(batch_text or ""):
        card = scenes.get(b["scene"])
        if not card:
            continue
        cap = card["dialogue_char_cap"]
        if cap and b["dialogue_chars"] > cap * 1.15:
            errs.append(
                f"场{b['scene']} 台词{b['dialogue_chars']}字超规划上限"
                f"约{cap}字（预算{card['budget_seconds']:g}s），未落盘："
                "只重写本场精简重复台词/合并寒暄，保留剧情点"
                f"「{card['key_plot_point']}」，禁止加速语速、禁止删"
                "关键台词质量")
        if card.get("role") == "ad" and not b["has_ad"]:
            errs.append(
                f"场{b['scene']} 是规划广告植入场但缺【广告植入】标记，"
                "未落盘：补标记与产品正面演示/口播/下单动作后重写本场")
        if card.get("role") == "setup" and not b["has_setup"]:
            errs.append(
                f"场{b['scene']} 是规划铺垫场但缺【铺垫】标记，未落盘："
                "补产品相关道具/困境伏笔并标【铺垫】后重写本场")
    return errs


def system_duration_header(report: dict) -> str:
    """系统按正文实测生成的页眉时长行（替代模型自报）。"""
    return (f"**目标时长**：{report['target_seconds']:.0f} 秒"
            f"｜系统实测：正文估算 {report['estimated_seconds']:g}s"
            f"（场标题跨度合计 {report['span_seconds']:g}s、"
            f"段落秒数合计 {report['paragraph_seconds']:g}s、"
            f"台词 {report['dialogue_chars']} 字说话约 "
            f"{report['speak_seconds']:g}s+动作反应；"
            f"与目标偏差 {report['deviation_seconds']:+g}s，"
            "系统校验生成，非模型自报）")


def apply_system_duration_header(text: str, target_seconds: float,
                                 orig_text: str | None = None
                                 ) -> tuple[str, dict]:
    """把页眉目标时长行换成系统实测行；无该行则插到标题后。

    只在实测达标时由调用方落盘；不达标走打回，不用系统页眉
    掩盖超支正文。
    """
    report = script_duration_report(text or "", target_seconds, orig_text)
    line = system_duration_header(report)
    if re.search(r"(?m)^\*\*目标时长\*\*[^\n]*$", text or ""):
        new = re.sub(r"(?m)^\*\*目标时长\*\*[^\n]*$", line, text, count=1)
    else:
        lines = (text or "").splitlines()
        idx = 1 if lines and lines[0].startswith("#") else 0
        lines.insert(idx, line)
        new = "\n".join(lines) + "\n"
    return new, report


def replace_script_scene(text: str, new_block: str) -> tuple[str, int]:
    """只替换指定场：new_block 含一个场标题，替换正文同号场整块，
    其余场/页眉原样保留。返回 (新文本, 场号)；场号不存在抛错。"""
    heads = list(_SCENE_HEAD_FULL.finditer(new_block or ""))
    if len(heads) != 1:
        raise ValueError("replace_scene 内容必须恰好含一个场标题"
                         "（一次只改一场，超支多场分批替换）")
    scene_no = int(heads[0].group(1) or heads[0].group(2))
    old_heads = list(_SCENE_HEAD_FULL.finditer(text or ""))
    for i, m in enumerate(old_heads):
        if int(m.group(1) or m.group(2)) == scene_no:
            end = old_heads[i + 1].start() if i + 1 < len(old_heads) \
                else len(text)
            block = new_block.strip() + "\n\n"
            return text[:m.start()] + block + text[end:], scene_no
    raise ValueError(f"正文没有场{scene_no}，replace_scene 无可替换场次；"
                     "缺失场次用 append 续写")


def script_structure_errors(text: str, target_seconds: float = 0,
                            orig_text: str | None = None,
                            enforce_duration: bool = False) -> list[str]:
    """①②剧本③可识别结构校验：场次/场景人物行/人物表/时长总和。

    返回错误列表（空=合格），生成后打回模型修正，不合格不静默放行
    到③。enforce_duration=True（仅②植入版）：正文实测估算与目标
    偏差>10%、页眉自报与实测不一致、关键剧情点缺失一律判未完成；
    ①原剧本不启用（还原原片时长，压缩改写是②的职责）。"""
    text = text or ""
    errs: list[str] = []
    scene_heads = list(re.finditer(
        r"(?m)^#{1,4}\s*(?:第\s*\d+\s*场|场\s*\d+)\b[^\n]*", text))
    if not scene_heads:
        errs.append("③可识别格式不合格：没有可识别场标题（须用"
                    "「#### 第1场｜场名 0:00–1:10」或「### 场1｜场名｜0:00–1:10」），"
                    "③无法拆段；请 overwrite 补场次结构、正文保留")
        return errs
    missing_scene = missing_people = 0
    for i, m in enumerate(scene_heads):
        block = text[m.end():(scene_heads[i + 1].start()
                              if i + 1 < len(scene_heads) else len(text))]
        if not re.search(r"场景\s*[*]*\s*[｜|:：]", block):
            missing_scene += 1
        if not re.search(r"人物\s*[*]*\s*[｜|:：]", block):
            missing_people += 1
    if missing_scene or missing_people:
        errs.append(
            f"③可识别格式不合格：共 {len(scene_heads)} 场，"
            f"{missing_scene} 场缺「**场景**｜…」行、"
            f"{missing_people} 场缺「**人物**｜…」行，③拆段会丢场景/出镜名单；"
            "请 overwrite 给每场补齐两行、正文保留")
    chars = parse_character_table(text)
    if not chars:
        errs.append("③可识别格式不合格：文件头缺五列人物表"
                    "（人物|年龄|身份|造型|性格/功能），④人物图无依据；"
                    "请 overwrite 补人物表、正文保留")
    else:
        no_look = [n for n, c in chars.items()
                   if not str(c.get("look") or "").strip()]
        if no_look:
            errs.append("③可识别格式不合格：人物表缺造型列："
                        + "、".join(no_look[:8])
                        + "；请 overwrite 补造型（服装/发型/妆容/标志物）")
    stats = script_body_stats(text)
    scenes = stats["scenes"]
    gaps = [n for n in range(1, max(scenes) + 1) if n not in scenes] \
        if scenes else []
    if gaps:
        errs.append("场次缺失：正文场号缺 "
                    + "、".join(f"场{n}" for n in gaps)
                    + f"（已有场{scenes}），须 append 续写补齐缺失场次，"
                    "已有场次禁止重写")
    body_end = stats["body_end_seconds"]
    para_s = stats["paragraph_seconds"]
    covered = max(body_end, para_s)
    if target_seconds and covered and covered < target_seconds * 0.8:
        nxt = (max(scenes) + 1) if scenes else 1
        errs.append(
            f"场次时长覆盖不足：正文只到场{max(scenes) if scenes else 0}"
            f"（场标题末时间码 {body_end}s、【段落N】共 "
            f"{stats['paragraph_count']} 段合计 {para_s:g}s）/目标 "
            f"{target_seconds:.0f}s，缺约 {target_seconds - covered:.0f}s；"
            f"须 append 从场{nxt}续写后续场次/段落到目标时长"
            "（场标题带时间码、段落标【段落N｜Xs】），"
            "已有场次/段落原样保留禁止重写，梗概里规划的时间码不算正文覆盖")
    elif target_seconds and not body_end and not para_s:
        errs.append("③可识别格式不合格：场标题无起止时间码，"
                    "无法校验时长总和；请 overwrite 给每场补时间码"
                    "（如 0:00–1:10，全片连续对齐目标时长）")
    if enforce_duration and target_seconds:
        report = script_duration_report(text, target_seconds, orig_text)
        if report["header_mismatch"]:
            errs.append(
                f"页眉时长与正文实测不一致：页眉自报 "
                f"{report['header_claimed_seconds']:g}s，正文实测估算 "
                f"{report['estimated_seconds']:g}s（场标题跨度合计 "
                f"{report['span_seconds']:g}s、段落秒数合计 "
                f"{report['paragraph_seconds']:g}s、台词"
                f"{report['dialogue_chars']}字说话约"
                f"{report['speak_seconds']:g}s+动作反应）；页眉是模型"
                "自报不是系统校验结果，禁止用页眉宣称已达目标、禁止"
                "「成片按同比例压缩交付」式说法，必须改写正文到目标"
                "时长，达标后页眉由系统按实测生成")
        if not report["within_tolerance"] and report["scenes"]:
            per_scene = "；".join(
                f"场{r['scene']}预算{r['budget_seconds']:g}s/实际"
                f"{r['estimated_seconds']:g}s"
                if r.get("budget_seconds") else
                f"场{r['scene']}实际{r['estimated_seconds']:g}s"
                for r in report["scenes"])
            if report["deviation_seconds"] > 0:
                over = report["over_scenes"] or sorted(
                    report["scenes"],
                    key=lambda r: -r["estimated_seconds"])[:3]
                over_txt = "、".join(f"场{r['scene']}" for r in over)
                errs.append(
                    f"时长预算超支：②正文实测估算 "
                    f"{report['estimated_seconds']:g}s，目标 "
                    f"{target_seconds:.0f}s，超 "
                    f"{report['deviation_seconds']:g}s"
                    f"（{report['deviation_ratio']:+.0%}，偏差闸门±10%），"
                    f"不标完成。每场预算vs实际：{per_scene}。只改超支场"
                    f"（{over_txt}）：用 write_file mode=replace_scene "
                    "逐场替换超支场（合并场次/精简重复台词/砍支线空镜，"
                    "保留剧情骨架与关键台词质量，禁止加速语速凑时长、"
                    "禁止整篇重写、达标场原样保留），替换后场标题时间码"
                    "与段落秒数按新预算重排；轮次与费用熔断口径不变"
                    "（单阶段估算超¥5或单次输入超20万token暂停明示）")
            elif not any("覆盖不足" in e for e in errs):
                errs.append(
                    f"时长预算不足：②正文实测估算 "
                    f"{report['estimated_seconds']:g}s，目标 "
                    f"{target_seconds:.0f}s，差 "
                    f"{-report['deviation_seconds']:g}s"
                    f"（{report['deviation_ratio']:+.0%}，偏差闸门±10%），"
                    f"不标完成。每场预算vs实际：{per_scene}。只补不足场"
                    "（replace_scene 扩写该场或 append 缺失场次），"
                    "禁止拖慢语速/拉长空镜凑时长、禁止整篇重写")
        if orig_text and len(script_scene_blocks(orig_text)) >= 5:
            # 广告/铺垫/名册硬闸只对多场短剧（单场夹具/短片无
            # 60-70%广告位与2处铺垫可言，不误拦）
            _plan = implant_scene_plan({}, orig_text, target_seconds)
            _blocks = {b["scene"]: b
                       for b in script_scene_blocks(text)}
            _ad = _plan.get("ad_scene")
            if _ad and _ad in _blocks and not _blocks[_ad]["has_ad"]:
                errs.append(
                    f"广告植入场缺标记：规划广告场为场{_ad}"
                    f"（预算{_plan['scenes'][_ad - 1]['budget_start']:g}–"
                    f"{_plan['scenes'][_ad - 1]['budget_end']:g}s，落全片"
                    "60%–70%），正文该场缺【广告植入】标记/产品正面"
                    "演示，只改该场补齐")
            _setups = [n for n, b in _blocks.items()
                       if b["has_setup"] and (not _ad or n < _ad)]
            if _ad and len(_setups) < min(2, len(_plan.get("setup_scenes") or [])):
                errs.append(
                    f"铺垫不足：广告场场{_ad}之前只有{len(_setups)}处"
                    f"【铺垫】（规划铺垫场{_plan.get('setup_scenes')}），"
                    "须至少2处产品相关道具/困境/职业伏笔，只改铺垫场")
            _orig_chars = parse_character_table(orig_text)
            _new_chars = parse_character_table(text)
            _missing_chars = []
            for _name in _orig_chars:
                if _name in _new_chars:
                    continue
                if _name.endswith("们") and any(
                        n.startswith(_name[:-1]) for n in _new_chars):
                    continue  # 群像拆成员（村婶们→甲/乙）算保留
                if "/" in _name and all(
                        part in _new_chars
                        for part in _name.split("/")):
                    continue  # 医生/护士拆行算保留
                _missing_chars.append(_name)
            if _missing_chars:
                errs.append(
                    "人物表缺人：①名册中的"
                    + "、".join(_missing_chars)
                    + "未进②人物表（系统汇总名册逐人保留五列，"
                    "群像可拆成员），补人物表行后重写文件头")
            cov = key_plot_coverage(orig_text, text)
            if cov["missing"]:
                miss = "；".join(
                    f"原场{m['scene']}「{m['title']}」"
                    for m in cov["missing"])
                errs.append(
                    f"关键剧情点缺失：①共{cov['total']}个剧情点，②覆盖"
                    f"{cov['covered']}个，缺 {miss}。②可改写精简台词、"
                    "合并场次，但剧情骨架/关键转折不能丢；补回缺失剧情"
                    "点，或在植入说明关键剧情点清单逐条标注"
                    "「原场N保留/合并到场M」去向")
    return errs


# ------------------------------------------------------------ 人物表
# 根因（2026-12-16 用户核查）：①生成规则只写「文件头含人物表」，
# 没要求造型列，实测人物表只有年龄/身份/性格、无发型服装；②植入
# 规则没要求保留人物表；21212 更是只有③段提示词、无①②文档。
# ④人物图只能从段提示词捡零星线索，年龄发型靠模型随机。修复：
# ①②规则明确人物表五列+造型可生图；④优先读人物表再叠段线索；
# 缺表时卡面标注并可补生成人物表（独立文档，不覆盖剧本）。
# 质量标准按用户 2026-12-16 提供的人物表样例细化（示例匿名化，
# 样例人物不进应用数据）：身份写关系+隐藏信息，造型带服装状态与
# 标志物等生活质感细节，多造型分阶段绑场景，性格与剧情功能分开。
CHARACTER_TABLE_RULE = (
    "人物表（硬要求，文件头必含，Markdown 表格五列："
    "人物 | 年龄 | 身份 | 造型 | 性格/功能），每个出场人物一行，"
    "按下面质量标准写；人物表是④人物图生成依据，缺造型列视为不合格。\n"
    "·身份：写清与主角的关系、职业/社会身份与隐藏信息（如「某集团"
    "董事长继承人，隐瞒身份在自家工厂做普工（她自己也不知道）」"
    "「丈夫，爱赌博游手好闲」「之子，农村小学生」），身份决定气质与"
    "服装档次，不能只写「女主/男主/配角」。\n"
    "·造型：写到可直接生成人物图且带生活质感——服装款式+颜色+材质"
    "与状态（起球的深色卫衣、洗得发白的校服、脏球鞋、袖口常卷起）、"
    "发型（低马尾/头发盘起/短发利落）、妆容（几乎素颜/素颜/唇色转"
    "正红）、鞋、配饰与标志物（粗金链（假金）、手机壳发黄、黑框眼镜"
    "+黑色公文包、挂工牌+围裙袖套、脸蛋冻得通红、疤/胡须）；禁止"
    "只写「普通服装/日常打扮/穿着得体」这类空话。\n"
    "·造型只写基础造型常态：服装款式颜色、发型、妆容常态、鞋、"
    "标志配饰；场景临时状态不进造型列——淋雨打湿、衣角沾雨渍/沾泥、"
    "头发散乱、唇色/脸色苍白、哭花妆、受伤血迹、某场临时披的外套"
    "等只属于单场戏的状态，写进性格/功能备注或留给段提示词，"
    "否则人物图会生成湿漉漉/狼狈的样子，后续干燥场景全错；"
    "起球、洗得发白、脏球鞋、袖口常卷起这类长期生活质感是常态，保留。\n"
    "·多造型：身份/场景转变导致换装的分阶段写并标注场景，如「前期"
    "（工厂/家里）：素色针织衫+深色工装外套+直筒长裤+平底鞋，低马尾、"
    "几乎素颜；后期（公司）：深灰西装套装+白衬衫，头发盘起，极简耳钉，"
    "唇色转正红」，每套写完整、不要混写。\n"
    "·性格/功能：先写性格词，再用「；」隔开剧情功能，如「委屈痛苦、"
    "话少刀快；布置好最坏的结果」「懂事天真；护母，也是第一个用上"
    "产品的人」「唯唯诺诺、老实本分；产品的制作人」，性格决定表情"
    "气质，功能关联产品植入。")

_CHARACTER_DOCS = ("视频提示词.md", "原剧本.md", "剧本.md", "人物表.md")


def _split_looks(look: str) -> list[dict]:
    """造型列拆多套：前期/后期/造型1/造型2 分开，默认用第一套，
    不把两套造型混进同一张人物图。"""
    text = (look or "").strip()
    if not text:
        return []
    parts = re.split(r"(?=(?:换装前|换装后|变装前|变装后|童年|少年|青年|"
                     r"中年|老年|伪装|前期|后期|"
                     r"造型\s*[一二三四五六七八九十\d]+|"
                     r"初期|中期|末期)\s*[（(：:])", text)
    looks = []
    for part in parts:
        part = part.strip(" ；;，,")
        if not part:
            continue
        m = re.match(r"(换装前|换装后|变装前|变装后|童年|少年|青年|中年|老年|伪装|前期|后期|初期|中期|末期|造型\s*[一二三四五六七八九十\d]+)"
                     r"\s*(?:[（(]([^）)]*)[）)])?\s*[：:]?\s*(.*)$", part, re.S)
        if m and (m.group(3) or m.group(2)):
            label = m.group(1) + (f"（{m.group(2)}）" if m.group(2) else "")
            looks.append({"label": label,
                          "desc": (m.group(3) or "").strip(" ；;，,")})
        else:
            looks.append({"label": "", "desc": part})
    return [x for x in looks if x["desc"]] or [{"label": "", "desc": text}]


def _clean_cell(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("<br>", "；")
                  .replace("<br/>", "；")).strip(" |")


def _register_character(out: dict, info: dict) -> None:
    """人物表登记：苏总（苏父）双键（苏总/苏父）+原名都可命中，
    同一 info 对象，视图按 id 去重不重复计人数。"""
    name = info.get("name") or ""
    keys = [name]
    m = re.match(r"^(.+?)[（(]([^）)]+)[）)]$", name)
    if m:
        keys += [m.group(1).strip(), m.group(2).strip()]
    for k in keys:
        if k:
            out[k] = info


def parse_character_table(text: str) -> dict:
    """解析人物表：兼容 Markdown 表格（人物/年龄/身份/造型/性格）、
    列表行「- 名：28 岁，身份。性格」、纯文本列（制表符/多空格分隔）。
    返回 {人物名: {name, age, identity, look, looks, personality, raw}}。
    只认真实文档内容，不编造。"""
    out: dict[str, dict] = {}
    lines = (text or "").splitlines()
    in_table = False
    header: list[str] = []
    for idx, raw_line in enumerate(lines):
        line = raw_line.strip()
        if line.startswith("#"):
            # 任何新标题都重置表头状态：剧本末尾「与原作逐场对应」
            # 等其他表格不能沿用人物表表头被误注册成人物
            # （2026-12-18 丝瓜抹布②：38 处假漏挂源于此）
            in_table = bool(re.search(r"人物表|角色表|人物设定", line))
            header = []
            continue
        # Markdown 表格行
        if line.startswith("|") and line.endswith("|"):
            cells = [_clean_cell(c) for c in line.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c or "-") for c in cells):
                continue
            if any(k in "".join(cells) for k in ("人物", "角色")) and \
                    any(k in "".join(cells) for k in ("年龄", "造型", "身份")):
                header = cells
                in_table = True
                continue
            # 下一行是分隔行 = 本行是某张表的表头；非人物表表头
            # （逐场对应/场景表等）重置 header，其数据行不再按
            # 人物表登记（无标题分隔时同样防误注册）
            _nxt = next((ln.strip() for ln in lines[idx + 1:]
                         if ln.strip()), "")
            if _nxt.startswith("|") and _nxt.endswith("|") and all(
                    re.fullmatch(r":?-{2,}:?", c or "-")
                    for c in (_clean_cell(c)
                              for c in _nxt.strip("|").split("|"))):
                header = []
                continue
            if header and len(cells) >= 2 and cells[0]:
                row = dict(zip(header, cells))
                name = _clean_cell(row.get("人物") or row.get("角色")
                                   or cells[0]).strip("* ")
                if name and name not in ("人物", "角色"):
                    look = ""
                    for k, v in row.items():
                        if "造型" in k or "外貌" in k or "服装" in k:
                            look = v
                    _register_character(out, {
                        "name": name,
                        "age": _clean_cell(row.get("年龄", "")),
                        "identity": _clean_cell(row.get("身份", "")),
                        "look": look, "looks": _split_looks(look),
                        "personality": _clean_cell(
                            row.get("性格/功能") or row.get("性格")
                            or row.get("功能") or ""),
                        "raw": "；".join(c for c in cells[1:] if c)})
                continue
        # 纯文本列：制表符或 2+ 空格分隔，首列人名、次列年龄
        if in_table and ("\t" in raw_line or re.search(r"\S\s{2,}\S", line)):
            cells = [_clean_cell(c) for c in
                     re.split(r"\t+|\s{2,}", line) if c.strip()]
            if len(cells) >= 3 and re.search(r"\d", cells[1]):
                name = cells[0].strip("-* ")
                look = cells[3] if len(cells) > 3 else ""
                _register_character(out, {
                    "name": name, "age": cells[1],
                    "identity": cells[2] if len(cells) > 2 else "",
                    "look": look, "looks": _split_looks(look),
                    "personality": cells[4] if len(cells) > 4 else "",
                    "raw": "；".join(cells[1:])})
                continue
        # 列表行：- 名：28 岁，身份描述。性格…（造型可能混在描述里）
        if in_table:
            m = re.match(r"^[-*]\s*\*{0,2}([^：:，,]{1,12})\*{0,2}\s*[：:]\s*(.+)$",
                         line)
            if m:
                name, desc = m.group(1).strip(), m.group(2).strip()
                age_m = re.search(r"(\d{1,3})\s*岁", desc)
                look_clues = [c for c in _clauses(desc)
                              if any(w in c for w in _APPEAR_WORDS)
                              and "岁" not in c]
                look = "，".join(look_clues)
                _register_character(out, {
                    "name": name,
                    "age": (age_m.group(1) + "岁") if age_m else "",
                    "identity": desc, "look": look,
                    "looks": _split_looks(look), "personality": "",
                    "raw": desc})
    return out


def load_character_table(project_root: Path, ep: str = "EP001") -> dict:
    """合并各文档人物表：③<①原剧本<②植入剧本<人物表.md（补生成），
    后者覆盖同名人物；上传/粘贴剧本自带人物表同样生效。"""
    merged: dict[str, dict] = {}
    sources: list[str] = []
    ep_dir = project_root / "剧集" / ep
    for fname in _CHARACTER_DOCS:
        f = ep_dir / fname
        if not f.is_file():
            continue
        table = parse_character_table(
            f.read_text(encoding="utf-8", errors="replace"))
        if table:
            sources.append(fname)
            for name, info in table.items():
                merged[name] = {**info, "source": fname}
    return {"characters": merged, "sources": sources,
            "found": bool(merged)}


def character_table_gaps(characters: dict, char_assets) -> dict:
    """④人物资产 vs 人物表缺口：缺人 / 缺年龄 / 缺造型 / 缺分时期
    造型条目。表里有人但年龄/造型列为空同样算缺（2026-12-18
    丝瓜抹布：12 人五列齐全但年龄造型全空，旧条件只看缺人，
    补生成按钮不出现）。char_assets=[(人名, 造型标签)]。"""
    from . import pd_looks as _looks
    missing, miss_age, miss_look, miss_entries = [], [], [], []
    for base, tag in char_assets:
        if not base:
            continue
        info = _looks.character_info(characters, base)
        if not info:
            if base not in missing:
                missing.append(base)
            continue
        if not str(info.get("age") or "").strip() and base not in miss_age:
            miss_age.append(base)
        if not str(info.get("look") or "").strip():
            if base not in miss_look:
                miss_look.append(base)
        elif tag and tag not in {
                _looks.look_tag(x.get("label") or "")
                for x in info.get("looks") or []}:
            entry = f"{base}{tag}"
            if entry not in miss_entries:
                miss_entries.append(entry)
    incomplete = list(dict.fromkeys(miss_age + miss_look))
    return {"missing_characters": missing,
            "missing_age_characters": miss_age,
            "missing_look_characters": miss_look,
            "missing_look_entries": miss_entries,
            "incomplete_characters": incomplete,
            "needs_supplement": bool(missing or incomplete
                                     or miss_entries)}

# 人物表查看/编辑：来源优先级与④读取一致（人物表.md 最高）。
# 内嵌在①②剧本的只替换人物表区块，不动正文；写前备份历史，
# expected_mtime 防冲突。编辑免费，不走付费拦截。
_CHARACTER_SOURCE_ORDER = ("人物表.md", "剧本.md", "原剧本.md", "视频提示词.md")
_CHARACTER_SOURCE_LABEL = {"人物表.md": "人物表.md（独立）",
                           "剧本.md": "②剧本内嵌",
                           "原剧本.md": "①原剧本内嵌",
                           "视频提示词.md": "③段提示词内嵌"}


def _character_section_span(text: str):
    """定位人物表区块 (start,end,heading) 字符区间；无则 None。
    认「#…人物表/角色表/人物设定」标题区块（到下一标题为止），
    或无标题的五列 Markdown 表格（表头+分隔+数据行）。"""
    lines = (text or "").splitlines(keepends=True)
    offsets, pos = [], 0
    for ln in lines:
        offsets.append(pos)
        pos += len(ln)
    for i, ln in enumerate(lines):
        if ln.lstrip().startswith("#") and \
                re.search(r"人物表|角色表|人物设定", ln):
            end = len(text)
            for j in range(i + 1, len(lines)):
                if lines[j].lstrip().startswith("#"):
                    end = offsets[j]
                    break
            return offsets[i], end, ln.strip()
    for i, ln in enumerate(lines):
        s = ln.strip()
        if s.startswith("|") and "人物" in s and \
                any(k in s for k in ("年龄", "造型", "身份")):
            end = offsets[i] + len(ln)
            for j in range(i + 1, len(lines)):
                t = lines[j].strip()
                if t.startswith("|"):
                    end = offsets[j] + len(lines[j])
                else:
                    break
            return offsets[i], end, ""
    return None


def render_character_table(rows: list[dict]) -> str:
    """结构化行 → 五列 Markdown 表格（造型多阶段以；分行语义保留）。"""
    def cell(v):
        return re.sub(r"\s+", " ", str(v or "")).replace("|", "／").strip()
    out = ["| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |",
           "|---|---|---|---|---|"]
    for r in rows:
        out.append("| " + " | ".join(cell(r.get(k)) for k in
                   ("name", "age", "identity", "look", "personality")) + " |")
    return "\n".join(out) + "\n"


def _validate_character_rows(rows) -> tuple[list[dict], list[str]]:
    clean, warnings, seen = [], [], set()
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        row = {k: str(r.get(k) or "").strip() for k in
               ("name", "age", "identity", "look", "personality")}
        if not any(row.values()):
            continue
        if not row["name"]:
            raise ValueError("人物表有行没填人物名，请补上或删掉该行")
        if row["name"] in seen:
            raise ValueError(f"人物表里「{row['name']}」重复，请合并成一行")
        seen.add(row["name"])
        if not row["look"]:
            warnings.append(f"{row['name']} 缺造型（发型/服装），"
                            "人物图年龄发型服装可能随机")
        clean.append(row)
    if not clean:
        raise ValueError("人物表至少保留一位人物（全删请直接改剧本文档）")
    return clean, warnings


def character_table_view(p, ep: str = "EP001") -> dict:
    """人物表查看数据：主来源（与④优先级一致）+ 五列行 + 原文区块。
    解析不了也返回原文，不丢内容；缺表明确 found=False。"""
    ep_dir = p.root / "剧集" / ep
    merged = load_character_table(p.root, ep)
    for fname in _CHARACTER_SOURCE_ORDER:
        f = ep_dir / fname
        if not f.is_file():
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        span = _character_section_span(text)
        table = parse_character_table(text)
        if not span and not table:
            continue
        raw = text[span[0]:span[1]].strip() if span else ""
        rows = [{k: info.get(k, "") for k in
                 ("name", "age", "identity", "look", "personality")}
                for info in {id(v): v for v in table.values()}.values()]
        miss_age = [r["name"] for r in rows if not r["age"]]
        miss_look = [r["name"] for r in rows if not r["look"]]
        warnings = []
        for r in rows:
            lack = [x for x, empty in (("年龄", not r["age"]),
                                       ("造型", not r["look"])) if empty]
            if lack:
                warnings.append(f"{r['name']} 缺{'/'.join(lack)}列")
        return {"found": True, "parse_ok": bool(rows),
                "source": fname,
                "source_label": _CHARACTER_SOURCE_LABEL[fname],
                "sources": merged["sources"],
                "mtime": int(f.stat().st_mtime),
                "characters": rows, "count": len(rows),
                "raw": raw, "warnings": warnings,
                "missing_age_characters": miss_age,
                "missing_look_characters": miss_look,
                "incomplete_characters": list(
                    dict.fromkeys(miss_age + miss_look)),
                "needs_supplement": bool(miss_age or miss_look)}
    return {"found": False, "parse_ok": False, "source": "",
            "source_label": "", "sources": merged["sources"],
            "mtime": 0, "characters": [], "count": 0, "raw": "",
            "warnings": [], "missing_age_characters": [],
            "missing_look_characters": [], "incomplete_characters": [],
            "needs_supplement": True}


def _character_stale_state_path(project_root: Path, ep: str) -> Path:
    return project_root / "剧集" / ep / ".character-table-state.json"


def save_character_table(p, ep: str = "EP001", *, rows=None,
                         raw_markdown: str | None = None,
                         source: str | None = None,
                         expected_mtime: int | None = None) -> dict:
    """保存人物表：结构化行或 Markdown 原文二选一。
    写回主来源：独立人物表.md 直接写；内嵌①②③只替换人物表区块、
    正文不变；无表时新建独立人物表.md（不改剧本）。写前备份
    历史/<名>_vN.md；expected_mtime 不匹配抛冲突（路由层转 409）。
    保存后记录变更人物，④已有的人物图标过期提醒重新生成。"""
    ep_dir = p.root / "剧集" / ep
    ep_dir.mkdir(parents=True, exist_ok=True)
    view = character_table_view(p, ep)
    fname = source or view["source"] or "人物表.md"
    if fname not in _CHARACTER_SOURCE_ORDER:
        raise ValueError(f"人物表来源不合法：{fname}")
    if raw_markdown is not None:
        parsed = parse_character_table(raw_markdown)
        if not parsed:
            raise ValueError("这份 Markdown 解析不出人物行（需五列："
                             "人物/年龄/身份/造型/性格），未保存")
        rows = [{k: info.get(k, "") for k in
                 ("name", "age", "identity", "look", "personality")}
                for info in {id(v): v for v in parsed.values()}.values()]
    clean, warnings = _validate_character_rows(rows)
    target = ep_dir / fname
    old_text = (target.read_text(encoding="utf-8", errors="replace")
                if target.is_file() else "")
    if target.is_file() and expected_mtime is not None and \
            int(target.stat().st_mtime) != int(expected_mtime):
        raise ValueError("保存冲突：人物表来源文档已被别处修改，"
                         "请关闭重新打开人物表再编辑")
    old_rows = {r["name"]: r for r in view["characters"]}
    changed = [r["name"] for r in clean
               if old_rows.get(r["name"]) != r]
    changed += [n for n in old_rows
                if n not in {r["name"] for r in clean}]
    table_md = render_character_table(clean)
    if fname == "人物表.md":
        notes = [ln.strip() for ln in old_text.splitlines()
                 if ln.strip().startswith("推断说明")]
        new_text = "# 人物表\n\n" + table_md
        if notes:
            new_text += "\n" + "\n".join(notes) + "\n"
    else:
        span = _character_section_span(old_text)
        if span:
            heading = span[2] or "## 人物表"
            block = heading + "\n\n" + table_md + "\n"
            new_text = old_text[:span[0]] + block + old_text[span[1]:]
        else:
            # 来源文档还没有人物表区块：插到文件头标题后，不动正文
            block = "## 人物表\n\n" + table_md + "\n"
            m = re.search(r"^# .*\n", old_text, re.M)
            at = m.end() if m else 0
            new_text = old_text[:at] + "\n" + block + old_text[at:]
    backup = ""
    if target.is_file():
        hist = ep_dir / "历史"
        hist.mkdir(parents=True, exist_ok=True)
        stem = Path(fname).stem
        n = len(list(hist.glob(f"{stem}_v*.md"))) + 1
        shutil.copyfile(target, hist / f"{stem}_v{n}.md")
        backup = f"剧集/{ep}/历史/{stem}_v{n}.md"
    target.write_text(new_text, encoding="utf-8")
    # 过期标记：变更人物已有设定图 → ④卡面提醒重新生成（不自动生成）
    home = asset_home(p.root, ep)
    stale = []
    try:
        for a in extract_assets(load_segments(p.root, ep)):
            if a["kind"] == "character" and a["name"] in changed and \
                    (home / a["file"]).is_file():
                stale.append(a["name"])
    except Exception:  # noqa: BLE001 无段提示词时不影响保存
        stale = []
    _character_stale_state_path(p.root, ep).write_text(json.dumps(
        {"updated_at": time.time(), "changed": changed,
         "source": fname}, ensure_ascii=False), encoding="utf-8")
    out = character_table_view(p, ep)
    out.update({"saved": True, "backup": backup, "warnings": warnings,
                "changed_characters": changed,
                "stale_characters": stale})
    return out


# 性格词 → 表情气质（④人物图只取性格定神态，剧情功能不进画面）
# 性格只转轻微气质，不转强表情：人物图默认中性表情（2026-12-16
# 「委屈痛苦」生成皱眉委屈脸，用户纠正），原始性格词不进提示词。
_TRAIT_EXPRESSIONS = (
    ("唯唯诺诺", "拘谨内敛的气质"), ("委屈痛苦", "沉静克制的气质"),
    ("话少刀快", "利落干练的气质"), ("爱赌博", "散漫随意的气质"),
    ("游手好闲", "散漫随意的气质"), ("邋里邋遢", "不修边幅"),
    ("懂事天真", "清澈懂事的气质"), ("老实本分", "憨厚拘谨的气质"),
    ("秉公办事", "严谨克制的气质"), ("爱比较", "外放的气质"),
    ("色厉内荏", "略显紧绷的气质"), ("心黑", "阴沉的气质"),
    ("好色", "油滑的气质"), ("温柔坚定", "温柔坚定的气质"),
    ("强势", "沉稳有气场"), ("只认合同", "公事公办的克制气质"))
_NEUTRAL_EXPRESSION = ("表情中性自然，眉眼放松，不皱眉、不哭、"
                       "不做夸张表情，三视图与人脸近景表情一致")
# 剧情功能词：性格/功能列「；」后与含这些词的子句不进画面
_FUNCTION_WORDS = ("产品", "用上", "制作人", "布置", "结果", "打脸",
                   "洗脑", "执行人", "继承", "合同", "房产证", "剧情",
                   "功能", "第一个", "最终", "后来", "结局", "护母")
# 身份列只取气质相关职业/人群词，隐藏信息不剧透进画面
_HIDDEN_IDENTITY_WORDS = ("隐瞒", "隐藏", "秘密", "不知道", "继承人",
                          "真实身份", "卧底", "假扮")
_IDENTITY_VISUAL_WORDS = ("农村小学生", "小学生", "中学生", "大学生",
                          "工厂职工", "工厂普工", "普工", "工人", "职工",
                          "董事长助理", "助理", "农民", "教师", "老师",
                          "医生", "护士", "司机", "摊主", "店员", "服务员",
                          "保安", "快递员", "外卖员", "厨师", "老板娘",
                          "老板", "经理", "村干部", "退休老人", "老人")


def _personality_expression(personality: str) -> str:
    """性格/功能列 → 气质表情片段：取「；」前性格词并转神态描述，
    剧情功能（如第一个用上产品的人）不塞进画面。"""
    trait = re.split(r"[；;]", personality or "")[0]
    clauses = [c.strip() for c in re.split(r"[，,、]", trait)
               if c.strip()
               and not any(w in c for w in _FUNCTION_WORDS)]
    if not clauses:
        return ""
    expr = [v for k, v in _TRAIT_EXPRESSIONS
            if any(k in c for c in clauses)]
    # 原始性格词（如委屈痛苦）不进提示词，只留轻微气质
    return "气质：" + "、".join(dict.fromkeys(expr)) if expr else ""


def _identity_visual(identity: str) -> str:
    """身份列 → 气质片段：只留职业/人群词，隐藏身份不进画面。"""
    text = re.sub(r"[（(][^）)]*[）)]", "", identity or "")
    clauses = [c for c in re.split(r"[，,；;。]", text)
               if c and not any(w in c for w in _HIDDEN_IDENTITY_WORDS)]
    hits = [w for w in _IDENTITY_VISUAL_WORDS
            if any(w in c for c in clauses)]
    hits = [h for h in hits
            if not any(h != o and h in o for o in hits)]
    return "身份气质：" + "、".join(hits[:2]) if hits else ""


# 场景临时状态词：单场戏状态（淋雨/狼狈/受伤），不进人物图基础造型；
# 起球/洗得发白/脏球鞋/袖口常卷起/脸蛋冻得通红是长期生活质感，保留。
_TRANSIENT_STATE_WORDS = ("打湿", "淋湿", "淋雨", "雨渍", "湿透", "滴水",
                          "沾泥", "泥点", "哭花", "泪痕", "血迹", "散乱",
                          "苍白")
_TRANSIENT_STRIP = (r"雨水打湿[^，,；;、]*", r"打湿[^，,；;、]*",
                    r"衣角沾雨渍", r"沾雨渍", r"沾泥", r"泥点",
                    r"但发型略显散乱", r"发型略显散乱", r"略显散乱", r"散乱",
                    r"唇色苍白", r"脸色苍白", r"苍白", r"哭花了?妆",
                    r"泪痕", r"淋湿", r"湿透", r"还在滴水", r"滴水")


def _strip_transient_state(desc: str) -> tuple[str, list]:
    """造型文本剔除场景临时状态，返回（常态造型， 剔除项）。

    补生成人物表可能把段提示词的单场状态（雨水打湿裙摆、衣角沾
    雨渍、低马尾散乱、唇色苍白）写进造型列；人物图按常态生成，
    临时状态留给段提示词表达。礼服裙+工装外套这类真实搭配保留。
    """
    removed = []

    def _paren(m):
        if any(w in m.group(0) for w in _TRANSIENT_STATE_WORDS):
            removed.append(m.group(0).strip("（）()"))
            return ""
        return m.group(0)

    text = re.sub(r"[（(][^）)]*[）)]", _paren, desc or "")
    clauses = []
    for clause in re.split(r"[，,；;]", text):
        cleaned = clause.strip()
        for pat in _TRANSIENT_STRIP:
            m = re.search(pat, cleaned)
            if m:
                removed.append(m.group(0))
                cleaned = re.sub(pat, "", cleaned).strip(" ，,、；;+")
        if any(w in cleaned for w in _TRANSIENT_STATE_WORDS):
            removed.append(cleaned)
            continue
        if len(cleaned) >= 2:
            clauses.append(cleaned)
    return "，".join(clauses), removed


def character_table_prompt_part(info: dict, look_index: int = 0) -> tuple[str, str]:
    """人物表 → 人物图提示词片段 + 提醒。

    造型列完整进提示词（服装状态/配饰标志物/发型妆容）；多造型默认
    第一套，提醒里列出其他造型全文可在确认框切换；性格转表情气质、
    剧情功能不进画面；身份只取气质词、隐藏信息不剧透。"""
    bits = []
    if info.get("age"):
        age = str(info["age"])
        bits.append(age if "岁" in age else f"{age}岁")
    looks = info.get("looks") or []
    note = ""
    if looks:
        first = looks[min(max(look_index, 0), len(looks) - 1)]
        label = f"本套造型{first['label']}" if first.get("label") else "造型"
        desc = re.sub(r"[（(]造型为推断[^）)]*[）)]", "", first["desc"])
        desc, removed = _strip_transient_state(desc)
        bits.append(f"{label}：{desc.strip(' ，,；;')}")
        if removed:
            note = ("已剔除场景临时状态（"
                    + "、".join(dict.fromkeys(removed))
                    + "），人物图按常态造型生成；临时状态由段提示词表达。")
        if len(looks) > 1 and look_index == 0:
            others = "；".join(
                f"{x['label'] or f'造型{i + 2}'}："
                + _strip_transient_state(re.sub(
                    r"[（(]造型为推断[^）)]*[）)]", "", x["desc"]))[0]
                for i, x in enumerate(looks[1:]))
            note = (note + f"人物表含多套造型，本图默认用"
                    f"{first['label'] or '第一套'}；其他造型可切换"
                    f"（把提示词默认造型段替换为对应段）：{others}")
    ident = _identity_visual(info.get("identity") or "")
    if ident:
        bits.append(ident)
    expr = _personality_expression(info.get("personality") or "")
    if not expr and info.get("identity"):
        # 列表行人物表性格混在身份描述里：剔除关系/年龄/职业词后取性格
        rest = "，".join(
            c for c in re.split(r"[，,；;。]", info["identity"])
            if c and "岁" not in c
            and not any(w in c for w in _IDENTITY_VISUAL_WORDS)
            and not any(w in c for w in ("丈夫", "妻子", "之子", "之女",
                                         "好友", "女主", "男主", "配角")))
        expr = _personality_expression(rest)
    if expr:
        bits.append(expr)
    return "；".join(bits), note



_ASSET_IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")
_VERSION_STEM = re.compile(r"(.+)_v(\d+)$")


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
                                cleanup_all: bool = False) -> dict:
    """清理未引用旧图：整组（正图+_vN 版本）移到 设定图/历史/
    未引用清理_<时间>/，不直接抹除，可找回。只动当前③未引用组；
    传入被引用文件名明确报错，绝不误删在用图。删除免费。"""
    status = assets_status(p, ep)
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
    home = asset_home(p.root, ep)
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


def _asset_prompt_state_path(project_root: Path, ep: str) -> Path:
    return project_root / "剧集" / ep / ".asset-prompt-state.json"


def _prompt_hash(raw: str) -> str:
    return hashlib.sha256((raw or "").encode("utf-8")).hexdigest()


def _record_asset_prompt(p, ep: str, file: str, raw: str, *,
                         image_mtime: float = 0,
                         pending: bool = False,
                         summary_raw: str | None = None) -> None:
    """记录设定图生成时③总结提示词的指纹：③/人物表内容变化后，
    已有图与当前总结不一致即标过期提醒重新生成（不自动重生）。
    指纹按③总结（summary_raw）记，不按用户在确认框改过的生成提示词，
    免得改过提示词的图永远误标过期。Muse 任务建时 pending 记录，
    旧图 mtime 未更新前仍标过期，巡检回写新图后自动消。"""
    try:
        path = _asset_prompt_state_path(p.root, ep)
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
def _manual_prompt_path(project_root: Path, ep: str) -> Path:
    return project_root / "剧集" / ep / ".asset-prompt-manual.json"


def _load_manual_prompts(project_root: Path, ep: str) -> dict:
    try:
        data = json.loads(_manual_prompt_path(
            project_root, ep).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 无锁定记录=全走系统汇总
        return {}


def _write_manual_prompts(p, ep: str, data: dict) -> None:
    path = _manual_prompt_path(p.root, ep)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                    encoding="utf-8")


def _set_manual_prompt(p, ep: str, file: str, variable: str) -> None:
    data = _load_manual_prompts(p.root, ep)
    data[file] = {"variable": str(variable or "").strip(),
                  "locked": True, "ts": time.time()}
    _write_manual_prompts(p, ep, data)


def _clear_manual_prompt(p, ep: str, file: str) -> bool:
    data = _load_manual_prompts(p.root, ep)
    if file not in data:
        return False
    data.pop(file, None)
    _write_manual_prompts(p, ep, data)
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


def save_manual_asset_prompt(p, ep: str, file: str,
                             variable: str) -> dict:
    """卡片提示词编辑保存：差异框内容手动锁定落盘（免费）。"""
    var = str(variable or "").strip()
    if not var:
        raise ValueError("差异框不能为空：请填写本图的具体内容，"
                         "或点「恢复系统汇总」回到系统提示词")
    asset = next((a for a in assets_status(p, ep)["assets"]
                  if a["file"] == file), None)
    if asset is None:
        raise ValueError(f"设定图清单里没有 {file}，无法保存提示词")
    if asset["kind"] == "product":
        raise ValueError("产品图用上传原图，不 AI 重画，没有提示词可改")
    _set_manual_prompt(p, ep, file, var)
    return next(a for a in assets_status(p, ep)["assets"]
                if a["file"] == file)


def clear_manual_asset_prompt(p, ep: str, file: str) -> dict:
    """恢复系统汇总：清除手动锁定，差异框回到当前系统汇总。"""
    cleared = _clear_manual_prompt(p, ep, file)
    asset = next((a for a in assets_status(p, ep)["assets"]
                  if a["file"] == file), None)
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
def _library_link_state_path(project_root: Path, ep: str) -> Path:
    return project_root / "剧集" / ep / ".asset-library-links.json"


def _load_library_links(project_root: Path, ep: str) -> dict:
    try:
        data = json.loads(_library_link_state_path(
            project_root, ep).read_text(encoding="utf-8"))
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
                              home: Path) -> dict:
    """③清单资产缺图时自动关联素材库图片落盘就绪（免费、不扣费）。

    返回 {资产file: {match, source_path, matched_by, candidates}}；
    已有图只回读既往关联来源（文件大小/mtime 对得上才标自动关联，
    被重生/替换过不再冒充）。落盘等同从素材库选择：复制为资产
    文件、登记资产表、源文件保留；只补缺图不覆盖已有图。"""
    from . import media as _media, nodes as _nodes
    links = _load_library_links(p.root, ep)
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
            path = _library_link_state_path(p.root, ep)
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


def _character_prompt_path(project_root: Path, ep: str) -> Path:
    return project_root / "剧集" / ep / _CHARACTER_PROMPT_FILE


def _character_prompt_source_hash(project_root: Path, ep: str) -> str:
    """差异化源指纹：只认影响人物差异的内容。

    ③的上传清单/时间码/负向行/挂载修复不改变人物差异，旧口径
    全文哈希让每次③小修都判过期、反复弹付费确认。归一化去掉
    这些易变行与空白，剧本/人物表/分镜画面真变才过期。"""
    h = hashlib.sha256()
    ep_dir = project_root / "剧集" / ep
    for fname in ("原剧本.md", "剧本.md", "视频提示词.md", "人物表.md"):
        f = ep_dir / fname
        h.update(fname.encode())
        if f.is_file():
            text = f.read_text(encoding="utf-8", errors="replace")
            if fname == "视频提示词.md":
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


def _character_prompt_consent(p, ep: str) -> dict:
    """差异化付费确认的长期授权：用户确认过一次后同项目自动
    刷新不再弹确认（默认自动口径），费用口径变化才需再确认。"""
    path = p.root / "剧集" / ep / _CHARACTER_PROMPT_CONSENT_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 无授权记录=未确认过
        return {}


def _record_character_prompt_consent(p, ep: str, model: str = "") -> None:
    path = p.root / "剧集" / ep / _CHARACTER_PROMPT_CONSENT_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(
            {"approved": True, "model": model,
             "ts": datetime.now(timezone.utc).astimezone()
             .isoformat(timespec="seconds")},
            ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception:  # noqa: BLE001 授权落盘失败不阻塞生成
        pass


def character_prompt_cache(p, ep: str = "EP001") -> dict:
    """差异化提示词缓存状态：missing/fresh/stale/invalid 明示。"""
    path = _character_prompt_path(p.root, ep)
    cur = _character_prompt_source_hash(p.root, ep)
    base = {"status": "missing", "style_dna": {}, "prompts": {},
            "source_hash": cur, "generated_by": "", "updated_at": "",
            "target": f"剧集/{ep}/{_CHARACTER_PROMPT_FILE}",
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
                           prompts: dict | None = None) -> dict:
    """查看/编辑后保存差异化提示词（免费）；保存即按当前剧本生效。"""
    if prompts is not None and not isinstance(prompts, dict):
        raise ValueError("prompts 必须是 {文件名: {difference,state,negative}}")
    cur = character_prompt_cache(p, ep)
    data = {"source_hash": _character_prompt_source_hash(p.root, ep),
            "style_dna": style_dna if style_dna is not None
            else cur.get("style_dna") or {},
            "prompts": prompts if prompts is not None
            else cur.get("prompts") or {},
            "generated_by": "manual_edit",
            "updated_at": datetime.now(timezone.utc).astimezone()
            .isoformat(timespec="seconds")}
    path = _character_prompt_path(p.root, ep)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        hist = path.parent / "历史"
        hist.mkdir(parents=True, exist_ok=True)
        n = len(list(hist.glob("人物差异化提示词_v*.json"))) + 1
        shutil.copyfile(path, hist / f"人物差异化提示词_v{n}.json")
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    return character_prompt_cache(p, ep)


def _character_asset_files(p, ep: str) -> list[dict]:
    parsed = load_segments(p.root, ep)
    characters = load_character_table(p.root, ep)["characters"]
    from . import pd_looks as _looks
    out = []
    for a in extract_assets(parsed):
        if a["kind"] == "character":
            out.extend(_looks.expand_character_asset(a, characters))
    return out


def generate_character_prompts(p, ep: str = "EP001", *,
                               suite: str | None = None,
                               confirm: bool = False,
                               preview: bool = False, client=None) -> dict:
    """文本模型批量产出三层差异化提示词并缓存；Muse¥0队列/付费确认。

    生成失败/解析失败明示报错且不写缓存，④继续回落固定模板并标注。
    """
    from . import nodes
    suite = nodes.effective_suite(p, ep, suite)
    ep_dir = p.root / "剧集" / ep
    docs = [(f, ep_dir / f) for f in
            ("原剧本.md", "剧本.md", "视频提示词.md", "人物表.md")
            if (ep_dir / f).is_file() and (ep_dir / f).stat().st_size > 0]
    assets = _character_asset_files(p, ep)
    if not docs or not assets:
        raise ValueError("还没有剧本/③人物清单，先生成剧本与③段提示词，"
                         "再生成差异化提示词")
    files = [a["file"] for a in assets]
    source_hash = _character_prompt_source_hash(p.root, ep)
    instruction = (
        "为商品短剧④人物设定图批量产出差异化提示词，只输出 JSON，"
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
        "输入文档：" + "、".join(f"剧集/{ep}/{f}" for f, _ in docs))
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
                    _character_prompt_consent(p, ep).get("approved")),
                "target": f"剧集/{ep}/{_CHARACTER_PROMPT_FILE}",
                "cache": character_prompt_cache(p, ep)}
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
            "inputs": [{"path": f"剧集/{ep}/{f}", "role": "script",
                        "label": f} for f, _ in docs],
            "references": [], "dialogue_voice": True, "chain_prev": "",
            "blocked_by": "", "stale": False, "history": [],
            "target": {"path": f"剧集/{ep}/{_CHARACTER_PROMPT_FILE}",
                       "version": 1},
            "status": "pending",
            "created_at": datetime.now(timezone.utc).astimezone()
            .isoformat(timespec="seconds"),
            "result": None}
        task_dir = ep_dir / ".muse-tasks"
        task_dir.mkdir(parents=True, exist_ok=True)
        (task_dir / f"{task_id}.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        return {"suite": "muse", "status": "muse_task",
                "task_id": task_id,
                "target": f"剧集/{ep}/{_CHARACTER_PROMPT_FILE}"}
    if not confirm and not _character_prompt_consent(p, ep).get("approved"):
        raise ValueError("付费文本生成差异化提示词需 confirm=true"
                         "（计费闸门）；先 preview 看模型与费用口径")
    if confirm:
        # 首次确认即长期授权：之后同项目自动刷新不再弹确认，
        # 生成失败重试也不重复弹（费用口径不变）
        _record_character_prompt_consent(
            p, ep, "DeepSeek-V4.1-Flash（火山方舟）")
    if client is None:
        from .config import settings
        from .llm import LLMClient
        client = LLMClient.from_settings(settings)
    material = [f"# {f}\n" + fp.read_text(
        encoding="utf-8", errors="replace")[:30000] for f, fp in docs]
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
                                 prompts={f: prompts[f] for f in files})
    # save 标 manual_edit，纠正来源为文本模型
    path = _character_prompt_path(p.root, ep)
    saved = json.loads(path.read_text(encoding="utf-8"))
    saved["generated_by"] = getattr(client, "used_label", "") or "api_text"
    path.write_text(json.dumps(saved, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    return {"suite": "api", "status": "generated",
            "model": saved["generated_by"],
            "usage": getattr(reply, "usage", {}),
            "target": f"剧集/{ep}/{_CHARACTER_PROMPT_FILE}",
            "characters": files, "cache": character_prompt_cache(p, ep)}


def _pending_character_prompt_task(p, ep: str, source_hash: str):
    """已有同源 Muse 差异化任务在排队/生成中则复用，不重复建。"""
    task_dir = p.root / "剧集" / ep / ".muse-tasks"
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
                             confirm: bool = False, client=None) -> dict:
    """默认自动差异化：缓存 fresh 零调用；缺失/过期自动生成。

    Muse 套自动建 ¥0 队列任务（同源去重）；付费套必须 confirm
    （前端进④弹一次确认或人物图生成确认框含文本费后传入），
    未 confirm 只返回 needs_confirm 不调用不扣费。生成失败不抛，
    返回 fallback 明示回落固定模板，不阻塞场景/道具/⑤。
    """
    from . import nodes
    cache = character_prompt_cache(p, ep)
    if cache["status"] == "fresh":
        return {"status": "fresh", "cache": cache, "auto": True,
                "note": "差异化提示词缓存有效，零调用"}
    suite = nodes.effective_suite(p, ep, suite)
    if suite == "muse":
        pending = _pending_character_prompt_task(p, ep, cache["source_hash"])
        if pending:
            return {"status": "muse_task", "task_id": pending, "auto": True,
                    "cache": cache,
                    "note": "差异化提示词 Muse 任务已在排队，巡检回写后"
                            "自动生效；完成前人物图暂回落固定模板"}
    elif not confirm and not _character_prompt_consent(p, ep).get("approved"):
        return {"status": "needs_confirm", "auto": True, "cache": cache,
                "note": "付费文本自动生成差异化提示词需确认（含文本费"
                        "约几分钱，缓存后不再收）；未确认前回落固定模板"}
    try:
        out = generate_character_prompts(
            p, ep, suite=suite,
            confirm=confirm or bool(
                _character_prompt_consent(p, ep).get("approved")),
            client=client)
    except Exception as e:  # noqa: BLE001 失败明示回落，不阻塞其他图
        return {"status": "fallback", "auto": True,
                "cache": character_prompt_cache(p, ep),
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


def _ep_state_json(p, ep: str, fname: str) -> dict:
    try:
        data = json.loads((p.ep_dir(ep) / fname).read_text(
            encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_ep_state_json(p, ep: str, fname: str, data: dict) -> None:
    d = p.ep_dir(ep)
    d.mkdir(parents=True, exist_ok=True)
    (d / fname).write_text(json.dumps(data, ensure_ascii=False, indent=1),
                           encoding="utf-8")


def asset_skip_files(p, ep: str = "EP001") -> set:
    """④「不生成」清单：批量跳过不扣费、⑤挂载降级文字描述。"""
    return {str(k) for k, v in _ep_state_json(
        p, ep, _ASSET_SKIP_FILE).items() if v}


def set_asset_skip(p, ep: str, file: str, skip: bool) -> dict:
    file = Path(str(file or "")).name
    if not file:
        raise ValueError("缺文件名")
    data = _ep_state_json(p, ep, _ASSET_SKIP_FILE)
    if skip:
        data[file] = True
    else:
        data.pop(file, None)
    _write_ep_state_json(p, ep, _ASSET_SKIP_FILE, data)
    return {"file": file, "skip_generate": bool(skip),
            "note": ("已标记不生成：批量生成跳过不扣费，⑤引用段降级为"
                     "文字描述由视频模型自行生成，可恢复生成"
                     if skip else "已恢复生成：回到缺图/批量生成清单")}


def optional_mounts(p, ep: str = "EP001") -> dict:
    """⑤手动移除挂载清单 {段号: [文件名]}，可恢复重新挂载。"""
    out = {}
    for k, v in _ep_state_json(p, ep, _OPTIONAL_MOUNTS_FILE).items():
        if isinstance(v, list):
            out[str(k)] = [str(x) for x in v]
    return out


def set_segment_mount_optional(p, ep: str, index: int, file: str,
                               optional: bool) -> dict:
    file = Path(str(file or "")).name
    if not file:
        raise ValueError("缺文件名")
    data = optional_mounts(p, ep)
    cur = data.get(str(index), [])
    if optional and file not in cur:
        cur.append(file)
    if not optional:
        cur = [x for x in cur if x != file]
    if cur:
        data[str(index)] = cur
    else:
        data.pop(str(index), None)
    _write_ep_state_json(p, ep, _OPTIONAL_MOUNTS_FILE, data)
    return {"index": index, "file": file, "optional": bool(optional),
            "note": ("已移除挂载：本段不再等这张图，提示词保留文字描述"
                     "由视频模型自行生成，图号已同步，可恢复挂载"
                     if optional else "已恢复挂载：本段重新引用这张设定图")}


def auto_repair_deterministic(p, ep: str = "EP001") -> dict:
    """确定性格式问题识别即自动修复落盘备份，不等用户点按钮。

    只自动修：重复挂载去重、参考行重复、占位时间码、未引用
    补参考句、漏挂补挂、段头同步。拆分/重排/删段/改台词仍
    需用户确认（手动按钮预览）。返回已自动修复清单供横幅报告。
    """
    f = _prompts_path(p.root, ep)
    if not f.is_file():
        return {"changed": False, "items": []}
    text = f.read_text(encoding="utf-8", errors="replace")
    # 段头/分镜时长不一致涉及费用变化，仍需用户确认同步，不自动改
    if any((s.get("duration_mismatch") or {}).get("blocking")
           for s in parse_segment_prompts(text)["segments"]):
        return {"changed": False, "items": []}
    new_text, plan = repair_segment_format_text(
        text, renumber=False,
        characters=load_character_table(p.root, ep)["characters"])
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


def delete_asset_image(p, ep: str, fname: str) -> dict:
    """④删除/取消选定图片：移入设定图/历史/删除_<时间>/可恢复，
    卡片回到缺图待选；⑤引用该图的段变为缺图（道具降级文字，
    人物/场景/产品阻断生成），不改③挂载清单。免费。"""
    import shutil as _sh
    from datetime import datetime as _dt
    home = asset_home(p.root, ep)
    src = resolve_asset_path(home, fname)
    if not src.is_file():
        raise ValueError(f"图片不存在：{fname}（已是缺图待选状态）")
    stamp = _dt.now().strftime("%Y%m%d-%H%M%S")
    dest_dir = home / "历史" / f"删除_{stamp}"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    _sh.move(str(src), str(dest))
    parsed = load_segments(p.root, ep)
    affected = [s["label"] for s in parsed["segments"]
                if any(Path(u["file"]).stem == src.stem
                       for u in s.get("uploads") or [])]
    return {"ok": True, "file": src.name,
            "backup": dest.relative_to(p.root).as_posix(),
            "affected_segments": affected,
            "note": "已移入备份可恢复，卡片回到缺图待选；⑤引用段"
                    + ("、".join(affected) if affected else "无")
                    + "变为缺图（道具自动降级文字描述，"
                      "人物/场景/产品需补图后才能生成）"}


def assets_status(p, ep: str = "EP001") -> dict:
    """设定图状态：提取清单 + 是否已落盘 + 缺图影响的段。"""
    parsed = load_segments(p.root, ep)
    char_table = load_character_table(p.root, ep)
    characters = char_table["characters"]
    ct_view = character_table_view(p, ep)
    # 人物表保存后变更人物已有图 → 过期提醒（图重新生成后 mtime 更新自动消）
    ct_state = {}
    try:
        ct_state = json.loads(_character_stale_state_path(
            p.root, ep).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 无状态文件=没编辑过人物表
        ct_state = {}
    prompt_state = {}
    try:
        prompt_state = json.loads(_asset_prompt_state_path(
            p.root, ep).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 无指纹记录=旧图待核对
        prompt_state = {}
    home = asset_home(p.root, ep)
    # 已生成待下载：最新生图记录 download_failed 的卡片明示可
    # 重新下载（不重新生成不重复扣费），区别于生成失败
    try:
        from . import media as _media_dl
        _dl_failed = _media_dl.latest_download_failed(p.root.name, ep)
    except Exception:  # noqa: BLE001 账本读不出不阻断清单
        _dl_failed = {}
    prompt_cache = character_prompt_cache(p, ep)
    cfg = p.product_drama() or {}
    from . import styles as _styles
    style_changed = _styles.style_changed_at(p)
    _style = _styles.project_style(p, ep)
    assets = []
    from . import pd_looks as _looks
    expanded = []
    _extracted = extract_assets(parsed)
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
    library_links = _auto_link_library_assets(p, ep, expanded, home)
    manual_prompts = _load_manual_prompts(p.root, ep)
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
                                 image_mtime=f.stat().st_mtime)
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
    # 未被当前③引用的旧图（换剧本/换③遗留）不进主列表、不计
    # 缺图统计，归入 unreferenced 折叠区；还没有③时节点页独立
    # 生成的自定义图仍在主列表（无清单可引用，不算孤儿）
    known = {a["file"] for a in assets}
    known |= {a["prompt_file"] for a in assets if a.get("prompt_file")}
    known |= {a["base_file"] for a in assets if a.get("base_file")}
    orphans = _scan_unreferenced_assets(home, known, p.root)
    if parsed["segments"]:
        unreferenced = orphans
    else:
        assets.extend(orphans)
        unreferenced = []
    _skip = asset_skip_files(p, ep)
    for a in assets:
        a["skip_generate"] = a["file"] in _skip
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
    for a in assets:
        if a["kind"] != "character" or a.get("unreferenced"):
            continue
        _base, _tag = _looks2.normalize_character_name(
            a.get("character") or a["name"], a["file"])
        char_assets.append((_base, a.get("look_tag") or _tag))
    gaps = character_table_gaps(characters, char_assets)
    return {"assets": assets, "missing": missing,
            "missing_generatable": missing_generatable,
            "missing_incomplete": missing_incomplete,
            "skipped_missing": skipped_missing,
            "unreferenced": unreferenced,
            "unreferenced_count": len(unreferenced),
            "unreferenced_file_count": sum(
                a.get("file_count", 1) for a in unreferenced),
            "character_table": {
                "found": char_table["found"],
                "count": ct_view["count"],
                "source": ct_view["source"],
                "source_label": ct_view["source_label"],
                "parse_ok": ct_view["parse_ok"],
                "sources": char_table["sources"],
                "names": sorted({(v.get("name") or k)
                                  for k, v in characters.items()}),
                **gaps},
            "character_prompts": prompt_cache,
            "ready": bool(assets) and not missing,
            "segment_count": len(parsed["segments"]),
            "image_provider": prov, "image_model": model,
            "image_price": _media.IMAGE_PRICE.get(model, 0),
            "image_channels": _media.image_channels()}


def _asset_image_provider(provider: str | None = None) -> str:
    """④设定图默认生图通道：显式指定优先；未指定默认火山 Seedream
    （全局默认已统一，key 未配置时明确报错不静默回落 MiniMax）。
    费用在确认框明示。"""
    from . import media as _media
    return _media.default_image_provider(provider)


def _final_asset_prompt(p, ep: str, a: dict, cfg: dict,
                        parsed: dict | None = None) -> str:
    """确认框展示 = 实际发出的最终提示词（画风硬约束已注入）。"""
    from . import styles as _styles
    _style = _styles.project_style(p, ep)
    raw = a.get("prompt_raw") or summarize_asset_prompt(
        a, parsed, cfg, _style,
        characters=load_character_table(p.root, ep)["characters"])[0]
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
_APPEAR_WORDS = ("岁", "身高", "身材", "高挑", "清瘦", "微胖", "头发", "发梢",
                 "发型", "长发", "短发", "马尾", "盘发", "刘海", "眼镜",
                 "口红", "妆", "耳环", "珍珠", "项链", "手表", "穿", "大衣",
                 "外套", "裙", "西装", "衬衫", "夹克", "毛衣", "棉袄",
                 "制服", "工装", "鞋", "围巾", "帽", "胡须", "领带",
                 "起球", "发白", "卫衣", "运动裤", "球鞋", "校服",
                 "书包", "工牌", "围裙", "袖套", "金链", "手机壳",
                 "素颜", "唇色", "耳钉", "公文包", "胡子", "针织衫",
                 "裤", "卷起", "冻得通红", "油腻")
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


def _clean_desc(text: str) -> str:
    """去掉台词引文与图号引用，只留画面描述。"""
    t = re.sub(r"[^，。；：:]{0,12}说\s*[:：]\s*[\"“][^\"”]*[\"”]", "", text or "")
    t = re.sub(r"[\"“][^\"”]*[\"”]", "", t)
    t = re.sub(r"(?:人物形象参考|场景参考|参考)?\s*(?:图|图片)\s*\d+"
               r"(?:\s*[（(][^）)]*[）)])?", "", t)
    return re.sub(r"\s+", " ", t).strip(" ，,；;。")


def _clauses(text: str) -> list[str]:
    return [c.strip() for c in re.split(r"[，。；;]", _clean_desc(text))
            if len(c.strip()) >= 3]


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

def _pending_character_table_task(p, ep: str):
    """已有补生成人物表 Muse 任务排队/生成中则复用，不重复建
    （生成中状态可见、防连点重复任务）。"""
    task_dir = p.root / "剧集" / ep / ".muse-tasks"
    if not task_dir.is_dir():
        return None
    for f in sorted(task_dir.glob("*.json"), reverse=True):
        try:
            t = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 坏任务文件跳过
            continue
        if t.get("mode") == "character_table" and \
                t.get("status") in ("pending", "claimed", "generating"):
            return t.get("task_id")
    return None


def generate_character_table(p, ep: str = "EP001", *, suite: str | None = None,
                             confirm: bool = False, preview: bool = False,
                             client=None) -> dict:
    """已有项目缺人物表时补生成：读现有①②③文档，产出独立
    剧集/<ep>/人物表.md（不覆盖剧本），④人物图提示词自动优先读它。
    Muse 套建 ¥0 队列任务巡检回写；付费套走文本模型
    DeepSeek-V4.1-Flash（火山方舟，按 token 计费），preview 只报价、
    confirm 才调用，不擅自自动跑付费。"""
    from . import nodes
    suite = nodes.effective_suite(p, ep, suite)
    ep_dir = p.root / "剧集" / ep
    docs = [(fname, ep_dir / fname) for fname in
            ("原剧本.md", "剧本.md", "视频提示词.md")
            if (ep_dir / fname).is_file()
            and (ep_dir / fname).stat().st_size > 0]
    if not docs:
        raise ValueError("还没有①原剧本/②剧本/③段提示词，"
                         "先生成或上传剧本，再补生成人物表")
    # 已有补生成文件也作输入：再次补生成时保留其中已补内容，
    # 不因只读剧本把上次补的造型丢掉（点了仍未补齐的防线）
    supplement = ep_dir / "人物表.md"
    if supplement.is_file() and supplement.stat().st_size > 0:
        docs.append(("人物表.md", supplement))
    parsed = load_segments(p.root, ep)
    from . import pd_looks as _looks_g
    asset_names = [((a.get("character") or "") + (a.get("look_tag") or ""))
                   or a["name"]
                   for a in extract_assets(parsed)
                   if a["kind"] == "character"]
    existing = load_character_table(p.root, ep)
    # 覆盖范围 = ④资产人物 + 现有表全部人物（非资产人物如未出场
    # 配角也一并补齐，补生成文件成为主来源后不丢行）
    names = list(dict.fromkeys(asset_names))
    _covered = {_looks_g.normalize_character_name(n)[0] for n in names}
    for info in {id(v): v for v in existing["characters"].values()}.values():
        nm = info.get("name") or ""
        if nm and nm not in _covered:
            names.append(nm)
            _covered.add(nm)
    gaps = character_table_gaps(
        existing["characters"],
        [_looks_g.normalize_character_name(n) for n in asset_names])
    _table_rows = {id(v): v
                   for v in existing["characters"].values()}.values()
    incomplete = list(dict.fromkeys(
        gaps["incomplete_characters"]
        + [r["name"] for r in _table_rows
           if not str(r.get("age") or "").strip()
           or not str(r.get("look") or "").strip()]))
    stale_note = ("补齐后④人物图提示词带新年龄/造型，已生成的人物图"
                  "可能标过期、需重新生成（生图费用另计，不自动重生）")
    instruction = (
        "根据现有剧本文档补生成人物表，只输出 Markdown 人物表，"
        "不要解释、不要代码围栏。\n"
        + CHARACTER_TABLE_RULE + "\n"
        + ("必须覆盖这些人物及造型（④设定图清单，人名与清单一致、"
           "不要只写括号别名；每套造型在造型列用标签分开写，如"
           "前期（场景）：…；换装后（场景）：…）："
           + "、".join(dict.fromkeys(names)) + "\n" if names else "")
        + ("重点补齐缺年龄/造型的人物：" + "、".join(incomplete)
           + "（已有表格的身份/性格/功能逐字保留、已写明的年龄/"
             "造型不改写，只补缺失的年龄与造型）\n" if incomplete else "")
        + "已有文档写明的年龄/身份/隐藏信息/外貌逐字保留；文档没写明"
          "的造型按人物身份、年龄与剧情合理推断（服装状态/发型/妆容/"
          "配饰标志物齐全，禁止「普通服装」等空话），不编造与剧本矛盾"
          "的设定；同一造型服装必须多段交叉验证：多段描述一致才写为"
          "常态，段间不一致时以出现频次高/首现为准，不把单段场景细节"
          "（淋雨打湿、沾雨渍、头发散乱、唇色苍白、临时披外套等临时"
          "状态）当常态写进造型列；只有段提示词、没有剧本时尤其注意，"
          "段里多是单场状态。推断的人物在表格下方另起一行标注「推断"
          "说明：<人名>造型为推断，可改」，并逐项写明具体存疑点（如"
          "礼服裙+工装外套是否为常态搭配存疑、发型鞋款为推断）；同一"
          "人物全片造型一致，有造型变化分前期/后期并标注场景。\n"
        + "输入文档：" + "、".join(f"剧集/{ep}/{f}" for f, _ in docs))
    if preview:
        return {"preview": True, "suite": suite,
                "model": "Muse 队列" if suite == "muse"
                         else "DeepSeek-V4.1-Flash（火山方舟）",
                "estimated_cost": 0 if suite == "muse" else None,
                "cost_note": "Muse 套 ¥0，巡检生成回写人物表.md"
                             if suite == "muse" else
                             "付费文本模型按 token 计费（输入约¥1/百万、"
                             "输出约¥4/百万，闲时），一份人物表预计"
                             "几分钱；确认后才调用",
                "characters": list(dict.fromkeys(names)),
                "incomplete_characters": incomplete,
                "missing_characters": gaps["missing_characters"],
                "missing_look_entries": gaps["missing_look_entries"],
                "needs_supplement": bool(gaps["needs_supplement"]
                                         or incomplete),
                "stale_note": stale_note,
                "existing_sources": existing["sources"],
                "target": f"剧集/{ep}/人物表.md"}
    target = ep_dir / "人物表.md"
    if suite == "muse":
        pending = _pending_character_table_task(p, ep)
        if pending:
            return {"suite": "muse", "status": "muse_task",
                    "task_id": pending, "deduped": True,
                    "target": f"剧集/{ep}/人物表.md",
                    "note": "已有补生成人物表 Muse 任务在排队/生成中，"
                            "不重复建；巡检回写后刷新④查看"}
        task_id = f"MT-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:6]}"
        manifest = {
            "task_id": task_id, "suite": "muse", "kind": "text",
            "mode": "character_table", "project": p.root.name,
            "episode": ep,
            "node": {"type": "character_table", "id": "人物表",
                     "label": "补生成人物表"},
            "asset": None, "prompt": instruction, "negative_prompt": "",
            "params": {"character_table": True,
                       "incomplete_characters": incomplete,
                       "missing_look_entries":
                           gaps["missing_look_entries"]},
            "inputs": [{"path": f"剧集/{ep}/{f}", "role": "script",
                        "label": f} for f, _ in docs],
            "references": [],
            "dialogue_voice": True, "chain_prev": "", "blocked_by": "",
            "stale": False, "history": [],
            "target": {"path": f"剧集/{ep}/人物表.md", "version": 1},
            "status": "pending",
            "created_at": datetime.now(timezone.utc).astimezone()
                            .isoformat(timespec="seconds"),
            "result": None}
        task_dir = ep_dir / ".muse-tasks"
        task_dir.mkdir(parents=True, exist_ok=True)
        (task_dir / f"{task_id}.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        return {"suite": "muse", "status": "muse_task",
                "task_id": task_id, "target": f"剧集/{ep}/人物表.md"}
    if not confirm:
        raise ValueError("付费文本生成人物表需 confirm=true（计费闸门）；"
                         "先 preview 看模型与费用口径")
    if client is None:
        from .config import settings
        from .llm import LLMClient
        client = LLMClient.from_settings(settings)
    material = []
    for fname, f in docs:
        material.append(f"# {fname}\n"
                        + f.read_text(encoding="utf-8",
                                      errors="replace")[:30000])
    try:
        client.cost_context = (p.root.name, ep, "character-table")
    except Exception:  # noqa: BLE001
        pass
    reply = client.chat(
        [{"role": "system", "content": "你是短剧编剧，只输出人物表。"},
         {"role": "user", "content": instruction + "\n\n"
          + "\n\n".join(material)}], tools=[])
    text = (reply.text or "").strip()
    text = re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "", text).strip()
    if not parse_character_table(text):
        raise ValueError("文本模型返回的人物表无法解析，未写入；请重试")
    if target.is_file():
        hist = ep_dir / "历史"
        hist.mkdir(parents=True, exist_ok=True)
        n = len(list(hist.glob("人物表_v*.md"))) + 1
        shutil.copyfile(target, hist / f"人物表_v{n}.md")
    if not text.startswith("#"):
        text = "# 人物表\n\n" + text
    target.write_text(text + "\n", encoding="utf-8")
    parsed_table = parse_character_table(text)
    from . import pd_looks as _looks4
    missing_chars, missing_looks, missing_fields = [], [], []
    for raw_name in dict.fromkeys(names):
        base, tag = _looks4.normalize_character_name(raw_name)
        info = _looks4.character_info(parsed_table, base)
        if not info:
            if base and base not in missing_chars:
                missing_chars.append(base)
            continue
        lack = [x for x, empty in
                (("年龄", not str(info.get("age") or "").strip()),
                 ("造型", not str(info.get("look") or "").strip()))
                if empty]
        if lack and f"{base}缺{'/'.join(lack)}" not in missing_fields:
            missing_fields.append(f"{base}缺{'/'.join(lack)}")
        if tag and str(info.get("look") or "").strip() and tag not in {
                _looks4.look_tag(x.get("label") or "")
                for x in info.get("looks") or []}:
            missing_looks.append(f"{base}{tag}")
    warning = ""
    if missing_chars or missing_looks or missing_fields:
        warning = ("补生成人物表覆盖不全："
                   + ("缺人物 " + "、".join(missing_chars) + "；"
                      if missing_chars else "")
                   + ("缺造型条目 " + "、".join(missing_looks) + "；"
                      if missing_looks else "")
                   + ("、".join(missing_fields) + "；"
                      if missing_fields else "")
                   + "④仍会报缺，请再点补生成或手动编辑人物表补齐")
    return {"suite": "api", "status": "generated",
            "model": getattr(client, "used_label", ""),
            "usage": getattr(reply, "usage", {}),
            "target": f"剧集/{ep}/人物表.md",
            "characters": sorted({v.get("name") or k
                                   for k, v in parsed_table.items()}),
            "missing_characters": missing_chars,
            "missing_looks": missing_looks,
            "missing_fields": missing_fields,
            "stale_note": stale_note,
            "warning": warning}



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
                    character_prompts_auto: bool = True) -> dict:
    """缺图生成：产品图直接复制上传原图登记；其余 Muse 建任务 / API 生图（confirm 门禁）。

    API 生图产物复制归位到 设定图/<素材文件名> 并登记资产表；
    Muse 任务 target 同样指向该文件名，巡检回写即落位，确认后登记。
    force=True（上游过期重生）：已有设定图也全部重新生成，旧图先备份到
    设定图/历史/；产品图仍复制上传原图，无上传但已有产品图时保留现有图。
    """
    from . import media, nodes
    status = assets_status(p, ep)
    cfg = p.product_drama() or {}
    home = asset_home(p.root, ep)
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
        cp_auto = ensure_character_prompts(p, ep, suite=suite, confirm=confirm)
        if cp_auto.get("status") == "generated":
            status = assets_status(p, ep)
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
                a, load_segments(p.root, ep), cfg,
                _styles2.project_style(p, ep),
                characters=load_character_table(
                    p.root, ep)["characters"])[0]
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
                _clear_manual_prompt(p, ep, a["file"])
                a = {**a, "prompt_manual_locked": False}
            elif _variable:
                _set_manual_prompt(p, ep, a["file"], _variable)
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
                    for x in status["assets"])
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
            out = nodes.generate(p, ep=ep, suite="muse", kind="image",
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
            nodes._save_task(p, ep, task)
            _record_asset_prompt(
                p, ep, a["file"], prompt, pending=True,
                summary_raw=summary_raw or prompt,
                image_mtime=(home / a["file"]).stat().st_mtime
                if (home / a["file"]).is_file() else 0)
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
                                      pid=p.root.name, ep=ep,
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
                                 image_mtime=dst.stat().st_mtime)
            results.append({**a, "status": "generated", "job": res,
                            "asset": entry, "submitted_prompt": prompt})
    out = {"suite": suite, "character_prompts_auto": cp_auto,
           "provider": provider if suite != "muse" else "muse",
           "model": model if suite != "muse" else "", "results": results,
           "remaining_missing": [a["file"] for a in assets_status(p, ep)["missing"]]}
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
                 allow_incomplete: bool = False) -> dict:
    """节点页④独立传提示词生成设定图：落 设定图/<素材ID> 并登记资产表，
    与工作室④同源。产品图复制上传原图不重画；Muse 建任务 ¥0；
    API 需 confirm，preview 只估价不生成。"""
    from . import media, nodes
    if kind not in _ASSET_KINDS:
        raise ValueError(f"未知设定图类别: {kind}（可用: {', '.join(_ASSET_KINDS)}）")
    name = str(name or "").strip()
    if not name:
        raise ValueError("设定图名称不能为空")
    fname = _safe_asset_file(file_id, name)
    home = asset_home(p.root, ep)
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
    characters = load_character_table(p.root, ep)["characters"]
    hit = {"file": fname, "name": name, "kind": kind}
    if kind == "character":
        # 单张生成造型资产：从清单展开命中（含造型/角色），提示词与
        # 保脸参考都按本套造型走，不再套默认第一套
        parsed0 = load_segments(p.root, ep)
        for x in extract_assets(parsed0):
            if x["kind"] != "character":
                continue
            for ex in _looks.expand_character_asset(x, characters):
                if ex["file"] == fname:
                    hit = ex
    if not str(prompt or "").strip():
        parsed = load_segments(p.root, ep)
        if hit["file"] != fname or "asset_role" not in hit:
            hit = next((x for x in extract_assets(parsed)
                        if x["file"] == fname), hit)
        from . import styles as _styles3
        prompt, prompt_note = summarize_asset_prompt(
            hit, parsed, p.product_drama() or {},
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
        _cur_asset = next((x for x in assets_status(p, ep)["assets"]
                           if x["file"] == fname), None)
    except Exception:  # noqa: BLE001 状态读不出走总结兜底
        _cur_asset = None
    if prompt_variable is not None or (
            _cur_asset and str(prompt or "").strip()):
        from . import styles as _styles5
        _parts = (_cur_asset or {}).get("prompt_parts") or {}
        if not _parts.get("fixed"):
            _parts = _prompt_parts(
                kind, prompt, _styles5.project_style(p, ep),
                _load_manual_prompts(p.root, ep).get(fname))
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
            parsed_s = load_segments(p.root, ep)
            hit_s = hit
            for x in extract_assets(parsed_s):
                cands = (_looks.expand_character_asset(x, characters)
                         if x["kind"] == "character" else [x])
                for ex in cands:
                    if ex["file"] == fname:
                        hit_s = ex
            from . import styles as _styles4
            summary_raw = _current_asset_raw(
                hit_s, parsed_s, p.product_drama() or {},
                _styles4.project_style(p, ep), characters,
                character_prompt_cache(p, ep))[0] or prompt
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
                for x in assets_status(p, ep)["assets"])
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
    if preview:
        out = nodes.generate(p, ep=ep, suite=suite, kind="image", mode=mode,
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
            _clear_manual_prompt(p, ep, fname)
        elif _var_lock:
            _set_manual_prompt(p, ep, fname, _var_lock)
    if suite == "muse":
        _backup_asset_file(home, fname)
        out = nodes.generate(p, ep=ep, suite="muse", kind="image", mode=mode,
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
        nodes._save_task(p, ep, task)
        _record_asset_prompt(
            p, ep, fname, prompt, pending=True, summary_raw=summary_raw,
            image_mtime=dst.stat().st_mtime if dst.is_file() else 0)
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
                          pid=p.root.name, ep=ep,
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
                         image_mtime=dst.stat().st_mtime)
    return {"suite": "api", "status": "generated", "file": fname,
            "path": dst.relative_to(p.root).as_posix(), "job": res,
            "asset": entry, "submitted_prompt": prompt,
            "prompt_manual_locked": bool(
                _pending_lock and _pending_lock[0]
                and _pending_lock[0] != _pending_lock[1])}


def redownload_asset(p, ep: str = "EP001", *, kind: str, name: str,
                     file_id: str = "") -> dict:
    """重新下载已生成但下载失败的设定图：按 media_jobs 保存的
    URL 下载落位登记，零生成调用、不重复扣费（URL 约24h有效）。"""
    from . import media, nodes
    if kind not in _ASSET_KINDS:
        raise ValueError(f"未知设定图类别: {kind}")
    fname = _safe_asset_file(file_id, name)
    stem = Path(fname).stem
    failed = media.latest_download_failed(p.root.name, ep)
    job = failed.get(stem)
    if not job:
        raise ValueError(f"{fname} 没有已生成待下载的记录（可能已下载"
                         "成功或URL已过期）；如需新图再重新生成")
    res = media.redownload_image_job(job["id"])
    home = asset_home(p.root, ep)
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
        cur = next((x for x in assets_status(p, ep)["assets"]
                    if x["file"] == fname), None)
        if cur:
            _record_asset_prompt(p, ep, fname, cur.get("prompt_raw") or "",
                                 image_mtime=dst.stat().st_mtime)
    except Exception:  # noqa: BLE001 指纹失败不阻断落位
        pass
    return {"status": "redownloaded", "file": fname,
            "path": dst.relative_to(p.root).as_posix(),
            "job": res, "asset": entry,
            "note": "已重新下载落位，未重新生成、未重复扣费"}


def upload_custom_asset(p, ep: str, data: bytes, filename: str, *, kind: str,
                        name: str, file_id: str = "") -> dict:
    """④上传/替换设定图：任意文件名都按③资产名落盘对应。

    file_id 是提示词里的资产文件名，用户选的图片叫什么都行，
    系统自动存为资产名（扩展名按实际图片），卡片即就绪、
    ⑤按 stem 挂图；同名旧图（任意扩展名）先备份历史再覆盖。
    """
    from . import nodes
    if kind not in _ASSET_KINDS:
        raise ValueError(f"未知设定图类别: {kind}")
    if Path(filename or "").suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
        raise ValueError(f"不支持的图片格式: {filename}")
    if len(data) > 30 * 1024 * 1024:
        raise ValueError("文件过大（单张上限 30MB）")
    name = str(name or "").strip() or Path(filename).stem
    stem = Path(_safe_asset_file(file_id or filename, name)).stem
    fname = stem + Path(filename).suffix.lower()
    home = asset_home(p.root, ep)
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
        cur = next((x for x in assets_status(p, ep)["assets"]
                    if x["file"] == fname), None)
        if cur:
            _record_asset_prompt(p, ep, fname, cur.get("prompt_raw") or "",
                                 image_mtime=dst.stat().st_mtime)
    except Exception:  # noqa: BLE001 指纹失败不阻断上传
        pass
    return {"status": "uploaded", "file": fname,
            "path": dst.relative_to(p.root).as_posix(), "asset": entry}


def pick_asset_from_library(p, ep: str, *, kind: str, name: str,
                            file_id: str = "",
                            source_path: str = "") -> dict:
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
                              kind=kind, name=name, file_id=file_id)
    return {**out, "status": "picked_from_library",
            "source_path": src.relative_to(p.root).as_posix()}


def _record_segment_prompt_history(p, ep: str, index: int, prompt: str,
                                   instruction: str = "",
                                   source: str = "regen") -> list:
    """段提示词版本记录进段版本.json：每次改提示词/带修改意见重生留痕，
    旧提示词可查不丢失（文档旧版另备份 历史/视频提示词_vN.md）。"""
    with _SEG_REGISTRY_LOCK:
        reg = _load_seg_registry(p.root, ep)
        entry = reg.setdefault(str(index), {"versions": [], "selected": 0})
        hist = entry.setdefault("prompt_history", [])
        item = {"prompt": prompt, "instruction": (instruction or "").strip(),
                "source": source,
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S")}
        if hist and hist[-1].get("prompt") == item["prompt"] \
                and hist[-1].get("instruction") == item["instruction"]:
            return hist
        hist.append(item)
        del hist[:-50]
        _save_seg_registry(p.root, ep, reg)
        return hist


def update_segment_prompt(p, ep: str, index: int, prompt: str, *,
                          instruction: str = "",
                          source: str = "edit") -> dict:
    """改单段提示词：只替换该段代码块写回 视频提示词.md（上传素材清单不动）；
    改动前旧文档备份 历史/，新旧提示词进段版本.json 历史。未改动不备份。"""
    f = _prompts_path(p.root, ep)
    if not f.is_file():
        raise ValueError("还没有视频提示词.md，先在节点页生成段提示词")
    prompt = str(prompt or "").strip()
    if not prompt:
        raise ValueError("段提示词不能为空")
    if "```" in prompt:
        raise ValueError("段提示词不能包含 ``` 代码块标记")
    text = f.read_text(encoding="utf-8", errors="replace")
    heads = list(_SEG_HEAD.finditer(text))
    for i, h in enumerate(heads):
        if int(h.group(1)) != index:
            continue
        start, end = h.end(), (heads[i + 1].start() if i + 1 < len(heads) else len(text))
        body = text[start:end]
        m = _CODE_BLOCK.search(body)
        old_prompt = m.group(1).strip() if m else ""
        if old_prompt == prompt:
            _record_segment_prompt_history(p, ep, index, prompt,
                                           instruction, source)
            segs = segments_status(p, ep)["segments"]
            return {"index": index, "prompt": prompt, "changed": False,
                    "backup": "", "segments": segs,
                    "duration_mismatch": _seg_mismatch_of(segs, index)}
        if m:
            body = _CODE_BLOCK.sub(lambda mm: "```text\n" + prompt + "\n```", body, count=1)
        else:
            body = body.rstrip() + "\n\n```text\n" + prompt + "\n```\n"
        backup = _backup_doc_version(p, f)
        f.write_text(text[:start] + body + text[end:], encoding="utf-8")
        if old_prompt:
            _record_segment_prompt_history(p, ep, index, old_prompt, "",
                                           "previous")
        _record_segment_prompt_history(p, ep, index, prompt,
                                       instruction, source)
        segs = segments_status(p, ep)["segments"]
        return {"index": index, "prompt": prompt, "changed": True,
                "backup": backup, "segments": segs,
                "duration_mismatch": _seg_mismatch_of(segs, index)}
    raise ValueError(f"段{index} 不存在")


def _apply_segment_prompt_override(p, ep: str, index: int,
                                   prompt_override, instruction: str = "",
                                   current_prompt: str = "") -> bool:
    """重生确认框改的提示词落盘为该段当前提示词；None=不改（旧调用兼容），
    空串明确报错不静默按旧提示词生成。只填修改意见也留历史。"""
    if prompt_override is None:
        if (instruction or "").strip() and current_prompt:
            _record_segment_prompt_history(p, ep, index, current_prompt,
                                           instruction, "regen")
        return False
    prompt = str(prompt_override or "").strip()
    if not prompt:
        raise ValueError("段提示词不能为空（取消重生则原提示词不变）")
    if current_prompt and prompt == current_prompt.strip():
        _record_segment_prompt_history(p, ep, index, prompt,
                                       instruction, "regen")
        return False
    out = update_segment_prompt(p, ep, index, prompt,
                                instruction=instruction, source="regen")
    return bool(out.get("changed"))


# ------------------------------------------------------------ 重写指定段
# 2026-12-18：尾部段复制凑时长事故后补最小能力——选段范围→按②
# 对应场次+新规则生成候选（付费确认框/Muse¥0队列）→预览台词
# 覆盖/逐段时长/语速/新资产→确认后只替换指定段写回并备份旧版，
# 其余段逐字不动；失败/取消不破坏原文档。
REWRITE_CANDIDATE_FILE = "重写指定段候选.md"


def parse_segment_spec(spec, action: str = "重写") -> list[int]:
    """段范围解析：「37,41-54」/「37、41–54」/列表 → 去重排序段号。"""
    if isinstance(spec, (list, tuple)):
        vals = [int(x) for x in spec]
    else:
        vals = []
        for part in re.split(r"[,，、\s]+", str(spec or "").strip()):
            if not part:
                continue
            m = re.fullmatch(r"(\d+)\s*[-–~]\s*(\d+)", part)
            if m:
                a, b = int(m.group(1)), int(m.group(2))
                if b < a:
                    a, b = b, a
                vals += list(range(a, b + 1))
            elif part.isdigit():
                vals.append(int(part))
            else:
                raise ValueError(f"段范围无法解析：{part}（示例 37,41-54）")
    vals = sorted(set(vals))
    if not vals or vals[0] < 1 or len(vals) > 60:
        raise ValueError(f"请填写要{action}的段范围（示例 37,41-54，"
                         "单次最多60段）")
    return vals


def _segment_block_bounds(text: str) -> list[dict]:
    """段块边界：段标题到下一段/场标题（场标题不吞进上一段）。"""
    events = [(h.start(), "scene", h)
              for h in _PD_SCENE_HEAD.finditer(text)]
    events += [(h.start(), "seg", h) for h in _SEG_HEAD.finditer(text)]
    events += [(h.start(), "seg", h)
               for h in _SEG_HEAD_BARE.finditer(text)]
    events += [(h.start(), "seg", h)
               for h in _SEG_HEAD_XIAOJIE.finditer(text)]
    events.sort(key=lambda x: x[0])
    bounds = [pos for pos, _, _ in events]
    out = []
    for pos, kind, h in events:
        if kind != "seg":
            continue
        end = next((b for b in bounds if b > pos), len(text))
        out.append({"index": int(h.group(1)), "part": h.group(2) or "",
                    "start": pos, "end": end,
                    "block": text[pos:end]})
    return out


def replace_segment_blocks(text: str, candidate_text: str,
                           indices: list[int]) -> str:
    """只替换指定段块，其余段逐字不动。候选段号必须与指定一致。"""
    cand = {b["index"]: b["block"].rstrip() + "\n\n"
            for b in _segment_block_bounds(candidate_text)}
    if sorted(cand) != sorted(indices):
        raise ValueError(
            f"候选段号{sorted(cand)}与指定重写段{sorted(indices)}不一致，"
            "未写回；请重新生成候选（只写指定段、段号不变）")
    blocks = _segment_block_bounds(text)
    have = {b["index"] for b in blocks}
    missing = [i for i in indices if i not in have]
    if missing:
        raise ValueError(f"③里没有段{missing}，无法重写；先核对段范围")
    out = text
    for b in sorted(blocks, key=lambda x: x["start"], reverse=True):
        if b["index"] in cand:
            out = out[:b["start"]] + cand[b["index"]] + out[b["end"]:]
    return out


def _rewrite_report(p, ep: str, indices: list[int],
                    candidate_text: str) -> dict:
    """候选合并后报告：覆盖率/逐段时长语速/重复/新资产（不写盘）。"""
    f = _prompts_path(p.root, ep)
    text = f.read_text(encoding="utf-8", errors="replace") \
        if f.is_file() else ""
    merged = replace_segment_blocks(text, candidate_text, indices)
    parsed = parse_segment_prompts(merged)
    cfg = p.product_drama() or {}
    script = load_script_text(p.root, ep)
    _dur = effective_target_seconds(cfg, script)
    comp = segment_completeness(
        parsed, _dur["seconds"], "seedance-2.5",
        characters=load_character_table(p.root, ep)["characters"],
        script_text=script, duration_source=_dur)
    old_assets = {a["file"] for a in
                  extract_assets(parse_segment_prompts(text))}
    new_assets = [a for a in extract_assets(parsed)
                  if a["file"] not in old_assets]
    speech = speech_rate_report(parsed)
    rows = []
    for s in parsed["segments"]:
        if s["index"] in indices:
            sp = speech["per_segment"].get(s["index"]) or {}
            rows.append({"index": s["index"], "label": s["label"],
                         "duration": s["duration"],
                         "dialogue_chars": sp.get("chars", 0),
                         "implied_rate": sp.get("implied_rate"),
                         "suggested_seconds":
                             sp.get("suggested_seconds")})
    return {"indices": indices, "merged_text": merged,
            "completeness": comp, "segments": rows,
            "total_seconds": parsed["total_seconds"],
            "new_assets": new_assets,
            "new_asset_cost_note": (
                f"新增{len(new_assets)}个资产需④生图，Seedream约"
                f"¥{len(new_assets) * 0.12:.2f}（估算）/Muse ¥0"
                if new_assets else "复用现有资产，不新增生图费用"),
            "existing_mtime": int(f.stat().st_mtime) if f.is_file() else 0}


def _rewrite_instruction(p, ep: str, indices: list[int],
                         instruction: str = "") -> str:
    f = _prompts_path(p.root, ep)
    text = f.read_text(encoding="utf-8", errors="replace") \
        if f.is_file() else ""
    parsed = parse_segment_prompts(text)
    assets = extract_assets(parsed)
    script = load_script_text(p.root, ep)
    _dur = effective_target_seconds(p.product_drama() or {}, script)
    comp = segment_completeness(
        parsed, _dur["seconds"], "seedance-2.5",
        script_text=script, duration_source=_dur)
    missing = comp["dialogue_coverage"]["missing"]
    return (
        f"重写指定段：只重写段{indices}，段号不变，只输出这些段的"
        "完整段块（段标题+上传素材清单+代码块），不要输出其它段、"
        "不要文件头。依据②《剧本.md》对应场次（缺失台词/场次优先"
        "覆盖），与保留段资产引用口径一致：复用现有资产 "
        + "、".join(a["file"] for a in assets)
        + "；不新增无图资产，如确需新资产在段块后单独明示。\n"
        + segment_format_block(
            "seedance-2.5",
            float((p.product_drama() or {}).get("target_seconds")
                  or DEFAULT_TARGET_SECONDS))
        + "\n当前缺失台词（必须逐句覆盖）：\n"
        + ("\n".join(f"- 场{x['scene'] or '?'} {x['speaker']}：{x['text']}"
                     for x in missing) or "（无缺失，按指定段对应场次重写）")
        + (f"\n修改意见（最高优先级）：{instruction.strip()}"
           if instruction.strip() else "")
        + "\n\n# ②剧本.md\n" + script[:60000]
        + "\n\n# 现有③（保留段口径参考，只输出指定段）\n"
        + text[:60000])


def rewrite_segments_preview(p, ep: str, spec, *, suite: str | None = None,
                             confirm: bool = False,
                             instruction: str = "",
                             client=None) -> dict:
    """重写指定段·生成候选：Muse建¥0任务写候选文件；付费文本
    confirm 后调用并返回候选+校验报告（不写回③）。"""
    indices = parse_segment_spec(spec)
    f = _prompts_path(p.root, ep)
    if not f.is_file():
        raise ValueError("还没有③段提示词，先生成段提示词再重写指定段")
    blocks = {b["index"] for b in _segment_block_bounds(
        f.read_text(encoding="utf-8", errors="replace"))}
    if [i for i in indices if i not in blocks]:
        raise ValueError(f"③里没有段{[i for i in indices if i not in blocks]}，"
                         "先核对段范围")
    prompt = _rewrite_instruction(p, ep, indices, instruction)
    if suite == "muse":
        task_id = f"MT-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:6]}"
        manifest = {
            "task_id": task_id, "suite": "muse", "kind": "text",
            "mode": "rewrite_segments", "project": p.root.name,
            "episode": ep,
            "node": {"type": "rewrite_segments",
                     "id": "重写指定段", "label": "重写指定段"},
            "asset": None, "prompt": prompt
            + f"\n\n把候选段块写到 剧集/{ep}/{REWRITE_CANDIDATE_FILE}"
              "（只写指定段），不要改视频提示词.md，"
              "不要自行确认；用户在③预览校验后确认写回。",
            "negative_prompt": "",
            "params": {"rewrite_segments": True, "indices": indices},
            "inputs": [{"path": f"剧集/{ep}/剧本.md", "role": "script",
                        "label": "剧本.md"},
                       {"path": f"剧集/{ep}/视频提示词.md",
                        "role": "script", "label": "视频提示词.md"}],
            "references": [], "dialogue_voice": True, "chain_prev": "",
            "blocked_by": "", "stale": False, "history": [],
            "target": {"path": f"剧集/{ep}/{REWRITE_CANDIDATE_FILE}",
                       "version": 1},
            "status": "pending",
            "created_at": datetime.now(timezone.utc).astimezone()
            .isoformat(timespec="seconds"),
            "result": None}
        task_dir = p.ep_dir(ep) / ".muse-tasks"
        task_dir.mkdir(parents=True, exist_ok=True)
        (task_dir / f"{task_id}.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        return {"suite": "muse", "status": "muse_task",
                "task_id": task_id, "indices": indices,
                "target": f"剧集/{ep}/{REWRITE_CANDIDATE_FILE}",
                "note": "Muse ¥0 队列生成候选，巡检回写后回③点"
                        "「查看重写候选」预览校验再确认写回"}
    if not confirm:
        raise ValueError("付费文本重写指定段需 confirm=true（计费闸门）；"
                         "确认框显示模型与费用口径后才调用")
    if client is None:
        from .config import settings
        from .llm import LLMClient
        prefer = (p.product_drama() or {}).get("text_provider") or None
        client = LLMClient.from_settings(settings, prefer=prefer)
    try:
        client.cost_context = (p.root.name, ep, "rewrite-segments")
    except Exception:  # noqa: BLE001
        pass
    reply = client.chat(
        [{"role": "system",
          "content": "你是短剧段提示词编剧，只输出指定段的完整段块。"},
         {"role": "user", "content": prompt}], tools=[])
    candidate = (reply.text or "").strip()
    candidate = re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "",
                       candidate).strip()
    if not candidate:
        raise ValueError("文本模型未返回候选段，未写回③，可重试")
    report = _rewrite_report(p, ep, indices, candidate)
    cand_path = p.ep_dir(ep) / REWRITE_CANDIDATE_FILE
    cand_path.write_text(candidate + "\n", encoding="utf-8")
    return {"suite": "api", "status": "candidate", "indices": indices,
            "candidate_text": candidate,
            "model": getattr(client, "used_label", "") or "api_text",
            "usage": getattr(reply, "usage", {}),
            "report": {k: v for k, v in report.items()
                       if k != "merged_text"},
            "existing_mtime": report["existing_mtime"]}


def rewrite_segments_candidate(p, ep: str, spec) -> dict:
    """查看已回写候选（Muse/付费共用）：只预览校验，不写回。"""
    indices = parse_segment_spec(spec)
    cand_path = p.ep_dir(ep) / REWRITE_CANDIDATE_FILE
    if not cand_path.is_file():
        raise ValueError("还没有重写候选：先点「重写指定段」生成候选"
                         "（Muse 巡检回写后刷新）")
    candidate = cand_path.read_text(encoding="utf-8", errors="replace")
    report = _rewrite_report(p, ep, indices, candidate)
    return {"status": "candidate", "indices": indices,
            "candidate_text": candidate,
            "report": {k: v for k, v in report.items()
                       if k != "merged_text"},
            "existing_mtime": report["existing_mtime"]}


def apply_rewrite_segments(p, ep: str, spec, candidate_text: str,
                           expected_mtime: int | None = None) -> dict:
    """确认写回：只替换指定段、备份旧版、逐段记提示词历史。"""
    indices = parse_segment_spec(spec)
    f = _prompts_path(p.root, ep)
    if not f.is_file():
        raise ValueError("还没有③段提示词，无法写回")
    _check_doc_mtime(f, expected_mtime, "视频提示词.md")
    report = _rewrite_report(p, ep, indices, candidate_text)
    backup = _backup_doc_version(p, f)
    f.write_text(report["merged_text"], encoding="utf-8")
    parsed = parse_segment_prompts(report["merged_text"])
    for s in parsed["segments"]:
        if s["index"] in indices:
            _record_segment_prompt_history(
                p, ep, s["index"], s["prompt"],
                f"重写指定段{indices}", "rewrite_segments")
    return {"ok": True, "indices": indices, "backup": backup,
            "completeness": report["completeness"],
            "total_seconds": report["total_seconds"],
            "new_assets": report["new_assets"]}

# ------------------------------------------------------------ 安全删段
# 2026-12-18：原有能力只有「清理同段号重复条目」与整文档手动编辑，
# 手动删段不同步段版本登记/选定版/段号（登记按内部段序键控，
# 删中间段后后续段登记整体错位、拼接按错位选定版拼）。补最小
# 安全删段：预览（段数/时长/台词覆盖/受影响选定版）→确认→备份
# 旧③+旧段版本.json→删段块+段号重排+登记映射迁移。视频文件
# 本身不删（保留可恢复），只解除被删段的登记/选定；拼接/下载
# 清单都实时读③+登记，迁移后口径自动一致，旧成片不删需重拼。

def _renumber_segment_block(block: str, old: int, new: int) -> str:
    """只改段块标题行的段号（段N/小节N，含上/下），正文逐字不动。"""
    if old == new:
        return block
    head, sep, rest = block.partition("\n")
    head2 = re.sub(
        r"(段|小节)(\s*)" + str(old) + r"(?=\s*(?:上|下)?\s*(?:[｜|:：]|$))",
        lambda m: f"{m.group(1)}{m.group(2)}{new}", head, count=1)
    return head2 + sep + rest


def _delete_segments_plan(p, ep: str, spec) -> dict:
    indices = parse_segment_spec(spec, "删除")
    f = _prompts_path(p.root, ep)
    if not f.is_file():
        raise ValueError("还没有③段提示词，无段可删")
    text = f.read_text(encoding="utf-8", errors="replace")
    blocks = _segment_block_bounds(text)
    if not blocks:
        raise ValueError("③里未解析到任何段，无段可删")
    declared = [b["index"] for b in blocks]
    if len(set(declared)) != len(declared) and not all(
            part for _n, part in
            [(b["index"], b["part"]) for b in blocks
             if declared.count(b["index"]) > 1]):
        raise ValueError(
            "③存在同段号重复条目（非上/下拆分），先点「清理重复段」"
            "保留最新版，再删段，避免登记映射错位")
    missing = [i for i in indices if i not in declared]
    if missing:
        raise ValueError(f"③里没有段{missing}，先核对段范围"
                         f"（现有段{min(declared)}–{max(declared)}）")
    if len(indices) >= len(set(declared)):
        raise ValueError("不能删掉全部段：至少保留一段"
                         "（整集重做请重新生成③）")
    parsed = parse_segment_prompts(text)
    segs = parsed["segments"]
    if len(segs) != len(blocks):
        raise ValueError("③段块与解析段数不一致，先清理重复段再删段")
    # 内部段序（登记键）→ 声明段号；删后内部段序按保留顺序重排，
    # 声明段号减去其前被删段数（保起始号与既有缺口，不凭空补号）
    deleted_internal = [i + 1 for i, b in enumerate(blocks)
                        if b["index"] in indices]
    mapping: dict[int, int] = {}          # 旧内部段序 → 新内部段序
    declared_mapping: dict[int, int] = {}  # 旧声明段号 → 新声明段号
    new_internal = 0
    for i, b in enumerate(blocks):
        if b["index"] in indices:
            continue
        new_internal += 1
        mapping[i + 1] = new_internal
        declared_mapping[b["index"]] = b["index"] - sum(
            1 for d in indices if d < b["index"])
    # 新文本：删块 + 保留块标题重排，其余（场标题/文件头）逐字保留
    out = text
    for i, b in sorted(enumerate(blocks), key=lambda x: x[1]["start"],
                       reverse=True):
        if b["index"] in indices:
            out = out[:b["start"]] + out[b["end"]:]
        else:
            out = (out[:b["start"]]
                   + _renumber_segment_block(
                       b["block"], b["index"],
                       declared_mapping[b["index"]])
                   + out[b["end"]:])
    new_parsed = parse_segment_prompts(out)
    script = load_script_text(p.root, ep)
    cfg = p.product_drama() or {}
    _dur = effective_target_seconds(cfg, script)
    target = _dur["seconds"]
    chars = load_character_table(p.root, ep)["characters"]
    comp_before = segment_completeness(
        parsed, target, "seedance-2.5", characters=chars,
        script_text=script, duration_source=_dur)
    comp_after = segment_completeness(
        new_parsed, target, "seedance-2.5", characters=chars,
        script_text=script, duration_source=_dur)
    reg = _load_seg_registry(p.root, ep)
    stale_keys = [k for k in reg if str(k).isdigit()
                  and int(k) > len(segs)]
    blockers = []
    if stale_keys:
        blockers.append(
            f"段版本登记含③之外的段号{sorted(stale_keys, key=int)}，"
            "登记与③不一致，先核对段版本.json 再删段，避免迁移错位")
    # 在途 Muse 段视频任务按旧段号回写登记，删段移位后会落错段
    try:
        from . import nodes as _nodes
        active = []
        for t in _nodes.list_muse_tasks(p, ep):
            nid = str((t.get("node") or {}).get("id") or "")
            m = re.match(r"SEG-(\d+)$", nid)
            if (m and t.get("kind") == "video"
                    and t.get("status") in ("pending", "claimed",
                                            "generating",
                                            "written_back",
                                            "awaiting_confirm")
                    and int(m.group(1)) >= min(deleted_internal)):
                active.append(f"段{int(m.group(1))}任务{t.get('task_id')}"
                              f"（{t.get('status')}）")
        if active:
            blockers.append(
                "有在途 Muse 段视频任务按旧段号回写：" + "、".join(active)
                + "；等其回写确认/取消后再删段，避免版本落错段")
    except Exception:  # noqa: BLE001 任务表读不到不阻断预览
        pass
    deleted_detail = []
    for i in deleted_internal:
        seg = segs[i - 1]
        entry = reg.get(str(i)) or {}
        sel = next((v for v in entry.get("versions") or []
                    if v.get("version") == entry.get("selected")), None)
        _norm, preview = _segment_dialogue_concat(seg)
        deleted_detail.append({
            "index": seg["index"], "label": seg.get("label"),
            "duration": seg.get("duration"),
            "dialogue_preview": preview[:60],
            "versions": len(entry.get("versions") or []),
            "selected": entry.get("selected") or 0,
            "selected_path": (sel or {}).get("path") or ""})
    affected_selected = []
    for old_i, new_i in sorted(mapping.items()):
        if old_i == new_i:
            continue
        entry = reg.get(str(old_i)) or {}
        if entry.get("selected"):
            affected_selected.append(
                {"from": old_i, "to": new_i,
                 "selected": entry["selected"],
                 "versions": len(entry.get("versions") or [])})
    cov_b = comp_before["dialogue_coverage"]
    cov_a = comp_after["dialogue_coverage"]
    warnings = [
        "视频文件本身不删除：被删段已生成视频保留在制作成果/视频，"
        "只解除其版本登记/选定（旧登记备份到历史/，可恢复）",
        "旧成片不删除但已过期，删段后需在⑤重新拼接；"
        "文档头若写了总段数/总时长请人工核对",
    ]
    if cov_a["missing_count"] > cov_b["missing_count"]:
        warnings.append(
            f"⚠ 删后新缺台词{cov_a['missing_count'] - cov_b['missing_count']}"
            "句（被删段台词在保留段里没有副本），确认不是误删")
    return {
        "indices": indices,
        "before_count": len(segs),
        "after_count": len(new_parsed["segments"]),
        "before_seconds": parsed["total_seconds"],
        "after_seconds": new_parsed["total_seconds"],
        "coverage_before": cov_b, "coverage_after": cov_a,
        "duplicate_dialogues_before":
            comp_before["duplicate_dialogues"],
        "duplicate_dialogues_after": comp_after["duplicate_dialogues"],
        "completeness_after": comp_after,
        "deleted": deleted_detail,
        "mapping": {str(k): v for k, v in mapping.items() if k != v},
        "declared_mapping": {str(k): v for k, v in
                             declared_mapping.items() if k != v},
        "affected_selected": affected_selected,
        "blockers": blockers, "warnings": warnings,
        "existing_mtime": int(f.stat().st_mtime),
        "_new_text": out, "_mapping": mapping,
        "_deleted_internal": deleted_internal}


def delete_segments_preview(p, ep: str, spec) -> dict:
    """安全删段·预览（不写盘）：删后段数/总时长/台词覆盖变化/
    受影响选定版/段号映射/拦截项。"""
    plan = _delete_segments_plan(p, ep, spec)
    return {k: v for k, v in plan.items() if not k.startswith("_")}


def delete_segments(p, ep: str, spec,
                    expected_mtime: int | None = None) -> dict:
    """安全删段·确认执行：冲突拦截（预览后文档被改拒绝）→备份旧③
    与旧段版本.json到历史/→删段+段号重排+版本登记映射迁移。
    不删视频文件、不触发任何生成、不计费。"""
    f = _prompts_path(p.root, ep)
    if not f.is_file():
        raise ValueError("还没有③段提示词，无段可删")
    _check_doc_mtime(f, expected_mtime, "视频提示词.md")
    plan = _delete_segments_plan(p, ep, spec)
    if plan["blockers"]:
        raise ValueError("删段已拦截：" + "；".join(plan["blockers"]))
    backup = _backup_doc_version(p, f)
    reg_backup = ""
    reg_file = _seg_registry_path(p.root, ep)
    if reg_file.is_file():
        hist = reg_file.parent / "历史"
        hist.mkdir(parents=True, exist_ok=True)
        n = len(list(hist.glob("段版本_v*.json"))) + 1
        dst = hist / f"段版本_v{n}.json"
        while dst.exists():
            n += 1
            dst = hist / f"段版本_v{n}.json"
        shutil.copyfile(reg_file, dst)
        reg_backup = dst.relative_to(p.root).as_posix()
    with _SEG_REGISTRY_LOCK:
        reg = _load_seg_registry(p.root, ep)
        new_reg = {k: v for k, v in reg.items()
                   if not str(k).isdigit()}
        for old_i, new_i in plan["_mapping"].items():
            if str(old_i) in reg:
                new_reg[str(new_i)] = reg[str(old_i)]
        f.write_text(plan["_new_text"], encoding="utf-8")
        _save_seg_registry(p.root, ep, new_reg)
    result = {k: v for k, v in plan.items() if not k.startswith("_")}
    result.update({"ok": True, "backup": backup,
                   "registry_backup": reg_backup,
                   "mtime": int(f.stat().st_mtime)})
    return result



# ------------------------------------------------------------ ③ 上传视频提示词
SEGMENT_PROMPT_UPLOAD_MAX_BYTES = 5 * 1024 * 1024
SEGMENT_PROMPT_UPLOAD_EXTS = (".md", ".txt")


def decode_doc_upload(data: bytes, filename: str = "", label: str = "文档",
                      save_as: str = "") -> tuple[str, str]:
    """上传文档解码（①原剧本/②剧本/③视频提示词共用）：只收 .md/.txt，
    UTF-8（含 BOM）优先，GBK 兜底；都解不开明确报错，不写乱码进文档。
    返回 (文本, 编码名)。"""
    name = Path(str(filename or "")).name
    if Path(name).suffix.lower() not in SEGMENT_PROMPT_UPLOAD_EXTS:
        raise ValueError(f"{label}只支持上传 .md / .txt 文本文件"
                         f"（收到：{name or '无文件名'}；建议文件名「{save_as}」）")
    if not data:
        raise ValueError(f"上传文件是空的，没有可导入的{label}")
    if len(data) > SEGMENT_PROMPT_UPLOAD_MAX_BYTES:
        raise ValueError(
            f"{label}文件过大（{len(data) / 1024 / 1024:.1f}MB，"
            f"上限 {SEGMENT_PROMPT_UPLOAD_MAX_BYTES // 1024 // 1024}MB）")
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(enc), ("UTF-8" if enc == "utf-8-sig" else "GBK")
        except UnicodeDecodeError:
            continue
    raise ValueError("文件编码无法识别：请另存为 UTF-8 或 GBK 编码的 .md/.txt 再上传")


def decode_segment_prompt_upload(data: bytes, filename: str = "") -> tuple[str, str]:
    return decode_doc_upload(data, filename, "视频提示词", "视频提示词.md")


def _backup_doc_version(p, f: Path) -> str:
    """覆盖文档前把旧版备份到同目录 历史/<名>_vN.md，返回项目相对路径。"""
    if not (f.is_file()
            and f.read_text(encoding="utf-8", errors="replace").strip()):
        return ""
    hist = f.parent / "历史"
    hist.mkdir(parents=True, exist_ok=True)
    stem = f.stem
    n = len(list(hist.glob(f"{stem}_v*.md"))) + 1
    dst = hist / f"{stem}_v{n}.md"
    while dst.exists():
        n += 1
        dst = hist / f"{stem}_v{n}.md"
    shutil.copyfile(f, dst)
    return dst.relative_to(p.root).as_posix()


def _check_doc_mtime(f: Path, expected_mtime: int | None, save_as: str) -> None:
    if f.is_file() and expected_mtime is not None \
            and int(f.stat().st_mtime) != int(expected_mtime):
        raise ValueError(f"{save_as} 已被修改（预览后又有新版本），"
                         "请刷新页面重新上传确认，避免覆盖他人改动")


def _segment_prompt_upload_summary(p, ep: str, text: str, filename: str,
                                   encoding: str, model: str | None) -> dict:
    cfg = p.product_drama() or {}
    model = "seedance-2.5"  # 商品短剧固定，旧 target 回退

    parsed = parse_segment_prompts(text)
    assets = extract_assets(parsed)
    f = _prompts_path(p.root, ep)
    _chars0 = load_character_table(p.root, ep)["characters"]
    _script = load_script_text(p.root, ep)
    # 上传/保存同生成口径硬查单段 5–28s（旧口径只查 API 4–30，
    # 29/30s 段导入后⑤才报）；格式问题明示+完整性不标完成，
    # 导入后③横幅「拆分超限段」确定性修复
    errors = validate_segments(parsed, model, characters=_chars0,
                               script_text=_script,
                               strict_duration_range=True)
    _mount = segment_mount_report(parsed, _chars0, model)
    _cfg = p.product_drama() or {}
    _dur = effective_target_seconds(_cfg, _script)
    _comp = segment_completeness(
        parsed, _dur["seconds"], model,
        characters=_chars0, script_text=_script, duration_source=_dur)
    # 导入后旧图去向预览：未被新③引用的设定图转入④未引用折叠区
    from . import pd_looks as _looks2
    _chars = load_character_table(p.root, ep)["characters"]
    _known = set()
    for _a in assets:
        _known.add(_a["file"])
        if _a["kind"] == "character" and not _a.get("look_tag") \
                and not _looks2.parse_look_asset_file(_a["file"]):
            for _e in _looks2.expand_character_asset(_a, _chars):
                _known.add(_e["file"])
                if _e.get("base_file"):
                    _known.add(_e["base_file"])
    _orphans_after = (_scan_unreferenced_assets(
        asset_home(p.root, ep), _known, p.root)
        if parsed["segments"] else [])
    # 硬警告：有段但素材清单一张没识别时不再静默导入——④将为空、
    # ⑤挂载为空（2026-12-18 丝瓜抹布：预览只看段数，用户导入后
    # 才发现④没有清单）。仍可由用户确认导入，但后果必须明示。
    warnings = []
    _cov = _comp["dialogue_coverage"]
    if _cov["missing_count"]:
        warnings.append(
            f"台词未全覆盖：②共{_cov['total_lines']}句，缺"
            f"{_cov['missing_count']}句（覆盖率{_cov['coverage']:.0%}），"
            "缺失：" + "；".join(
                f"场{x['scene'] or '?'} {x['speaker']}「{x['text'][:30]}」"
                for x in _cov["missing"][:5])
            + "；导入后③横幅会明示，可续写补台词或重写指定段")
    for _g in _comp["duplicate_bodies"]["exact_groups"]:
        warnings.append("段正文完全重复：" + "、".join(_g["segments"])
                        + "（疑似复制凑时长），⑤生成这些段会被拦截，"
                        "导入后请重写指定段")
    for _g in _comp["duplicate_dialogues"]["exact_groups"]:
        warnings.append(
            "段台词完全重复：" + "=".join(_g["segments"])
            + f"（整段台词{_g['chars']}字逐字相同，②只出现"
            f"{_g['script_allowance']}次，台词「{_g['preview']}…」），"
            "③判未完成、⑤拦截超出段"
            + "、".join(_g["excess_segments"])
            + "不提交不扣费；导入后请删段或重写指定段")
    for _g in _comp["duplicate_dialogues"]["similar_pairs"]:
        warnings.append(
            "段台词高度相似：" + "≈".join(_g["segments"])
            + f"（相似度{_g['similarity']}，台词「{_g['preview']}…」），"
            "仅警告可人工放行，不判未完成、不拦生成")
    if _comp["speech_compressed_count"]:
        warnings.append(
            f"语速异常：{_comp['speech_compressed_count']}镜疑似压缩台词"
            "（讲太快），" + "；".join(
                x["message"] for x in _comp["speech_issues"]
                if x["kind"] == "compressed")[:300])
    if _comp["anchor_warning"]:
        warnings.append(_comp["anchor_warning"]["message"])
    if _comp["duration_warning"]:
        warnings.append(_comp["duration_warning"])
    for _fi in _comp.get("format_issue_messages") or []:
        warnings.append("⛔ " + _fi
                        + "；导入后③横幅点「拆分超限段/重排段号」修复，"
                        "修复前③不标完成、⑤拦截超限段不扣费")
    for _mm in _comp["duration_mismatches"]:
        warnings.append(_mm["message"]
                        + ("（导入后回③一键同步段头再去⑤生成）"
                           if _mm["blocking"] else ""))
    if parsed["segments"] and not assets:
        warnings.append(
            "素材清单未识别，④将为空：共 %d 段但引用素材 0 张，"
            "每段需有「上传素材：图 N = 文件名（名字）」清单行；"
            "照常导入后④没有设定图清单、⑤每段挂载为空，"
            "请核对清单行写法或改好文件再上传"
            % len(parsed["segments"]))
    return {
        "filename": Path(str(filename or "")).name,
        "save_as": "视频提示词.md",
        "encoding": encoding,
        "model": model,
        "model_label": VIDEO_MODELS[model]["label"],
        "segment_count": len(parsed["segments"]),
        "total_seconds": parsed["total_seconds"],
        "asset_count": len(assets),
        "asset_files": [a["file"] for a in assets],
        "unreferenced_after_count": len(_orphans_after),
        "unreferenced_after_file_count": sum(
            a.get("file_count", 1) for a in _orphans_after),
        "unreferenced_after_files": [a["file"] for a in _orphans_after],
        "errors": errors,
        "warnings": warnings,
        "duration_mismatches": _comp["duration_mismatches"],
        "mount_missing_count": _mount["missing_count"],
        "mount_missing_items": _mount["missing_items"],
        "ref_over_limit_segments": _mount["over_limit_segments"],
        "completeness": _comp,
        "dialogue_coverage": _cov,
        "diagnosis": parsed.get("diagnosis") or "",
        "can_import": bool(parsed["segments"]),
        "existing": f.is_file(),
        "existing_mtime": int(f.stat().st_mtime) if f.is_file() else 0,
    }


def preview_segment_prompt_upload(p, ep: str, data: bytes, filename: str,
                                  model: str | None = None) -> dict:
    """上传前预览校验：只解析不落盘。0 段 can_import=False，前端拒绝导入。"""
    text, encoding = decode_segment_prompt_upload(data, filename)
    return _segment_prompt_upload_summary(p, ep, text, filename, encoding, model)


def import_segment_prompt_upload(p, ep: str, data: bytes, filename: str,
                                 model: str | None = None,
                                 expected_mtime: int | None = None) -> dict:
    """确认导入：写入 剧集/<ep>/视频提示词.md（与生成写回同源），
    旧版先备份到 剧集/<ep>/历史/视频提示词_vN.md。0 段拒绝且不覆盖。
    ④设定图清单/⑤段卡片都实时读本文档，导入后自动按新提示词重建；
    已有④⑤产物不删，靠 mtime 过期口径（pd_auto.step_stale）标过期。"""
    text, encoding = decode_segment_prompt_upload(data, filename)
    summary = _segment_prompt_upload_summary(p, ep, text, filename, encoding, model)
    if not summary["can_import"]:
        diag = summary.get("diagnosis") or ""
        raise ValueError(f"未解析到任何段。{diag}（{SEGMENT_FORMAT_HINT}），"
                         "已拒绝导入，现有视频提示词.md 未改动")
    f = _prompts_path(p.root, ep)
    _check_doc_mtime(f, expected_mtime, "视频提示词.md")
    f.parent.mkdir(parents=True, exist_ok=True)
    backup = _backup_doc_version(p, f)
    f.write_text(text, encoding="utf-8")
    summary.update({"ok": True, "backup": backup,
                    "path": f.relative_to(p.root).as_posix(),
                    "mtime": int(f.stat().st_mtime),
                    "assets": assets_status(p, ep),
                    "segments_total": len(load_segments(p.root, ep)["segments"])})
    return summary


# ------------------------------------------------------------ ①② 上传剧本文档
DOC_UPLOAD_STAGES = {
    "script-source": ("原剧本.md", "原剧本"),
    "product-implant": ("剧本.md", "植入版剧本"),
}
_SCENE_HEAD = re.compile(
    r"(?m)^(?:#{1,4}\s*.*(?:第\s*[0-9一二三四五六七八九十百]+\s*[场幕]|场\s*[0-9]+)"
    r"|\s*第\s*[0-9一二三四五六七八九十百]+\s*[场幕][\s：:·｜|])")


def _doc_upload_spec(stage: str) -> tuple[str, str]:
    spec = DOC_UPLOAD_STAGES.get(str(stage or ""))
    if not spec:
        raise ValueError("不支持上传的文档阶段：" + str(stage or ""))
    return spec


def _doc_upload_summary(p, ep: str, stage: str, text: str, filename: str,
                        encoding: str) -> dict:
    save_as, label = _doc_upload_spec(stage)
    f = p.root / "剧集" / ep / save_as
    body = text.strip()
    duration = {}
    if stage == "product-implant":
        # 上传②同口径明示实测（不拦截用户自带文档导入，但页眉
        # 自报与正文不一致/超预算在预览里说清，不冒充已达标）
        cfg = p.product_drama() or {}
        orig_f = p.root / "剧集" / ep / "原剧本.md"
        orig = (orig_f.read_text(encoding="utf-8", errors="replace")
                if orig_f.is_file() else "")
        plan = implant_duration_plan(cfg, orig, text)
        cur = plan.get("current") or {}
        duration = {
            "original_seconds": plan["original_seconds"],
            "target_seconds": plan["target_seconds"],
            "compression_ratio": plan["compression_ratio"],
            "estimated_seconds": cur.get("estimated_seconds"),
            "header_claimed_seconds": cur.get("header_claimed_seconds"),
            "header_mismatch": cur.get("header_mismatch"),
            "complete": cur.get("complete"),
            "warning": ("" if cur.get("complete") else
                        f"②正文实测约{cur.get('estimated_seconds')}s/"
                        f"目标{plan['target_seconds']:.0f}s，未达时长预算"
                        + (f"，页眉自报{cur.get('header_claimed_seconds')}s"
                           "与正文不一致（页眉非系统校验）"
                           if cur.get("header_mismatch") else "")
                        + "；导入后重新生成②或手动改到预算内再进③"),
        }
    return {
        "stage": stage,
        "label": label,
        "filename": Path(str(filename or "")).name,
        "save_as": save_as,
        "encoding": encoding,
        "char_count": len(re.sub(r"\s+", "", body)),
        "scene_count": len(_SCENE_HEAD.findall(text)),
        "paragraph_count": len([x for x in re.split(r"\n\s*\n", body) if x.strip()]),
        "line_count": len(text.splitlines()),
        "can_import": bool(body),
        "existing": f.is_file(),
        "existing_mtime": int(f.stat().st_mtime) if f.is_file() else 0,
        "duration": duration,
    }


def preview_doc_upload(p, ep: str, stage: str, data: bytes,
                       filename: str) -> dict:
    """①②上传剧本文档·预览：只统计不落盘（字数/场次/段落）。
    空文件/纯空白明确报错，不覆盖现有文档。"""
    save_as, label = _doc_upload_spec(stage)
    text, encoding = decode_doc_upload(data, filename, label, save_as)
    if not text.strip():
        raise ValueError(f"上传文件没有正文内容（空文件），已拒绝导入，现有{save_as} 未改动")
    return _doc_upload_summary(p, ep, stage, text, filename, encoding)


def import_doc_upload(p, ep: str, stage: str, data: bytes, filename: str,
                      expected_mtime: int | None = None) -> dict:
    """①②确认导入：写入 剧集/<ep>/原剧本.md 或 剧本.md（与生成写回同源），
    旧版备份到 历史/。下游已有产物不删，靠 mtime 过期口径
    （nodes.stage_stale_map / pd_auto.step_stale）标过期。"""
    save_as, label = _doc_upload_spec(stage)
    text, encoding = decode_doc_upload(data, filename, label, save_as)
    if not text.strip():
        raise ValueError(f"上传文件没有正文内容（空文件），已拒绝导入，现有{save_as} 未改动")
    summary = _doc_upload_summary(p, ep, stage, text, filename, encoding)
    f = p.root / "剧集" / ep / save_as
    _check_doc_mtime(f, expected_mtime, save_as)
    f.parent.mkdir(parents=True, exist_ok=True)
    backup = _backup_doc_version(p, f)
    f.write_text(text, encoding="utf-8")
    summary.update({"ok": True, "backup": backup,
                    "path": f.relative_to(p.root).as_posix(),
                    "mtime": int(f.stat().st_mtime)})
    return summary


# ------------------------------------------------------------ ⑤ 段生产
def _seg_registry_path(project_root: Path, ep: str) -> Path:
    return project_root / "剧集" / ep / "段版本.json"


def _load_seg_registry(project_root: Path, ep: str) -> dict:
    f = _seg_registry_path(project_root, ep)
    if not f.is_file():
        return {}
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_seg_registry(project_root: Path, ep: str, reg: dict) -> None:
    f = _seg_registry_path(project_root, ep)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(reg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


_SEG_REGISTRY_LOCK = threading.Lock()  # 并发完成登记串行，防版本表竞态丢版


def register_segment_version(p, ep: str, index: int, path: Path, *,
                             model: str = "", cost: float = 0.0,
                             source: str = "api", select: bool = True,
                             prompt: str = "", instruction: str = "") -> dict:
    with _SEG_REGISTRY_LOCK:
        return _register_segment_version_locked(
            p, ep, index, path, model=model, cost=cost,
            source=source, select=select, prompt=prompt,
            instruction=instruction)


def _register_segment_version_locked(p, ep: str, index: int, path: Path, *,
                                     model: str = "", cost: float = 0.0,
                                     source: str = "api",
                                     select: bool = True, prompt: str = "",
                                     instruction: str = "") -> dict:
    reg = _load_seg_registry(p.root, ep)
    key = str(index)
    entry = reg.setdefault(key, {"versions": [], "selected": 0})
    rel = path.relative_to(p.root).as_posix()
    if not any(v.get("path") == rel for v in entry["versions"]):
        version = len(entry["versions"]) + 1
        entry["versions"].append({"version": version, "path": rel, "model": model,
                                  "cost": cost, "source": source,
                                  "prompt": prompt,
                                  "instruction": (instruction or "").strip(),
                                  "created_at": time.strftime("%Y-%m-%d %H:%M:%S")})
        if select or not entry.get("selected"):
            entry["selected"] = version
    _save_seg_registry(p.root, ep, reg)
    return entry


def select_segment_version(p, ep: str, index: int, version: int) -> dict:
    with _SEG_REGISTRY_LOCK:
        return _select_segment_version_locked(p, ep, index, version)


def _select_segment_version_locked(p, ep: str, index: int,
                                   version: int) -> dict:
    reg = _load_seg_registry(p.root, ep)
    entry = reg.get(str(index))
    if not entry or not any(v["version"] == version for v in entry["versions"]):
        raise ValueError(f"段{index} 没有版本 v{version}")
    entry["selected"] = version
    _save_seg_registry(p.root, ep, reg)
    return entry


_ACTUAL_SEC_CACHE: dict = {}


def _actual_seconds(path: Path) -> float | None:
    """成片实际时长（ffprobe，mtime+size 缓存；读不出返回 None 不阻断段卡）。"""
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    if key in _ACTUAL_SEC_CACHE:
        return _ACTUAL_SEC_CACHE[key]
    val = None
    exe = shutil.which("ffprobe")
    if exe:
        try:
            r = subprocess.run(
                [exe, "-v", "error", "-show_entries", "format=duration",
                 "-of", "json", str(path)],
                capture_output=True, text=True, timeout=20,
                encoding="utf-8", errors="replace")
            dur = float((json.loads(r.stdout or "{}").get("format") or {})
                        .get("duration") or 0)
            val = round(dur, 2) if dur else None
        except Exception:
            val = None
    _ACTUAL_SEC_CACHE[key] = val
    return val


def segments_selected_done(p, ep: str = "EP001") -> bool:
    """⑤段是否全部选定（轻量判定）：只查段版本登记 selected 对应
    成片文件存在，不跑 segments_status（逐版本 ffprobe 读时长）。
    列表/步骤条/自动化完成判定用它；段卡详情仍走 segments_status。"""
    parsed = load_segments(p.root, ep)
    segs = parsed["segments"]
    if not segs:
        return False
    reg = _load_seg_registry(p.root, ep)
    for seg in segs:
        entry = reg.get(str(seg["index"])) or {}
        sel = next((v for v in entry.get("versions") or []
                    if v.get("version") == entry.get("selected")), None)
        if not sel or not sel.get("path") \
                or not (p.root / str(sel["path"])).is_file():
            return False
    return True


def mount_text_description(seg: dict, ref: dict) -> dict:
    """段提示词里该挂载资产的文字描述原文（移除挂载确认框展示）。

    按资产名/文件名词干匹配提示词行；场景首帧泛称不算描述。
    有描述=移除后靠这段文字生成；没有=模型无依据须警告。
    """
    name = str(ref.get("name") or "").strip()
    stem = Path(str(ref.get("file") or "")).stem
    keys = []
    for k in (name, stem):
        k = re.sub(r"^(?:s\d+_|01_|\d+_)", "", k or "").strip()
        # 小牛_老金 这类复合名拆词匹配提示词里的「小牛」
        for part in re.split(r"[_\-·\s]+", k):
            if part and part not in ("场景首帧", "关键道具", "产品图") \
                    and len(part) >= 2 and part not in keys:
                keys.append(part)
    lines = []
    for ln in str(seg.get("prompt") or "").splitlines():
        t = ln.strip().strip("`")
        if not t or "上传素材" in t:
            continue
        if any(k in t for k in keys):
            # 只摘含关键词的句子，避免整段塞进确认框
            for sent in re.split(r"(?<=[。；])", t):
                if any(k in sent for k in keys) and sent.strip():
                    lines.append(sent.strip()[:160])
    lines = list(dict.fromkeys(lines))[:4]
    return {"has_text_description": bool(lines),
            "text_description": "；".join(lines)}


def segments_status(p, ep: str = "EP001", *, model: str | None = None,
                    resolution: str | None = None) -> dict:
    """段卡片数据源：提示词/按序图片/缺图/版本/选版/单段与总价预览。"""
    _auto = auto_repair_deterministic(p, ep)
    cfg = p.product_drama() or {}
    model = "seedance-2.5"  # 商品短剧固定，旧 target 回退
    spec = model_spec(model)
    resolution = "480P"  # 商品短剧固定档位，旧 720P 回退
    parsed = load_segments(p.root, ep)
    home = asset_home(p.root, ep)
    reg = _load_seg_registry(p.root, ep)
    # Muse 任务状态（段视频任务 node_id=SEG-NN）
    from . import nodes
    task_by_seg: dict[int, dict] = {}
    for t in nodes.list_muse_tasks(p, ep):
        nid = str((t.get("node") or {}).get("id") or "")
        m = re.match(r"SEG-(\d+)$", nid)
        if m and t.get("kind") == "video":
            task_by_seg[int(m.group(1))] = {"task_id": t.get("task_id"),
                                            "status": t.get("status")}
    segments, total = [], 0.0
    dl_selected, dl_missing = [], []
    from . import pd_looks as _looks
    characters = load_character_table(p.root, ep)["characters"]
    mount = segment_mount_report(parsed, characters, model)
    limits = mount["ref_limits"]
    _script = load_script_text(p.root, ep)
    _dur = effective_target_seconds(cfg, _script)
    _comp = segment_completeness(
        parsed, _dur["seconds"], model,
        characters=characters, script_text=_script, duration_source=_dur)
    _speech = speech_rate_report(parsed)
    _dup_indices = {i for g in _comp["duplicate_bodies"]["exact_groups"]
                    for i in g["indices"]}
    _dup_dlg = {i: g for g in _comp["duplicate_dialogues"]["exact_groups"]
                for i in g["indices"]}
    for s in parsed["segments"]:
        uploads = []
        for u in s["uploads"]:
            f = resolve_asset_path(home, u["file"])
            uploads.append({**u, "file": f.name if f.is_file() else u["file"],
                            "exists": f.is_file(),
                            "path": f.relative_to(p.root).as_posix() if f.is_file() else ""})
        # 实际传入参考图：人物换对应造型一张图（三视图+人脸同图锁脸锁服装），
        # 超通道上限按人物>场景>产品>道具舍弃并明确提示；
        # H3 只挂首帧场景图，人物一致性靠文字（卡面警告明示）
        resolved = _looks.resolve_segment_refs(
            s, home=home, project_root=p.root, characters=characters,
            asset_kind_fn=asset_kind,
            max_refs=limits["image"] if model != "h3" else 0)
        # 可选挂载降级：手动移除/④不生成/道具缺图默认降级为文字
        # 描述由视频模型自行生成，不阻断；人物/场景/产品缺图仍
        # 阻断（手动移除需前端风险确认）。移除后 refs 重编号，
        # prompt_submit 里被移除图号换成资产名文字，保留描述。
        _opt_manual = set(optional_mounts(p, ep).get(
            str(s["index"]), []))
        _skip_files = asset_skip_files(p, ep)
        _degraded = []
        _kept_refs = []
        for _r in resolved["refs"]:
            _reason = ""
            if _r["file"] in _opt_manual:
                _reason = "manual"
            elif _r["file"] in _skip_files:
                _reason = "skip_generate"
            elif not _r["exists"] and _r["kind"] == "prop":
                _reason = "prop_missing"
            _r = {**_r, **mount_text_description(s, _r)}
            if _reason:
                _degraded.append({**_r, "reason": _reason})
            else:
                _kept_refs.append(_r)
        for _i, _r in enumerate(_kept_refs, 1):
            _r["n"] = _i
        resolved["refs"] = _kept_refs
        missing = [r["file"] for r in _kept_refs if not r["exists"]]
        _prompt_submit = s.get("prompt") or ""
        for _r in _degraded:
            _label = _r.get("name") or Path(_r["file"]).stem
            _prompt_submit = re.sub(
                r"(?:参考|形象参考|场景参考)?\s*(?:图|图片)\s*"
                + str(_r.get("src_n") or _r.get("n") or "")
                + r"(?:\s*[（(][^）)]*[）)])?",
                _label, _prompt_submit)
        if _degraded:
            _prompt_submit = _prompt_submit.rstrip() + (
                "\n以下道具/素材无参考图，按文字描述自行生成："
                + "、".join((_r.get("name")
                             or Path(_r["file"]).stem)
                            for _r in _degraded) + "。")
        if model == "h3":
            scene_refs = [r for r in resolved["refs"] if r["kind"] == "scene"]
            missing = [r["file"] for r in scene_refs if not r["exists"]]
            if any(r["kind"] == "character" for r in resolved["refs"]):
                resolved["warnings"].append(
                    "H3 只支持首帧驱动：人物图不传入，"
                    "一致性靠提示词文字，换 Wan3/Seedance/Muse 可挂参考图锁脸")
        # 提交时长=③标注时长（小数向上取整，见 platform_seconds），
        # 无标注时长不回落12s：价格按0并在 errors 明示无法生成
        price = segment_price(model, s["duration"] or 0, resolution)
        # 段头/分镜不一致/单段超5–28s硬拦段不进预览总价
        # （批量跳过不扣费，总价口径与可生成段一致）
        if not missing and not _duration_block_reason(s) \
                and not _duration_range_block_reason(s):
            total += price["cost"]
        entry = reg.get(str(s["index"]), {"versions": [], "selected": 0})
        # 下载名按段序补零（EP001_段001_标题_v1.mp4），下载到同一文件夹
        # 按名称排序即播放顺序；内部落盘名 SEG-01_v1.mp4 不动（登记/尾帧引用它）
        versions = [{**v, "download_name": segment_download_name(
            ep, s, v.get("version") or 1,
            Path(str(v.get("path") or "")).suffix or ".mp4",
            total=len(parsed["segments"])),
            "actual_seconds": (_actual_seconds(p.root / str(v.get("path")))
                               if v.get("path") else None)}
            for v in entry["versions"]]
        sel = next((v for v in versions
                    if v["version"] == entry["selected"]), None)
        if sel and (p.root / sel["path"]).is_file():
            dl_selected.append(s["index"])
        else:
            dl_missing.append(s["index"])
        _m = mount["segments"].get(s["index"], {})
        segments.append({**s, "uploads": uploads, "missing": missing,
                         "missing_optional": _degraded,
                         "prompt_submit": _prompt_submit,
                         "duration_out_of_range": bool(
                             _duration_range_block_reason(s)),
                         "duration_range_reason":
                             _duration_range_block_reason(s),
                         "mount_missing": _m.get("missing") or [],
                         "speech": _speech["per_segment"].get(s["index"]),
                         "speech_issues": [x for x in _speech["issues"]
                                           if x["segment"] == s["index"]],
                         "dialogue_chars":
                             (_speech["per_segment"].get(s["index"]) or {})
                             .get("chars", 0),
                         "duplicate_body": s["index"] in _dup_indices,
                         "duplicate_dialogue": s["index"] in _dup_dlg,
                         "duplicate_dialogue_with": (
                             _dup_dlg[s["index"]]["segments"]
                             if s["index"] in _dup_dlg else []),
                         "submit_seconds": platform_seconds(
                             model, s["duration"] or 0),
                         "ref_over_limit": _m.get("over_limit"),
                         "ref_counts": _m.get("ref_counts") or {},
                         "ref_limits": limits,
                         "refs": resolved["refs"],
                         "dropped_refs": [d["file"]
                                          for d in resolved["dropped"]],
                         "ref_warnings": resolved["warnings"],
                         "price": price, "versions": versions,
                         "prompt_history": entry.get("prompt_history") or [],
                         "selected": entry["selected"],
                         "muse_task": task_by_seg.get(s["index"])})
    splice_file = (p.ep_dir(ep) / "制作成果" / "成片"
                   / f"{p.root.name}_{ep}_成片.mp4")
    return {"model": model, "model_label": spec["label"], "resolution": resolution,
            "negative": parsed["negative"], "segments": segments,
            "total_seconds": parsed["total_seconds"],
            "completeness": _comp,
            "duration_mismatches": _comp["duration_mismatches"],
            "mount_missing_count": mount["missing_count"],
            "mount_missing_items": mount["missing_items"],
            "ref_over_limit_segments": mount["over_limit_segments"],
            "ref_limits": limits,
            "errors": validate_segments(parsed, model,
                                        characters=characters,
                                        script_text=_script)
                      if segments else [],
            "auto_repaired": _auto,
            "preview_total_cost": round(total, 2),
            "price_estimated": spec["price_estimated"],
            "splice": ({"path": splice_file.relative_to(p.root).as_posix(),
                        "download_name": splice_download_name(p, ep)}
                       if splice_file.is_file() else None),
            "download": {"selected": dl_selected, "missing": dl_missing}}


def _data_uri(path: Path) -> str:
    mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".webp": "image/webp"}.get(path.suffix.lower(), "image/png")
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()


def dashscope_payload(model: str, prompt: str, image_paths: list[Path], *,
                      duration: float, ratio: str, resolution: str,
                      negative: str = "") -> dict:
    """Wan3/HappyWan 同构 payload：media reference_image 数组，负向拼进提示词。"""
    spec = model_spec(model)
    full = prompt_with_negatives(prompt, negative)
    return {
        "model": spec["model_id"],
        "input": {"prompt": full,
                  "media": [{"type": "reference_image", "url": _data_uri(p)}
                            for p in image_paths]},
        "parameters": {"duration": int(round(duration)), "resolution": resolution,
                       "ratio": ratio, "audio": True, "watermark": False,
                       **({"return_last_frame": True} if spec["return_last_frame"] else {})},
    }


def seedance_payload(model: str, prompt: str, image_paths: list[Path], *,
                     duration: float, ratio: str, resolution: str,
                     negative: str = "") -> dict:
    """Seedance payload：content 数组，图片 role=reference_image。"""
    spec = model_spec(model)
    full = prompt_with_negatives(prompt, negative)
    content = [{"type": "text", "text": full}]
    content += [{"type": "image_url", "image_url": {"url": _data_uri(p)},
                 "role": "reference_image"} for p in image_paths]
    return {"model": spec["model_id"], "content": content,
            "resolution": resolution.lower(), "ratio": ratio,
            "duration": int(round(duration)), "generate_audio": True,
            "watermark": False, "return_last_frame": True}


CIYUAN_ASPECTS = ("16:9", "4:3", "1:1", "3:4", "9:16")


def _ciyuan_image_uri(path: Path) -> str:
    """本地参考图 → Base64 Data URL；大图先压缩（请求体上限 64MB）。"""
    data = path.read_bytes()
    if len(data) > 6 * 1024 * 1024:
        try:
            import io
            from PIL import Image
            im = Image.open(io.BytesIO(data)).convert("RGB")
            im.thumbnail((2048, 2048))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=88)
            return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
        except Exception:
            pass
    return _data_uri(path)


def ciyuan_payload(prompt: str, image_paths: list[Path], *, duration: float,
                   ratio: str, resolution: str, negative: str = "",
                   first_frame: Path | None = None,
                   last_frame: Path | None = None, model_id: str = "") -> dict:
    """Ciyuan POST /v1/videos payload（FY-seedance2.5-flash）。

    参考图走 images（Base64 Data URL 保序，≤10）；首/尾帧单独字段不混进 images。
    """
    from .config import settings
    if ratio not in CIYUAN_ASPECTS:
        raise ValueError(f"Seedance 2.5（Ciyuan）不支持比例 {ratio}"
                         f"（可用: {'/'.join(CIYUAN_ASPECTS)}）")
    res = (resolution or "480P").lower()
    if res not in ("480p", "720p"):
        raise ValueError(f"Seedance 2.5（Ciyuan）不支持分辨率 {resolution}（可用: 480P/720P）")
    if len(image_paths) > 10:
        raise ValueError(f"Seedance 2.5（Ciyuan）参考图上限 10 张，当前 {len(image_paths)} 张")
    full = prompt_with_negatives(prompt, negative)
    body: dict = {"model": model_id or settings.ciyuanart_seedance_model,
                  "prompt": full,
                  "seconds": float(math.ceil(float(duration) - 1e-9)),
                  "aspect_ratio": ratio, "resolution": res}
    if image_paths:
        body["images"] = [_ciyuan_image_uri(p) for p in image_paths]
    if first_frame is not None:
        body["first_frame"] = _ciyuan_image_uri(first_frame)
    if last_frame is not None:
        body["last_frame"] = _ciyuan_image_uri(last_frame)
    return body


class CiyuanTransientError(ValueError):
    """Ciyuan 提交期平台抖动（404/502/断连）：未拿到任务 id、未扣费，
    批次连续出现应熔断停批，避免整批无意义跑完。"""
    transient_submit = True

    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code


class CiyuanPollUnknownError(ValueError):
    """已提交已扣费，但轮询重试窗口内平台查询一直不可用：
    任务可能仍在生成/已完成，保留任务号拦截重生，可后续恢复下载。"""
    charged_unknown = True

    def __init__(self, message, task_id="", refunded=None):
        super().__init__(message)
        self.task_id = task_id
        self.refunded = refunded


def run_ciyuan_video(client, payload: dict, out: Path, progress_cb=None) -> dict:
    """Ciyuan 提交→轮询→下载。返回 {task_id, cost_points, remaining_points}。

    提交成功即扣积分，失败/被拒自动退——必须轮询到 failed 才触发退款，
    所以失败状态也走完轮询再抛错；429 按 Retry-After 退避重试提交。
    """
    import uuid
    from .config import settings
    if not settings.ciyuanart_api_key:
        raise ValueError("CIYUANART_API_KEY 未配置（填 app/.env 后重启）")
    base = settings.ciyuanart_base_url.rstrip("/")
    headers = {"Authorization": f"Bearer {settings.ciyuanart_api_key}",
               "Content-Type": "application/json",
               "Idempotency-Key": uuid.uuid4().hex}
    cost_points = remaining = None
    task_id = ""
    if progress_cb:  # 提交前先落幂等键：崩在提交响应前也有据可查，不盲目重提
        progress_cb(phase="submitting", idempotency_key=headers["Idempotency-Key"])
    for attempt in range(4):
        try:
            r = client.post(f"{base}/videos", headers=headers, json=payload)
        except Exception as e:  # noqa: BLE001 断连/SSL抖动：未拿到任务id未扣费
            raise CiyuanTransientError(
                f"Ciyuan 提交连接失败（未提交未扣费）: {type(e).__name__}: {e}") from e
        cost_points = r.headers.get("X-Vozeb-Pro-Points-Cost", cost_points)
        remaining = r.headers.get("X-Vozeb-Pro-Points-Remaining", remaining)
        if r.status_code == 429 and attempt < 3:
            wait = r.headers.get("Retry-After") or "10"
            time.sleep(min(float(wait) if str(wait).replace(".", "").isdigit() else 10, 60))
            continue
        if r.status_code >= 400:
            bal = provider_errors.friendly_error("Ciyuan", r.text[:300],
                                                 r.status_code)
            if bal:
                raise ValueError(bal)
            if r.status_code in (404, 429, 500, 502, 503, 504):
                raise CiyuanTransientError(
                    f"Ciyuan 提交失败 HTTP {r.status_code}（平台暂时不可用，"
                    f"未提交未扣费）: {r.text[:300]}", r.status_code)
            raise ValueError(f"Ciyuan 提交失败 HTTP {r.status_code}: {r.text[:300]}")
        task_id = str((r.json() or {}).get("id") or "")
        break
    if not task_id:
        raise ValueError("Ciyuan 未返回任务 id")
    print(f"[ciyuan] task={task_id} points_cost={cost_points} remaining={remaining}")
    if progress_cb:  # 平台任务 id 立即持久化（job 落库）：重启后靠它恢复轮询
        progress_cb(phase="polling", provider_task_id=task_id,
                    provider_status="queued", cost_points=cost_points,
                    remaining_points=remaining, charged=True)
    res = poll_ciyuan_video(
        client, task_id, out, progress_cb=progress_cb,
        first_delay_sec=video_concurrency.CIYUAN_FIRST_POLL_DELAY_SECONDS)
    res.update({"cost_points": cost_points, "remaining_points": remaining})
    return res


def poll_ciyuan_video(client, task_id: str, out: Path, progress_cb=None, *,
                      retry_window_sec: float = 600,
                      interval_sec: float = video_concurrency.CIYUAN_POLL_INTERVAL_SECONDS,
                      first_delay_sec: float = 0,
                      timeout_sec: float = 1800,
                      _sleep=None, _now=None) -> dict:
    """只轮询已有 Ciyuan 任务（不提交、不重复扣费）：成功下载，
    失败抛错并带退款头信息。服务重启恢复与正常提交共用。
    官方口径（2026-12-16 文档）：每 10-30 秒查一次到 completed/failed；
    本地新提交先等 first_delay_sec（150 秒）再首查、之后 40 秒/次，
    每任务 40 秒/次（用户定版轮询不按 15 次/分额度节流，见 video_concurrency），
    提交错峰使各任务轮询天然错开；恢复轮询 first_delay_sec=0 立即查；
    404/502 重试窗口从首查失败起算，延迟不吃重试窗口；
    查询不计费；failed 自动退积分（响应头 X-Vozeb-Pro-Points-Refunded，
    重复轮询只退一次）；只有同一账户提交的任务能查，别人的返回 404；
    GET /v1/tasks/{任务号} 与 /v1/videos/{任务号} 等价；不轮询不触发退款，
    保留任务号可后续再查。实测终态还有 success、成片在 result 字段。
    平台抖动（404/502/断连）有限重试 retry_window_sec（默认 10 分钟，
    404 时交替试等价路径）；窗口内仍查不到标已扣费状态不明拦截重生，
    绝不标可重新生成——2026-12-16 实测任务在后台照常生成完。"""
    from .config import settings
    sleep = _sleep or time.sleep
    now = _now or time.time
    base = settings.ciyuanart_base_url.rstrip("/")
    headers = {"Authorization": f"Bearer {settings.ciyuanart_api_key}"}
    deadline = now() + timeout_sec
    if first_delay_sec and first_delay_sec > 0:
        if progress_cb:
            progress_cb(
                phase="polling", provider_task_id=task_id,
                provider_status=(f"已提交·生成中（约"
                                 f"{max(1, round(first_delay_sec / 60))} 分钟后开始查询）"))
        sleep(first_delay_sec)
    transient_since = None
    attempt = 0
    last_err = ""
    while now() < deadline:
        # 404 时交替等价路径：videos -> tasks -> videos ...
        path = "tasks" if attempt % 2 == 1 else "videos"
        attempt += 1
        try:
            r = client.get(f"{base}/{path}/{task_id}", headers=headers)
        except Exception as e:  # noqa: BLE001 断连抖动重试，不放弃已扣费任务
            r = None
            last_err = f"{type(e).__name__}: {e}"
        if r is not None and r.status_code < 400:
            transient_since = None
            data = r.json() or {}
            refunded = r.headers.get("X-Vozeb-Pro-Points-Refunded")
            status = str(data.get("status") or "")
            if progress_cb:
                progress_cb(provider_task_id=task_id,
                            provider_status=status or "processing",
                            refunded=refunded)
            result_url = (data.get("result_url") or data.get("result")
                          or data.get("video_url") or "")
            if status in ("completed", "success", "succeeded") and result_url:
                try:
                    dl = client.get(result_url)
                except Exception as e:  # noqa: BLE001 下载抖动回轮询拿新地址
                    dl = None
                    last_err = f"下载连接失败 {type(e).__name__}: {e}"
                if dl is not None and dl.status_code < 400:
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_bytes(dl.content)
                    return {"task_id": task_id, "refunded": refunded}
                last_err = last_err or f"成片下载 HTTP {dl.status_code}"
                # 落到下方 transient 重试（重新轮询刷新成片地址）
            elif status in ("failed", "fail", "error", "cancelled", "canceled"):
                if progress_cb:
                    progress_cb(phase="failed", provider_task_id=task_id,
                                provider_status="failed", refunded=refunded)
                bal = provider_errors.friendly_error(
                    "Ciyuan", str(data.get("error") or data)[:300])
                if bal:
                    err = ValueError(bal + "（已扣积分自动退回）")
                else:
                    err = ValueError(
                        f"Ciyuan 视频任务失败（积分自动退 refunded={refunded}）: "
                        f"{str(data.get('error') or data)[:300]}")
                err.refunded = refunded  # 落库退款状态
                raise err
            else:
                sleep(interval_sec)
                continue
        elif r is not None:
            if r.status_code not in (404, 429, 500, 502, 503, 504):
                r.raise_for_status()
            last_err = f"HTTP {r.status_code}"
        # transient：404/502/断连/下载失败，有限重试
        if transient_since is None:
            transient_since = now()
        if progress_cb:
            progress_cb(phase="polling", provider_task_id=task_id,
                        provider_status=f"平台查询暂时不可用（{last_err}），重试中")
        if now() - transient_since >= retry_window_sec:
            if progress_cb:
                progress_cb(phase="unknown", provider_task_id=task_id,
                            provider_status="已扣费状态不明")
            raise CiyuanPollUnknownError(
                f"Ciyuan 已扣费状态不明：任务 {task_id} 轮询重试 "
                f"{int(retry_window_sec)} 秒仍查不到（{last_err}），任务可能"
                "仍在生成或已完成。不要重新生成（二次扣费），稍后点"
                "「按平台任务号恢复下载」再查（查询不计费；404 也可能是"
                "任务不属于当前账户）", task_id=task_id)
        sleep(interval_sec)
    if progress_cb:
        progress_cb(phase="unknown", provider_task_id=task_id,
                    provider_status="已扣费状态不明")
    raise CiyuanPollUnknownError(
        f"Ciyuan 已扣费状态不明：任务 {task_id} 轮询超时，任务可能仍在"
        "生成。不要重新生成，稍后按平台任务号恢复下载",
        task_id=task_id)

def dashscope_host() -> str:
    """百炼端点：填了 WorkspaceId 用专属域名，否则回退 WAN3_API_HOST。"""
    from .config import settings
    if settings.dashscope_workspace_id:
        return (f"https://{settings.dashscope_workspace_id}."
                f"{settings.dashscope_region}.maas.aliyuncs.com")
    return settings.wan3_api_host.rstrip("/")


def _poll_and_download(client, *, poll_url: str, headers: dict, out: Path,
                       extract_url, timeout: int = 1800, interval: int = 10,
                       provider: str = "", progress_cb=None,
                       provider_task_id: str = "") -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(poll_url, headers=headers)
        r.raise_for_status()
        data = r.json()
        status, url = extract_url(data)
        if progress_cb:
            progress_cb(phase="polling", provider_task_id=provider_task_id,
                        provider_status=str(status or "processing"))
        if status in ("SUCCEEDED", "succeeded") and url:
            dl = client.get(url)
            dl.raise_for_status()
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(dl.content)
            return data
        if status in ("FAILED", "failed", "CANCELED", "cancelled"):
            raw = json.dumps(data, ensure_ascii=False)[:400]
            bal = provider_errors.friendly_error(provider, raw) if provider else None
            if bal:
                raise ValueError(bal)
            raise ValueError(f"视频任务失败: {raw}")
        time.sleep(interval)
    raise ValueError("视频任务轮询超时")


def _duplicate_block_reason(seg: dict) -> str:
    """⑤重复硬拦文案（正文完全重复/台词完全重复超出段同口径）。"""
    if seg.get("duplicate_dialogue"):
        with_txt = "=".join(seg.get("duplicate_dialogue_with") or [])
        return (f"段{seg['index']} 台词与其它段完全重复"
                + (f"（{with_txt}）" if with_txt else "")
                + "，已拦截不提交不扣费：回③删段或用「重写指定段」"
                "重写本段后再生成")
    if seg.get("duplicate_body"):
        return (f"段{seg['index']} 正文与其它段完全重复"
                "（疑似复制凑时长），已拦截不提交不扣费："
                "回③删段或用「重写指定段」重写本段后再生成")
    return ""


def run_segment_api(p, ep: str, index: int, *, model: str,
                    resolution: str | None = None,
                    instruction: str = "", prompt_override=None,
                    client=None, progress_cb=None) -> dict:
    """API 套单段生成（调用方已过 confirm 门禁）：提交→轮询→下载→登记版本。"""
    import httpx
    from . import media, nodes
    from .config import settings
    # 商品短剧只留 Seedance 2.5 480P：旧模型/720P 提交拦截不扣费
    # （resume_segment_api 恢复已提交旧任务不受此限）
    if model != "seedance-2.5":
        raise ValueError("商品短剧只支持 Muse ¥0 与 Seedance 2.5 480P"
                         f"（收到 {model}，提交已拦截不扣费）")
    if resolution and resolution.upper() != "480P":
        raise ValueError(f"商品短剧固定 480P，不支持 {resolution.upper()}"
                         "（720P 已移除，提交已拦截不扣费）")
    resolution = "480P"
    status = segments_status(p, ep, model=model, resolution=resolution)
    seg = next((s for s in status["segments"] if s["index"] == index), None)
    # 重复硬拦：无改稿直接拦；带 prompt_override（前端确认框总会传，
    # 未改也传）先落改稿再按新提示词复检，仍重复照样拦——不能因
    # 传了 override 就绕过（旧口径 duplicate_body 可被绕过）。
    if seg and prompt_override is None and _duplicate_block_reason(seg):
        raise ValueError(_duplicate_block_reason(seg))
    if seg and prompt_override is None and _duration_block_reason(seg):
        raise ValueError(_duration_block_reason(seg))
    if seg and prompt_override is None \
            and _duration_range_block_reason(seg):
        raise ValueError(_duration_range_block_reason(seg))
    if not seg:
        raise ValueError(f"段{index} 不存在：还缺③段提示词，先去③生成段提示词")
    if seg.get("ref_over_limit"):
        raise ValueError(
            f"段{index} 参考素材超限 {seg.get('ref_counts')}，上限 "
            f"{seg.get('ref_limits')}（图片≤10/视频≤5/音频≤5），"
            "提交已拦截不扣费：回③拆段或减挂（优先主出镜人物+场景"
            "+产品，反应/背景人物与小道具先取舍）后再生成")
    if seg["missing"]:
        raise ValueError(f"段{index} 缺设定图 {seg['missing']}，先去④设定图补齐")
    # 重生改提示词：校验通过后才落盘为当前提示词（旧版备份+历史），
    # 再按新提示词重算挂载/缺图/超限，确认框素材口径不变
    if _apply_segment_prompt_override(p, ep, index, prompt_override,
                                      instruction, seg.get("prompt") or ""):
        status = segments_status(p, ep, model=model, resolution=resolution)
        seg = next((x for x in status["segments"] if x["index"] == index), None)
        if not seg:
            raise ValueError(f"段{index} 不存在")
        if seg.get("ref_over_limit"):
            raise ValueError(
                f"段{index} 改后提示词参考素材超限 {seg.get('ref_counts')}，"
                "提交已拦截不扣费：回③拆段或减挂后再生成")
        if seg["missing"]:
            raise ValueError(f"段{index} 缺设定图 {seg['missing']}，先去④设定图补齐")
    if _duplicate_block_reason(seg):
        raise ValueError(_duplicate_block_reason(seg))
    # 确认框里改长分镜（如 15s 段头改到 28s）改稿已落盘保留，
    # 但提交秒数仍是段头：硬拦不扣费，先一键同步段头到 28s
    # 再确认生成（费用按新秒数重新确认），不静默按段头提交
    if _duration_block_reason(seg):
        raise ValueError(_duration_block_reason(seg))
    if _duration_range_block_reason(seg):
        raise ValueError(_duration_range_block_reason(seg))
    spec = model_spec(model)
    _charged = {"charged": False, "provider_task_id": "", "refunded": None}
    _orig_cb = progress_cb
    def progress_cb(**kw):  # noqa: F811 包装：捕获已扣费信号供失败入账
        if kw.get("charged"):
            _charged["charged"] = True
        if kw.get("provider_task_id"):
            _charged["provider_task_id"] = kw["provider_task_id"]
            _charged["charged"] = True
        if kw.get("refunded") not in (None, ""):
            _charged["refunded"] = kw["refunded"]
        if _orig_cb:
            _orig_cb(**kw)
    if progress_cb:
        progress_cb(phase="submitting", provider_status="")
    from . import styles as _styles
    _style = _styles.project_style(p, ep)
    if spec["provider"] == "minimax":
        # H3 段生产：首帧驱动（只挂图1），复用 media 适配器与计费登记
        prompt_h3 = _styles.apply_style_to_prompt(seg["prompt"], _style)
        if instruction.strip():
            from .checker import video_instruction_block
            prompt_h3 = video_instruction_block(instruction.strip()) + "\n" + prompt_h3
        prompt_h3 = prompt_with_negatives(prompt_h3, status["negative"])
        first = seg["uploads"][0]["path"] if seg["uploads"] else None
        vspec = media.VideoJobSpec(
            prompt=prompt_h3, duration=int(round(seg["duration"])),
            ratio=nodes.project_aspect(p), resolution=resolution,
            provider="minimax-h3",
            mode="first_frame" if first else "text_to_video",
            first_frame=first, node_id=f"SEG-{index:02d}")
        job = media.run_video_spec(p, vspec, ep=ep)
        out_h3 = Path(job["output_path"])
        entry = register_segment_version(
            p, ep, index, out_h3, model=job.get("model") or spec["model_id"],
            cost=job.get("cost") or segment_price(model, seg["duration"], resolution)["cost"],
            source="api")
        ver = entry["versions"][-1]["version"] if entry["versions"] else 1
        return {"index": index, "path": out_h3.relative_to(p.root).as_posix(),
                "version": ver, "cost": job.get("cost"), "entry": entry}
    # ⑤视频提示词带当前画风（段提示词已含风格块时 apply 内部不重复堆叠）；
    # 图号按实际传入参考图重写（超限舍弃后顺移，清单与传入一致）
    from . import pd_looks as _looks
    prompt = _looks.rewrite_ref_numbers(seg.get("prompt_submit") or seg["prompt"], seg.get("refs") or [],
                                        word=spec["ref_word"])
    prompt = _styles.apply_style_to_prompt(prompt, _style)
    if instruction.strip():
        from .checker import video_instruction_block
        prompt = video_instruction_block(instruction.strip()) + "\n" + prompt
    image_paths = [p.root / r["path"] for r in seg.get("refs") or []]
    ratio = nodes.project_aspect(p)
    out_dir = p.ep_dir(ep) / "制作成果" / "视频"
    out, version = media.versioned_output_path(out_dir, f"SEG-{index:02d}", ".mp4")
    price = segment_price(model, seg["duration"], resolution)
    client = client or httpx.Client(timeout=120)
    try:
        return _run_segment_provider(p, ep, index, model=model, spec=spec,
                                     seg=seg, status=status, prompt=prompt,
                                     image_paths=image_paths, ratio=ratio,
                                     out=out, version=version, price=price,
                                     resolution=resolution,
                                     instruction=instruction, client=client,
                                     progress_cb=progress_cb, settings=settings,
                                     media=media)
    except Exception as exc:  # noqa: BLE001 已扣费失败入账后原样抛出
        refunded = getattr(exc, "refunded", None)
        if refunded in (None, ""):
            refunded = _charged.get("refunded")
        charged = bool(_charged.get("charged")
                       or getattr(exc, "charged_unknown", False)
                       or getattr(exc, "task_id", ""))
        if charged:
            try:
                media._record_job(
                    id=f"SEG-{index:02d}-fail-{int(time.time() * 1000)}",
                    pid=p.root.name, ep=ep, shot=f"SEG-{index:02d}",
                    provider=model, model=spec["model_id"],
                    seconds=seg["duration"],
                    price=price["unit_price_per_second"], cost=price["cost"],
                    status="failed", suite="api", version=version,
                    node_type="segment", node_id=f"SEG-{index:02d}",
                    task_file="",
                    params_json=json.dumps(
                        {"resolution": resolution, "charged": True,
                         "refunded": refunded,
                         "provider_task_id": (_charged.get("provider_task_id")
                                              or getattr(exc, "task_id", ""))},
                        ensure_ascii=False),
                    error=str(exc)[:300], created_at=time.time())
            except Exception:  # noqa: BLE001 入账失败不掩盖原错误
                pass
        raise


def _run_segment_provider(p, ep, index, *, model, spec, seg, status, prompt,
                          image_paths, ratio, out, version, price, resolution,
                          instruction, client, progress_cb, settings, media):
    if spec["provider"] == "dashscope":
        if not settings.wan3_configured:
            raise ValueError("DASHSCOPE_API_KEY 未配置（填 app/.env 后重启）")
        headers = {"Authorization": f"Bearer {settings.dashscope_api_key}",
                   "Content-Type": "application/json", "X-DashScope-Async": "enable"}
        payload = dashscope_payload(model, prompt, image_paths,
                                    duration=seg["duration"], ratio=ratio,
                                    resolution=resolution, negative=status["negative"])
        host = dashscope_host()
        r = client.post(f"{host}/api/v1/services/aigc/video-generation/video-synthesis",
                        headers=headers, json=payload)
        if getattr(r, "status_code", 200) >= 400:
            bal = provider_errors.friendly_error("百炼", r.text[:300],
                                                 r.status_code)
            if bal:
                raise ValueError(bal)
            raise ValueError(f"百炼提交失败 HTTP {r.status_code}: {r.text[:300]}")
        task_id = (r.json().get("output") or {}).get("task_id")
        if not task_id:
            raise ValueError(f"百炼未返回 task_id: {r.text[:300]}")
        _poll_and_download(
            client, poll_url=f"{host}/api/v1/tasks/{task_id}", headers=headers,
            out=out,
            extract_url=lambda d: ((d.get("output") or {}).get("task_status"),
                                   (d.get("output") or {}).get("video_url")),
            provider="百炼", progress_cb=progress_cb,
            provider_task_id=str(task_id))
    elif spec["provider"] == "ciyuan":
        payload = ciyuan_payload(prompt, image_paths, duration=seg["duration"],
                                 ratio=ratio, resolution=resolution,
                                 negative=status["negative"])
        res = run_ciyuan_video(client, payload, out, progress_cb=progress_cb)
        if res.get("cost_points") not in (None, ""):
            try:
                price = {**price, "cost": float(res["cost_points"])}
            except (TypeError, ValueError):
                pass
    else:
        if not settings.ark_api_key:
            raise ValueError("ARK_API_KEY 未配置（填 app/.env 后重启）")
        headers = {"Authorization": f"Bearer {settings.ark_api_key}",
                   "Content-Type": "application/json"}
        payload = seedance_payload(model, prompt, image_paths,
                                   duration=seg["duration"], ratio=ratio,
                                   resolution=resolution, negative=status["negative"])
        if model == "seedance" and settings.seedance_model:
            payload["model"] = settings.seedance_model
        base = settings.ark_base_url.rstrip("/")
        r = client.post(f"{base}/contents/generations/tasks",
                        headers=headers, json=payload)
        if getattr(r, "status_code", 200) >= 400:
            bal = provider_errors.friendly_error("火山方舟", r.text[:300],
                                                 r.status_code)
            if bal:
                raise ValueError(bal)
            raise ValueError(f"方舟提交失败 HTTP {r.status_code}: {r.text[:300]}")
        task_id = r.json().get("id")
        if not task_id:
            raise ValueError(f"方舟未返回任务 id: {r.text[:300]}")
        _poll_and_download(
            client, poll_url=f"{base}/contents/generations/tasks/{task_id}",
            headers=headers, out=out,
            extract_url=lambda d: (d.get("status"),
                                   (d.get("content") or {}).get("video_url")),
            provider="火山方舟", progress_cb=progress_cb,
            provider_task_id=str(task_id))
    actual_model = (settings.ciyuanart_seedance_model
                    if spec["provider"] == "ciyuan" else spec["model_id"])
    entry = register_segment_version(p, ep, index, out, model=actual_model,
                                     cost=price["cost"], source="api",
                                     prompt=seg.get("prompt") or "",
                                     instruction=instruction)
    try:
        media._record_job(id=f"SEG-{index:02d}-v{version}-{int(time.time())}",
                          pid=p.root.name, ep=ep, shot=f"SEG-{index:02d}",
                          provider=model, model=actual_model,
                          seconds=seg["duration"], price=price["unit_price_per_second"],
                          cost=price["cost"], status="succeeded", suite="api",
                          version=version, node_type="segment",
                          node_id=f"SEG-{index:02d}", task_file="",
                          params_json=json.dumps({"resolution": resolution,
                                                  "instruction": instruction},
                                                 ensure_ascii=False),
                          output_path=str(out), created_at=time.time())
    except Exception:
        pass
    return {"index": index, "path": out.relative_to(p.root).as_posix(),
            "version": version, "cost": price["cost"], "entry": entry}


def resume_segment_api(p, ep: str, index: int, *, model: str,
                       provider_task_id: str, resolution: str | None = None,
                       client=None, progress_cb=None,
                       select_version: bool = True) -> dict:
    """服务重启恢复：只轮询已提交的平台任务并登记版本，绝不重新提交计费。"""
    import httpx
    from . import media
    from .config import settings
    if not provider_task_id:
        raise ValueError("无平台任务 id，无法恢复轮询（状态不明，勿重新生成）")
    resolution = (resolution or default_resolution(model)).upper()
    status = segments_status(p, ep, model=model, resolution=resolution)
    seg = next((s for s in status["segments"] if s["index"] == index), None)
    if not seg:
        raise ValueError(f"段{index} 不存在，无法登记恢复的视频")
    spec = model_spec(model)
    out_dir = p.ep_dir(ep) / "制作成果" / "视频"
    out, version = media.versioned_output_path(out_dir, f"SEG-{index:02d}", ".mp4")
    price = segment_price(model, seg["duration"], resolution)
    client = client or httpx.Client(timeout=120)
    if progress_cb:
        progress_cb(phase="recovering", provider_task_id=provider_task_id,
                    provider_status="恢复轮询中")
    if spec["provider"] == "ciyuan":
        res = poll_ciyuan_video(client, provider_task_id, out,
                                progress_cb=progress_cb)
        if res.get("cost_points") not in (None, ""):
            try:
                price = {**price, "cost": float(res["cost_points"])}
            except (TypeError, ValueError):
                pass
    elif spec["provider"] == "dashscope":
        headers = {"Authorization": f"Bearer {settings.dashscope_api_key}"}
        _poll_and_download(
            client, poll_url=f"{dashscope_host()}/api/v1/tasks/{provider_task_id}",
            headers=headers, out=out,
            extract_url=lambda d: ((d.get("output") or {}).get("task_status"),
                                   (d.get("output") or {}).get("video_url")),
            provider="百炼", progress_cb=progress_cb,
            provider_task_id=provider_task_id)
    elif spec["provider"] == "ark":
        headers = {"Authorization": f"Bearer {settings.ark_api_key}"}
        _poll_and_download(
            client,
            poll_url=f"{settings.ark_base_url.rstrip('/')}/contents/generations/tasks/{provider_task_id}",
            headers=headers, out=out,
            extract_url=lambda d: (d.get("status"),
                                   (d.get("content") or {}).get("video_url")),
            provider="火山方舟", progress_cb=progress_cb,
            provider_task_id=provider_task_id)
    else:
        raise ValueError(f"{spec['label']} 无平台任务恢复通道（状态不明，勿重新生成）")
    actual_model = (settings.ciyuanart_seedance_model
                    if spec["provider"] == "ciyuan" else spec["model_id"])
    entry = register_segment_version(p, ep, index, out, model=actual_model,
                                     cost=price["cost"], source="api",
                                     select=select_version)
    try:
        media._record_job(id=f"SEG-{index:02d}-v{version}-{int(time.time())}",
                          pid=p.root.name, ep=ep, shot=f"SEG-{index:02d}",
                          provider=model, model=actual_model,
                          seconds=seg["duration"],
                          price=price["unit_price_per_second"],
                          cost=price["cost"], status="succeeded", suite="api",
                          version=version, node_type="segment",
                          node_id=f"SEG-{index:02d}", task_file="",
                          params_json=json.dumps(
                              {"resolution": resolution, "recovered": True,
                               "provider_task_id": provider_task_id},
                              ensure_ascii=False),
                          output_path=str(out), created_at=time.time())
    except Exception:
        pass
    return {"index": index, "path": out.relative_to(p.root).as_posix(),
            "version": version, "cost": price["cost"], "entry": entry,
            "recovered": True}


def create_segment_muse_task(p, ep: str, index: int, *, instruction: str = "",
                             prompt_override=None) -> dict:
    """Muse 套单段：建视频任务进队列（巡检生成回写，≤6 段/批由巡检控制）。"""
    from . import nodes
    status = segments_status(p, ep)
    seg = next((s for s in status["segments"] if s["index"] == index), None)
    if not seg:
        raise ValueError(f"段{index} 不存在：还缺③段提示词，先去③生成段提示词")
    if prompt_override is None and _duplicate_block_reason(seg):
        raise ValueError(_duplicate_block_reason(seg)
                         .replace("已拦截不提交不扣费", "建任务已拦截"))
    if prompt_override is None and _duration_block_reason(seg):
        raise ValueError(_duration_block_reason(seg)
                         .replace("⑤已拦截不提交不扣费", "建任务已拦截"))
    if prompt_override is None and _duration_range_block_reason(seg):
        raise ValueError(_duration_range_block_reason(seg)
                         .replace("⑤已拦截不提交不扣费", "建任务已拦截"))
    if seg.get("ref_over_limit"):
        raise ValueError(
            f"段{index} 参考素材超限 {seg.get('ref_counts')}，上限 "
            f"{seg.get('ref_limits')}（图片≤10/视频≤5/音频≤5），"
            "建任务已拦截：回③拆段或减挂后再生成")
    if seg["missing"]:
        raise ValueError(f"段{index} 缺设定图 {seg['missing']}，先去④设定图补齐")
    if _apply_segment_prompt_override(p, ep, index, prompt_override,
                                      instruction, seg.get("prompt") or ""):
        status = segments_status(p, ep)
        seg = next((x for x in status["segments"] if x["index"] == index), None)
        if not seg or seg["missing"] or seg.get("ref_over_limit"):
            raise ValueError(f"段{index} 改后提示词缺图或参考素材超限，建任务已拦截")
    if _duplicate_block_reason(seg):
        raise ValueError(_duplicate_block_reason(seg)
                         .replace("已拦截不提交不扣费", "建任务已拦截"))
    if _duration_block_reason(seg):
        raise ValueError(_duration_block_reason(seg)
                         .replace("⑤已拦截不提交不扣费", "建任务已拦截"))
    if _duration_range_block_reason(seg):
        raise ValueError(_duration_range_block_reason(seg)
                         .replace("⑤已拦截不提交不扣费", "建任务已拦截"))
    from . import pd_looks as _looks
    prompt = _looks.rewrite_ref_numbers(seg.get("prompt_submit") or seg["prompt"], seg.get("refs") or [],
                                        word="图")
    prompt = prompt_with_negatives(prompt, status["negative"])
    refs = [{"path": r["path"], "role": "reference_image",
             "label": f"图{r['n']} {r['name']}{r.get('role_label') or ''}"}
            for r in seg.get("refs") or []]
    return nodes.generate(p, ep=ep, suite="muse", kind="video",
                          mode="reference_to_video", prompt=prompt,
                          node_type="segment", node_id=f"SEG-{index:02d}",
                          label=f"段{index} {seg['title']}",
                          params={"duration": int(platform_seconds("seedance-2.5", seg["duration"])),
                                  "user_instruction": instruction,
                                  "prompt_edited": prompt_override is not None,
                                  "segment_prompt": seg["prompt"]},
                          references=refs)


# ------------------------------------------------------------ 段视频下载命名/批量下载
def _safe_name_part(text: str, fallback: str = "", limit: int = 40) -> str:
    """文件名片段清洗：去非法字符，空白/分隔符折成下划线，限长。"""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", str(text or ""))
    name = re.sub(r"[\s·・｜|]+", "_", name).strip("._- ")
    name = re.sub(r"_+", "_", name)[:limit].strip("._- ")
    return name or fallback


def segment_download_name(ep: str, seg: dict, version: int,
                          ext: str = ".mp4", total: int = 0) -> str:
    """段视频下载名：EP001_段001_城市路口_路口救人_v1.mp4。

    段号补零到至少 3 位（总段数更宽时同宽），同文件夹按名称排序即播放顺序，
    方便下载后直接拖进剪辑软件按序排列。只改下载名，不改内部落盘名。
    """
    width = max(3, len(str(total or seg.get("index") or 0)))
    title = _safe_name_part(seg.get("title") or seg.get("scene") or "")
    ext = ext if ext.startswith(".") else f".{ext}"
    parts = [_safe_name_part(ep, "EP001"),
             f"段{int(seg.get('index') or 0):0{width}d}"]
    if title:
        parts.append(title)
    parts.append(f"v{int(version or 1)}")
    return "_".join(parts) + ext.lower()


def _project_title(p) -> str:
    try:
        cfg = json.loads(p.config_path.read_text(encoding="utf-8"))
        return str(cfg.get("title") or "")
    except Exception:
        return ""


def splice_download_name(p, ep: str = "EP001") -> str:
    """成片下载名：<项目名>_EP001_成片.mp4，与段文件区分。"""
    title = _safe_name_part(_project_title(p), _safe_name_part(p.root.name, "项目"))
    return f"{title}_{_safe_name_part(ep, 'EP001')}_成片.mp4"


def selected_download_plan(p, ep: str = "EP001") -> dict:
    """批量下载清单：已选定版且文件在的段（按段序）+ 缺选定版的段号。"""
    status = segments_status(p, ep)
    items, missing = [], []
    for s in status["segments"]:
        sel = next((v for v in s["versions"]
                    if v["version"] == s["selected"]), None)
        f = p.root / sel["path"] if sel else None
        if sel and f.is_file():
            items.append({"index": s["index"], "title": s["title"],
                          "duration": s["duration"], "version": sel["version"],
                          "path": sel["path"], "file": f,
                          "download_name": sel["download_name"]})
        else:
            missing.append(s["index"])
    return {"items": items, "missing": missing,
            "total": len(status["segments"])}


def build_selected_zip(p, ep: str = "EP001") -> tuple[Path, str, dict]:
    """打包全部已选定版段视频为 zip（顺序命名 + 顺序清单.txt）。

    视频已压缩，zip 用 STORED 不再压；逐文件写入不全读进内存，
    临时文件由调用方在响应结束后清理。无选定版明确报错。
    """
    plan = selected_download_plan(p, ep)
    if not plan["total"]:
        raise ValueError("还缺③段提示词：先去③生成段提示词，再下载段视频")
    if not plan["items"]:
        raise ValueError("还没有选定版视频：先在⑤视频生成生成并选定版本，"
                         "再批量下载")
    title = _safe_name_part(_project_title(p), _safe_name_part(p.root.name, "项目"))
    zip_name = f"{title}_{_safe_name_part(ep, 'EP001')}_段视频_选定版.zip"
    lines = [f"{title} {ep} 段视频顺序清单（选定版）",
             f"共 {plan['total']} 段，本包 {len(plan['items'])} 段"
             + (f"，缺选定版段：{plan['missing']}" if plan["missing"] else ""),
             "按文件名排序即播放顺序。", "",
             "段号\t场景/标题\t时长(秒)\t版本\t文件名"]
    for it in plan["items"]:
        lines.append(f"{it['index']}\t{it['title']}\t{it['duration']}"
                     f"\tv{it['version']}\t{it['download_name']}")
    with tempfile.NamedTemporaryFile(
            prefix="aivideo-segs-", suffix=".zip", delete=False) as fh:
        tmp_path = Path(fh.name)
    try:
        with zipfile.ZipFile(tmp_path, "w",
                             compression=zipfile.ZIP_STORED) as zf:
            zf.writestr("顺序清单.txt",
                        ("\n".join(lines) + "\n").encode("utf-8-sig"))
            for it in plan["items"]:
                zf.write(it["file"], arcname=it["download_name"])
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return tmp_path, zip_name, plan


def build_assets_zip(p, ep: str = "EP001") -> tuple[Path, str, dict]:
    """打包④全部已就绪设定图为 zip（zip 内文件名=卡片显示文件名）。

    附清单.txt（文件名/类别/名称/引用段 + 缺图名单）；缺图不进包。
    无已就绪图明确报错。临时文件由调用方在响应结束后清理。
    """
    status = assets_status(p, ep)
    kind_label = {"character": "人物", "scene": "场景首帧", "prop": "道具",
                  "product": "产品图（原图）", "product_use": "产品使用图"}
    items, missing, seen = [], [], set()
    for a in status["assets"]:
        f = p.root / a["path"] if a.get("path") else None
        if a.get("exists") and f is not None and f.is_file():
            if a["file"] not in seen:  # 同名多卡只打包一份
                seen.add(a["file"])
                items.append({"file": f, "name": a["file"],
                              "kind": kind_label.get(a.get("kind"), a.get("kind") or ""),
                              "label": a.get("group") or a.get("name") or "",
                              "segments": a.get("segments") or []})
        else:
            missing.append(a["file"])
    if not items:
        raise ValueError("还没有已就绪设定图：先在④生成或上传设定图，"
                         "再批量下载")
    title = _safe_name_part(_project_title(p), _safe_name_part(p.root.name, "项目"))
    zip_name = f"{title}_{_safe_name_part(ep, 'EP001')}_设定图.zip"
    lines = [f"{title} {ep} 设定图清单",
             f"共 {len(status['assets'])} 张，本包 {len(items)} 张"
             + (f"，缺图未打包：{'、'.join(missing)}" if missing else ""),
             "zip 内文件名与④卡片显示文件名一致，可按同名批量上传回项目。",
             "", "文件名\t类别\t名称\t引用段"]
    for it in items:
        lines.append(f"{it['name']}\t{it['kind']}\t{it['label']}\t"
                     + "、".join(str(s) for s in it["segments"]))
    with tempfile.NamedTemporaryFile(
            prefix="aivideo-assets-", suffix=".zip", delete=False) as fh:
        tmp_path = Path(fh.name)
    try:
        with zipfile.ZipFile(tmp_path, "w",
                             compression=zipfile.ZIP_STORED) as zf:
            zf.writestr("清单.txt",
                        ("\n".join(lines) + "\n").encode("utf-8-sig"))
            for it in items:
                zf.write(it["file"], arcname=it["name"])
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    plan = {"items": [it["name"] for it in items], "missing": missing,
            "total": len(status["assets"])}
    return tmp_path, zip_name, plan


def splice_segments(p, ep: str = "EP001", *, runner=None) -> dict:
    """按段序拼接选定版成片（统一转码归一化画幅，缺段报错不拼残片）。"""
    from . import nodes
    run = runner or _run
    status = segments_status(p, ep)
    if not status["segments"]:
        raise ValueError("还缺③段提示词：先去③生成段提示词，再拼接成片")
    clips = []
    for s in status["segments"]:
        sel = next((v for v in s["versions"] if v["version"] == s["selected"]), None)
        if not sel:
            raise ValueError(f"段{s['index']} 还没有选定版视频：先在⑤视频生成生成并选版，再拼接")
        f = p.root / sel["path"]
        if not f.is_file():
            raise ValueError(f"段{s['index']} 选定版文件不存在: {sel['path']}")
        clips.append(f)
    aspect = nodes.project_aspect(p)
    w, h = (720, 1280) if aspect == "9:16" else (1280, 720)
    out_dir = p.ep_dir(ep) / "制作成果" / "成片"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{p.root.name}_{ep}_成片.mp4"
    inputs: list[str] = []
    filters = []
    for i, c in enumerate(clips):
        inputs += ["-i", str(c)]
        filters.append(
            f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps=30,format=yuv420p[v{i}];"
            f"[{i}:a]aresample=48000[a{i}]")
    concat = "".join(f"[v{i}][a{i}]" for i in range(len(clips)))
    filters.append(f"{concat}concat=n={len(clips)}:v=1:a=1[v][a]")
    r = run([_ffmpeg_bin("ffmpeg"), "-y", *inputs,
             "-filter_complex", ";".join(filters),
             "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-c:a", "aac",
             str(out)], timeout=1800)
    if r.returncode != 0 or not out.is_file():
        raise ValueError(f"拼接失败: {(r.stderr or '')[-400:]}")
    return {"path": out.relative_to(p.root).as_posix(), "segments": len(clips),
            "size": out.stat().st_size}
