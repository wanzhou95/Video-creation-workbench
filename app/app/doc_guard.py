"""通用文档保存身份闸门：写盘前核对项目/文档/flow/结构，防串写覆盖。

背景：团2③曾被通用保存入口整篇覆盖成碎片（内容残缺、保存接口不核对
归属与结构、且无备份）。前端编辑态防串已修，本模块是后端最后一道：
- 项目配置可读（存在性由 _project 把关，账号归属由中间件 _can_access
  把关，本模块再核对配置身份可解析，坏配置不落盘）；
- 文档类型与项目 flow 明显不匹配时拦截（存量/未知 flow 不误拦）；
- 内容强特征串文档（③段头写进剧本、分镜 SHOT 头写进其它文档）拦截；
- 异常骤变拦截：空覆盖、字节骤降、标题/段数骤降（③段数闸门在此
  统一实现，routes_projects 与 nodes.save_text 共用，不再各写一份）；
- 拦截时明确报错且不落盘；正常覆盖由调用方先备份历史再写。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

EP_RE = re.compile(r"^EP\d{1,4}$")

# flow 明确时不属于该流程的输入文档（存量未知 flow 不拦，防误伤）
_FLOW_FORBIDDEN = {
    "manju10": {"卖点", "场景登记"},
    "drama10": {"原著", "场景登记"},
}
_FLOW_LABEL = {"manju10": "漫剧新流程", "drama10": "商品短剧"}

_SEG_HEAD = re.compile(r"^##\s*段\s*\d+", re.M)
_SHOT_HEAD = re.compile(r"^##\s*SHOT-", re.M)
_HEADING = re.compile(r"^#{1,3}\s+\S", re.M)


class DocGuardError(ValueError):
    """保存身份/结构校验失败：调用方转 400/NodeError，不落盘。"""


def project_flow(p) -> str:
    """项目 flow 标识：drama10/manju10/空（民宿或存量未知）。"""
    try:
        if (p.product_drama() or {}).get("flow") == "drama10":
            return "drama10"
        if (p.manju_drama() or {}).get("flow") == "manju10":
            return "manju10"
    except Exception:
        return ""
    return ""


def check_episode(ep: str) -> None:
    if not EP_RE.match(ep or ""):
        raise DocGuardError(
            f"保存已拦截：集号「{ep}」不合法（应为 EP001 形式），"
            "疑似串集或路径异常，未落盘。请刷新页面后重试。")


def _signature(text: str) -> str:
    """内容强特征：segments=③段提示词，storyboard=分镜，空=无强特征。"""
    if len(_SEG_HEAD.findall(text)) >= 2 or text.lstrip().startswith("# 视频提示词"):
        return "segments"
    if len(_SHOT_HEAD.findall(text)) >= 2:
        return "storyboard"
    return ""


def check_save(p, name: str, old_text: str, new_text: str) -> None:
    """保存前校验（不写盘）。old_text 为磁盘现行内容（不存在传空串）。"""
    # 项目身份：配置必须可解析，坏配置/串目录不落盘
    try:
        cfg = json.loads(Path(p.config_path).read_text(encoding="utf-8"))
        if not isinstance(cfg, dict):
            raise ValueError("config not dict")
    except Exception:
        raise DocGuardError(
            "保存已拦截：项目配置 short-drama.json 不可读，无法确认项目"
            "身份，未落盘。请刷新页面确认项目后再保存。")
    # 文档类型 vs flow
    flow = project_flow(p)
    if name in _FLOW_FORBIDDEN.get(flow, set()):
        raise DocGuardError(
            f"保存已拦截：「{name}」不属于{_FLOW_LABEL[flow]}项目的文档，"
            "疑似串项目/串流程，未落盘。请刷新页面确认当前项目后再保存。")
    new = new_text or ""
    # 强特征串文档
    sig = _signature(new)
    if sig == "segments" and name != "视频提示词.md":
        raise DocGuardError(
            f"保存已拦截：新内容是③段提示词格式（段头），却要存进「{name}」，"
            "疑似串文档，未落盘。请刷新页面确认编辑的文档后再保存。")
    if sig == "storyboard" and name != "分镜.md":
        raise DocGuardError(
            f"保存已拦截：新内容是分镜格式（SHOT 头），却要存进「{name}」，"
            "疑似串文档，未落盘。请刷新页面确认编辑的文档后再保存。")
    old = old_text or ""
    if not old.strip():
        return
    # 空覆盖
    if not new.strip():
        raise DocGuardError(
            f"保存已拦截：新内容为空，覆盖会清空「{name}」现行 "
            f"{len(old.encode('utf-8'))} 字节，未落盘。确要清空请走删除/上传入口。")
    # ③段数骤降（原 routes_projects 闸门，统一到此）
    if name == "视频提示词.md":
        from .pd_segments import parse_segment_prompts
        old_n = len(parse_segment_prompts(old)["segments"])
        new_n = len(parse_segment_prompts(new)["segments"])
        if old_n and (new_n == 0 or new_n * 2 < old_n):
            raise DocGuardError(
                f"保存已拦截：③现行 {old_n} 段，新内容只解析出 {new_n} 段，"
                "疑似内容残缺，覆盖会让⑤已生成段对不上。"
                "请刷新页面确认③全文后再保存；确要换整篇请走③上传导入。")
        return
    # 字节骤降（大文档才判，小文档正常改写不误拦）
    old_b = len(old.encode("utf-8"))
    new_b = len(new.encode("utf-8"))
    if old_b >= 2000 and new_b * 2 < old_b:
        raise DocGuardError(
            f"保存已拦截：「{name}」现行 {old_b} 字节，新内容只有 {new_b} 字节"
            "（不足一半），疑似内容残缺或串文档，未落盘。"
            "请刷新页面确认全文后再保存；确要换整篇请走上传导入。")
    # 结构骤降：标题数
    old_h = len(_HEADING.findall(old))
    new_h = len(_HEADING.findall(new))
    if old_h >= 4 and new_h * 2 < old_h:
        raise DocGuardError(
            f"保存已拦截：「{name}」现行 {old_h} 个标题，新内容只有 {new_h} 个"
            "（不足一半），疑似内容残缺或串文档，未落盘。"
            "请刷新页面确认全文后再保存；确要换整篇请走上传导入。")
