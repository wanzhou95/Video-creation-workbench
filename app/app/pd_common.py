"""商品短剧文件 IO 助手层（拆分第7b步自 product_drama.py 搬出，只搬不改）。

设定图目录/资产路径解析/③文档路径与加载/文档备份与 mtime 校验。
只依赖标准库；_IMG_EXTS/parse_segment_prompts 在 pd_segments，
函数内延迟直引防循环（pd_segments 顶层 import 本模块）。
转发层 product_drama.py 已于拆分7c删除，调用方与测试一律直引本模块。
"""
from __future__ import annotations

import shutil
from pathlib import Path


# ------------------------------------------------------------ ④ 设定图
def asset_home(project_root: Path, ep: str = "EP001") -> Path:
    """设定图目录：文件名即素材 ID，与段提示词上传素材清单一一对应。"""
    return project_root / "剧集" / ep / "设定图"


def shared_asset_home(project_root: Path) -> Path:
    """跨集共享设定图目录（漫剧④）：项目级 设定图/，文件名=资产 ID
    与商品④同口径，供⑤按文件名挂载；同一文件跨集只存一张。"""
    return project_root / "设定图"


def resolve_asset_path(home: Path, fname: str) -> Path:
    """按资产名找已落盘图：精确名优先，同名不同扩展名也算同一张。

    上传任意文件名图片时按③资产名落盘、扩展名按实际图片
    （提示词写 .png、选的是 .jpg 就存 .jpg），④⑤按 stem 对应，
    不要求用户先改名/转格式。找不到返回精确名路径（缺图口径）。
    """
    from .pd_segments import _IMG_EXTS  # 延迟直引防循环（pd_segments 顶层引本模块）
    exact = home / Path(str(fname)).name
    if exact.is_file():
        return exact
    if home.is_dir():
        for ext in _IMG_EXTS:
            cand = home / (exact.stem + ext)
            if cand.is_file():
                return cand
    return exact


def _prompts_path(project_root: Path, ep: str) -> Path:
    return project_root / "剧集" / ep / "视频提示词.md"


def load_segments(project_root: Path, ep: str = "EP001") -> dict:
    from .pd_segments import parse_segment_prompts  # 延迟直引防循环（pd_segments 顶层引本模块）
    f = _prompts_path(project_root, ep)
    if not f.is_file():
        return {"negative": "", "segments": [], "total_seconds": 0.0}
    return parse_segment_prompts(f.read_text(encoding="utf-8", errors="replace"))


def _backup_doc_version(p, f: Path) -> str:
    """覆盖文档前把旧版备份到同目录 历史/<名>_vN.md，返回项目相对路径。"""
    if not (f.is_file()
            and f.read_text(encoding="utf-8", errors="replace").strip()):
        return ""
    hist = f.parent / "历史"
    hist.mkdir(parents=True, exist_ok=True)
    stem = f.stem
    n = len(list(hist.glob(f"{stem}_v*.md"))) + 1
    dst = hist / f"{stem}_v{n}.md"
    while dst.exists():
        n += 1
        dst = hist / f"{stem}_v{n}.md"
    shutil.copyfile(f, dst)
    return dst.relative_to(p.root).as_posix()


def _check_doc_mtime(f: Path, expected_mtime: int | None, save_as: str) -> None:
    if f.is_file() and expected_mtime is not None \
            and int(f.stat().st_mtime) != int(expected_mtime):
        raise ValueError(f"{save_as} 已被修改（预览后又有新版本），"
                         "请刷新页面重新上传确认，避免覆盖他人改动")
