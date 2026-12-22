"""应用配置：全部来自环境变量 / .env（密钥只在服务端）。"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

APP_DIR = Path(__file__).resolve().parent.parent          # .../app
REPO_DIR = APP_DIR.parent                                 # .../aivideo
load_dotenv(APP_DIR / ".env")


def _env(name: str, default: str = "") -> str:
    value = os.environ.get(name, "")
    return value if value.strip() else default


class Settings:
    """全部配置集中在这一处：实例化时读一次环境变量，改 .env 后需重启进程生效。"""

    # 文本 LLM（阶段引擎用；主力 DeepSeek-V4.1-Flash，兜底 glm-4.7-flash，见开发计划 §9）
    llm_api_key: str = _env("LLM_API_KEY")

    # MiniMax 共用一把 key（视频 + Speech + Image）
    minimax_api_key: str = _env("MINIMAX_API_KEY")
    llm_base_url: str = _env("LLM_BASE_URL", "https://open.bigmodel.cn/api/paas/v4")
    llm_model: str = _env("LLM_MODEL", "glm-4-flash")
    # 兜底模型（可选）：主力限流/报错时自动切换一次
    llm_fallback_api_key: str = _env("LLM_FALLBACK_API_KEY")
    llm_fallback_base_url: str = _env("LLM_FALLBACK_BASE_URL")
    llm_fallback_model: str = _env("LLM_FALLBACK_MODEL")
    # 文本主通道（2026-12-15 用户决定）：默认火山方舟 DeepSeek-V4.1-Flash，
    # 复用 ARK_API_KEY/ARK_BASE_URL；硅基流动（LLM_*）降兜底，智谱（LLM_FALLBACK_*）再兜底。
    # TEXT_PROVIDER=siliconflow 回到旧主通道（LLM_* 主 + LLM_FALLBACK_* 兜底）。
    text_provider: str = _env("TEXT_PROVIDER", "ark").strip().lower()   # ark | siliconflow
    ark_text_model: str = _env("ARK_TEXT_MODEL", "deepseek-v4-1-flash-261017")
    ark_text_thinking: str = _env("ARK_TEXT_THINKING", "disabled").strip().lower()  # disabled | enabled

    def _legacy_text_channels(self, model_override: str | None = None) -> list[dict]:
        """旧链路两级：LLM_*（硅基流动）+ LLM_FALLBACK_*（智谱）。"""
        def label(model: str, base: str) -> str:
            if "siliconflow" in base:
                return f"{model}（硅基流动）"
            if "bigmodel" in base:
                return f"{model}（智谱）"
            return model
        chans = [{"provider": "siliconflow" if "siliconflow" in self.llm_base_url else "legacy",
                  "label": label(model_override or self.llm_model, self.llm_base_url),
                  "model": model_override or self.llm_model,
                  "base_url": self.llm_base_url, "api_key": self.llm_api_key,
                  "extra_body": None}]
        if self.llm_fallback_model:
            chans.append({"provider": "zhipu" if "bigmodel" in self.llm_fallback_base_url else "fallback",
                          "label": label(self.llm_fallback_model, self.llm_fallback_base_url),
                          "model": self.llm_fallback_model,
                          "base_url": self.llm_fallback_base_url or self.llm_base_url,
                          "api_key": self.llm_fallback_api_key, "extra_body": None})
        return chans

    def text_channels(self, model_override: str | None = None,
                      prefer: str | None = None,
                      account: str | None = None) -> list[dict]:
        """文本通道链（主→兜底），只含已配置 key+model 的通道。
        节点页显式指定 model 时按旧链路走（该模型名是旧通道的）。
        account 非 None 时方舟通道按管理员 key 池指派取 key（项目主人
        账号）；未指派+回落关/指派已删则方舟通道下线、硅基/智谱全局
        兜底保留（无兜底时链为空，上层明示未配置，不静默用全局方舟）。
        account=None 是无账号上下文的全局视图（下拉/标注），行为不变。"""
        if model_override:
            chans = self._legacy_text_channels(model_override)
        elif self.text_provider == "ark":
            thinking = "enabled" if self.ark_text_thinking == "enabled" else "disabled"
            name = ("DeepSeek-V4.1-Flash" if self.ark_text_model.startswith("deepseek-v4-1-flash")
                    else self.ark_text_model)
            _ark_key, _ark_label, _ark_source = self.ark_api_key, "global", "global"
            if account is not None:
                from . import key_pool
                try:
                    _rk = key_pool.resolve(account, "ark", self.ark_api_key)
                    _ark_key, _ark_label, _ark_source = _rk.key, _rk.label, _rk.source
                except key_pool.KeyPoolError:
                    _ark_key, _ark_label, _ark_source = "", "", ""
            chans = [{"provider": "ark", "supports_vision": True,
                      "label": f"{name}（火山方舟）",
                      "model": self.ark_text_model, "base_url": self.ark_base_url,
                      "api_key": _ark_key, "key_label": _ark_label,
                      "key_source": _ark_source, "account": account or "",
                      "extra_body": {"thinking": {"type": thinking}}}]
            chans += self._legacy_text_channels()
        else:
            chans = self._legacy_text_channels()
        for c in chans:  # 硅基/智谱兜底保留全局 key，账本标 global
            c.setdefault("key_label", "global")
            c.setdefault("key_source", "global")
            c.setdefault("account", account or "")
        chans = [c for c in chans if c["api_key"] and c["model"]]
        if prefer == "siliconflow":  # 旧选择已下线显示，自动回落火山方舟（硅基仍作后端兜底）
            prefer = "ark"
        if prefer:  # 项目选的文本通道排链首，其余仍作兜底（失败自动切并明示）
            chans.sort(key=lambda c: 0 if c.get("provider") == prefer else 1)
        return chans

    def text_channel_options(self, account: str | None = None) -> list[dict]:
        """①②③文本模型下拉选项：只显示方舟/智谱（硅基流动不显示，仅作后端兜底），未配 key 置灰。
        account 给定时方舟 configured 按该账号 key 池指派判断（全局空已指派不置灰，
        回落关未指派置灰）；account=None 保持全局口径。"""
        seen, out = set(), []
        for c in self.text_channels(account=account):
            pid = c.get("provider") or ""
            if pid == "siliconflow" or pid in seen:  # 硅基流动不进下拉
                continue
            if pid in seen:
                continue
            seen.add(pid)
            out.append({"id": pid, "label": c["label"], "configured": True})
        # 未配置的已知通道也列出并置灰，不假装可用
        known = [("ark", "DeepSeek-V4.1-Flash（火山方舟）"),
                 ("zhipu", f"{self.llm_fallback_model or 'glm-4.7-flash'}（智谱）")]
        for pid, label in known:
            if pid not in seen:
                out.append({"id": pid, "label": label, "configured": False})
        return out

    def text_model_label(self, prefer: str | None = None) -> str:
        """页面标注用：实际主通道的模型+平台（方舟 key 未配时如实显示兜底通道）。"""
        chans = self.text_channels(prefer=prefer)
        if chans:
            return chans[0]["label"]
        return self.ark_text_model if self.text_provider == "ark" else self.llm_model

    def text_fallback_label(self) -> str | None:
        chans = self.text_channels()
        return chans[1]["label"] if len(chans) > 1 else None

    def text_configured(self) -> bool:
        return bool(self.text_channels())

    # 运行环境标识：dev=测试环境（8001）/ online=线上（8000）；
    # 空=按请求端口识别，成本账本标注用（dev 账本与线上不互通）
    app_env: str = _env("APP_ENV").strip().lower()

    # 路径
    projects_root: Path = Path(_env("PROJECTS_ROOT") or (REPO_DIR / "projects"))
    skills_root: Path = REPO_DIR / "vendor" / "drama-skills" / "skills"   # 内置技能库（M0-0.2 核实：可脱离 Agent 独立运行）
    app_skills_root: Path = REPO_DIR / "app" / "skills"                   # 应用自建技能（覆盖 vendor 同名技能，放自定义 SKILL.md）

    # 其它
    admin_password: str = _env("ADMIN_PASSWORD")
    max_turns_per_stage: int = int(_env("MAX_TURNS_PER_STAGE", "30"))
    max_stage_seconds: int = int(_env("MAX_STAGE_SECONDS", "600"))   # 单阶段墙钟上限，超时早停
    # ②③直调批并行数（保守防限流；批间无依赖，顺序落盘）
    direct_batch_concurrency: int = max(1, int(_env("DIRECT_BATCH_CONCURRENCY", "3")))
    # 单阶段文本费用熔断阈值（元，估算口径含缓存命中价）
    stage_cost_fuse_yuan: float = float(_env("STAGE_COST_FUSE_YUAN", "5"))

    # 单镜时长规则（视频模型只收整数秒；H3 支持 4–15s，2K/1080p 上限 15s）
    video_duration_min: int = int(_env("VIDEO_DURATION_MIN", "4"))
    video_duration_max: int = int(_env("VIDEO_DURATION_MAX", "15"))

    # 视频模型（produce 适配器读取同名环境变量；这里只用于 health 自检展示）
    minimax_video_model: str = _env("MINIMAX_VIDEO_MODEL")
    minimax_video_resolutions: str = _env("MINIMAX_VIDEO_RESOLUTIONS")
    minimax_video_base_url: str = _env("MINIMAX_VIDEO_BASE_URL")
    minimax_configured: bool = bool(_env("MINIMAX_API_KEY"))
    seedance_model: str = _env("SEEDANCE_MODEL", "doubao-seedance-2-0-260128")
    seedance_configured: bool = bool(_env("ARK_API_KEY"))
    # Seedance 2.5 来源：Ciyuan 平台 RXMF-seedance2.5-flash（FY-seedance2.5-flash 已下线，2026-12-21 核 /v1/models 不在列表）
    # （方舟账号 Seedance 未开通）；key 只放 .env 的 CIYUANART_API_KEY。
    ciyuanart_api_key: str = _env("CIYUANART_API_KEY")
    ciyuanart_base_url: str = _env("CIYUANART_BASE_URL", "https://ciyuanart.im/v1")
    ciyuanart_seedance_model: str = _env("CIYUANART_SEEDANCE_MODEL", "RXMF-seedance2.5-flash")
    ciyuanart_configured: bool = bool(_env("CIYUANART_API_KEY"))
    # 万相 3.0（百炼）：视频 provider 开关 minimax-h3 / wan3；model 与 API Host 可直接给适配器
    wan3_model: str = _env("WAN3_MODEL", "wan3.0-video")
    wan3_api_host: str = _env("WAN3_API_HOST", "https://dashscope.aliyuncs.com")
    wan3_configured: bool = bool(_env("DASHSCOPE_API_KEY"))
    # 商品短剧重构：HappyWan 与 Wan 同百炼 key/API；官方要求业务空间专属域名
    # {WorkspaceId}.{region}.maas.aliyuncs.com，填 DASHSCOPE_WORKSPACE_ID 后自动拼域名，
    # 未填时回退 WAN3_API_HOST（旧 dashscope 域名，HappyWan 官方不支持，需实测）。
    dashscope_api_key: str = _env("DASHSCOPE_API_KEY")
    dashscope_workspace_id: str = _env("DASHSCOPE_WORKSPACE_ID")
    dashscope_region: str = _env("DASHSCOPE_REGION", "cn-beijing")
    happywan_model: str = _env("HAPPYWAN_MODEL", "happywan")
    video_provider: str = _env("VIDEO_PROVIDER", "minimax-h3").strip().lower()

    # 配音（M2.6）：MiniMax Speech — 与 H3 同一把 API_KEY，但 endpoint 域名不同
    # Speech = https://api.minimax.cn/v1/t2a_v2（官方文档确认）
    minimax_speech_url: str = _env("MINIMAX_SPEECH_URL")
    minimax_speech_model: str = _env("MINIMAX_SPEECH_MODEL", "speech-2.8-hd")
    minimax_speech_configured: bool = bool(_env("MINIMAX_API_KEY")) and bool(_env("MINIMAX_SPEECH_URL"))

    # 图像（M2.3）：MiniMax Image — 与 H3 同一把 API_KEY，但 endpoint 域名不同
    minimax_image_url: str = _env("MINIMAX_IMAGE_URL")
    minimax_image_model: str = _env("MINIMAX_IMAGE_MODEL", "image-01-live")
    minimax_image_configured: bool = bool(_env("MINIMAX_API_KEY")) and bool(_env("MINIMAX_IMAGE_URL"))

    # 2.0 第二期：A 套图片/配音供应商选择 + 硅基流动第二通道（key 默认复用文本 LLM_API_KEY 体系）
    image_provider: str = _env("IMAGE_PROVIDER", "volcengine").strip().lower()  # 默认火山 Seedream；minimax | siliconflow 手动切换
    # 火山引擎方舟 Seedream 生图（2026-12-14 用户要求接入）：key 只放 .env 的 ARK_API_KEY
    ark_api_key: str = _env("ARK_API_KEY")
    ark_base_url: str = _env("ARK_BASE_URL", "https://ark.cn-beijing.volces.com/api/v3")
    seedream_image_model: str = _env("SEEDREAM_IMAGE_MODEL", "doubao-seedream-5-0-flash-260915")
    volcengine_image_configured: bool = bool(_env("ARK_API_KEY"))
    speech_provider: str = _env("SPEECH_PROVIDER", "minimax").strip().lower()    # minimax | siliconflow
    siliconflow_api_key: str = _env("SILICONFLOW_API_KEY") or _env("LLM_API_KEY")
    siliconflow_base_url: str = _env("SILICONFLOW_BASE_URL", "https://api.siliconflow.cn/v1")
    siliconflow_image_model: str = _env("SILICONFLOW_IMAGE_MODEL", "Kwai-Kolors/Kolors")
    siliconflow_speech_model: str = _env("SILICONFLOW_SPEECH_MODEL", "FunAudioLLM/CosyVoice2-0.5B")
    siliconflow_speech_voice: str = _env("SILICONFLOW_SPEECH_VOICE", "FunAudioLLM/CosyVoice2-0.5B:alex")

    # ---- 媒体生产（M0-0.5 起；真正计费调用在 media.py，且必须显式 confirm）----
    produce_resolution: str = _env("PRODUCE_RESOLUTION", "480P")   # 480P 试片 / 768P 定稿
    app_data_dir: Path = APP_DIR / "data"       # SQLite 任务库 + 临时目录（运行产物，不进 git）

    # 2.0 双套：全局默认生成套 api（原配置）/ muse（半自动）；项目级 short-drama.json generation_suite 覆盖
    default_suite: str = _env("GENERATION_SUITE_DEFAULT", "api").strip().lower()
    # 提示词全集只留本地 _local/（不上传）；线上旧位置根目录作回退
    prompt_collection_root: Path = (REPO_DIR / "_local" / "动画创作_提示词全集") if (REPO_DIR / "_local" / "动画创作_提示词全集").exists() else (REPO_DIR / "动画创作_提示词全集")

    # 剪辑（M0-0.6 / M1-1.10）：ffmpeg/ffprobe 所在目录；默认取 PATH
    ffmpeg_dir: Path = Path(_env("FFMPEG_DIR")) if _env("FFMPEG_DIR") else Path()


settings = Settings()
