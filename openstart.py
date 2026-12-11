r"""一键启动：后端 + Cloudflare 临时隧道，并打印公网域名。

用法（仓库根目录 F:\AItool\aivideo）：
    .\app\.venv\Scripts\python.exe openstart.py
或双击配套的 openstart.bat。

它做三件事：
1. 在**新窗口**里启动 FastAPI 后端（端口 8000，日志留在那个窗口，关窗即停）；
2. 在**当前窗口**前台运行 cloudflared quick tunnel，从它的输出里抓
   https://xxxx.trycloudflare.com 这个随机域名；
3. 打印本地地址 + 公网地址，把公网地址写入 logs\tunnel-url.txt 并尽量复制到剪贴板。

停止：在本窗口按 Ctrl+C → 隧道退出，同时把后端窗口一起关掉。
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP_DIR = ROOT / "app"
CLOUDFLARED = ROOT / "tools" / "cloudflared.exe"
URL_FILE = ROOT / "logs" / "tunnel-url.txt"

PORT = 8000
HOST_PORT = f"127.0.0.1:{PORT}"
URL_RE = re.compile(r"https://[a-z0-9][a-z0-9-]*\.trycloudflare\.com")

CREATE_NEW_CONSOLE = 0x00000010  # Windows: 给子进程开一个独立控制台窗口
CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008  # Windows: 完全脱离控制台；不脱离则 AttachConsole 会被拒（err=5）


# ---------------------------------------------------------------- 终端美化
def _setup_console() -> None:
    """UTF-8 输出 + 开启 Windows 控制台 ANSI 颜色（老 conhost 需要手动开）。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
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
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except Exception:
        pass


def _c(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m"


# ---------------------------------------------------------------- 环境检查
def port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.4)
        return s.connect_ex(("127.0.0.1", port)) == 0


def local_healthy(timeout: float = 2.5) -> bool:
    """端口开着不代表后端能用（uvicorn 退出瞬间仍占端口）。探一下 /api/health 才算数。"""
    try:
        import urllib.request

        with urllib.request.urlopen(f"http://{HOST_PORT}/api/health", timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def pick_python() -> str:
    """优先用 app/.venv 里的解释器；退而求其次用当前解释器。"""
    for rel in ("app/.venv/Scripts/python.exe", "app/.venv/bin/python"):
        p = ROOT / rel
        if p.exists():
            return str(p)
    return sys.executable


def preflight() -> tuple[str, list[str]]:
    """返回 (python 路径, 错误列表)。"""
    errors: list[str] = []

    if not (APP_DIR / ".env").exists():
        errors.append(f"缺少 {APP_DIR / '.env'} —— 先复制 app/.env.example 并填好密钥")
    if not CLOUDFLARED.exists():
        errors.append(
            f"缺少 {CLOUDFLARED}\n"
            "    下载：https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe\n"
            f"    放到：{CLOUDFLARED.parent}"
        )
    if sys.platform != "win32":
        errors.append("本脚本按 Windows 编写（依赖 CREATE_NEW_CONSOLE / cloudflared.exe）")

    return pick_python(), errors


def warn_if_no_password() -> None:
    """ADMIN_PASSWORD 为空 = 公网免密，等于把付费接口公开。这里只提醒，不拦。"""
    env = APP_DIR / ".env"
    try:
        for line in env.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.strip().startswith("ADMIN_PASSWORD="):
                if not line.split("=", 1)[1].strip():
                    print(_c("  ⚠ 注意：ADMIN_PASSWORD 为空，公网访问者可直接调用付费接口（生产/LLM）。", "33"))
                    print(_c("    只想自己临时看可以忽略；要发给别人建议先在 app\\.env 里填个密码。", "33"))
                    print()
                break
    except Exception:
        pass


# ---------------------------------------------------------------- 启动后端
_QUICKEDIT_OFF = r"""
import ctypes, sys, time
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.CreateFileW.restype = ctypes.c_void_p
k32.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
                            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
                            ctypes.c_void_p]
GENERIC_READ, GENERIC_WRITE, OPEN_EXISTING = 0x80000000, 0x40000000, 3
EXTENDED, QUICKEDIT = 0x0080, 0x0040
pid = int(sys.argv[1])
for _ in range(20):
    if k32.AttachConsole(pid):
        # 必须自己开 CONIN$：本进程的 stdin 是 NUL，GetStdHandle 拿到的是无效句柄
        h = k32.CreateFileW("CONIN$", GENERIC_READ | GENERIC_WRITE, 0, None,
                            OPEN_EXISTING, 0, None)
        if h and h != ctypes.c_void_p(-1).value:
            mode = ctypes.c_uint(0)
            if k32.GetConsoleMode(ctypes.c_void_p(h), ctypes.byref(mode)):
                k32.SetConsoleMode(ctypes.c_void_p(h),
                                   ctypes.c_uint((mode.value | EXTENDED) & ~QUICKEDIT))
        k32.FreeConsole()
        break
    time.sleep(0.2)
"""


def disable_quickedit(python: str, pid: int) -> None:
    """关掉后端那个控制台窗口的「快速编辑」模式（Windows 专有，失败不影响启动）。

    为什么必须关：Windows 控制台只要被鼠标拖选一下就会进入「选择」模式，
    此时任何往它写 stdout 的进程都会被内核挂起。后端日志就写在这个窗口里，
    所以用户在那个窗口里随手一划，后端就整个冻住——现象是端口还在 LISTENING、
    TCP 能连上、但 HTTP 一个字节都不回，Cloudflare 等满 100 秒报 524。
    窗口标题会变成「选择 xxx.exe」，这是判断依据。
    """
    if os.name != "nt":
        return
    try:
        subprocess.run(
            [python, "-c", _QUICKEDIT_OFF, str(pid)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=8, creationflags=DETACHED_PROCESS,
        )
    except Exception:
        pass


def start_backend(python: str) -> subprocess.Popen | None:
    if port_open(PORT):
        if local_healthy():
            print(_c(f"[=] 端口 {PORT} 已被占用，复用已在运行的后端（不再新开窗口）", "36"))
            return None
        # 端口被占但健康检查不过：多半是上一个后端正在退出，等它放开端口
        print(_c(f"[=] 端口 {PORT} 被占用但后端无响应，等它退出…", "33"))
        deadline = time.time() + 8
        while time.time() < deadline and port_open(PORT):
            time.sleep(0.5)
        if port_open(PORT):
            print(_c(f"[!] 端口 {PORT} 被一个不响应的后端占着，直接复用会让页面一直 524。", "31"))
            print(_c("    最常见原因：那个后端窗口被鼠标拖选过（标题变成「选择 …」），进程被挂起了。", "33"))
            print(_c("    处理：点一下那个黑窗口按 Esc；或关掉它再重跑本脚本。", "33"))
            return None

    print(_c(f"[>] 启动后端窗口 → http://{HOST_PORT}/", "36"))
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    # 直接起 uvicorn，而不是调 start.py：
    # start.py 带 reload（会再 fork 一个子进程，父进程 terminate 杀不干净），
    # 且它的依赖预检会拦 requests 之类与启动无关的包。
    proc = subprocess.Popen(
        [python, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(PORT)],
        cwd=str(APP_DIR),
        env=env,
        creationflags=CREATE_NEW_CONSOLE,
    )
    # 立刻关掉这个窗口的快速编辑，避免误拖选就把后端冻住（见 disable_quickedit 注释）
    disable_quickedit(python, proc.pid)

    # 等「端口通 + 真能应答」两件事都成立，最多 30s。
    # 只等端口是不够的：进程被挂起时端口照样 LISTENING，那时报「就绪」等于骗人。
    deadline = time.time() + 30
    started = time.time()
    while time.time() < deadline:
        if port_open(PORT) and local_healthy(1.0):
            print(_c(f"[✓] 后端就绪（{int(time.time() - started)}s）", "32"))
            try:
                webbrowser.open(f"http://{HOST_PORT}/")
            except Exception:
                pass
            return proc
        if proc.poll() is not None:
            print(_c(f"[X] 后端启动失败（退出码 {proc.returncode}），看它自己的窗口报错", "31"))
            return None
        time.sleep(0.4)

    print(_c("[!] 30s 内没等到端口就绪，继续尝试建隧道（可能仍会成功）", "33"))
    return proc


# ---------------------------------------------------------------- 启动隧道
def start_tunnel() -> tuple[subprocess.Popen, str | None]:
    cmd = [str(CLOUDFLARED), "tunnel", "--url", f"http://{HOST_PORT}", "--no-autoupdate"]
    print(_c("[>] 建立 Cloudflare 临时隧道…", "36"))
    proc = subprocess.Popen(
        cmd,
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )

    public_url: str | None = None
    deadline = time.time() + 60
    lines: list[str] = []
    assert proc.stdout is not None

    # 先读到域名为止（之后的日志交给 stream_tunnel_logs 继续消费）
    while time.time() < deadline:
        line = proc.stdout.readline()
        if not line:
            if proc.poll() is not None:
                break
            continue
        lines.append(line)
        m = URL_RE.search(line)
        if m and not public_url:
            public_url = m.group(0)
            break

    if not public_url:
        joined = "".join(lines)
        if "429" in joined or "Too Many Requests" in joined:
            print(_c("[X] Cloudflare 拒绝了这次建隧道请求：429 频率限制。", "31"))
            print("    匿名 quick tunnel 对同一 IP 有配额（短时间内建太多次会触发），不是网络坏了。")
            print("    脚本会自动退避重试；如果连续失败，等 10 分钟再手动跑一次即可。")
        else:
            print(_c("[X] 没能从 cloudflared 输出里抓到域名，下面是它的原始输出：", "31"))
        for line in lines[-25:]:
            print("    " + line.rstrip())
        return proc, None

    # 把已经读到的日志（precheck 表格之类）补印出来，方便判断链路是否健康
    for line in lines:
        if "quick Tunnel has been created" in line or "Visit it at" in line:
            continue
        print(_c("  [tunnel] ", "90") + line.rstrip())

    return proc, public_url


def stream_tunnel_logs(proc: subprocess.Popen) -> None:
    """域名打印之后，继续把隧道日志透传到本窗口，直到进程退出。"""
    assert proc.stdout is not None
    for line in proc.stdout:
        text = line.rstrip()
        if not text:
            continue
        if "Registered tunnel connection" in text:
            print(_c("  [tunnel] " + text, "32"))
        else:
            print(_c("  [tunnel] " + text, "90"))


# ---------------------------------------------------------------- 收尾杂活
def save_url(url: str) -> Path | None:
    try:
        URL_FILE.parent.mkdir(parents=True, exist_ok=True)
        URL_FILE.write_text(url + "\n", encoding="utf-8")
        return URL_FILE
    except Exception:
        return None


def copy_to_clipboard(text: str) -> bool:
    try:
        subprocess.run("clip", input=text.encode("utf-16le"), shell=True, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def banner(public_url: str) -> None:
    local = f"http://{HOST_PORT}/"
    line = "=" * 66
    print()
    print(_c(line, "36"))
    print(_c("  🎉 公网地址（可直接发给别人）", "1;36"))
    print()
    print("     " + _c(public_url, "1;32"))
    print()
    print(f"     带项目打开： {public_url}/?p=minsu_test")
    print()
    print(_c(line, "36"))
    print(f"  本地地址   {local}")
    print(f"  后端窗口   另一个控制台窗口（关它 = 停后端）")
    print(f"  域名已写入 {URL_FILE.relative_to(ROOT) if URL_FILE.is_relative_to(ROOT) else URL_FILE}")
    print(_c("  停止服务   在本窗口按 Ctrl+C", "90"))
    print(_c(line, "36"))
    print()
    # 输出被重定向到文件/管道时 Python 是块缓冲，这里强制刷一次，域名立即可见
    try:
        sys.stdout.flush()
    except Exception:
        pass


# ---------------------------------------------------------------- 主流程
def main() -> int:
    _setup_console()
    print()
    print(_c("  AI 视频与漫剧工作台 · 一键启动（后端 + 公网隧道）", "1;36"))
    print(_c("  " + "-" * 62, "90"))

    python, errors = preflight()
    if errors:
        for e in errors:
            print(_c("[X] " + e, "31"))
        return 1

    warn_if_no_password()

    # 清掉上次的域名文件，避免隧道没起来时有人误用已失效的旧地址
    try:
        URL_FILE.unlink(missing_ok=True)
    except Exception:
        pass

    backend = start_backend(python)
    if backend is None and not port_open(PORT):
        print(_c("[X] 后端没起来，隧道建了也没用，先解决上面的报错。", "31"))
        return 1

    # 匿名 quick tunnel 有频率配额：偶发 429 时自动退避重试，省得手动等
    MAX_TRIES = 3
    RETRY_WAIT = 45
    tunnel, public_url = None, None
    for attempt in range(1, MAX_TRIES + 1):
        tunnel, public_url = start_tunnel()
        if public_url:
            break
        if tunnel and tunnel.poll() is None:
            try:
                tunnel.terminate()
                tunnel.wait(timeout=5)
            except Exception:
                pass
        if attempt < MAX_TRIES:
            print(_c(f"[!] 第 {attempt}/{MAX_TRIES} 次没建成，{RETRY_WAIT}s 后自动重试（Ctrl+C 可取消）", "33"))
            try:
                time.sleep(RETRY_WAIT)
            except KeyboardInterrupt:
                print()
                print(_c("[>] 已取消。", "33"))
                public_url = None
                break

    if not public_url:
        # 隧道失败不代表白干：后端留着，本地照样能看
        print()
        if backend and backend.poll() is None:
            print(_c(f"  后端仍在运行： http://{HOST_PORT}/   （关掉那个后端窗口即停止）", "36"))
        else:
            print(_c(f"  本地地址： http://{HOST_PORT}/   （后端未由本脚本启动）", "36"))
        print(_c("  公网域名：等 10 分钟再跑一次 openstart.py 即可（脚本会自动重试）。", "90"))
        return 1

    if save_url(public_url) is None:
        print(_c("[!] 域名写入文件失败（logs 目录不可写），只显示在本窗口", "33"))
    copied = copy_to_clipboard(public_url)
    banner(public_url)
    # 隧道通了但本地后端没响应时，公网会返回 502 —— 这里先探一次，别让人白试
    if not local_healthy():
        print(_c(f"[!] 本地 {HOST_PORT} 没有响应，公网打开会 502。", "33"))
        print(_c("    检查后端窗口是否已退出，或先结束占用 8000 端口的进程再重启本脚本。", "33"))
        print()
    if copied:
        print(_c("  （域名已复制到剪贴板）", "90"))
    print(_c("  隧道日志如下，保持本窗口开着即可。Ctrl+C 退出。", "90"))
    print()

    try:
        stream_tunnel_logs(tunnel)
    except KeyboardInterrupt:
        print()
        print(_c("[>] 收到 Ctrl+C，正在停止…", "33"))
    finally:
        for name, proc in (("隧道", tunnel), ("后端", backend)):
            if proc and proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=6)
                    print(_c(f"[✓] {name}已停止", "32"))
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
        print(_c("[✓] 已退出。隧道域名已失效，下次启动会换新域名。", "90"))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n已取消。")
        sys.exit(130)
