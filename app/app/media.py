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

from .config import settings
from .project import Project

_ADAPTER = settings.skills_root / "short-drama-produce" / "scripts" / "provider_adapters.py"
_WAN3_ADAPTER = Path(__file__).resolve().parent / "wan3_adapter.py"
_DB_PATH = settings.app_data_dir / "media.db"
_DB_LOCK = threading.Lock()          # SQLite 跨线程写保护
_ADAPTER_TIMEOUT = 2100              # 子进程上限须大于适配器自身轮询上限（默认 1800s）

# 单价表（元/秒）。MiniMax 来源《开发计划.md》D4：768P 0.50 · Lite 480P 0.16。
# Wan3 来源百炼官方计价（wan3.0-video）：480P 0.3 / 720P 0.6 / 1080P 1.2；
# wan3.0-video-prime 为 0.45 / 0.9 / 1.8（资源紧张时可能降级按标准版计费）。
PRICE_PER_SECOND = {"MiniMax-H3-Lite": 0.16, "MiniMax-H3": 0.50, "MiniMax-H3-Highspeed": 0.50}
_WAN3_PRICE = {
    "wan3.0-video": {"480P": 0.3, "720P": 0.6, "1080P": 1.2},
    "wan3.0-video-prime": {"480P": 0.45, "720P": 0.9, "1080P": 1.8},
}
PROVIDERS = {"minimax-h3", "wan3"}


def active_provider() -> str:
    provider = settings.video_provider
    return provider if provider in PROVIDERS else "minimax-h3"


def provider_ready(provider: str | None = None) -> bool:
    p = provider or active_provider()
    if p == "wan3":
        return bool(settings.wan3_configured)
    return bool(settings.minimax_configured and settings.minimax_video_model)


def active_model() -> str:
    p = active_provider()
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
_REF_BIND = re.compile(r"REF-[A-Z0-9][A-Z0-9-]*（顺序：\d+）·\s*(输入/实景/[^\s（《]+)")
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
    """媒体任务失败；submitted 标记远端请求是否已发出（已发出 = 已计费，走 collect 找回）。"""

    def __init__(self, message: str, *, submitted: bool = False):
        super().__init__(message)
        self.submitted = submitted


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

    @property
    def video_prompt(self) -> str:
        """视频生成 prompt：锚定首帧后描述运动。中文运动段落，H3 支持中文提示词。"""
        parts = []
        if self.move:
            parts.append(f"镜头运动：{self.move.rstrip('。')}")
        parts.extend(p.rstrip("。") for p in (self.start, self.action, self.end) if p)
        return "。".join(parts) + "。"


def parse_shots(ep_dir: Path) -> list[ShotPlan]:
    """把 分镜.md 解析成 ShotPlan 列表（不含「整集汇总」等非 SHOT 段）。"""
    board = ep_dir / "分镜.md"
    if not board.exists():
        raise MediaError("分镜.md 不存在，请先跑过分镜阶段")
    text = board.read_text(encoding="utf-8")
    plans: list[ShotPlan] = []
    parts = re.split(r"^## ", text, flags=re.M)
    for block in parts[1:]:
        m = _SHOT_HEAD.match(block.split("\n", 1)[0])
        if not m:
            continue
        body = block.split("\n", 1)[1] if "\n" in block else ""
        ref_line = _field(body, "输入参考图")
        ref_hit = _REF_BIND.search(ref_line)
        duration_m = re.search(r"([\d.]+)", _field(body, "时长"))
        duration = int(float(duration_m.group(1))) if duration_m else 0
        prompt_m = re.search(r"### 首帧提示词\s*\n+((?:>.*(?:\n|$))+)", block)
        first_frame = "\n".join(
            ln.lstrip("> ").strip() for ln in (prompt_m.group(1).splitlines() if prompt_m else [])
        ).strip()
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
            ref_path=ref_hit.group(1) if ref_hit else None,
            ref_pending=_REF_PENDING_MARK in ref_line,   # 写了「待补参考图」= 实景镜缺照片，禁止生产
            control_text=control_m.group(1).strip() if control_m else "",
            avoid_text=avoid_m.group(1).strip() if avoid_m else "",
        ))
    return plans


def price_for(model: str, resolution: str | None = None) -> float:
    """模型 → 单价（元/秒）；Wan3 按分辨率计价，未登记模型按 0 计并在预览里如实显示「单价未知」。"""
    name = (model or "").strip()
    if name in _WAN3_PRICE:
        res = (resolution or settings.produce_resolution or "480P").strip().upper()
        return _WAN3_PRICE[name].get(res, 0.0)
    return PRICE_PER_SECOND.get(name, 0.0)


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
        row = conn.execute("SELECT * FROM media_jobs WHERE id=?", (jid,)).fetchone()
    return dict(row) if row else None


# ---- job 组装与运行 ----

def _ref_candidates(plan: ShotPlan) -> list[str]:
    """该镜的实景参考文件（项目相对路径）；实景镜必须已绑定真实照片。"""
    if plan.ref_pending:
        raise MediaError(
            f"{plan.shot} 的输入参考图仍是「待补参考图」：请把实景照片放进 输入/实景/ 并重新生成分镜，"
            "让该镜绑定 REF-SCENE-* 后再生产"
        )
    if plan.ref_path:
        return [plan.ref_path]
    return []   # 非实景镜：文生视频（ratio 显式 9:16）


def _split_items(text: str) -> list[str]:
    """把分镜里顿号/逗号/分号混合分隔的自然语言段落切成 adapter 要求的 list[str]。"""
    if not text:
        return []
    parts = [p.strip() for p in re.split(r"[、，,;；]", text) if p.strip()]
    # adapter 要求 may_control / must_not_control 都至少 1 项；如果切完只有一整段，直接返回
    return parts or [text.strip()]


def build_video_job(project: Project, plan: ShotPlan, *, ep: str, run_id: str,
                    resolution: str, provider: str | None = None) -> dict:
    """组装适配器的 stdin 任务单（契约见 adapter-contract.md §运行输入）。

    handle_path 指向 data/tmp/<run_id>/handle.json：适配器拿到远端任务号后、轮询前原子写入，
    进程中断可凭此 collect 找回结果，不重复计费。
    """
    p = provider or active_provider()
    tmp = settings.app_data_dir / "tmp" / run_id
    tmp.mkdir(parents=True, exist_ok=True)
    refs = _ref_candidates(plan)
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
        "prompt": plan.video_prompt,
        "output_root": str(tmp),
        "handle_path": str(tmp / "handle.json"),
    }
    if refs:
        job["references"] = refs
        job["reference_bindings"] = [{
            "slot_id": "REF-1", "order": 1, "path": refs[0],
            "label": plan.title or "实景首帧", "role": "first_frame",
            "may_control": _split_items(plan.control_text) or ["首帧构图、光线与场景基调"],
            "must_not_control": _split_items(plan.avoid_text) or ["人物替换、场景重绘"],
        }]
    return job


def run_shot(project: Project, *, ep: str, shot: str, resolution: str | None = None) -> dict:
    """生产一镜（调用前必须过闸门：界面确认按钮 / CLI --confirm）。

    返回落库后的任务行；失败抛 MediaError（submitted=True 时钱已花，用 collect 找回）。
    """
    provider = active_provider()
    script = _WAN3_ADAPTER if provider == "wan3" else _ADAPTER
    if not script.exists():
        raise MediaError(f"视频适配器缺失: {script}")
    model = active_model()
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
    job = build_video_job(project, plan, ep=ep, run_id=run_id, resolution=res, provider=provider)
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
              shot: str | None = None) -> dict:
    """单镜/单句配音（同步 HTTP，不存 handle_path / provider_job_id 因为接口无）。

    落库仍走 media_jobs 表（cost=0，MiniMax Speech 按字符计费，单价表未登记 — 留给未来）。
    output_path 统一落在 剧集/<EP>/制作成果/语音/<shot 或 "tts">.mp3
    """
    import requests
    if not settings.minimax_speech_configured:
        raise MediaError("MINIMAX_SPEECH_URL 未配置")
    if not text.strip():
        raise MediaError("text 不能为空")
    out_dir = settings.projects_root / pid / "剧集" / ep / "制作成果" / "语音"
    out_path, version = versioned_output_path(out_dir, shot or "tts", ".mp3")
    run_id = uuid.uuid4().hex[:12]

    _record_job(
        id=run_id, pid=pid, ep=ep, shot=shot or "tts",
        provider="minimax-speech", model=settings.minimax_speech_model,
        seconds=0, price=0, cost=0, status="pending", version=version,
        node_type="audio", node_id=shot or "tts",
        output_path=str(out_path), created_at=time.time(),
    )

    payload = {
        "model": settings.minimax_speech_model,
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
                price=0, cost=0,
                output_path=str(out_path))
    return get_job(run_id)


# ================================================================
# Image 出图（M2.3）— 同步接口，直接返回 url，需下载
# endpoint: MINIMAX_IMAGE_URL (api.minimax.cn/v1/image_generation)
# ================================================================

def run_image(prompt: str, *, pid: str, ep: str = "EP001", aspect_ratio: str = "9:16",
              image_model: str | None = None, shot: str | None = None,
              anchor_label: str | None = None, out_dir: Path | None = None,
              node_type: str = "image") -> dict:
    """单张出图（同步 HTTP 返回 url）。

    落库仍走 media_jobs（provider="minimax-image", cost=0 — MiniMax Image 按张计费，未登记单价）。
    output_path 落在 剧集/<EP>/制作成果/图片/<shot 或 anchor_label>.jpeg
    anchor_label 用于命名锚点角色/场景（如 IMG-CHAR-01）；shot 用于命名某镜首帧图。
    """
    import requests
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
        seconds=0, price=0, cost=0, status="pending",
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

    # 下载
    try:
        rd = requests.get(img_url, timeout=60, stream=True)
        rd.raise_for_status()
        out_path.write_bytes(rd.content)
    except Exception as e:  # noqa: BLE001
        _update_job(run_id, status="failed", error=f"下载失败: {e}")
        raise MediaError(f"Image 下载失败: {e}")

    _update_job(run_id, status="succeeded",
                provider_job_id=str(data.get("id", ""))[:64],
                output_path=str(out_path))
    return get_job(run_id)
