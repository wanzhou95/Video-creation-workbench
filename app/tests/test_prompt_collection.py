"""2.0 第一期：提示词全集第一批按阶段注入。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import skills
from app.config import settings


def test_collection_refs_exist_and_injected():
    for stage in skills.STAGES.values():
        for ref in stage.skill.refs:
            if ref.startswith("collection:"):
                assert (settings.prompt_collection_root / ref.removeprefix("collection:")).exists(), ref
    for sid in ("write", "assets", "storyboard", "image-prompts", "video-prompts"):
        prompt = skills.STAGES[sid].skill.system_prompt()
        assert "提示词全集·质量增强" in prompt, sid
        assert len(prompt) < 30000, (sid, len(prompt))  # refs 每轮重发，防撑爆


def test_node_fragments():
    assert "no_dialogue_voice" in skills.NODE_TEMPLATE_FRAGMENTS
