"""媒体适配层（M0-0.5 起）：分镜条目 → 任务单 → 子进程调视频适配器。

职责与计费纪律：
- 提交 / 轮询 / 下载全部由适配器完成（minimax-h3 走 vendor/provider_adapters.py，
  wan3 走 app/wan3_adapter.py）：它们在远端任务号生成后、开始轮询前原子写入
  handle_path（{"provider_job_id": ...}），断电可用 collect_provider_job_id
  只查询下载、绝不重新提交——计费只发生在提交那一刻。
- 本模块只做：分镜解析 → job 组装 → SQLite 任务落库（= 成本流水）→ 子进程调用 → 产物归位。
- 真正发请求必须显式 confirm（闸门在 main.py 的 /produce/run 与 CLI 的 --confirm）。
"""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from . import key_pool, provider_errors, styles
from .pricing import (IMAGE_PRICE, MEDIA_PRICE_PER_SECOND, MEDIA_WAN3_PRICE,
                      SPEECH_PRICE_PER_1K, media_price_for)
from .config import settings
from .project import Project

_ADAPTER = settings.skills_root / "short-drama-produce" / "scripts" / "provider_adapters.py"
_WAN3_ADAPTER = Path(__file__).resolve().parent / "wan3_adapter.py"
_DB_PATH = settings.app_data_dir / "media.db"
_DB_LOCK = threading.Lock()          # SQLite 跨线程写保护
_ADAPTER_TIMEOUT = 2100              # 子进程上限须大于适配器自身轮询上限（默认 1800s）

# 单价表统一在 pricing.py（第5c步）；此处 re-export 同一对象保持旧引用。
PRICE_PER_SECOND = MEDIA_PRICE_PER_SECOND
_WAN3_PRICE = MEDIA_WAN3_PRICE
PROVIDERS = {"minimax-h3", "wan3"}

# 2.0 第二期：供应商能力矩阵（前端灰化与后端校验共用；未确认能力不承诺）
# wan3: 文生/首帧/多参考图/首尾帧均已由适配器支持；minimax-h3: 仅文生/首帧确认。
VIDEO_CAPABILITIES = {
    "wan3": {"text_to_video": True, "first_frame": True, "reference_image": True,
             "first_last_frame": True, "dialogue_voice": False},
    "minimax-h3": {"text_to_video": True, "first_frame": True, "reference_image": False,
                   "first_last_frame": False, "dialogue_voice": False},
}
IMAGE_PROVIDERS = {
    "minimax": {"models": ["image-01-live"], "reference_image": False},
    # 参考图生图（第四期核实）：硅基流动 FLUX.1-Kontext-dev 支持 image 入参改图；
    # Kolors/schnell/Z-Image 仅文生图，MiniMax image-01-live 未确认参考图，均灰化。
    "siliconflow": {"models": ["Kwai-Kolors/Kolors", "black-forest-labs/FLUX.1-schnell",
                               "Tongyi-MAI/Z-Image-Turbo", "black-forest-labs/FLUX.1-dev",
                               "black-forest-labs/FLUX.1-Kontext-dev"],
                    "reference_image": True,
                    "reference_models": ["black-forest-labs/FLUX.1-Kontext-dev"]},
    # 火山方舟 Seedream-5.0-flash：文生图 + 参考图生图（最多 10 张参考图，官方文档 2026-12-14 核实）
    "volcengine": {"models": ["doubao-seedream-5-0-flash-260915"],
                   "reference_image": True,
                   "reference_models": ["doubao-seedream-5-0-flash-260915"]},
}
SPEECH_PROVIDERS = {
    "minimax": {"models": ["speech-2.8-hd"], "voices": ["male-qn-qingse"]},
    "siliconflow": {"models": ["FunAudioLLM/CosyVoice2-0.5B", "IndexTeam/IndexTTS-2",
                               "fishaudio/fish-speech-1.5"],
                    "voices": ["FunAudioLLM/CosyVoice2-0.5B:alex",
                               "FunAudioLLM/CosyVoice2-0.5B:anna",
                               "FunAudioLLM/CosyVoice2-0.5B:bella"]},
}
# IMAGE_PRICE / SPEECH_PRICE_PER_1K 已迁 pricing.py，顶部 import re-export。

def default_image_provider(provider: str | None = None) -> str:
    """通用生图默认通道：显式指定优先；未指定默认火山 Seedream
    （2026-12-16 统一，旧默认 MiniMax image-01-live 偏动漫风）。
    火山 key 未配置时仍返回 volcengine，由调用方明确报错提示填
    ARK_API_KEY，不静默回落 MiniMax。"""
    return (provider or settings.image_provider or "volcengine").strip().lower()


def image_model_for(provider: str | None = None) -> str:
    prov = default_image_provider(provider)
    return (settings.siliconflow_image_model if prov == "siliconflow"
            else settings.seedream_image_model if prov == "volcengine"
            else settings.minimax_image_model)


def image_channels(account: str | None = None) -> list[dict]:
    """④设定图生图通道清单（确认框下拉数据源）：Muse ¥0 + 已注册
    付费通道，带单价/是否已配置 key/是否支持参考图。前端据此灰化
    未配置通道、切换时联动费用；后端生成前再校验，不信任前端。
    account 给定时 Seedream configured 按该账号（项目主人）key 池指派
    判断：全局空但已指派不灰化，回落关且未指派灰化。"""
    from . import key_pool as _kp
    _ark_ready = (_kp.configured(account, "ark", settings.ark_api_key)
                  if account is not None
                  else settings.volcengine_image_configured)
    def ch(value, provider, model, label, configured, reference, note):
        return {"value": value, "provider": provider, "model": model,
                "label": label, "price": IMAGE_PRICE.get(model, 0),
                "configured": bool(configured),
                "reference_image": bool(reference), "note": note}
    return [
        ch(f"volcengine|{settings.seedream_image_model}", "volcengine",
           settings.seedream_image_model, "火山 Seedream-5.0-flash",
           _ark_ready, True,
           "同步生成，支持参考图保脸/保包装"),
        ch("muse", "muse", "", "Muse 队列", True, True,
           "¥0 建队列任务，巡检生成回写后确认登记"),
        ch(f"minimax|{settings.minimax_image_model}", "minimax",
           settings.minimax_image_model, "MiniMax Image",
           settings.minimax_image_configured, False,
           "同步生成；未确认参考图能力，带参考图的设定图不可选"),
        ch("siliconflow|Kwai-Kolors/Kolors", "siliconflow",
           "Kwai-Kolors/Kolors", "硅基流动 Kolors",
           bool(settings.siliconflow_api_key), False,
           "同步生成；仅文生图，带参考图的设定图不可选"),
        ch("siliconflow|black-forest-labs/FLUX.1-Kontext-dev", "siliconflow",
           "black-forest-labs/FLUX.1-Kontext-dev",
           "硅基流动 FLUX.1-Kontext-dev",
           bool(settings.siliconflow_api_key), True,
           "同步生成，支持参考图改图"),
    ]


def validate_image_channel(provider: str | None,
                           model: str | None) -> tuple[str, str]:
    """校验生图通道选择：provider 必须是已注册通道，model 必须是
    该通道注册模型（未传 model 用通道默认模型）。返回 (provider, model)。"""
    prov = default_image_provider(provider)
    if prov not in IMAGE_PROVIDERS:
        raise ValueError(
            f"未知生图供应商: {prov}（可用: volcengine/siliconflow/minimax）")
    mdl = (model or image_model_for(prov)).strip()
    if mdl not in IMAGE_PROVIDERS[prov]["models"]:
        raise ValueError(
            f"模型 {mdl} 不在 {prov} 注册清单里"
            f"（可用: {', '.join(IMAGE_PROVIDERS[prov]['models'])}）")
    return prov, mdl


def capabilities(account: str | None = None) -> dict:
    """供应商/模型能力与默认选择（前端下拉与灰化的数据源）。"""
    return {"video": VIDEO_CAPABILITIES, "video_provider": active_provider(),
            "image": IMAGE_PROVIDERS, "image_provider": default_image_provider(),
            "image_model": image_model_for(),
            "image_channels": image_channels(account),
            "speech": SPEECH_PROVIDERS, "speech_provider": settings.speech_provider,
            "speech_model": (settings.siliconflow_speech_model if settings.speech_provider == "siliconflow"
                             else settings.minimax_speech_model),
            "image_price": IMAGE_PRICE, "speech_price_per_1k": SPEECH_PRICE_PER_1K}


def active_provider(provider: str | None = None) -> str:
    provider = provider or settings.video_provider
    return provider if provider in PROVIDERS else "minimax-h3"


def provider_ready(provider: str | None = None) -> bool:
    p = provider or active_provider()
    if p == "wan3":
        return bool(settings.wan3_configured)
    return bool(settings.minimax_configured and settings.minimax_video_model)


def active_model(provider: str | None = None) -> str:
    p = active_provider(provider)
    return settings.wan3_model.strip() if p == "wan3" else (settings.minimax_video_model or "").strip()


def _adapter_cmd(provider: str) -> tuple[str, ...]:
    """返回 (解释器, 脚本路径, provider 参数)；wan3 是独立脚本，不需要额外参数。"""
    script = _WAN3_ADAPTER if provider == "wan3" else _ADAPTER
    return (sys.executable, str(script)) + (() if provider == "wan3" else (provider,))


def available_resolutions(provider: str | None = None) -> list[str]:
    p = provider or active_provider()
    if p == "wan3":
        return ["480P", "720P", "1080P"]
    raw = settings.minimax_video_resolutions or "480P,720P,768P,2K"
    return [x.strip().upper() for x in raw.split(",") if x.strip()]

# 分镜解析：按 "^## " 切块后，块首行即 "SHOT-xxx · 标题"；「- 字段：值」行 / ### 首帧提示词 下的 > 引用行
_SHOT_HEAD = re.compile(r"^(SHOT-[\w-]+)\s*·\s*(.+)$")
_REF_BIND = re.compile(r"(REF-[A-Z0-9][A-Z0-9-]*)（顺序：\d+）·\s*([^\s（《]+\.(?:png|jpe?g|webp))")
_REF_TOKEN = re.compile(r"(?<![\w/.-])REF-[A-Z0-9][A-Z0-9-]*")  # 路径文件名里的 REF- 不算绑定
_IMG_PATH = re.compile(r"[^\s；;｜|）》\"'，。、：:·《（`]+?\.(?:png|jpe?g|webp)", re.I)
_REF_ROLE = {"CHAR": "character", "SCENE": "scene", "PROP": "prop", "PROD": "product"}


def _parse_ref_bindings(ref_line: str) -> list[dict]:
    """解析「输入参考图」行的全部 REF 绑定（新旧格式都认，多 REF 不丢）。

    旧：REF-CHAR-01（顺序：1）· 设定集/.../x.png《名》
    新：REF-SCENE-04（用途：起始帧，控制：…）｜照片：输入/实景/x.jpg
    无「照片：」字段时，取该 REF 段内出现的图片路径。返回 [{ref,path,role[,usage]}]。
    """
    line = ref_line or ""
    tokens = list(_REF_TOKEN.finditer(line))
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(ref: str, path: str, seg: str) -> None:
        path = (path or "").strip().strip("`'\"，。；;｜|）》").lstrip("·-—")
        if not path or (ref, path) in seen:
            return
        seen.add((ref, path))
        entry = {"ref": ref, "path": path,
                 "role": _REF_ROLE.get(ref.split("-")[1] if ref.count("-") >= 2 else "",
                                       "scene" if not ref else "reference_image")}
        usage_m = re.search(r"用途[：:]\s*([^，,；;）]+)", seg)
        if usage_m and any(k in usage_m.group(1) for k in ("起始帧", "首帧")):
            entry["usage"] = "first_frame"
        out.append(entry)

    for i, tok in enumerate(tokens):
        seg = line[tok.start():(tokens[i + 1].start() if i + 1 < len(tokens) else len(line))]
        photo_m = re.search(r"照片[：:]\s*`?(" + _IMG_PATH.pattern + ")", seg, re.I)
        old_m = _REF_BIND.search(seg)
        any_m = _IMG_PATH.search(seg)
        path = (photo_m.group(1) if photo_m else
                old_m.group(2) if old_m else
                any_m.group(0) if any_m else "")
        add(tok.group(0), path, seg)
    if not out:  # 无 REF 编号但行内写了照片路径：仍绑定，避免实景镜被当文生
        photo_m = re.search(r"照片[：:]\s*`?(" + _IMG_PATH.pattern + ")", line, re.I)
        if photo_m:
            add("", photo_m.group(1), line)
    return out
_REF_PENDING_MARK = "待补参考图"
# 从输入参考图行末的「（...）」里抽出 控制 / 不得控制 段（adapter 的 reference_bindings 会拼进 prompt）
_CONTROL_PATTERN = re.compile(r"控制：(.+?)(?:；不得控制：|）)")
_AVOID_PATTERN = re.compile(r"不得控制：(.+?)）")


def _field(body: str, key: str) -> str:
    """取「- 键：值」/「- **键**：值」/「- __键__：值」行的值；缺失返回空串。"""
    # Markdown 允许 **加粗** / *斜体* / __加粗__ / _斜体_；四种包裹都能吃。
    bare = re.escape(key)
    pattern = re.compile(
        rf"^- (?:\*\*|\*|__|_)?{bare}(?:\*\*|\*|__|_)?[：:]\s*(.*)$", re.M
    )
    m = pattern.search(body)
    return (m.group(1) or "").strip() if m else ""


class MediaError(RuntimeError):
    """媒体任务失败；submitted 标记远端请求是否已发出（已发出 = 已计费，走 collect 找回）；
    balance 标记余额/欠费错误（充值前重试无效，批量生成应立即停批）。"""

    def __init__(self, message: str, *, submitted: bool = False,
                 balance: bool = False, download_failed: bool = False,
                 job_id: str = ""):
        super().__init__(message)
        self.submitted = submitted
        self.balance = balance
        # download_failed：图片已生成（已扣费）只是下载落盘失败，
        # result_url 已落库，可重新下载，绝不能当生成失败重生重复扣费
        self.download_failed = download_failed
        self.job_id = job_id


def _balance_media_error(provider: str, raw: object,
                         status: int | None = None) -> MediaError | None:
    msg = provider_errors.friendly_error(provider, raw, status)
    return MediaError(msg, balance=True) if msg else None


@dataclass
class ShotPlan:
    """一镜的生产计划（解析自 分镜.md）。"""
    shot: str
    title: str
    duration: int                      # 整数秒（软门禁已保证 4–15）
    move: str                          # 运镜
    start: str                         # 起点画面
    action: str                        # 动作推进
    end: str                           # 终点画面
    first_frame_prompt: str            # ### 首帧提示词（英文，用于出图；M1-1.8 图像步用）
    ref_path: str | None = None        # 绑定的实景照片（项目相对路径）；None = 非实景镜或未绑定
    ref_pending: bool = False          # True = 分镜写的是「待补参考图」（实景镜缺照片）
    control_text: str = ""             # 分镜输入参考图里的「控制：...」段
    avoid_text: str = ""               # 分镜输入参考图里的「不得控制：...」段
    refs: list = None                  # 2.0: [{ref,path,role}] 多参考图（角色/场景/道具/商品/实景）
    chain_prev: str = ""               # 2.0 尾帧接力：上一镜 SHOT id（分镜「连续」字段）
    continuous_with_prev: bool = False  # 连贯画面：首帧必须用上一段选定版尾帧，优先于场景登记图
    dialogue_voice: bool = True        # 2.0 台词声音开关（分镜「台词声音：关」）
    ref_line: str = ""                 # 输入参考图原行（待补锚点名解析用）
    motion_prompt: str = ""            # 视频提示词.md MOTION 可复制提示词（重跑后以此为准）

    @property
    def video_prompt(self) -> str:
        """视频生成 prompt：锚定首帧后描述运动。中文运动段落，H3 支持中文提示词。"""
        if self.motion_prompt:
            return self.motion_prompt
        parts = []
        if self.move:
            parts.append(f"镜头运动：{self.move.rstrip('。')}")
        parts.extend(p.rstrip("。") for p in (self.start, self.action, self.end) if p)
        return "。".join(parts) + "。"


def motion_prompts(ep_dir: Path) -> dict:
    """解析 视频提示词.md：MOTION 条目「- 分镜：SHOT-*」+ ### 可复制提示词 > 引用 → {shot: prompt}。"""
    f = ep_dir / "视频提示词.md"
    if not f.is_file():
        return {}
    out = {}
    for block in re.split(r"^#{2,3} (?=MOTION-)", f.read_text(encoding="utf-8"), flags=re.M)[1:]:
        if "MOTION-" not in block.split("\n", 1)[0]:
            continue
        shot = _field(block, "分镜")
        if not shot:
            m = re.search(r"SHOT-[\w-]+", block)
            shot = m.group(0) if m else ""
        pm = re.search(r"### 可复制提示词\s*\n+((?:>.*(?:\n|$))+)", block)
        if not pm:
            pm = re.search(r"((?:^>.*(?:\n|$))+)", block, flags=re.M)
        prompt = "\n".join(ln.lstrip("> ").strip()
                            for ln in (pm.group(1).splitlines() if pm else [])).strip()
        if shot and prompt:
            out[shot.strip()] = prompt
    return out


def _parse_continuity(body: str) -> tuple[str, bool]:
    """解析连贯标注：- 连续：SHOT-* / - continuous_with_prev: true / - 连贯：是（同场景连续动作）。

    返回 (chain_prev, continuous_with_prev)。明确写否/换场景/不连续 → ("", False)；
    只写是/连续但没写上一镜号 → ("", True)，由 parse_shots 按顺序补上一镜。
    """
    raw = ""
    for key in ("continuous_with_prev", "连续", "连贯", "是否连贯", "与上一镜连贯"):
        raw = _field(body, key)
        if raw:
            break
    if not raw:
        return "", False
    low = raw.strip().lower()
    if any(k in low for k in ("否", "false", "no", "不连续", "不连贯", "换场景", "切场景", "独立")):
        return "", False
    m = re.search(r"SHOT-[\w-]+", raw)
    if m:
        return m.group(0), True
    if any(k in low for k in ("true", "yes", "是", "连续", "连贯", "接上一", "同场景连续")):
        return "", True
    return "", False


def parse_shots(ep_dir: Path) -> list[ShotPlan]:
    """把 分镜.md 解析成 ShotPlan 列表（不含「整集汇总」等非 SHOT 段）。"""
    board = ep_dir / "分镜.md"
    if not board.exists():
        raise MediaError("分镜.md 不存在，请先跑过分镜阶段")
    text = board.read_text(encoding="utf-8")
    motions = motion_prompts(ep_dir)
    plans: list[ShotPlan] = []
    parts = re.split(r"^## ", text, flags=re.M)
    for block in parts[1:]:
        m = _SHOT_HEAD.match(block.split("\n", 1)[0])
        if not m:
            continue
        body = block.split("\n", 1)[1] if "\n" in block else ""
        ref_line = _field(body, "输入参考图")
        refs = _parse_ref_bindings(ref_line)
        # ref_path = 实景/首帧绑定优先（场景登记图），否则第一条绑定
        ref_hit = next((r for r in refs if r.get("usage") == "first_frame"
                        or r["role"] == "scene" or r["path"].startswith("输入/实景/")),
                       refs[0] if refs else None)
        duration_m = re.search(r"([\d.]+)", _field(body, "时长"))
        duration = int(float(duration_m.group(1))) if duration_m else 0
        prompt_m = re.search(r"### 首帧提示词\s*\n+((?:>.*(?:\n|$))+)", block)
        first_frame = "\n".join(
            ln.lstrip("> ").strip() for ln in (prompt_m.group(1).splitlines() if prompt_m else [])
        ).strip()
        chain_prev, continuous = _parse_continuity(body)
        control_m = _CONTROL_PATTERN.search(ref_line)
        avoid_m = _AVOID_PATTERN.search(ref_line)
        plans.append(ShotPlan(
            shot=m.group(1).strip(),
            title=m.group(2).strip(),
            duration=duration,
            move=_field(body, "运镜"),
            start=_field(body, "起点"),
            action=_field(body, "动作"),
            end=_field(body, "终点"),
            first_frame_prompt=first_frame,
            ref_path=ref_hit["path"] if ref_hit else None,
            refs=refs,
            chain_prev=chain_prev,
            continuous_with_prev=continuous,
            dialogue_voice=_field(body, "台词声音").strip() not in ("关", "否", "off", "false"),
            ref_pending=_REF_PENDING_MARK in ref_line,   # 写了「待补参考图」= 实景镜缺照片，禁止生产
            control_text=control_m.group(1).strip() if control_m else "",
            avoid_text=avoid_m.group(1).strip() if avoid_m else "",
            ref_line=ref_line,
            motion_prompt=motions.get(m.group(1).strip(), ""),
        ))
    for i, pl in enumerate(plans):
        if pl.continuous_with_prev and not pl.chain_prev and i > 0:
            pl.chain_prev = plans[i - 1].shot
    return plans


def price_for(model: str, resolution: str | None = None) -> float:
    """模型 → 单价（元/秒）；Wan3 按分辨率计价，未登记模型按 0 计并在预览里如实显示「单价未知」。"""
    return media_price_for(model, resolution, settings.produce_resolution)


# ---- SQLite 任务库（= 任务表 + 成本流水）----

_DDL = """
CREATE TABLE IF NOT EXISTS media_jobs (
  id TEXT PRIMARY KEY,          -- run_id
  pid TEXT NOT NULL, ep TEXT NOT NULL, shot TEXT NOT NULL,
  provider TEXT NOT NULL, model TEXT, resolution TEXT, seconds INTEGER, price REAL, cost REAL,
  status TEXT NOT NULL,         -- pending / succeeded / failed / collected
  provider_job_id TEXT,         -- 远端任务号（断电由此 collect 找回，不重投）
  handle_path TEXT, output_path TEXT, error TEXT,
  created_at REAL NOT NULL, updated_at REAL NOT NULL
);
"""


def _db() -> sqlite3.Connection:
    settings.app_data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(_DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


# 2.0 第0期：media_jobs 扩展字段（双套/版本/节点）；旧库幂等迁移，旧记录默认值 suite=api、version=1
_NEW_COLS = {
    "suite": "TEXT NOT NULL DEFAULT 'api'",
    "version": "INTEGER NOT NULL DEFAULT 1",
    "selected": "INTEGER NOT NULL DEFAULT 0",
    "node_type": "TEXT",
    "node_id": "TEXT",
    "task_file": "TEXT",
    "params_json": "TEXT",
    "result_url": "TEXT",  # 生图成功返回的图片URL（下载失败时靠它重新下载）
    "account": "TEXT",     # 项目主人账号（key池批1账本归属；旧行 NULL）
    "key_label": "TEXT",   # 实际用哪把key的标签/global（旧行 NULL）
}


def _ensure_schema(conn) -> None:
    conn.execute(_DDL)
    have = {r[1] for r in conn.execute("PRAGMA table_info(media_jobs)")}
    for col, decl in _NEW_COLS.items():
        if col not in have:
            conn.execute(f"ALTER TABLE media_jobs ADD COLUMN {col} {decl}")


def versioned_output_path(out_dir: Path, node_id: str, ext: str) -> tuple[Path, int]:
    """产物版本命名 <节点ID>_v<N>.<ext>；旧同名 <节点ID>.<ext> 视为 v1 不动，新产物从 v2 起。"""
    ext = ext if ext.startswith(".") else f".{ext}"
    out_dir.mkdir(parents=True, exist_ok=True)
    versions = [1] if (out_dir / f"{node_id}{ext}").exists() else []
    for f in out_dir.glob(f"{node_id}_v*{ext}"):
        m = re.fullmatch(rf"{re.escape(node_id)}_v(\d+){re.escape(ext)}", f.name)
        if m:
            versions.append(int(m.group(1)))
    v = max(versions, default=0) + 1
    return out_dir / f"{node_id}_v{v}{ext}", v


def init_db() -> None:
    with _DB_LOCK, _db() as conn:
        _ensure_schema(conn)


def _record_job(**kw) -> None:
    kw.setdefault("updated_at", kw.get("created_at", time.time()))
    kw.setdefault("suite", "api")
    kw.setdefault("version", 1)
    kw.setdefault("selected", 0)
    cols = ", ".join(kw)
    ph = ", ".join("?" for _ in kw)
    with _DB_LOCK, _db() as conn:
        _ensure_schema(conn)
        conn.execute(f"INSERT INTO media_jobs ({cols}) VALUES ({ph})", tuple(kw.values()))


def _update_job(jid: str, **kw) -> None:
    kw["updated_at"] = time.time()
    sets = ", ".join(f"{k}=?" for k in kw)
    with _DB_LOCK, _db() as conn:
        _ensure_schema(conn)
        conn.execute(f"UPDATE media_jobs SET {sets} WHERE id=?", (*kw.values(), jid))


def list_jobs(pid: str | None = None) -> list[dict]:
    with _DB_LOCK, _db() as conn:
        if pid:
            rows = conn.execute("SELECT * FROM media_jobs WHERE pid=? ORDER BY created_at DESC", (pid,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM media_jobs ORDER BY created_at DESC").fetchall()
    return [dict(r) for r in rows]


def get_job(jid: str) -> dict | None:
    with _DB_LOCK, _db() as conn:
        _ensure_schema(conn)
        row = conn.execute("SELECT * FROM media_jobs WHERE id=?", (jid,)).fetchone()
    return dict(row) if row else None


# ---- 生图结果下载：URL 先落库 + 退避重试 + 失败保留可重新下载 ----
# 根因（2026-12-18 实测）：Seedream 已生成并扣费、返回签名URL后，
# 单次下载遇 SSL EOF 直接标 failed，URL 没保存，用户点重试生成
# 会再调一次生图重复扣费。下载与生成必须分开记状态。
_DOWNLOAD_ATTEMPTS = 4
_DOWNLOAD_BACKOFF = (1, 2, 4)  # 秒；测试可 monkeypatch 为 (0,0,0)


def _sanitize_download_error(e: object) -> str:
    """错误信息去掉签名URL（凭证类参数不进日志/页面/账本）。"""
    return re.sub(r"https?://\S+", "<图片URL已保存>", str(e))[:300]


def _download_image_bytes(url: str, *, timeout: int = 60) -> bytes:
    import requests
    last = None
    for i in range(_DOWNLOAD_ATTEMPTS):
        try:
            rd = requests.get(url, timeout=timeout)
            rd.raise_for_status()
            if not rd.content:
                raise MediaError("下载到的图片为空")
            return rd.content
        except Exception as e:  # noqa: BLE001 网络抖动退避重试
            last = e
            if i < len(_DOWNLOAD_BACKOFF):
                time.sleep(_DOWNLOAD_BACKOFF[i])
    raise last


def _finish_image_download(run_id: str, url: str, out_path: Path,
                           label: str, *, timeout: int = 60,
                           provider_job_id: str = "") -> dict:
    """生成成功后收尾：先持久化URL再下载；下载失败标
    download_failed（区别于生成失败）并保留URL供重新下载。"""
    _update_job(run_id, status="pending", result_url=url,
                provider_job_id=provider_job_id or None, error=None)
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(_download_image_bytes(url, timeout=timeout))
    except Exception as e:  # noqa: BLE001
        err = _sanitize_download_error(e)
        _update_job(run_id, status="download_failed",
                    error=f"已生成待下载，下载失败: {err}")
        raise MediaError(
            f"{label}已生成但下载失败（已扣费，图片URL已保存，"
            f"24小时内点「重新下载」即可，不重新生成不重复扣费）: {err}",
            submitted=True, download_failed=True, job_id=run_id)
    _update_job(run_id, status="succeeded", output_path=str(out_path),
                error=None)
    return get_job(run_id)


def redownload_image_job(job_id: str) -> dict:
    """按已保存URL重新下载已生成的图片：零生成调用、不重复扣费。"""
    job = get_job(job_id)
    if not job:
        raise MediaError(f"生图任务不存在: {job_id}")
    url = (job.get("result_url") or "").strip()
    if not url:
        # 旧版本下载失败只把签名URL写进了 error 文本，尝试回收
        m = re.search(r"https?://\S+", job.get("error") or "")
        url = m.group(0).rstrip(chr(39)+chr(34)+')') if m else ''
    if not url:
        raise MediaError("该任务没有保存图片URL（可能已过期或旧记录），"
                         "无法重新下载；确认后再重新生成")
    out_path = Path(job["output_path"])
    return _finish_image_download(job_id, url, out_path, "图片",
                                  timeout=60,
                                  provider_job_id=job.get("provider_job_id") or "")


def latest_download_failed(pid: str, ep: str = "EP001") -> dict:
    """每 node_id 最新一条生图记录若为 download_failed 则返回
    {node_id: job}，供④卡片显示「已生成待下载/重新下载」。"""
    out: dict[str, dict] = {}
    seen: set[str] = set()
    for j in list_jobs(pid):  # 新→旧
        if j.get("ep") != ep or not str(j.get("provider") or "").endswith("-image"):
            continue
        node = j.get("node_id") or j.get("shot") or ""
        if not node or node in seen:
            continue
        seen.add(node)
        if j.get("status") == "download_failed" or (
                j.get("status") == "failed"
                and "下载失败" in (j.get("error") or "")
                and "http" in (j.get("error") or "")):
            # 旧版本下载失败标 failed 且签名URL在 error 里，
            # 同样视为已生成待下载，可重新下载找回不重复扣费
            out[node] = j
    return out


# ---- job 组装与运行 ----

def _anchor_core(name: str) -> str:
    """锚点名归一：去掉设定图/锚点图等后缀与括号补充，便于与资产登记名匹配。"""
    s = re.sub(r"（[^）]*）", "", name or "").strip()
    for suf in ("特写设定图", "设定图", "锚点图", "造型图", "道具图", "表情组", "面部特写", "三视图", "图"):
        if s.endswith(suf) and len(s) > len(suf):
            s = s[:-len(suf)]
            break
    return s.strip()


_PRODUCT_IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def product_images(project_root) -> list[str]:
    """用户在「商品图+卖点」步上传的商品原图（项目相对路径，排序稳定）。

    带货视频的商品包装必须用原图作参考，不许 AI 重画（包装文字/版式必漂移）。
    """
    d = Path(project_root) / "输入" / "商品图"
    if not d.is_dir():
        return []
    return [f"输入/商品图/{f.name}" for f in sorted(d.iterdir())
            if f.is_file() and f.suffix.lower() in _PRODUCT_IMG_EXTS]


def is_product_packaging_anchor(name: str) -> bool:
    """锚点名是否指商品包装本体（单片/单件内容物不算，仍需单独出图）。"""
    s = name or ""
    if "单片" in s or "单件" in s:
        return False
    return any(k in s for k in ("包装", "商品", "产品"))


def registered_anchor_refs(project_root, plan: ShotPlan) -> tuple[list[dict], list[str]]:
    """待补参考图《锚点名》→ 设定集 assets.json 已登记且文件存在的资产。

    返回 (已满足 [{name,path,ref,category}], 仍缺 [锚点名])。锚点图回写确认登记后，
    分镜文档无需改写，生产就绪判定即自动解除缺图。
    """
    if not plan.ref_pending:
        return [], []
    names = re.findall(r"《([^》]+)》", plan.ref_line or "")
    if not names:
        return [], ["待补参考图"]
    assets = []
    reg = Path(project_root) / "设定集" / "assets.json"
    if reg.exists():
        try:
            assets = json.loads(reg.read_text(encoding="utf-8")).get("assets", [])
        except (ValueError, OSError):
            assets = []
    satisfied, missing = [], []
    for name in names:
        core = _anchor_core(name)
        hit = None
        for a in assets:
            acore = _anchor_core(a.get("name", ""))
            if core and acore and (core == acore or core in acore or acore in core) \
                    and (Path(project_root) / a.get("path", "")).is_file():
                hit = a
                break
        if hit:
            if hit["path"] not in [s["path"] for s in satisfied]:
                satisfied.append({"name": name, "path": hit["path"], "ref": hit.get("ref", ""),
                                  "category": hit.get("category", "")})
        elif is_product_packaging_anchor(name) and product_images(project_root):
            # 商品包装锚点：用户上传的商品原图直接满足并挂载，不 AI 重画包装
            path = product_images(project_root)[0]
            if path not in [s["path"] for s in satisfied]:
                satisfied.append({"name": name, "path": path, "ref": "REF-PROD-01",
                                  "category": "prop"})
        else:
            missing.append(name)
    return satisfied, missing


def _ref_candidates(plan: ShotPlan, project=None) -> list[str]:
    """该镜的参考文件（项目相对路径）；待补锚点已登记时自动挂登记图。"""
    if plan.ref_pending:
        satisfied, missing = registered_anchor_refs(project.root, plan) if project else ([], ["待补参考图"])
        if missing:
            raise MediaError(
                f"{plan.shot} 还缺参考图：{'、'.join(missing)}。先在生产页出图锚点生成/上传并确认登记后再生产"
            )
        return [s["path"] for s in satisfied]
    if plan.ref_path:
        return [plan.ref_path]
    return []   # 非实景镜：文生视频


def _split_items(text: str) -> list[str]:
    """把分镜里顿号/逗号/分号混合分隔的自然语言段落切成 adapter 要求的 list[str]。"""
    if not text:
        return []
    parts = [p.strip() for p in re.split(r"[、，,;；]", text) if p.strip()]
    # adapter 要求 may_control / must_not_control 都至少 1 项；如果切完只有一整段，直接返回
    return parts or [text.strip()]


def _instruction_prefix(user_instruction: str) -> str:
    """原配置套：用户修改意见拼成 prompt 顶部硬约束段（与 Muse 套同口径）。"""
    instr = (user_instruction or "").strip()
    if not instr:
        return ""
    from .checker import video_instruction_block
    block = video_instruction_block(instr)
    return block + "\n" if block else ""


def aspect_value(aspect: str) -> float | None:
    """'16:9' → 1.777…；解析不了返回 None。"""
    try:
        a, b = (float(x) for x in str(aspect).split(":"))
        return a / b if a > 0 and b > 0 else None
    except (ValueError, AttributeError, ZeroDivisionError):
        return None


def fit_image_to_aspect(src: Path, aspect: str, out: Path,
                        mode: str = "pad_blur") -> Path | None:
    """首帧图画幅预处理：参考图宽高比与项目画幅不一致时生成项目画幅图。

    默认 pad_blur：原图完整居中，两侧/上下用原图模糊放大填充，不裁切内容；
    crop 预留（居中裁切到目标画幅）。画幅已一致（误差≤2%）、文件缺失、
    Pillow 不可用或图片读不出时返回 None，调用方用原图（生成指令仍约束画幅）。
    结果缓存：out 比 src 新则直接复用。
    """
    want = aspect_value(aspect)
    if want is None or not src.is_file():
        return None
    try:
        from PIL import Image, ImageFilter
    except ImportError:
        return None
    try:
        with Image.open(src) as im:
            im = im.convert("RGB")
            w, h = im.size
            if not w or not h or abs(w / h - want) / want <= 0.02:
                return None
            if out.is_file() and out.stat().st_mtime >= src.stat().st_mtime:
                return out
            if want > w / h:            # 目标更横：高度不变，左右补边
                cw, ch = round(h * want), h
            else:                       # 目标更竖：宽度不变，上下补边
                cw, ch = w, round(w / want)
            scale = min(1.0, 2560 / max(cw, ch))
            if scale < 1.0:
                cw, ch = max(2, round(cw * scale)), max(2, round(ch * scale))
                fg = im.resize((max(2, round(w * scale)), max(2, round(h * scale))),
                               Image.LANCZOS)
            else:
                fg = im
            if mode == "crop":
                cover = max(cw / fg.width, ch / fg.height)
                bg = fg.resize((round(fg.width * cover), round(fg.height * cover)),
                               Image.LANCZOS)
                x, y = (bg.width - cw) // 2, (bg.height - ch) // 2
                canvas = bg.crop((x, y, x + cw, y + ch))
            else:                       # pad_blur
                cover = max(cw / fg.width, ch / fg.height)
                bg = fg.resize((round(fg.width * cover), round(fg.height * cover)),
                               Image.LANCZOS)
                x, y = (bg.width - cw) // 2, (bg.height - ch) // 2
                canvas = bg.crop((x, y, x + cw, y + ch)).filter(
                    ImageFilter.GaussianBlur(radius=max(20, min(cw, ch) // 24)))
                canvas.paste(fg, ((cw - fg.width) // 2, (ch - fg.height) // 2))
            out.parent.mkdir(parents=True, exist_ok=True)
            canvas.save(out, "JPEG", quality=92)
            return out
    except Exception:  # noqa: BLE001 读图失败不阻断生成，退回原图+画幅指令
        return None


def image_aspect_mismatch(src: Path, aspect: str) -> bool:
    """图片宽高比与目标画幅是否不一致（误差>2%）。读不出/画幅解析不了返回 False。"""
    want = aspect_value(aspect)
    if want is None or not src.is_file():
        return False
    try:
        from PIL import Image
        with Image.open(src) as im:
            w, h = im.size
        return bool(w and h and abs(w / h - want) / want > 0.02)
    except Exception:  # noqa: BLE001
        return False


def outpaint_first_frame_relpath(project: Project, ep: str, aspect: str,
                                 label: str) -> str:
    """扩图补边首帧目标相对路径：制作成果/首帧/<段号>_<画幅>_outpaint.jpg。"""
    safe = re.sub(r"[^0-9A-Za-z_\-]+", "_", label or "first")
    out = (project.ep_dir(ep) / "制作成果" / "首帧"
           / f"{safe}_{str(aspect).replace(':', 'x')}_outpaint.jpg")
    return out.relative_to(project.root).as_posix()


def cached_outpaint_first_frame(project: Project, ep: str, rel_path: str,
                                aspect: str, label: str) -> str | None:
    """已有扩图首帧缓存（存在且不比原图旧）返回相对路径，否则 None。"""
    src = project.root / rel_path
    rel = outpaint_first_frame_relpath(project, ep, aspect, label)
    out = project.root / rel
    if src.is_file() and out.is_file() and out.stat().st_mtime >= src.stat().st_mtime:
        return rel
    return None


def fitted_first_frame(project: Project, ep: str, rel_path: str, aspect: str,
                       label: str, mode: str = "pad_blur") -> str | None:
    """把项目内首帧图预处理到项目画幅，存 制作成果/首帧/，返回相对路径；无需处理返回 None。

    只做本地 pad_blur/crop（A 套原配置无扩图能力时的兜底）；outpaint 扩图补边
    由 Muse 套巡检两步流程完成，不在这里假装生成。"""
    if not rel_path:
        return None
    src = project.root / rel_path
    if not src.is_file() or aspect_value(aspect) is None:
        return None
    safe = re.sub(r"[^0-9A-Za-z_\-]+", "_", label or src.stem)
    out = (project.ep_dir(ep) / "制作成果" / "首帧"
           / f"{safe}_{str(aspect).replace(':', 'x')}_{mode}.jpg")
    fitted = fit_image_to_aspect(src, aspect, out, mode)
    return fitted.relative_to(project.root).as_posix() if fitted else None

def build_video_job(project: Project, plan: ShotPlan, *, ep: str, run_id: str,
                    resolution: str, provider: str | None = None,
                    mode: str | None = None, first_frame: str | None = None,
                    last_frame: str | None = None, references: list | None = None,
                    dialogue_voice: bool | None = None,
                    user_instruction: str = "") -> dict:
    """组装适配器的 stdin 任务单（契约见 adapter-contract.md §运行输入）。

    handle_path 指向 data/tmp/<run_id>/handle.json：适配器拿到远端任务号后、轮询前原子写入，
    进程中断可凭此 collect 找回结果，不重复计费。
    """
    p = provider or active_provider()
    tmp = settings.app_data_dir / "tmp" / run_id
    tmp.mkdir(parents=True, exist_ok=True)
    refs = _ref_candidates(plan, project)
    cfg = json.loads(project.config_path.read_text(encoding="utf-8"))
    job: dict = {
        "schema_version": "1.0",
        "project_root": str(project.root),     # adapter 必校验：绝对路径目录存在
        "job_id": f"{plan.shot}-video",
        "modality": "video",
        "adapter": p,
        "source": f"剧集/{ep}/分镜.md",
        "source_entry": plan.shot,
        "outputs": [f"{plan.shot}.mp4"],
        "parameters": {
            "duration": plan.duration,
            "ratio": cfg.get("format", {}).get("aspect_ratio", "9:16"),
            "resolution": resolution,      # 调用方已归一化（H3: 480P/768P；Wan3: 480P/720P/1080P）
        },
        # 用户修改意见置顶硬约束 + 画风定版注入（原配置生产）：已带风格块不重复
        "prompt": _instruction_prefix(user_instruction) + styles.apply_style_to_prompt(
            plan.video_prompt, styles.project_style(project, ep)),
        "user_instruction": (user_instruction or "").strip(),
        "output_root": str(tmp),
        "handle_path": str(tmp / "handle.json"),
    }
    # 2.0 第二期：按 mode 组装绑定。mode 缺省推断：有首尾帧>首尾帧，有参考图>参考图，
    # 有实景单图>首帧（兼容旧行为），否则文生视频。
    bindings = []
    dv = plan.dialogue_voice if dialogue_voice is None else dialogue_voice
    _style = styles.project_style(project, ep)
    if _style:
        job["style"] = _style
    if not dv:
        job["prompt"] += "人物张嘴说话但不生成台词声音，保留环境音、背景音与音效，口型与台词节奏匹配。"
    job["parameters"]["dialogue_voice"] = dv
    if first_frame or last_frame or mode == "first_last_frame":
        if first_frame:
            bindings.append({"slot_id": "FIRST", "order": 1, "path": first_frame,
                             "label": "首帧", "role": "first_frame",
                             "may_control": ["首帧构图与画面起点"],
                             "must_not_control": ["人物替换、场景重绘"]})
        if last_frame:
            bindings.append({"slot_id": "LAST", "order": len(bindings) + 1, "path": last_frame,
                             "label": "尾帧", "role": "last_frame",
                             "may_control": ["尾帧落点画面"],
                             "must_not_control": ["人物替换、场景重绘"]})
        job["parameters"]["mode"] = "first_last_frame" if last_frame else "first_frame"
    elif references or len(refs) > 1 or (plan.refs and len(plan.refs) > 1) or mode == "reference_image":
        src = references or ([{"path": r} for r in refs] if len(refs) > 1 else plan.refs) or []
        for i, r in enumerate(src, 1):
            path = r["path"] if isinstance(r, dict) else str(r)
            role = (r.get("role") if isinstance(r, dict) else "") or "reference_image"
            bindings.append({"slot_id": (r.get("ref") if isinstance(r, dict) else "") or f"REF-{i}",
                             "order": i, "path": path, "label": role, "role": "reference_image",
                             "asset_role": role,
                             "may_control": _split_items(plan.control_text) or ["人物/场景/道具一致性"],
                             "must_not_control": _split_items(plan.avoid_text) or ["人物替换、场景重绘"]})
        job["parameters"]["mode"] = "reference_image"
    elif refs:
        bindings = [{
            "slot_id": "REF-1", "order": 1, "path": refs[0],
            "label": plan.title or "实景首帧", "role": "first_frame",
            "may_control": _split_items(plan.control_text) or ["首帧构图、光线与场景基调"],
            "must_not_control": _split_items(plan.avoid_text) or ["人物替换、场景重绘"],
        }]
        job["parameters"]["mode"] = "first_frame"
    else:
        job["parameters"]["mode"] = "text_to_video"
    # 能力矩阵校验：不支持的模式直接报错，不静默降级计费
    cap = VIDEO_CAPABILITIES.get(p, {})
    m = job["parameters"]["mode"]
    if m in ("reference_image", "first_last_frame") and not cap.get(m):
        raise MediaError(f"供应商 {p} 不支持 {m} 模式（能力矩阵未确认），请切换 wan3 或改模式")
    # 首/尾帧画幅预处理（A 套）：原配置无扩图补边能力，登记照片方向与项目画幅
    # 不一致时保留 pad_blur 模糊填充兜底（不擅自接计费扩图），避免生成画幅跟随
    # 首帧方向、各镜宽高不一致。原图路径保留在 source_path，aspect_fit 标明。
    ratio = job["parameters"]["ratio"]
    for b in bindings:
        if b.get("role") in ("first_frame", "last_frame"):
            fitted = fitted_first_frame(project, ep, b["path"], ratio, plan.shot)
            if fitted:
                b["source_path"] = b["path"]
                b["path"] = fitted
                b["aspect_fit"] = "pad_blur"
                job["parameters"]["aspect_fit"] = "pad_blur"
    if bindings:
        job["references"] = [b["path"] for b in bindings]
        job["reference_bindings"] = bindings
    return job


@dataclass
class VideoJobSpec:
    """节点自由参数视频生成（不依赖分镜条目）。"""
    prompt: str
    duration: int = 5
    ratio: str = "9:16"
    resolution: str | None = None
    provider: str | None = None
    mode: str = "text_to_video"        # text_to_video/first_frame/reference_image/first_last_frame
    first_frame: str | None = None
    last_frame: str | None = None
    references: list = None            # [{path,role,ref}]
    dialogue_voice: bool = True
    node_id: str = "video"


def preview_video_spec(project: Project, spec: VideoJobSpec, *, ep: str = "EP001") -> dict:
    """自由参数视频 preview：组装任务单+估价，绝不计费。"""
    provider = spec.provider or active_provider()
    if provider not in PROVIDERS:
        raise MediaError(f"未知视频供应商: {provider}")
    plan = ShotPlan(shot=spec.node_id, title=spec.node_id, duration=int(spec.duration),
                    move="", start=spec.prompt, action="", end="", first_frame_prompt="",
                    refs=spec.references or [], dialogue_voice=spec.dialogue_voice)
    res = (spec.resolution or settings.produce_resolution).strip().upper()
    if provider == "wan3" and res == "768P":
        res = "720P"
    job = build_video_job(project, plan, ep=ep, run_id="preview", resolution=res,
                          provider=provider, mode=spec.mode, first_frame=spec.first_frame,
                          last_frame=spec.last_frame, references=spec.references,
                          dialogue_voice=spec.dialogue_voice)
    model = settings.wan3_model if provider == "wan3" else settings.minimax_video_model
    price = price_for(model, res)
    return {"provider": provider, "model": model, "resolution": res, "mode": job["parameters"]["mode"],
            "duration": plan.duration, "price_per_second": price,
            "estimated_cost": round(price * plan.duration, 2),
            "references": job.get("references", []),
            "bindings": job.get("reference_bindings", []),
            "dialogue_voice": spec.dialogue_voice, "prompt": job["prompt"],
            "ready": provider_ready(provider)}


def run_video_spec(project: Project, spec: VideoJobSpec, *, ep: str = "EP001") -> dict:
    """自由参数视频生成（调用前必须过 confirm 闸门）。产物版本命名落 制作成果/视频。"""
    prev = preview_video_spec(project, spec, ep=ep)
    provider = prev["provider"]
    if not prev["ready"]:
        raise MediaError(f"供应商 {provider} 未配置，无法生产")
    plan = ShotPlan(shot=spec.node_id, title=spec.node_id, duration=int(spec.duration),
                    move="", start=spec.prompt, action="", end="", first_frame_prompt="",
                    refs=spec.references or [], dialogue_voice=spec.dialogue_voice)
    run_id = uuid.uuid4().hex[:12]
    job = build_video_job(project, plan, ep=ep, run_id=run_id, resolution=prev["resolution"],
                          provider=provider, mode=spec.mode, first_frame=spec.first_frame,
                          last_frame=spec.last_frame, references=spec.references,
                          dialogue_voice=spec.dialogue_voice)
    out_dir = project.ep_dir(ep) / "制作成果" / "视频"
    target, version = versioned_output_path(out_dir, spec.node_id, ".mp4")
    _record_job(id=run_id, pid=project.root.name, ep=ep, shot=spec.node_id,
                provider=provider, model=prev["model"], resolution=prev["resolution"],
                seconds=plan.duration, price=prev["price_per_second"],
                cost=prev["estimated_cost"], status="pending", version=version,
                node_type="video", node_id=spec.node_id,
                params_json=json.dumps({"mode": spec.mode, "dialogue_voice": spec.dialogue_voice},
                                       ensure_ascii=False),
                handle_path=job["handle_path"], output_path=str(target), created_at=time.time())
    proc = subprocess.run(list(_adapter_cmd(provider)),
                          input=json.dumps(job, ensure_ascii=False), capture_output=True,
                          text=True, encoding="utf-8", errors="replace",
                          timeout=_ADAPTER_TIMEOUT, cwd=str(project.root),
                          env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
    try:
        payload = json.loads(proc.stdout.strip() or "{}")
    except json.JSONDecodeError:
        payload = {}
    if proc.returncode != 0 or "error" in payload:
        err = payload.get("error") or {"code": "adapter_crash", "detail": (proc.stderr or proc.stdout)[-300:]}
        _update_job(run_id, status="failed", error=json.dumps(err, ensure_ascii=False))
        raise MediaError(f"适配器失败: {err.get('code') if isinstance(err, dict) else err}")
    src = Path(payload["outputs"][0]["source"])
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(target))
    shutil.rmtree(job["output_root"], ignore_errors=True)
    _update_job(run_id, status="succeeded", provider_job_id=payload.get("provider_job_id"),
                output_path=str(target))
    extract_tail_frame(target)
    return get_job(run_id)


def extract_tail_frame(video: Path) -> Path | None:
    """抽尾帧到同目录 <stem>_尾帧.png（尾帧接力资产）；ffmpeg 不可用返回 None 不抛错。"""
    video = Path(video)
    if not video.is_file():
        return None
    out = video.with_name(video.stem + "_尾帧.png")
    exe = str(Path(settings.ffmpeg_dir) / "ffmpeg") if str(settings.ffmpeg_dir) not in ("", ".") else "ffmpeg"
    try:
        r = subprocess.run([exe, "-y", "-sseof", "-0.1", "-i", str(video),
                            "-frames:v", "1", str(out)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out if r.returncode == 0 and out.is_file() else None


def run_shot(project: Project, *, ep: str, shot: str, resolution: str | None = None,
             provider: str | None = None, user_instruction: str = "") -> dict:
    """生产一镜（调用前必须过闸门：界面确认按钮 / CLI --confirm）。

    返回落库后的任务行；失败抛 MediaError（submitted=True 时钱已花，用 collect 找回）。
    """
    provider = active_provider(provider)
    script = _WAN3_ADAPTER if provider == "wan3" else _ADAPTER
    if not script.exists():
        raise MediaError(f"视频适配器缺失: {script}")
    model = active_model(provider)
    if not provider_ready(provider):
        need = ("DASHSCOPE_API_KEY" if provider == "wan3"
                else "MINIMAX_API_KEY / MINIMAX_VIDEO_MODEL")
        raise MediaError(f"{need} 未配置，无法生产（当前 provider={provider}）")

    plan = next((p for p in parse_shots(project.ep_dir(ep)) if p.shot == shot), None)
    if plan is None:
        raise MediaError(f"分镜里没有 {shot}")
    if not plan.duration:
        raise MediaError(f"{shot} 时长缺失或非法")
    if plan.ref_path:
        if not (project.root / plan.ref_path).is_file():
            raise MediaError(f"{shot} 绑定的实景照片不存在: {plan.ref_path}")

    res = (resolution or settings.produce_resolution).strip().upper()
    # 768P 是 H3 档，Wan3 没有该档：静默降到 720P（Wan3 标准档）避免无谓的计费失败
    if provider == "wan3" and res == "768P":
        res = "720P"
    run_id = uuid.uuid4().hex[:12]
    first_frame = None
    if plan.chain_prev:  # 第三期遗留：run-batch/单镜接尾帧接力首帧
        prev = project.ep_dir(ep) / "制作成果" / "视频" / f"{plan.chain_prev}.mp4"
        if not prev.is_file():
            raise MediaError(f"尾帧接力：上一镜 {plan.chain_prev} 还没有产物，先生产上一镜（链串行）")
        tail = prev.with_name(prev.stem + "_尾帧.png")
        if not tail.is_file():
            tail = extract_tail_frame(prev)
        if not tail:
            raise MediaError(f"尾帧接力：无法从 {prev.name} 抽尾帧")
        first_frame = tail.relative_to(project.root).as_posix()
    job = build_video_job(project, plan, ep=ep, run_id=run_id, resolution=res, provider=provider,
                          first_frame=first_frame, user_instruction=user_instruction)
    price = price_for(model, res)
    _record_job(id=run_id, pid=project.root.name, ep=ep, shot=shot,
                provider=provider, model=model, resolution=res, seconds=plan.duration,
                price=price, cost=round(price * plan.duration, 2),
                status="pending", handle_path=job["handle_path"],
                output_path=str(project.ep_dir(ep) / "制作成果" / "视频" / f"{shot}.mp4"),
                created_at=time.time())

    proc = subprocess.run(
        list(_adapter_cmd(provider)),
        input=json.dumps(job, ensure_ascii=False), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=_ADAPTER_TIMEOUT,
        cwd=str(project.root), env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"},
    )
    out = proc.stdout.strip()
    try:
        payload = json.loads(out) if out else {}
    except json.JSONDecodeError:
        payload = {}

    if proc.returncode != 0 or "error" in payload:
        err = payload.get("error") or {"code": "adapter_crash", "detail": (proc.stderr or out)[-300:]}
        submitted = bool(payload.get("error", {}).get("submitted", True)) if isinstance(err, dict) else True
        handle = _read_handle(job["handle_path"])
        if handle:
            _update_job(run_id, status="pending", provider_job_id=handle, error=json.dumps(err, ensure_ascii=False))
        else:
            _update_job(run_id, status="failed", error=json.dumps(err, ensure_ascii=False))
        raise MediaError(f"适配器失败: {err.get('code')} {err.get('detail', '')}".strip(), submitted=submitted)

    src = Path(payload["outputs"][0]["source"])          # 适配器已验签名/大小
    target = Path(_job_output(run_id))
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(target))                   # 临时目录 → 制作成果/视频/
    shutil.rmtree(job["output_root"], ignore_errors=True)
    _update_job(run_id, status="succeeded", provider_job_id=payload.get("provider_job_id"), output_path=str(target))
    extract_tail_frame(target)
    return get_job(run_id)


def _read_handle(handle_path: str) -> str | None:
    """提交后断电也能找回的远端任务号（适配器在轮询前原子写入）。"""
    try:
        return json.loads(Path(handle_path).read_text(encoding="utf-8")).get("provider_job_id")
    except (OSError, json.JSONDecodeError, AttributeError):
        return None


def _job_output(jid: str) -> str:
    row = get_job(jid)
    if not row or not row.get("output_path"):
        raise MediaError(f"任务 {jid} 不存在或缺少输出路径")
    return row["output_path"]


def collect_shot(jid: str) -> dict:
    """断点续跑：只查询/下载既有远端任务，严禁重新提交（重投 = 重复扣费）。"""
    row = get_job(jid)
    if not row:
        raise MediaError(f"任务不存在: {jid}")
    if row["status"] == "succeeded":
        return row
    if not row.get("provider_job_id"):
        raise MediaError("该任务从未拿到远端任务号，无法 collect（若未提交成功则没有产生费用）")
    plan_shot, ep, pid = row["shot"], row["ep"], row["pid"]
    project = Project(settings.projects_root / pid)
    plan = next((p for p in parse_shots(project.ep_dir(ep)) if p.shot == plan_shot), None)
    if plan is None:
        raise MediaError(f"分镜里已找不到 {plan_shot}，无法组装 collect 任务")
    provider = row.get("provider") or "minimax-h3"
    script = _WAN3_ADAPTER if provider == "wan3" else _ADAPTER
    if not script.exists():
        raise MediaError(f"视频适配器缺失: {script}")
    run_id = uuid.uuid4().hex[:12]
    job = build_video_job(project, plan, ep=ep, run_id=run_id,
                          resolution=row["resolution"], provider=provider)
    job["collect_provider_job_id"] = row["provider_job_id"]
    job["handle_path"] = str(settings.app_data_dir / "tmp" / run_id / "handle.json")
    Path(job["handle_path"]).parent.mkdir(parents=True, exist_ok=True)

    proc = subprocess.run(
        list(_adapter_cmd(provider)),
        input=json.dumps(job, ensure_ascii=False), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=_ADAPTER_TIMEOUT, cwd=str(project.root),
        env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"},
    )
    try:
        payload = json.loads(proc.stdout.strip() or "{}")
    except json.JSONDecodeError:
        payload = {}
    if proc.returncode != 0 or "error" in payload:
        err = payload.get("error") or {"code": "collect_failed", "detail": (proc.stderr or proc.stdout)[-300:]}
        _update_job(jid, status="failed", error=json.dumps(err, ensure_ascii=False))
        raise MediaError(f"collect 失败: {err.get('code')} {err.get('detail', '')}".strip(), submitted=False)
    src = Path(payload["outputs"][0]["source"])
    target = Path(row["output_path"])
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(target))
    shutil.rmtree(job["output_root"], ignore_errors=True)
    _update_job(jid, status="collected", output_path=str(target))
    return get_job(jid)


# ================================================================
# Speech TTS（M2.6）— 同步接口，直接 hex → mp3，无需轮询
# endpoint: MINIMAX_SPEECH_URL (api.minimax.cn/v1/t2a_v2)
# ================================================================

def run_voice(text: str, *, pid: str, ep: str = "EP001", voice_id: str = "male-qn-qingse",
              shot: str | None = None, provider: str | None = None,
              model: str | None = None) -> dict:
    """单镜/单句配音（同步 HTTP，不存 handle_path / provider_job_id 因为接口无）。

    落库仍走 media_jobs 表（cost=0，MiniMax Speech 按字符计费，单价表未登记 — 留给未来）。
    output_path 统一落在 剧集/<EP>/制作成果/语音/<shot 或 "tts">.mp3
    """
    import requests
    if (provider or settings.speech_provider) == "siliconflow":
        return _run_voice_siliconflow(text, pid=pid, ep=ep, voice_id=voice_id, shot=shot, model=model)
    if not settings.minimax_speech_configured:
        raise MediaError("MINIMAX_SPEECH_URL 未配置")
    if not text.strip():
        raise MediaError("text 不能为空")
    out_dir = settings.projects_root / pid / "剧集" / ep / "制作成果" / "语音"
    out_path, version = versioned_output_path(out_dir, shot or "tts", ".mp3")
    run_id = uuid.uuid4().hex[:12]

    _record_job(
        id=run_id, pid=pid, ep=ep, shot=shot or "tts",
        provider="minimax-speech", model=model or settings.minimax_speech_model,
        seconds=0, price=SPEECH_PRICE_PER_1K.get(model or settings.minimax_speech_model, 0),
        cost=round(SPEECH_PRICE_PER_1K.get(model or settings.minimax_speech_model, 0) * len(text) / 1000, 6),
        status="pending", version=version,
        node_type="audio", node_id=shot or "tts",
        output_path=str(out_path), created_at=time.time(),
    )

    payload = {
        "model": model or settings.minimax_speech_model,
        "text": text,
        "stream": False,
        "voice_setting": {"voice_id": voice_id, "speed": 1, "vol": 1, "pitch": 0},
        "audio_setting": {"sample_rate": 32000, "bitrate": 128000, "format": "mp3", "channel": 1},
        "output_format": "hex",
    }
    try:
        r = requests.post(
            settings.minimax_speech_url, json=payload,
            headers={"Authorization": f"Bearer {settings.minimax_api_key}",
                     "Content-Type": "application/json"},
            timeout=60,
        )
        data = r.json()
    except Exception as e:  # noqa: BLE001
        _update_job(run_id, status="failed", error=str(e)[:300])
        raise MediaError(f"Speech 请求异常: {e}", submitted=False)
    br = data.get("base_resp", {})
    if br.get("status_code") != 0:
        _update_job(run_id, status="failed", error=json.dumps(br, ensure_ascii=False)[:300])
        raise MediaError(f"Speech 失败: {br.get('status_msg')}")
    audio_hex = ((data.get("data") or {}).get("audio") or "")
    if not audio_hex:
        _update_job(run_id, status="failed", error="返回空 audio")
        raise MediaError("Speech 返回空 audio 数据")
    try:
        audio_bytes = bytes.fromhex(audio_hex)
    except ValueError:
        _update_job(run_id, status="failed", error="hex 解码失败")
        raise MediaError("Speech hex 解码失败")
    out_path.write_bytes(audio_bytes)
    extra = data.get("extra_info", {}) or {}
    _update_job(run_id, status="succeeded",
                provider_job_id=data.get("trace_id", "")[:64],
                seconds=round((extra.get("audio_length") or 0) / 1000, 2),
                output_path=str(out_path))
    return get_job(run_id)


# ================================================================
# Image 出图（M2.3）— 同步接口，直接返回 url，需下载
# endpoint: MINIMAX_IMAGE_URL (api.minimax.cn/v1/image_generation)
# ================================================================

def run_image(prompt: str, *, pid: str, ep: str = "EP001", aspect_ratio: str = "9:16",
              image_model: str | None = None, shot: str | None = None,
              anchor_label: str | None = None, out_dir: Path | None = None,
              node_type: str = "image", provider: str | None = None,
              reference_image: str | None = None,
              account: str | None = None) -> dict:
    """单张出图（同步 HTTP 返回 url）。

    落库仍走 media_jobs（provider="minimax-image", cost=0 — MiniMax Image 按张计费，未登记单价）。
    output_path 落在 剧集/<EP>/制作成果/图片/<shot 或 anchor_label>.jpeg
    anchor_label 用于命名锚点角色/场景（如 IMG-CHAR-01）；shot 用于命名某镜首帧图。
    """
    import requests
    prov = default_image_provider(provider)
    if prov not in IMAGE_PROVIDERS:
        raise MediaError(f"未知生图供应商: {prov}（可用: volcengine/siliconflow/minimax）")
    if prov == "siliconflow":
        return _run_image_siliconflow(prompt, pid=pid, ep=ep, aspect_ratio=aspect_ratio,
                                      image_model=image_model, shot=shot,
                                      anchor_label=anchor_label, out_dir=out_dir,
                                      node_type=node_type, reference_image=reference_image)
    if prov == "volcengine":
        return _run_image_volcengine(prompt, pid=pid, ep=ep, aspect_ratio=aspect_ratio,
                                     image_model=image_model, shot=shot,
                                     anchor_label=anchor_label, out_dir=out_dir,
                                     node_type=node_type, reference_image=reference_image,
                                     account=account)
    if reference_image:
        raise MediaError("MiniMax Image 未确认参考图生图能力，已灰化；请切火山 Seedream、硅基流动 FLUX.1-Kontext-dev 或 Muse 套")
    if not settings.minimax_image_configured:
        raise MediaError("MINIMAX_IMAGE_URL 未配置")
    if not prompt.strip():
        raise MediaError("prompt 不能为空")
    model = (image_model or settings.minimax_image_model).strip()
    node_id = shot or anchor_label or "image"
    out_dir = out_dir or (settings.projects_root / pid / "剧集" / ep / "制作成果" / "图片")
    out_path, version = versioned_output_path(out_dir, node_id, ".jpeg")
    run_id = uuid.uuid4().hex[:12]

    _record_job(
        id=run_id, pid=pid, ep=ep, shot=shot or anchor_label or "image",
        provider="minimax-image", model=model, version=version,
        node_type=node_type, node_id=node_id,
        seconds=0, price=IMAGE_PRICE.get(model, 0), cost=IMAGE_PRICE.get(model, 0),
        status="pending",
        output_path=str(out_path), created_at=time.time(),
    )

    payload = {
        "model": model,
        "prompt": prompt,
        "aspect_ratio": aspect_ratio,
        "response_format": "url",
        "n": 1,
    }
    try:
        r = requests.post(
            settings.minimax_image_url, json=payload,
            headers={"Authorization": f"Bearer {settings.minimax_api_key}",
                     "Content-Type": "application/json"},
            timeout=120,
        )
        data = r.json()
    except Exception as e:  # noqa: BLE001
        _update_job(run_id, status="failed", error=str(e)[:300])
        raise MediaError(f"Image 请求异常: {e}", submitted=False)
    br = data.get("base_resp", {})
    if br.get("status_code") != 0:
        _update_job(run_id, status="failed", error=json.dumps(br, ensure_ascii=False)[:300])
        bal = _balance_media_error("MiniMax", br.get("status_msg"))
        if bal:
            raise bal
        raise MediaError(f"Image 失败: {br.get('status_msg')}")
    # 响应结构: { data: { image_urls: [...] }, base_resp: { status_code: 0 } }
    img_url = None
    d = data.get("data") or {}
    if isinstance(d, dict):
        urls = d.get("image_urls") or d.get("urls") or d.get("images") or []
        if isinstance(urls, list) and urls and isinstance(urls[0], str):
            img_url = urls[0]
    if not img_url:
        _update_job(run_id, status="failed", error=f"响应里没找到图片 url: {json.dumps(data, ensure_ascii=False)[:200]}")
        raise MediaError("Image 响应里没找到图片 url")

    return _finish_image_download(
        run_id, img_url, out_path, "MiniMax Image", timeout=60,
        provider_job_id=str(data.get("id", ""))[:64])


# ================================================================
# 硅基流动第二通道（2.0 第二期）：图片 OpenAI 风格 / 配音 CosyVoice2
# key 复用文本体系（SILICONFLOW_API_KEY 留空时用 LLM_API_KEY，见 config）
# ================================================================

def _sf_headers() -> dict:
    if not settings.siliconflow_api_key:
        raise MediaError("硅基流动 key 未配置（SILICONFLOW_API_KEY / LLM_API_KEY）")
    return {"Authorization": f"Bearer {settings.siliconflow_api_key}",
            "Content-Type": "application/json"}


def _run_image_siliconflow(prompt, *, pid, ep, aspect_ratio, image_model, shot,
                           anchor_label, out_dir, node_type, reference_image=None) -> dict:
    import requests
    if not prompt.strip():
        raise MediaError("prompt 不能为空")
    model = (image_model or settings.siliconflow_image_model).strip()
    if reference_image and model not in IMAGE_PROVIDERS["siliconflow"]["reference_models"]:
        raise MediaError(f"模型 {model} 不支持参考图生图（仅 FLUX.1-Kontext-dev），已灰化")
    node_id = shot or anchor_label or "image"
    out_dir = out_dir or (settings.projects_root / pid / "剧集" / ep / "制作成果" / "图片")
    out_path, version = versioned_output_path(out_dir, node_id, ".png")
    run_id = uuid.uuid4().hex[:12]
    price = IMAGE_PRICE.get(model, 0)
    _record_job(id=run_id, pid=pid, ep=ep, shot=node_id, provider="siliconflow-image",
                model=model, version=version, node_type=node_type, node_id=node_id,
                seconds=0, price=price, cost=price, status="pending",
                output_path=str(out_path), created_at=time.time())
    size = {"9:16": "720x1280", "16:9": "1280x720", "1:1": "1024x1024",
            "3:4": "768x1024", "4:3": "1024x768"}.get(aspect_ratio, "720x1280")
    try:
        payload = {"model": model, "prompt": prompt, "image_size": size, "n": 1}
        if reference_image:  # Kontext 改图：参考图以 base64 data URI 传入
            import base64
            ref = Path(reference_image)
            if not ref.is_file():
                ref = settings.projects_root / pid / reference_image
            if not ref.is_file():
                raise MediaError(f"参考图不存在: {reference_image}")
            mime = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(
                ref.suffix.lower(), "image/png")
            payload["image"] = f"data:{mime};base64," + base64.b64encode(ref.read_bytes()).decode()
        r = requests.post(f"{settings.siliconflow_base_url}/images/generations",
                          json=payload, headers=_sf_headers(), timeout=180)
        data = r.json()
    except Exception as e:  # noqa: BLE001
        _update_job(run_id, status="failed", error=str(e)[:300])
        raise MediaError(f"硅基流动图片请求异常: {e}", submitted=False)
    imgs = data.get("images") or data.get("data") or []
    url = None
    if imgs and isinstance(imgs[0], dict):
        url = imgs[0].get("url")
    if not url:
        _update_job(run_id, status="failed", error=json.dumps(data, ensure_ascii=False)[:300])
        bal = _balance_media_error(
            "硅基流动", json.dumps(data, ensure_ascii=False), r.status_code)
        if bal:
            raise bal
        raise MediaError("硅基流动图片响应里没找到 url")
    return _finish_image_download(run_id, url, out_path, "硅基流动图片",
                                  timeout=60)


# Seedream-5.0-flash 显式像素尺寸（官方 2K 档映射表；总像素须在 [921600, 4624220]）
_SEEDREAM_SIZE = {"9:16": "1584x2816", "16:9": "2816x1584", "1:1": "2048x2048",
                  "3:2": "2496x1664", "2:3": "1664x2496", "3:4": "1776x2368",
                  "4:3": "2368x1776", "4:5": "1664x2080", "21:9": "3136x1344"}


def image_network_error_text(e, provider="图片服务") -> str:
    """生图网络异常中文化：不外露原始英文/URL/主机名。"""
    s = str(e or "")
    if _image_connect_failed(e):
        return (f"{provider}网络异常：连接未建立，请求未提交、未扣费，"
                "可直接重试生成")
    if any(k in s for k in ("ConnectionReset", "ReadTimeout", "timed out",
                            "Connection aborted", "RemoteDisconnected",
                            "HTTPSConnectionPool", "Max retries")):
        return (f"{provider}网络异常：连接中断，生成状态不明，可能已提交"
                "扣费。先点「重新下载」或查平台流水确认未扣费，"
                "再重试生成，不要直接重复生成")
    return f"{provider}请求失败：网络或服务异常，状态不明，先查平台流水再重试"


def _image_connect_failed(e) -> bool:
    """仅连接从未建立（DNS/拒连/连接超时）才保证未提交，可安全重试。"""
    s = str(e or "")
    name = type(e).__name__
    if name == "ConnectTimeout":
        return True
    return any(k in s for k in ("NewConnectionError",
                                "Failed to establish a new connection",
                                "NameResolutionError", "getaddrinfo failed",
                                "Connection refused", "积极拒绝"))


def _run_image_volcengine(prompt, *, pid, ep, aspect_ratio, image_model, shot,
                          anchor_label, out_dir, node_type, reference_image=None,
                          account=None) -> dict:
    """火山方舟 Seedream 生图：文生图/参考图生图，¥0.12/张，输入图免费。

    接口 POST {ARK_BASE_URL}/images/generations，Bearer ARK_API_KEY（只读 .env，
    不进代码/日志）；watermark=false 去 AI 水印；返回 url 24 小时失效，立即下载落盘。
    """
    import requests
    if not prompt.strip():
        raise MediaError("prompt 不能为空")
    # key池批1：按项目主人账号指派取方舟key（无项目场景调用方传 account=
    # 登录/记录owner）；未指派回落全局标 global，回落关明示拦截不扣费
    _acct = account if account is not None else key_pool.account_for_pid(pid)
    _global = settings.ark_api_key if settings.volcengine_image_configured else ""
    try:
        _rk = key_pool.resolve(_acct, "ark", _global)
    except key_pool.KeyPoolError as e:
        raise MediaError(str(e)) from e
    if not _rk.key:
        raise MediaError("火山方舟 key 未配置：请在 app/.env 填 ARK_API_KEY 后重启后端")
    model = (image_model or settings.seedream_image_model).strip()
    node_id = shot or anchor_label or "image"
    out_dir = out_dir or (settings.projects_root / pid / "剧集" / ep / "制作成果" / "图片")
    out_path, version = versioned_output_path(out_dir, node_id, ".jpeg")
    run_id = uuid.uuid4().hex[:12]
    price = IMAGE_PRICE.get(model, 0.12)
    _record_job(id=run_id, pid=pid, ep=ep, shot=node_id, provider="volcengine-image",
                model=model, version=version, node_type=node_type, node_id=node_id,
                seconds=0, price=price, cost=price, status="pending",
                account=_rk.account, key_label=_rk.label,
                params_json=json.dumps(_rk.ref(), ensure_ascii=False),
                output_path=str(out_path), created_at=time.time())
    try:
        payload = {"model": model, "prompt": prompt,
                   "size": _SEEDREAM_SIZE.get(aspect_ratio, "1584x2816"),
                   "response_format": "url", "output_format": "jpeg",
                   "watermark": False}
        if reference_image:  # 参考图以 base64 data URI 传入（最多 10 张，这里单张）
            import base64
            ref = Path(reference_image)
            if not ref.is_file():
                ref = settings.projects_root / pid / reference_image
            if not ref.is_file():
                raise MediaError(f"参考图不存在: {reference_image}")
            mime = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
                    ".bmp": "image/bmp"}.get(ref.suffix.lower(), "image/png")
            payload["image"] = f"data:{mime};base64," + base64.b64encode(ref.read_bytes()).decode()
        # 自动重试一次仅限连接未建立（保证未提交未扣费）；连接重置/
        # 读超时状态不明不自动重试，防重复扣费。
        for _attempt in range(2):
            try:
                r = requests.post(
                    f"{settings.ark_base_url}/images/generations",
                    json=payload,
                    headers={"Authorization": f"Bearer {_rk.key}",
                             "Content-Type": "application/json"}, timeout=300)
                break
            except Exception as _e:  # noqa: BLE001
                if _attempt == 0 and _image_connect_failed(_e):
                    time.sleep(2)
                    continue
                raise
        data = r.json()
    except MediaError:
        _update_job(run_id, status="failed", error="参考图不存在")
        raise
    except Exception as e:  # noqa: BLE001
        # 原始英文异常不外露/不落卡：连接未建立=未提交未扣费；
        # 连接重置/读超时=状态不明，可能已提交扣费，禁止自动重试，
        # 先查平台流水/重新下载确认再手动重试。
        _msg = image_network_error_text(e, "火山 Seedream")
        _update_job(run_id, status="failed", error=_msg)
        raise MediaError(_msg, submitted=False)
    err = data.get("error") or {}
    if err:
        _update_job(run_id, status="failed",
                    error=f"{err.get('code', '')} {err.get('message', '')}"[:300])
        bal = _balance_media_error(
            "火山方舟", f"{err.get('message') or ''} {err.get('code') or ''}",
            r.status_code)
        if bal:
            raise bal
        raise MediaError(f"火山 Seedream 生图失败: {err.get('message') or err.get('code')}")
    imgs = data.get("data") or []
    url = imgs[0].get("url") if imgs and isinstance(imgs[0], dict) else None
    if not url:
        _update_job(run_id, status="failed", error=json.dumps(data, ensure_ascii=False)[:300])
        raise MediaError("火山 Seedream 响应里没找到图片 url")
    return _finish_image_download(run_id, url, out_path,
                                  "火山 Seedream 图片", timeout=120)


def _run_voice_siliconflow(text, *, pid, ep, voice_id, shot, model) -> dict:
    import requests
    if not text.strip():
        raise MediaError("text 不能为空")
    model = (model or settings.siliconflow_speech_model).strip()
    voice = voice_id if ":" in (voice_id or "") else settings.siliconflow_speech_voice
    out_dir = settings.projects_root / pid / "剧集" / ep / "制作成果" / "语音"
    out_path, version = versioned_output_path(out_dir, shot or "tts", ".mp3")
    run_id = uuid.uuid4().hex[:12]
    price = SPEECH_PRICE_PER_1K.get(model, 0)
    _record_job(id=run_id, pid=pid, ep=ep, shot=shot or "tts", provider="siliconflow-speech",
                model=model, seconds=0, price=price,
                cost=round(price * len(text) / 1000, 6), status="pending", version=version,
                node_type="audio", node_id=shot or "tts",
                output_path=str(out_path), created_at=time.time())
    try:
        r = requests.post(f"{settings.siliconflow_base_url}/audio/speech",
                          json={"model": model, "input": text, "voice": voice,
                                "response_format": "mp3"},
                          headers=_sf_headers(), timeout=120)
        if r.status_code != 200 or not r.content:
            bal = _balance_media_error("硅基流动", r.text[:300], r.status_code)
            if bal:
                raise bal
            raise MediaError(f"硅基流动配音失败 HTTP {r.status_code}: {r.text[:200]}")
        out_path.write_bytes(r.content)
    except MediaError:
        _update_job(run_id, status="failed", error="siliconflow speech failed")
        raise
    except Exception as e:  # noqa: BLE001
        _update_job(run_id, status="failed", error=str(e)[:300])
        raise MediaError(f"硅基流动配音请求异常: {e}", submitted=False)
    _update_job(run_id, status="succeeded", output_path=str(out_path))
    return get_job(run_id)
