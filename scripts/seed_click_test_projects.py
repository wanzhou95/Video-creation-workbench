#!/usr/bin/env python3
"""给点测账号在 dev 种项目：复制指定项目、归属改测试账号（只动 dev 数据）。

用法: python scripts/seed_click_test_projects.py <测试账号> [源项目ID...]
默认源: product_20261217_1（团2） 12121（丝瓜抹布）
复制为 click_<源ID>，改 project.json/config 的 owner；已存在则跳过。
发布前更新快照后重跑一次即可。线上数据绝不碰（只在 aivideo-dev 内运行）。
"""
import json, shutil, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
assert ROOT.name == "aivideo-dev", f"只允许在 aivideo-dev 运行，当前 {ROOT}"

def main():
    if len(sys.argv) < 2:
        print(__doc__); return 2
    owner = sys.argv[1]
    sources = sys.argv[2:] or ["product_20261217_1", "12121"]
    for src in sources:
        sdir = ROOT / "projects" / src
        ddir = ROOT / "projects" / f"click_{src}"
        if not sdir.is_dir():
            print(f"SKIP 源项目不存在 {src}"); continue
        if ddir.exists():
            print(f"SKIP 已种过 click_{src}"); continue
        shutil.copytree(sdir, ddir, ignore=shutil.ignore_patterns("*.mp4", "*.mov"))
        for name in ("project.json", "config.json"):
            f = ddir / name
            if f.exists():
                try:
                    d = json.loads(f.read_text(encoding="utf-8"))
                    d["owner"] = owner
                    f.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
                except Exception as e:
                    print(f"  {name} 改 owner 失败: {e}")
        print(f"OK click_{src} owner={owner}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
