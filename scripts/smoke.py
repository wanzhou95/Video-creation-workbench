#!/usr/bin/env python3
"""aivideo 冒烟检查（零费用，只读）。

防低级崩溃：页面加载、JS 控制台报错/红条、接口连通、关键元素存在。
只发 GET 请求，不登录、不生成、不写任何数据。

用法（在 aivideo-dev 目录）：
    python scripts/smoke.py                 # 默认查 http://127.0.0.1:8001
    python scripts/smoke.py --base http://127.0.0.1:8001
    python scripts/smoke.py --static-only   # 不连服务，只查文件与 JS 语法
    python scripts/smoke.py --no-browser    # 跳过无头浏览器控制台检查
    python scripts/smoke.py --screenshot smoke.png

退出码：0 = 全部通过；1 = 有失败项（逐项打印 PASS/FAIL/SKIP）。
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "app" / "web"

results = []  # (status, name, detail)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def report(status, name, detail=""):
    results.append((status, name, detail))
    line = f"[{status}] {name}"
    if detail:
        line += f" — {detail}"
    print(line, flush=True)


def http_get(url, timeout=5):
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:  # 连接拒绝/超时等
        return None, f"{type(e).__name__}: {e}"


# ---------- 静态检查 ----------
def static_checks():
    index = WEB / "index.html"
    if not index.exists():
        report("FAIL", "静态:index.html 存在", str(index))
        return []
    html = index.read_text(encoding="utf-8")
    report("PASS", "静态:index.html 存在", f"{len(html)} 字符")

    scripts = re.findall(r'<script src="([^"?]+\.js)(?:\?[^"]*)?"></script>', html)
    if scripts:
        report("PASS", "静态:script 标签", "顺序 " + " → ".join(scripts))
    else:
        report("FAIL", "静态:script 标签", "index.html 未找到外链 script")
    # adapter 分段必须在 adapter.js 残余之前加载（拆分第3步约定）
    adapters = [s for s in scripts if s.startswith("adapter")]
    if "adapter.js" in scripts:
        report("FAIL", "adapter residual", "adapter.js should be deleted after 3i")
    elif adapters and adapters[-1] == "adapter-init.js" and scripts[-1] == "canvas3.js":
        report("PASS", "adapter load order", "adapter-init last, canvas3 after")
    else:
        report("FAIL", "adapter load order", f"scripts={scripts}")
    for name in scripts:
        p = WEB / name
        if p.exists() and p.stat().st_size > 0:
            report("PASS", f"静态:{name} 存在", f"{p.stat().st_size} 字节")
        else:
            report("FAIL", f"静态:{name} 存在", "缺失或为空")

    for marker, label in [
        ('id="sidebar"', "侧边栏 #sidebar"),
        ('id="toast"', "提示条 #toast"),
        ('data-nav="home"', "导航:创作"),
        ('data-nav="minsu"', "导航:民宿工作室"),
        ('data-nav="manju"', "导航:漫剧工作室"),
    ]:
        if marker in html:
            report("PASS", f"静态:关键元素 {label}")
        else:
            report("FAIL", f"静态:关键元素 {label}", f"index.html 未找到 {marker}")

    node = shutil.which("node")
    if not node:
        report("SKIP", "静态:JS 语法 (node --check)", "本机无 node")
    else:
        for name in scripts:
            p = WEB / name
            if not p.exists():
                continue
            r = subprocess.run([node, "--check", str(p)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
            if r.returncode == 0:
                report("PASS", f"静态:JS 语法 {name}")
            else:
                report("FAIL", f"静态:JS 语法 {name}", (r.stderr or r.stdout).strip()[:300])
        # DOM 桩按加载顺序执行全部脚本，抓跨段引用断裂（is not defined 类红条）
        stub = ROOT / "scripts" / "smoke_dom_stub.js"
        if stub.exists():
            r = subprocess.run([node, str(stub), str(WEB)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
            out = (r.stdout or "").strip()
            if r.returncode == 0:
                report("PASS", "静态:JS 加载执行 (DOM桩)", out.replace("\n", " | ")[:300])
            else:
                report("FAIL", "静态:JS 加载执行 (DOM桩)", (out + " " + (r.stderr or "")).strip()[:500])
        else:
            report("SKIP", "静态:JS 加载执行 (DOM桩)", "缺 scripts/smoke_dom_stub.js")
    return scripts


# ---------- HTTP 检查 ----------
def http_checks(base, scripts):
    base = base.rstrip("/")
    status, body = http_get(base + "/api/health")
    if status == 200:
        report("PASS", "接口:/api/health", body[:120].replace("\n", " "))
    else:
        report("FAIL", "接口:/api/health", f"HTTP {status} {body[:200]}（8001 没启动？先跑 启动测试8001.bat）")
        return False

    status, body = http_get(base + "/")
    if status == 200 and 'id="sidebar"' in body:
        report("PASS", "页面:GET /", f"HTTP 200，{len(body)} 字符，含 #sidebar")
    else:
        report("FAIL", "页面:GET /", f"HTTP {status}，{len(body)} 字符")

    for name in scripts:
        status, body = http_get(f"{base}/{name}")
        if status == 200 and len(body) > 0:
            report("PASS", f"页面:GET /{name}", f"{len(body)} 字符")
        else:
            report("FAIL", f"页面:GET /{name}", f"HTTP {status}（静态文件路由断了，页面会白屏/红条）")

    # 未登录访问项目列表：401 = 登录门正常；200 = 本机已有会话或未开登录；
    # 5xx/连不上 = 接口坏了。只读 GET，不带任何凭据。
    status, body = http_get(base + "/api/projects")
    if status in (200, 401, 403):
        report("PASS", "接口:/api/projects 连通", f"HTTP {status}" + ("（未登录被拦，登录门正常）" if status in (401, 403) else ""))
    else:
        report("FAIL", "接口:/api/projects 连通", f"HTTP {status} {body[:200]}")
    return True


# ---------- 无头浏览器检查（控制台报错/红条） ----------
BAD_TEXT = ["is not defined", "后端未连接", "未连接", "加载失败", "ReferenceError", "TypeError"]


def browser_checks(base, screenshot=None):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        report("SKIP", "浏览器:控制台报错", "未装 playwright（pip install playwright 后重试）")
        return
    # 沙箱预检：Playwright 驱动 node 起不来就直接 SKIP，避免 asyncio 噪音刷屏
    try:
        import playwright as _pw
        driver = Path(_pw.__file__).parent / "driver" / "node.exe"
        if driver.exists():
            # Playwright 用 asyncio overlapped 管道拉驱动，沙箱恰好拦这个；
            # 用同方式预检，拦下就 SKIP，不让 asyncio 噪音刷屏
            import asyncio
            async def _probe():
                proc = await asyncio.create_subprocess_exec(
                    str(driver), "--version",
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
                await proc.communicate()
                return proc.returncode
            if asyncio.run(_probe()) != 0:
                raise OSError("driver node 启动失败")
    except Exception:
        report("SKIP", "浏览器:控制台报错", "Playwright 驱动在本环境起不来（沙箱 WinError 5）；本机终端跑 python scripts/smoke.py 可完整查，控制台类崩溃已由 DOM桩覆盖")
        return
    console_errors, page_errors = [], []
    try:
        with sync_playwright() as pw:
            browser = None
            last_err = None
            for kwargs in ({}, {"channel": "msedge"}, {"channel": "chrome"}):
                try:
                    browser = pw.chromium.launch(headless=True, **kwargs)
                    break
                except Exception as e:
                    last_err = e
            if browser is None:
                report("SKIP", "浏览器:控制台报错", f"无可用浏览器内核: {str(last_err)[:200]}")
                return
            page = browser.new_page()
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.goto(base.rstrip("/") + "/", wait_until="networkidle", timeout=30000)
            page.wait_for_timeout(2500)

            if page.query_selector("#sidebar"):
                report("PASS", "浏览器:#sidebar 渲染")
            else:
                report("FAIL", "浏览器:#sidebar 渲染", "页面打开了但侧边栏没渲染出来")
            nav = page.query_selector_all(".nav-item")
            if len(nav) >= 3:
                report("PASS", "浏览器:导航项渲染", f"{len(nav)} 项")
            else:
                report("FAIL", "浏览器:导航项渲染", f"只有 {len(nav)} 项")
            gate = page.query_selector("#loginGate")
            report("PASS", "浏览器:登录门状态", "未登录，登录门已弹出（正常）" if gate else "无登录门（已有会话或未开登录）")

            toast = page.query_selector("#toast")
            toast_text = (toast.inner_text() if toast else "").strip()
            bad = [t for t in BAD_TEXT if t in toast_text]
            if bad:
                report("FAIL", "浏览器:红条/错误提示", f"toast 显示: {toast_text[:200]}")
            else:
                report("PASS", "浏览器:红条/错误提示", "无错误红条" + (f"（toast: {toast_text[:80]}）" if toast_text else ""))

            body_text = page.inner_text("body")[:20000]
            bad = [t for t in BAD_TEXT if t in body_text]
            # “未连接”可能出现在正常文案里，只对强信号报错
            strong = [t for t in bad if t in ("is not defined", "ReferenceError", "TypeError", "后端未连接")]
            if strong:
                report("FAIL", "浏览器:页面错误文案", f"页面含 {strong}")
            else:
                report("PASS", "浏览器:页面错误文案", "无 is not defined / 后端未连接")

            if screenshot:
                page.screenshot(path=screenshot)
                report("PASS", "浏览器:截图", screenshot)
            browser.close()
    except Exception as e:
        msg = str(e)
        if "WinError 5" in msg or "拒绝访问" in msg or "Cannot launch" in msg:
            # MuseLink 沙箱拦多进程浏览器驱动；本机终端直跑可过。控制台类
            # 崩溃已由 DOM 桩加载检查覆盖，这里降级 SKIP 不误报 FAIL。
            report("SKIP", "浏览器:控制台报错", "沙箱拦 Playwright 驱动（WinError 5）；本机终端跑 python scripts/smoke.py 可完整查，或看 DOM桩结果")
        else:
            report("FAIL", "浏览器:打开页面", f"{type(e).__name__}: {msg[:300]}")
        return

    if page_errors:
        report("FAIL", "浏览器:JS 未捕获异常 (pageerror)", " | ".join(page_errors)[:400])
    else:
        report("PASS", "浏览器:JS 未捕获异常 (pageerror)", "无")
    # 401 类资源错误在未登录时属预期，只报非 401 的控制台错误
    real = [c for c in console_errors if "401" not in c and "favicon" not in c]
    if real:
        report("FAIL", "浏览器:控制台 error", " | ".join(real)[:400])
    else:
        report("PASS", "浏览器:控制台 error", "无（401/favicon 已忽略）")


def main():
    ap = argparse.ArgumentParser(description="aivideo 冒烟检查（零费用，只读）")
    ap.add_argument("--base", default="http://127.0.0.1:8001", help="服务地址，默认 dev 8001")
    ap.add_argument("--static-only", action="store_true", help="只查文件与 JS 语法，不连服务")
    ap.add_argument("--no-browser", action="store_true", help="跳过无头浏览器检查")
    ap.add_argument("--screenshot", default=None, help="浏览器截图保存路径")
    args = ap.parse_args()

    print(f"== aivideo 冒烟检查 base={args.base} ==")
    scripts = static_checks()
    if not args.static_only:
        alive = http_checks(args.base, scripts)
        if alive and not args.no_browser:
            browser_checks(args.base, args.screenshot)
        elif not alive:
            report("SKIP", "浏览器:控制台报错", "服务未连通，先启动 8001")

    fails = [r for r in results if r[0] == "FAIL"]
    skips = [r for r in results if r[0] == "SKIP"]
    passes = [r for r in results if r[0] == "PASS"]
    print(f"== 结果: PASS {len(passes)} / FAIL {len(fails)} / SKIP {len(skips)} ==")
    if fails:
        print("失败项:")
        for _, name, detail in fails:
            print(f"  - {name}: {detail}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
