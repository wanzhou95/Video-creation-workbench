"""统一价格表（架构拆分第5c步）：后端唯一价格源。

账本/预览均为提交时估算，平台流水是实际扣费权威；本模块只统一
估算源，不改计费逻辑。口径差异逐项保持现行为（2026-12-21 定版记录）：
- happywan：VIDEO_PRICE_PER_SECOND 有价 0.3/0.6/1.2，但 media 通道
  （MEDIA_* 表）无登记，price_for 仍返回 0.0（预览显示单价未知），不擅自补价。
- h3：商品短剧口径按分辨率 0.16/0.5/0.5（估算）；media 口径按型号
  平价（MiniMax-H3-Lite 0.16 / MiniMax-H3 0.50 / Highspeed 0.50，不分分辨率）。
  两口径并存，各派生各的，不合并成一张分辨率表。
- wan3 prime：仅 media 口径有价 0.45/0.9/1.8；VIDEO_MODELS 只有
  prime_model_id 无 prime 价，保持不变。
- seedance-2.5：RXMF-seedance2.5-flash 480P 0.17 积分/秒定版；
  720P 0.31 未核实，保留旧值并标注，核实前不改。
- 前端 index.html MODELS/顶栏标签为离线兜底写死值，本步不改下发，
  由 tests/test_pricing_guard.py 静态守卫与本表一致。
"""

# 商品短剧⑤/创作页/视频页口径：内部模型键 -> 分辨率 -> 元(积分)/秒。
# 来源：2026-12-14 官方文档核实（百炼 Wan3/HappyWan、火山方舟 Seedance
# 按 token 公式换算估算、MiniMax 登记值估算、Ciyuan RXMF 2026-12-21）。
VIDEO_PRICE_PER_SECOND: dict[str, dict[str, float]] = {
    "wan3": {"480P": 0.3, "720P": 0.6, "1080P": 1.2},
    "happywan": {"480P": 0.3, "720P": 0.6, "1080P": 1.2},
    "seedance": {"480P": 0.46, "720P": 0.99, "1080P": 2.48},
    "h3": {"480P": 0.16, "720P": 0.5, "1080P": 0.5},
    "seedance-2.5": {"480P": 0.17, "720P": 0.31},
}

# 民宿/漫剧 media 通道口径：平台 model_id -> 单价。
# MiniMax 来源《开发计划.md》D4：768P 0.50 · Lite 480P 0.16（平价不分分辨率）。
MEDIA_PRICE_PER_SECOND = {"MiniMax-H3-Lite": 0.16, "MiniMax-H3": 0.50,
                          "MiniMax-H3-Highspeed": 0.50}
# Wan3 来源百炼官方计价（wan3.0-video）；prime 资源紧张时可能降级按标准版计费。
MEDIA_WAN3_PRICE = {
    "wan3.0-video": {"480P": 0.3, "720P": 0.6, "1080P": 1.2},
    "wan3.0-video-prime": {"480P": 0.45, "720P": 0.9, "1080P": 1.8},
}


def media_price_for(model: str, resolution: str | None = None,
                    default_resolution: str | None = None) -> float:
    """media 通道单价（元/秒）：Wan3 按分辨率，未登记模型返回 0.0
    （含 happywan——media 无登记，保持现行为）。"""
    name = (model or "").strip()
    if name in MEDIA_WAN3_PRICE:
        res = (resolution or default_resolution or "480P").strip().upper()
        return MEDIA_WAN3_PRICE[name].get(res, 0.0)
    return MEDIA_PRICE_PER_SECOND.get(name, 0.0)


# 图片单价（元/张，登记值；Kolors/schnell 按计划核查为免费或极低价，先记 0，真实计费前以官网为准）
IMAGE_PRICE = {"image-01-live": 0.0, "Kwai-Kolors/Kolors": 0.0,
               "black-forest-labs/FLUX.1-schnell": 0.0, "Tongyi-MAI/Z-Image-Turbo": 0.036,
               "black-forest-labs/FLUX.1-dev": 0.1,
               "black-forest-labs/FLUX.1-Kontext-dev": 0.1,
               # Seedream-5.0-flash 官方刊例 ¥0.12/张，输入参考图免费（2026-12-14 核实）
               "doubao-seedream-5-0-flash-260915": 0.12}
# 配音单价（元/千字，登记值；CosyVoice2 约 $7.15/百万UTF-8字节≈¥0.015/千字量级）
SPEECH_PRICE_PER_1K = {"speech-2.8-hd": 0.0, "FunAudioLLM/CosyVoice2-0.5B": 0.015,
                       "IndexTeam/IndexTTS-2": 0.015, "fishaudio/fish-speech-1.5": 0.03}
