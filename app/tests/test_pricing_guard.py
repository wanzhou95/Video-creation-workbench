"""价格表统一守卫（拆分第5c步）：pricing.py 为后端唯一价格源，
pd_video VIDEO_MODELS 与 media.price_for 派生自它；前端 index.html
离线兜底写死值与顶栏标签静态断言与 pricing 一致（不改下发）。
口径差异逐项锁定现行为，改价必须先改 pricing 并同步此处。"""
import re
from pathlib import Path

from app import media, pd_video, pricing

WEB = Path(__file__).resolve().parents[1] / "web"


def test_video_models_derive_from_pricing():
    for key, spec in pd_video.VIDEO_MODELS.items():
        assert spec["price_per_second"] == pricing.VIDEO_PRICE_PER_SECOND[key], key
    # RXMF 定版 / 720P 未核实保留
    assert pricing.VIDEO_PRICE_PER_SECOND["seedance-2.5"] == {"480P": 0.17, "720P": 0.31}


def test_media_price_for_keeps_current_behavior():
    assert media.PRICE_PER_SECOND is pricing.MEDIA_PRICE_PER_SECOND
    assert media._WAN3_PRICE is pricing.MEDIA_WAN3_PRICE
    assert media.IMAGE_PRICE is pricing.IMAGE_PRICE
    assert media.SPEECH_PRICE_PER_1K is pricing.SPEECH_PRICE_PER_1K
    assert media.price_for("wan3.0-video", "720P") == 0.6
    assert media.price_for("wan3.0-video-prime", "720P") == 0.9  # prime 仅 media 有价
    assert media.price_for("MiniMax-H3", "480P") == 0.50  # h3 media 平价不分分辨率
    assert media.price_for("MiniMax-H3", "1080P") == 0.50
    assert media.price_for("MiniMax-H3-Lite", "720P") == 0.16
    assert media.price_for("happywan", "720P") == 0.0  # media 无登记，保持返回 0
    assert media.price_for("未登记模型", "480P") == 0.0
    assert pricing.IMAGE_PRICE["doubao-seedream-5-0-flash-260915"] == 0.12


def test_frontend_offline_prices_match_pricing():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    # MODELS 离线兜底 price 的口径映射（逐项锁定，非同一分辨率）：
    # h3/wan3=480P，happywan/seedance/seedance-2.5=720P，muse=0
    expect = {"muse": 0,
              "h3": pricing.VIDEO_PRICE_PER_SECOND["h3"]["480P"],
              "wan3": pricing.VIDEO_PRICE_PER_SECOND["wan3"]["480P"],
              "happywan": pricing.VIDEO_PRICE_PER_SECOND["happywan"]["720P"],
              "seedance": pricing.VIDEO_PRICE_PER_SECOND["seedance"]["720P"],
              "seedance-2.5": pricing.VIDEO_PRICE_PER_SECOND["seedance-2.5"]["720P"]}
    for key, price in expect.items():
        m = re.search(r"(?:^|\s)'?" + re.escape(key) + r"'?\s*:\s*\{[^}]*?price:([\d.]+)",
                      html, re.M)
        assert m, key
        assert float(m.group(1)) == price, (key, m.group(1), price)
    # 顶栏非 drama10 的 720P 写死表
    m = re.search(r"\{wan3:([\d.]+),happywan:([\d.]+),seedance:([\d.]+),"
                  r"'seedance-2\.5':([\d.]+),h3:([\d.]+)\}", html)
    assert m, "顶栏720P价格表未找到"
    for key, val in zip(["wan3", "happywan", "seedance", "seedance-2.5", "h3"],
                        m.groups()):
        assert float(val) == pricing.VIDEO_PRICE_PER_SECOND[key]["720P"], key
    # drama10 顶栏与③文案的 480P 0.17
    assert "480P ¥0.17/s" in html
    steps = (WEB / "adapter-pd-steps.js").read_text(encoding="utf-8")
    assert "480P ¥0.17/s" in steps
    assert pricing.VIDEO_PRICE_PER_SECOND["seedance-2.5"]["480P"] == 0.17
