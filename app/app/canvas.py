"""3.0 无限画布后端：布局/连线/自由节点持久化，数据与节点工作台同源。

画布不是第二套数据：派生节点（文本/资产/段视频/音频）每次从
nodes.aggregate + video_tree 现算；canvas.json 只存布局坐标、用户连线、
自由节点（双击添加的文本/图片/视频/音频草稿）、分组与视口。
连线 role 区分 first_frame/last_frame/reference/prompt/chain（尾帧接力）。
生成走既有 nodes.generate（双套+计费闸门+版本树），本模块只组装引用。
"""
from __future__ import annotations

import json
import time
import uuid

from . import nodes as node_layer
from .project import Project

ROLES = ("first_frame", "last_frame", "reference", "prompt", "chain", "style")
FREE_KINDS = ("text", "image", "video", "audio", "character", "scene", "storyboard")


def _path(p: Project, ep: str):
    return p.ep_dir(ep) / "canvas.json"


def load_layout(p: Project, ep: str = "EP001") -> dict:
    f = _path(p, ep)
    if f.is_file():
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return {"positions": d.get("positions") or {},
                        "edges": d.get("edges") or [],
                        "free_nodes": d.get("free_nodes") or [],
                        "groups": d.get("groups") or [],
                        "viewport": d.get("viewport") or {"x": 0, "y": 0, "k": 1},
                        "updated_at": d.get("updated_at") or 0}
        except (ValueError, OSError):
            pass
    return {"positions": {}, "edges": [], "free_nodes": [], "groups": [],
            "viewport": {"x": 0, "y": 0, "k": 1}, "updated_at": 0}


def save_layout(p: Project, ep: str, layout: dict) -> dict:
    """整存布局（前端防抖调用）：校验连线 role 与自由节点 kind，坐标数值化。"""
    positions = {}
    for nid, pos in (layout.get("positions") or {}).items():
        if not isinstance(pos, dict):
            continue
        positions[str(nid)] = {"x": float(pos.get("x") or 0),
                               "y": float(pos.get("y") or 0)}
    edges = []
    for e in layout.get("edges") or []:
        if not isinstance(e, dict) or not e.get("source") or not e.get("target"):
            continue
        role = e.get("role") if e.get("role") in ROLES else "reference"
        edges.append({"id": str(e.get("id") or uuid.uuid4().hex[:8]),
                      "source": str(e["source"]), "target": str(e["target"]),
                      "role": role})
    free = []
    for n in layout.get("free_nodes") or []:
        if not isinstance(n, dict) or n.get("kind") not in FREE_KINDS:
            continue
        free.append({"id": str(n.get("id") or "free-" + uuid.uuid4().hex[:8]),
                     "kind": n["kind"], "title": str(n.get("title") or "")[:80],
                     "prompt": str(n.get("prompt") or "")[:4000],
                     "path": str(n.get("path") or ""),
                     "group": str(n.get("group") or "")})
    groups = [{"id": str(g.get("id") or uuid.uuid4().hex[:8]),
               "title": str(g.get("title") or "分组")[:40],
               "members": [str(m) for m in (g.get("members") or [])]}
              for g in (layout.get("groups") or []) if isinstance(g, dict)]
    vp = layout.get("viewport") or {}
    out = {"positions": positions, "edges": edges, "free_nodes": free,
           "groups": groups,
           "viewport": {"x": float(vp.get("x") or 0), "y": float(vp.get("y") or 0),
                        "k": min(3.0, max(0.1, float(vp.get("k") or 1)))},
           "updated_at": time.time()}
    f = _path(p, ep)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n",
                 encoding="utf-8")
    return out


def canvas_data(p: Project, ep: str = "EP001") -> dict:
    """派生节点 + 布局 + 派生连线（chain_prev 尾帧接力、资产→段引用提示）。"""
    agg = node_layer.aggregate(p, ep)
    tree = node_layer.video_tree(p)
    ep_tree = next((e for e in tree["episodes"] if e["episode"] == ep),
                   {"segments": []})
    derived = []
    for t in agg["texts"] + agg["other_texts"]:
        if t.get("exists"):
            derived.append({"id": "text:" + t["name"], "kind": "text",
                            "title": t["name"], "path": t.get("path") or "",
                            "stage": t.get("stage") or "", "derived": True})
    for a in agg["assets"]:
        kind = {"character": "character", "scene": "scene"}.get(
            a.get("category"), "image")
        derived.append({"id": "asset:" + a["ref"], "kind": kind,
                        "title": f"{a['ref']} {a.get('name') or ''}".strip(),
                        "path": a.get("path") or "", "ref": a["ref"],
                        "category": a.get("category"), "locked": bool(a.get("locked")),
                        "version": a.get("version"), "derived": True})
    for s in ep_tree["segments"]:
        sel = next((v for v in s["versions"] if v.get("selected")), None)
        derived.append({"id": "seg:" + s["seg"], "kind": "video",
                        "title": f"段 {s['seg']}", "segment": s["seg"],
                        "prompt": s.get("prompt") or "",
                        "duration": s.get("duration"),
                        "status": s.get("status"),
                        "path": (sel or {}).get("path") or "",
                        "tail_frame": s.get("thumbnail") or "",
                        "versions": s["versions"],
                        "selected_version": s.get("selected_version"),
                        "chain_prev": s.get("chain_prev") or "",
                        "derived": True})
    for a in agg.get("audio") or []:
        derived.append({"id": "audio:" + str(a.get("path") or a.get("name") or ""),
                        "kind": "audio", "title": str(a.get("name") or "音频"),
                        "path": a.get("path") or "", "derived": True})
    layout = load_layout(p, ep)
    derived_edges = [{"id": "chain:" + s["seg"], "source": "seg:" + s["chain_prev"],
                      "target": "seg:" + s["seg"], "role": "chain", "derived": True}
                     for s in ep_tree["segments"] if s.get("chain_prev")]
    # 分镜组（LibTV 脚本节点思路）：shots 可编辑表 + 勾选批量
    storyboard = [{"shot": s["id"], "title": s.get("title") or "",
                   "duration": s.get("duration"), "move": s.get("move") or "",
                   "start": s.get("start") or "", "dialogue": s.get("dialogue") or "",
                   "reference": s.get("reference") or "",
                   "first_frame_prompt": s.get("first_frame_prompt") or ""}
                  for s in agg["shots"]]
    history = [{"task_id": t.get("task_id"), "kind": t.get("kind"),
                "status": t.get("status"), "node": t.get("node"),
                "created_at": t.get("created_at")}
               for t in agg["muse_tasks"]]
    return {"pid": p.root.name, "episode": ep, "episodes": agg["episodes"],
            "suite": agg["suite"], "nodes": derived, "layout": layout,
            "derived_edges": derived_edges, "storyboard": storyboard,
            "history": history, "capabilities": agg["capabilities"],
            "fragments": agg["fragments"]}


def references_for(p: Project, ep: str, target_id: str) -> list[dict]:
    """把指向 target 的用户连线翻译成 nodes.generate 的 references。"""
    data = canvas_data(p, ep)
    by_id = {n["id"]: n for n in data["nodes"]}
    for n in data["layout"]["free_nodes"]:
        by_id[n["id"]] = n
    refs = []
    for e in data["layout"]["edges"]:
        if e["target"] != target_id:
            continue
        src = by_id.get(e["source"]) or {}
        if src.get("path"):
            refs.append({"path": src["path"], "role": e["role"],
                         "label": src.get("title") or e["source"]})
    return refs


def generate_on_canvas(p: Project, ep: str, *, target_id: str, kind: str,
                       mode: str, prompt: str, suite: str | None = None,
                       params: dict | None = None, preview: bool = False,
                       confirm: bool = False, category: str = "scene",
                       name: str = "") -> dict:
    """画布节点生成：连线引用自动带入，走 nodes.generate 双套/闸门/版本树。"""
    refs = references_for(p, ep, target_id)
    params = dict(params or {})
    for r in refs:  # 首/尾帧角色落 params（与参考图互斥由 mode 决定）
        if r["role"] == "first_frame" and kind == "video":
            params.setdefault("first_frame", r["path"])
        if r["role"] == "last_frame" and kind == "video":
            params.setdefault("last_frame", r["path"])
    node_id = target_id.split(":", 1)[-1]
    return node_layer.generate(
        p, ep=ep, suite=suite, kind=kind, mode=mode, prompt=prompt,
        node_type="canvas", node_id=node_id, label=target_id, params=params,
        references=refs, preview=preview, confirm=confirm,
        category=category, name=name)
