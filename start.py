"""一键启动 AI 视频与漫剧平台。
直接运行: python start.py
"""
import os, sys, webbrowser, socket, time

ROOT = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(ROOT, "app")

# 强制用项目 venv 的 python（PATH 上是 anaconda，直接跑会缺依赖/跑错环境）
_VENV_PY = os.path.join(APP_DIR, ".venv", "Scripts", "python.exe")
if not os.path.exists(_VENV_PY):
    # 测试目录(aivideo-dev)无独立 venv 时共用线上目录的 venv
    _sibling = os.path.join(os.path.dirname(ROOT), "aivideo", "app", ".venv", "Scripts", "python.exe")
    if os.path.exists(_sibling):
        _VENV_PY = _sibling
if os.path.exists(_VENV_PY) and os.path.abspath(sys.executable).lower() != os.path.abspath(_VENV_PY).lower():
    import subprocess
    sys.exit(subprocess.call([_VENV_PY, os.path.abspath(__file__)] + sys.argv[1:]))

def check_port(port):
    s = socket.socket()
    try:
        s.connect(("127.0.0.1", port))
        return True  # 已占用
    except OSError:
        return False
    finally:
        s.close()

def main():
    # 切换工作目录（关键！uvicorn app.main:app 需要从 app/ 目录跑）
    os.chdir(APP_DIR)
    sys.path.insert(0, APP_DIR)

    PORT = int(os.environ.get("PORT", "8000"))  # 线上默认8000；测试目录启动脚本设 PORT=8001
    HOST = "0.0.0.0"
    URL = f"http://127.0.0.1:{PORT}/"

    if check_port(PORT):
        print(f"[!] 端口 {PORT} 已被占用，服务可能已经在跑了 → {URL}")
        webbrowser.open(URL)
        return

    # 预检查 .env 和关键依赖
    env_path = os.path.join(APP_DIR, ".env")
    if not os.path.exists(env_path):
        print(f"[X] 缺少 app/.env — 请复制 .env.example 填好密钥后再启动")
        sys.exit(1)

    missing = []
    for mod in ("fastapi", "uvicorn", "requests"):
        try: __import__(mod)
        except ImportError: missing.append(mod)
    if missing:
        print(f"[X] 缺少依赖: {missing} — 运行 pip install fastapi uvicorn requests pillow")
        sys.exit(1)

    print(f"[>] 启动服务 → {URL}")
    print(f"[>] 工作目录: {APP_DIR}")
    print("[>] 按 Ctrl+C 停止\n")

    # 延迟 1.5s 自动打开浏览器（后台线程，不阻塞）
    def _open():
        time.sleep(1.5)
        if not check_port(PORT):
            time.sleep(2)
        webbrowser.open(URL)
    import threading; threading.Thread(target=_open, daemon=True).start()

    import uvicorn
    # 前端和后端代码都纳入热重载；排除 data/ 与数据库/缓存（相对 CWD=app/ 的 glob 模式，
    # uvicorn 用 pathlib.glob 解析，绝对路径在 Windows 上会报 Non-relative patterns are unsupported）
    uvicorn.run(
        "app.main:app",
        host=HOST,
        port=PORT,
        reload=True,
        reload_dirs=[APP_DIR],
        reload_excludes=[
            "data/*", "*.db", "*.db-journal", "*.log", "*.pyc",
            "**/__pycache__/*", "__pycache__/*",
        ],
        log_level="info",
        # Windows 控制台不处理 ANSI 颜色转义码，会显示成方框乱码，关闭颜色输出
        use_colors=False,
    )

if __name__ == "__main__":
    main()
