"""Adapter segment global-name guard (split step 3i: no adapter.js residual).

All adapter-*.js are classic scripts sharing the global lexical scope.
Guard: no duplicate top-level declarations across segments (would throw
at load), adapter.js residual is gone, and the project-picker / login
landing dependencies stay defined and window-exported.
"""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"


def _top_level_names(text):
    return re.findall(
        r"^(?:async function|function|const|let|var)\s+([A-Za-z_$][\w$]*)",
        text, re.M)


def test_no_adapter_residual_and_no_duplicate_declarations():
    assert not (WEB / "adapter.js").exists()
    seen = {}
    for f in sorted(WEB.glob("adapter-*.js")):
        for name in _top_level_names(f.read_text(encoding="utf-8")):
            assert name not in seen, f"duplicate top-level {name}: {seen[name]} + {f.name}"
            seen[name] = f.name


def test_project_picker_dependencies_exported():
    parse_load = (WEB / "adapter-parse-load.js").read_text(encoding="utf-8")
    init = (WEB / "adapter-init.js").read_text(encoding="utf-8")
    for name in ("reload", "_confirmLeavePdDocEdit", "_confirmLeaveNodeText"):
        assert f"window.{name} = {name};" in parse_load
    for name in ("shortLanding", "minsuLanding"):
        assert f"window.{name} = {name};" in init
    projects = (WEB / "adapter-projects.js").read_text(encoding="utf-8")
    assert "el.onclick = () => _pickProject(el.dataset.pick, studioPage)" in projects
