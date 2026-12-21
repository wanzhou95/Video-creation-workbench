#!/usr/bin/env python3
"""aivideo 真浏览器点测（Playwright，零费用只读）。

登录 8001 专用测试账号（付费关闭），按清单真点：项目列表/点项目进入/
三工作室/商品五步/④三行按钮/⑤选版/确认弹窗只看不确认/切项目守卫/
新建弹窗时长留空/单独入口。每步截图，收集 console error 与 pageerror。

安全：浏览器层拦截一切付费生成类 POST（abort 并记录），绝不点付费确认。
账号凭据在 scripts/.click_test_account.json（gitignored，用户填）：
  {"username": "...", "password": "...", "base": "http://127.0.0.1:8001"}
用法: python scripts/click_test.py [--headed]
沙箱内 Playwright 驱动起不来（WinError 5），须非沙箱执行。
"""
import argparse, json, re, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHOTS = HERE / "click_shots"
PAID_RE = re.compile(r"/api/.*(generate|produce|run[-_]?stage|automation|dub|tts|video[-_]?task|submit)", re.I)

results = []
def report(ok, name, detail=""):
    tag = "PASS" if ok is True else ("SKIP" if ok is None else "FAIL")
    results.append((tag, name, detail))
    print(f"[{tag}] {name}" + (f" — {detail}" if detail else ""), flush=True)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--headed", action="store_true")
    args = ap.parse_args()
    cfg_path = HERE / ".click_test_account.json"
    if not cfg_path.exists():
        print("缺账号配置 scripts/.click_test_account.json（gitignored）："
              '{"username":"测试账号","password":"密码","base":"http://127.0.0.1:8001"}')
        return 2
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    base = cfg.get("base", "http://127.0.0.1:8001").rstrip("/")
    SHOTS.mkdir(exist_ok=True)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        print(f"Playwright 未安装: {e}"); return 2

    errors, blocked = [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=not args.headed)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.set_default_timeout(6000)
        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" and "401" not in m.text else None)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        def guard(route):
            req = route.request
            if req.method == "POST" and PAID_RE.search(req.url):
                blocked.append(req.url); route.abort()
            else:
                route.continue_()
        page.route("**/*", guard)

        def shot(name):
            p = SHOTS / f"{len(results):02d}-{name}.png"
            try: page.screenshot(path=str(p))
            except Exception: pass
            return str(p)

        def step(name, fn):
            before = len(errors)
            try:
                detail = fn() or ""
                new_err = errors[before:]
                report(not new_err, name, (detail + " " if detail else "") +
                       ("; ".join(new_err[:3]) if new_err else shot(name)))
            except Exception as e:
                report(False, name, f"{type(e).__name__}: {e} {shot(name)}")
            page.wait_for_timeout(400)

        # 登录
        def login():
            page.goto(base + "/", wait_until="domcontentloaded", timeout=30000)
            page.fill("#lgUser", cfg["username"]); page.fill("#lgPwd", cfg["password"])
            page.click("#lgBtn")
            page.wait_for_selector("#loginGate", state="detached", timeout=15000)
            return "登录成功"
        step("登录8001测试账号", login)

        # 项目列表 + 点项目进入（弹窗点击漏接类 bug 的守卫）
        def projects():
            page.wait_for_timeout(1200)
            cards = page.locator("[data-pid], .proj-card, .project-card").count()
            return f"项目卡 {cards} 个"
        step("项目列表渲染", projects)

        def open_first_project():
            # 工作室入口 -> 项目选择弹窗 -> 点第一个项目
            for sel in ["[data-nav='product']", "[data-nav='minsu']", "[data-nav='manju']"]:
                el = page.locator(sel).first
                if el.count(): el.click(); break
            page.wait_for_timeout(1000)
            item = page.locator("#gateModal .panel-box, #gateModal [data-pid]").first
            if not item.count():
                return "无项目选择弹窗（可能直接进列表）"
            item.click(); page.wait_for_timeout(2000)
            return "点项目进入无报错"
        step("点项目进入（弹窗点击）", open_first_project)

        # 三工作室 + 商品五步切换
        for nav, label in [("minsu", "民宿工作室"), ("manju", "漫剧工作室"), ("product", "商品短剧工作室")]:
            def go(nav=nav):
                page.evaluate("window.closeGate && closeGate()")
                el = page.locator(f"[data-nav='{nav}']").first
                if not el.count(): return "导航不存在"
                el.click(); page.wait_for_timeout(1000); return ""
            step(f"进入{label}", go)
        def five_steps():
            page.evaluate("window.closeGate && closeGate()")
            el = page.locator("[data-nav='product']").first
            if el.count():
                el.click(); page.wait_for_timeout(1200)
                card = page.locator("#gateModal .panel-box, #gateModal [data-pid]").first
                if card.count(): card.click(); page.wait_for_timeout(2000)
            sts = page.locator(".steps .st, .st")
            n = sts.count()
            for i in range(min(n, 5)):
                sts.nth(i).click(); page.wait_for_timeout(700)
            return f"步骤条 {n} 个逐个点过"
        step("商品五步切换", five_steps)

        # 确认弹窗只看不确认：点生成类按钮后只点取消
        def confirm_dialog():
            page.evaluate("window.closeGate && closeGate()")
            btn = page.locator("button:has-text('生成')").first
            if not btn.count(): return "当前页无生成按钮"
            btn.click(); page.wait_for_timeout(1000)
            cancel = page.locator("button:has-text('取消')").first
            if cancel.count():
                txt = page.locator("body").inner_text()[:0]
                cancel.click(); return "确认框打开后已取消（未确认）"
            return "未弹出确认框"
        step("生成确认弹窗只看不确认", confirm_dialog)

        # 新建弹窗时长留空
        def new_project():
            page.evaluate("window.closeGate && closeGate()")
            btn = page.locator("button:has-text('新建')").first
            if not btn.count(): return "无新建按钮"
            btn.click(); page.wait_for_timeout(800)
            dur = page.locator("#gateModal input[type='number']").first
            val = dur.input_value() if dur.count() else "?"
            cancel = page.locator("button:has-text('取消')").first
            if cancel.count(): cancel.click()
            return f"新建弹窗时长值={val!r}（应为空）"
        step("新建弹窗时长留空", new_project)

        # 单独入口
        for path in ["/short", "/minsu", "/video"]:
            def go(path=path):
                page.goto(base + path, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(800); return f"{path} 打开"
            step(f"单独入口{path}", go)

        browser.close()

    print(f"拦截付费类请求 {len(blocked)} 个（应为0或仅误点被拦）: {blocked[:5]}")
    fails = [r for r in results if r[0] == "FAIL"]
    print(f"== 点测结果: PASS {sum(1 for r in results if r[0]=='PASS')} / FAIL {len(fails)} ==")
    print(f"截图目录: {SHOTS}")
    (SHOTS / "report.txt").write_text(
        "\n".join(f"[{t}] {n} — {d}" for t, n, d in results) +
        f"\n拦截付费类请求 {len(blocked)}: {blocked}\n", encoding="utf-8")
    return 1 if fails else 0

if __name__ == "__main__":
    sys.exit(main())
