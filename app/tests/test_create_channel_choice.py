"""创作页通道选择不生效回归（2026-12-16）。

用户选 MiniMax 生图，出来却是 Muse。证据：creation.json 记录
CI-4aea260a85 model=muse（01:58:04），前一条 volcengine 01:57:43。
根因两处：
1. MiniMax/Kolors 注册价 ¥0，确认框用 estimated_cost===0 判定
   「用 Muse 生成/建 Muse 队列」，选了 MiniMax 也弹 Muse 文案。
2. 手动选择只靠 select 当前值，切图片/视频后 keep 取另一类型的
   当前值（视频默认 muse），切回来选择丢失变 muse；刷新也不保留。
修复：通道按图片/视频分别记入 localStorage 并在重填时恢复；
确认框是否 Muse 只看 model；提交前校验预览通道与选择一致。
mock/preview only，不真实计费。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest

from app import create_video as cv
from app.config import settings
from app.tests._adapter_src import adapter_source

ROOT = Path(__file__).resolve().parent.parent
ALICE = {"username": "alice", "role": "user"}


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "app_data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "projects_root", tmp_path / "projects")
    return tmp_path


def test_preview_minimax_is_not_muse_despite_zero_price():
    p = cv.preview_image(prompt="苏晚定妆照", model="minimax",
                         mode="text_to_image", aspect="16:9", image_count=0)
    assert p["model"] == "minimax"
    assert "MiniMax" in p["label"] and "Muse" not in p["label"]
    assert p["estimated_cost"] == 0.0  # 注册价 ¥0，但通道不是 Muse
    p2 = cv.preview_image(prompt="x", model="volcengine",
                          mode="text_to_image", aspect="16:9", image_count=0)
    assert p2["model"] == "volcengine" and p2["estimated_cost"] == 0.12
    p3 = cv.preview_image(prompt="x", model="muse",
                          mode="text_to_image", aspect="16:9", image_count=0)
    assert p3["model"] == "muse" and p3["estimated_cost"] == 0.0


def test_record_keeps_chosen_channel(home):
    rec = cv.create_image_record(ALICE, prompt="苏晚", model="minimax",
                                 mode="text_to_image", aspect="16:9", images=[])
    assert rec["model"] == "minimax" and rec["status"] == "pending_confirm"
    # 未确认前不建 Muse 队列任务
    tasks_dir = home / "data" / "creation_media" / ".muse-tasks"
    assert not tasks_dir.exists() or not list(tasks_dir.glob("*.json"))
    rec2 = cv.create_image_record(ALICE, prompt="苏晚", model="muse",
                                  mode="text_to_image", aspect="16:9", images=[])
    assert rec2["model"] == "muse"


def test_frontend_choice_persisted_and_confirm_not_price_based():
    adapter = adapter_source()
    # 手动选择按类型持久化，切类型先记后切，重填优先恢复手动选择
    assert "localStorage.getItem('cvModelChoice')" in adapter
    assert "localStorage.setItem('cvModelChoice'" in adapter
    assert "const chosen = CV.chosen[CV.kind];" in adapter
    assert "cvRememberModel();  // 先记下当前类型选的通道" in adapter
    assert "if (id === 'cvModel') { cvRememberModel(); cvSyncOptions(); }" in adapter
    # 没手动选过时图片仍默认火山
    assert "? 'volcengine'" in adapter
    # 确认框是否 Muse 只看通道，不看价格（MiniMax ¥0 不再弹 Muse 文案）
    assert "const isMuse = p.model === 'muse';" in adapter
    assert "title: price.estimated_cost === 0 ? '用 Muse 生成" not in adapter
    assert "不走 Muse 队列" in adapter
    # 提交前通道一致性校验
    assert "price.model !== p.model" in adapter
    assert "cvEl('cvModel').value !== p.model" in adapter
