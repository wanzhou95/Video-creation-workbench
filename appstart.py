r"""启动内网穿透客户端：本地 8000 → https://app.qinjieyichao.top

用法（项目根目录 F:\AItool\aivideo）：
    .\app\.venv\Scripts\python.exe appstart.py
或直接双击 appstart.bat。

它只做一件事：把 tunnel\frpc.exe 拉起来，并把隧道日志实时显示在本窗口。
后端没起也照样能起隧道，但会先警告——那种情况公网打开是 502。
停止：在本窗口按 Ctrl+C。

为什么不用 frpc.exe 直接跑：
1. 系统里如果有 HTTP_PROXY/HTTPS_PROXY，frp 会当成隧道代理用，直接报
   DialTcpByHttpProxy error；本脚本启动前会把这些变量清掉。
2. 日志写进 frpc.log，本窗口看不到；这里做了 tail，出错能第一时间看见。
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TUNNEL_DIR = ROOT / "tunnel"
FRPC = TUNNEL_DIR / "frpc.exe"
CONF = TUNNEL_DIR / "frpc.toml"
LOG = TUNNEL_DIR / "frpc.log"

DEFAULT_PORT = 8000
DEFAULT_DOMAIN = "app.qinjieyichao.top"

PROXY_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
              "http_proxy", "https_proxy", "all_proxy",
              "NO_PROXY", "no_proxy")


# ---------------------------------------------------------------- 终端美化
def _setup_console() -> None:
    """UTF-8 输出 + 开启 Windows 控制台 ANSI 颜色。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace",
                               line_buffering=True, write_through=True)
        except Exception:
            pass
    if sys.platform != "win32":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
    except Exception:
        pass


def _c(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m"


# ---------------------------------------------------------------- 环境检查
def read_conf() -> tuple[str, int]:
    """从 frpc.toml 里读出对外域名和本地端口，读不到就用默认值。"""
    domain, port = DEFAULT_DOMAIN, DEFAULT_PORT
    try:
        import tomllib

        data = tomllib.loads(CONF.read_text(encoding="utf-8"))
        proxy = (data.get("proxies") or [{}])[0]
        domains = proxy.get("customDomains") or []
        if domains:
            domain = str(domains[0])
        if proxy.get("localPort"):
            port = int(proxy["localPort"])
    except Exception:
        pass
    return domain, port


def backend_ok(port: int, timeout: float = 2.0) -> bool:
    """端口开着不代表后端能用，探一下 /api/health 才算数。"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/api/health", timeout=timeout) as r:
            return 200 <= r.status < 300
    except Exception:
        return False


def frpc_running() -> bool:
    """是否已经有 frpc 在跑（重复启动会报 proxy [workbench] already exists）。"""
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq frpc.exe"],
                             capture_output=True, text=True, timeout=8,
                             encoding="utf-8", errors="replace").stdout
        return "frpc.exe" in out
    except Exception:
        return False


def _clear_proxy_env() -> list[str]:
    """清掉代理变量，返回被清掉的变量名（用来告诉用户为什么）。"""
    cleared = []
    for key in PROXY_VARS:
        if os.environ.pop(key, None) is not None:
            cleared.append(key)
    return cleared


# ---------------------------------------------------------------- 日志跟随
def _tail_loop(proc: subprocess.Popen, start_pos: int, on_success) -> None:
    """把 frpc.log 的新增内容打到本窗口，直到 frpc 退出。"""
    success_shown = False
    while proc.poll() is None:
        size = LOG.stat().st_size if LOG.exists() else 0
        if size < start_pos:  # 日志被轮转/清空
            start_pos = 0
        if size > start_pos:
            try:
                with open(LOG, "rb") as f:
                    f.seek(start_pos)
                    chunk = f.read(size - start_pos)
                start_pos = size
                for raw in chunk.decode("utf-8", "replace").splitlines():
                    line = raw.strip()
                    if not line:
                        continue
                    if "start proxy success" in line:
                        print(_c("  [frp] " + line, "32"))
                        if not success_shown:
                            on_success()
                            success_shown = True
                    elif "[E]" in line or "error" in line.lower():
                        print(_c("  [frp] " + line, "31"))
                    elif "[W]" in line:
                        print(_c("  [frp] " + line, "33"))
                    else:
                        print(_c("  [frp] " + line, "90"))
            except Exception:
                pass
        time.sleep(0.3)


# ---------------------------------------------------------------- 主流程
def main() -> int:
    _setup_console()
    domain, port = read_conf()

    print()
    print(_c("  内网穿透 · 本地服务上公网", "1;36"))
    print(_c("  " + "-" * 56, "90"))

    if not FRPC.exists():
        print(_c(f"[X] 找不到 {FRPC}", "31"))
        print("    tunnel 目录应该包含 frpc.exe / frpc.toml / start_frp.bat。")
        return 1
    if not CONF.exists():
        print(_c(f"[X] 找不到配置文件 {CONF}", "31"))
        return 1
    if frpc_running():
        print(_c("[=] 已经有一个 frpc 在跑了，不再重复启动。", "36"))
        print(f"    公网地址： {_c('https://' + domain, '32')}")
        print("    要重启的话，先把那个 frpc 窗口关掉（或结束 frpc.exe 进程）。")
        return 0

    cleared = _clear_proxy_env()
    if cleared:
        print(_c(f"[i] 已清除代理变量 {', '.join(cleared)}（frp 会把它当隧道代理用）", "90"))

    if backend_ok(port):
        print(f"[✓] 本地 {port} 后端正常")
    else:
        print(_c(f"[!] 本地 {port} 没有响应，公网打开会 502。", "33"))
        print(_c("    先把后端起来（双击 openstart.py 里那套，或 uvicorn），或者忽略继续。", "33"))

    # 记录启动前的日志长度，只显示本次新增的部分
    start_pos = LOG.stat().st_size if LOG.exists() else 0

    print(_c("[>] 启动 frpc…", "36"))
    try:
        proc = subprocess.Popen(
            [str(FRPC), "-c", str(CONF)],
            cwd=str(TUNNEL_DIR),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception as e:
        print(_c(f"[X] 启动失败：{type(e).__name__}: {e}", "31"))
        return 1

    def on_success() -> None:
        line = "=" * 60
        print()
        print(_c(line, "36"))
        print(_c("  🎉 公网地址", "1;36"))
        print()
        print("     " + _c("https://" + domain, "1;32"))
        print()
        print(f"     本地地址   http://127.0.0.1:{port}/")
        print(_c("     停止服务   在本窗口按 Ctrl+C", "90"))
        print(_c(line, "36"))
        print()

    try:
        _tail_loop(proc, start_pos, on_success)
    except KeyboardInterrupt:
        print()
        print(_c("[>] 收到 Ctrl+C，正在断开隧道…", "33"))
    finally:
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=6)
                print(_c("[✓] 隧道已关闭", "32"))
            except Exception:
                pass

    code = proc.poll()
    if code not in (None, 0) and code > 0:
        print()
        print(_c(f"[!] frpc 异常退出（错误码 {code}），常见原因：", "33"))
        print("    1. 服务器 7000 端口没放行（腾讯云安全组）→ 表现为 i/o timeout")
        print("    2. 家里网络断了")
        print("    3. 服务器 frps 停了（systemctl status frps）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
