"""把仓库根的原型 index.html 构建成应用前端：原样复制 + 注入真实数据适配脚本。

产物：
  web/index.html     原型 + demo-data.js + adapter.js
  web/demo-data.js   当前真实项目快照（静态预览用，后端不可用时兜底）

改原型或项目内容后重跑：
    python build_web.py
"""
from __future__ import annotations

import json
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent          # .../app
REPO_DIR = APP_DIR.parent                          # .../aivideo
SRC = REPO_DIR / "index.html"
WEB = APP_DIR / "web"
DST = WEB / "index.html"
DEMO = WEB / "demo-data.js"
DEMO_PROJECT = REPO_DIR / "projects" / "minsu_test"

TAGS = '<script src="demo-data.js"></script>\n<script src="adapter.js"></script>\n'


def demo_payload() -> dict:
    cfg = json.loads((DEMO_PROJECT / "short-drama.json").read_text(encoding="utf-8"))
    fmt = cfg.get("format", {})
    ep = DEMO_PROJECT / "剧集" / "EP001"
    files = {
        "卖点": DEMO_PROJECT / "输入" / "卖点.md",
        "场景登记": DEMO_PROJECT / "输入" / "场景登记.md",
        "剧本.md": ep / "剧本.md",
        "视觉设定.md": ep / "视觉设定.md",
        "分镜.md": ep / "分镜.md",
    }
    docs = {name: (p.read_text(encoding="utf-8") if p.exists() else "") for name, p in files.items()}
    meta = {
        "id": DEMO_PROJECT.name,
        "title": cfg.get("title", DEMO_PROJECT.name),
        "aspect": fmt.get("aspect_ratio", "9:16"),
        "seconds": fmt.get("target_seconds_per_episode", 22),
        "episode": "EP001",
    }
    return {"meta": meta, "docs": docs}


def main() -> None:
    html = SRC.read_text(encoding="utf-8")
    if "adapter.js" not in html:
        if "</body>" not in html:
            raise SystemExit("原型里没有 </body>，无法注入脚本")
        html = html.replace("</body>", TAGS + "</body>", 1)

    WEB.mkdir(parents=True, exist_ok=True)
    DST.write_text(html, encoding="utf-8")
    DEMO.write_text("window.__DEMO__ = " + json.dumps(demo_payload(), ensure_ascii=False) + ";\n", encoding="utf-8")
    print(f"built {DST} ({DST.stat().st_size} B), {DEMO.name} ({DEMO.stat().st_size} B)")


if __name__ == "__main__":
    main()