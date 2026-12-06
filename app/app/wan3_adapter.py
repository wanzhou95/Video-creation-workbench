"""万相 3.0（Wan3）视频生成适配器 —— 独立脚本，stdin/stdout 契约与 vendor/provider_adapters.py 一致。

计费纪律（与 vendor 适配器一致）：
- 提交是唯一计费点；拿到 task_id 后、开始轮询前原子写 handle_path，断电可用
  collect_provider_job_id 只查询/下载，绝不重新提交。
- collect 模式一律不构造 input.media、不 POST 创建任务。

端点（HTTP 异步两步）：
  POST {base}/api/v1/services/aigc/video-generation/video-synthesis
       header: Authorization: Bearer KEY, X-DashScope-Async: enable
  GET  {base}/api/v1/tasks/{task_id}

配置（环境变量；密钥只走 env，不进文件/前端）：
  DASHSCOPE_API_KEY       必填，百炼 API Key
  WAN3_API_HOST           可选，默认 https://dashscope.aliyuncs.com
                          业务空间专属域名形如 https://llm-xxxxx.cn-beijing.maas.aliyuncs.com
  WAN3_MODEL              可选，默认 wan3.0-video（另一档 wan3.0-video-prime 单价更高）
  WAN3_POLL_INTERVAL      可选，默认 15 秒（官方建议）
  WAN3_TIMEOUT_SECONDS    可选，默认 1800 秒

安全：错误摘要只输出白名单字段，不含密钥、请求头、URL、长响应或本机绝对路径。
"""
from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import re
import socket
import stat
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Mapping

PROVIDER = "wan3"
DEFAULT_BASE = "https://dashscope.aliyuncs.com"
DEFAULT_MODEL = "wan3.0-video"
MAX_JSON_RESPONSE = 2 * 1024 * 1024
MAX_OUTPUT_BYTES = 512 * 1024 * 1024
MAX_REFERENCE_BYTES = 20 * 1024 * 1024        # 官方单图上限 20MB
TERMINAL_FAILURES = {"failed", "canceled", "cancelled", "unknown"}
_PUBLIC_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_ALLOWED_ROLES = {"first_frame", "last_frame", "reference_image"}
_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
         ".bmp": "image/bmp", ".webp": "image/webp"}


class AdapterFailure(RuntimeError):
    def __init__(self, message: str, *, category: str = "invalid_request",
                 code: str = "invalid_job", submitted: bool = False,
                 retryable: bool = False, request_id: str | None = None,
                 detail: str | None = None):
        super().__init__(message)
        self.payload = {"provider": PROVIDER, "category": category, "code": code,
                        "request_id": request_id, "retryable": retryable,
                        "submitted": submitted, "detail": _safe_detail(detail)}

    def public(self) -> dict[str, Any]:
        return self.payload


def _safe_detail(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    collapsed = " ".join(value.split())
    if not collapsed or len(collapsed) > 160:
        return None
    if re.search(r"://|\b[A-Za-z]:[\\/]|\bbearer\s+\S+|\bsk-[A-Za-z0-9._-]{8,}"
                 r"|\b(?:authorization|password|secret|api[_-]?key|access[_-]?token)\s*[:=]",
                 collapsed, re.IGNORECASE):
        return None
    return collapsed


def _base_url() -> str:
    value = os.environ.get("WAN3_API_HOST", DEFAULT_BASE).rstrip("/")
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        raise AdapterFailure("invalid API host", category="configuration",
                             code="invalid_base_url", detail="WAN3_API_HOST must be an HTTPS base URL")
    return value


def _token() -> str:
    value = os.environ.get("DASHSCOPE_API_KEY", "")
    if not value.strip():
        raise AdapterFailure("missing API key", category="configuration",
                             code="missing_credential", detail="DASHSCOPE_API_KEY is not configured")
    return value.strip()


def _request_id(headers: Mapping[str, str]) -> str | None:
    folded = {str(k).casefold(): v for k, v in headers.items()}
    value = folded.get("x-request-id") or folded.get("x-dashscope-request-id")
    return value if isinstance(value, str) and _PUBLIC_ID.fullmatch(value) else None


def _request_json(url: str, *, token: str, body: Mapping[str, Any] | None = None,
                  method: str = "POST", async_header: bool = False) -> tuple[dict[str, Any], str | None]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Bearer {token}")
    if body is not None:
        req.add_header("Content-Type", "application/json")
    if async_header:
        req.add_header("X-DashScope-Async", "enable")
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            raw = resp.read(MAX_JSON_RESPONSE + 1)
            rid = _request_id(dict(resp.headers.items()))
    except urllib.error.HTTPError as exc:
        raise AdapterFailure("provider HTTP error", category="provider", code="http_error",
                             submitted=exc.code < 500, retryable=exc.code >= 500,
                             request_id=_request_id(dict(exc.headers.items())),
                             detail=f"provider returned HTTP {exc.code}") from None
    except (TimeoutError, socket.timeout, urllib.error.URLError, OSError) as exc:
        timed = isinstance(exc, (TimeoutError, socket.timeout)) or (
            isinstance(exc, urllib.error.URLError)
            and isinstance(getattr(exc, "reason", None), (TimeoutError, socket.timeout))
        )
        raise AdapterFailure("provider request failed", category="timeout" if timed else "network",
                             code="request_timeout" if timed else "network_error",
                             retryable=True) from None
    if len(raw) > MAX_JSON_RESPONSE:
        raise AdapterFailure("provider response too large", code="response_too_large")
    try:
        document = json.loads(raw)
    except (UnicodeError, json.JSONDecodeError):
        raise AdapterFailure("provider returned invalid JSON", code="invalid_json") from None
    if not isinstance(document, dict):
        raise AdapterFailure("provider returned an invalid response", code="invalid_response")
    return document, rid


def _check_error(document: Mapping[str, Any], *, rid: str | None) -> None:
    code = document.get("code")
    if code:
        raise AdapterFailure("provider rejected the request", category="provider",
                             code="provider_error", request_id=rid,
                             detail=str(document.get("message") or code)[:160])


def _reference_paths(job: Mapping[str, Any]) -> list[Path]:
    raw_root = job.get("project_root")
    if not isinstance(raw_root, str) or not Path(raw_root).is_absolute() or not Path(raw_root).is_dir():
        raise ValueError("project_root is invalid")
    root = Path(raw_root).resolve()
    result: list[Path] = []
    for reference in job.get("references", []):
        if not isinstance(reference, str):
            raise ValueError("reference path is invalid")
        path = (root / reference).resolve()
        try:
            path.relative_to(root)
        except ValueError:
            raise ValueError("reference escapes project root") from None
        if not path.is_file() or path.is_symlink():
            raise ValueError("reference is not a regular file")
        result.append(path)
    return result


def _binding_roles(job: Mapping[str, Any], count: int) -> list[str]:
    bindings = job.get("reference_bindings", [])
    if not isinstance(bindings, list) or len(bindings) != count:
        raise AdapterFailure("references need one binding each", detail="reference_bindings count mismatch")
    roles: list[str] = []
    for binding in bindings:
        role = binding.get("role") if isinstance(binding, Mapping) else None
        if role not in _ALLOWED_ROLES:
            raise AdapterFailure("unsupported reference role",
                                 detail="wan3 accepts first_frame / reference_image only")
        roles.append(role)
    if sum(r == "first_frame" for r in roles) > 1 or sum(r == "last_frame" for r in roles) > 1:
        raise AdapterFailure("at most one first_frame and one last_frame")
    if "first_frame" in roles and any(r not in ("first_frame", "last_frame") for r in roles):
        raise AdapterFailure("first_frame cannot be mixed with reference_image")
    return roles


def _inline_image(path: Path) -> str:
    """本地图片按官方协议编码为 data:{mime};base64,...（单图 ≤20MB）。"""
    try:
        before = path.lstat()
        if stat.S_ISLNK(before.st_mode) or not stat.S_ISREG(before.st_mode):
            raise ValueError("reference is not a regular file")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags)
        try:
            opened = os.fstat(fd)
            if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
                raise ValueError("reference changed while opening")
            chunks: list[bytes] = []
            size = 0
            while chunk := os.read(fd, 1024 * 1024):
                size += len(chunk)
                if size > MAX_REFERENCE_BYTES:
                    raise ValueError("reference exceeds 20MB")
                chunks.append(chunk)
        finally:
            os.close(fd)
    except OSError:
        raise AdapterFailure("could not read reference image", code="unreadable_reference") from None
    except ValueError as exc:
        raise AdapterFailure(str(exc), code="invalid_reference") from None
    content = b"".join(chunks)
    if not content:
        raise AdapterFailure("reference image is empty", code="empty_reference")
    # 校验文件头，避免把非图片当图片提交（浪费一次计费调用）
    suffix = path.suffix.casefold()
    signatures = {
        ".png": content.startswith(b"\x89PNG\r\n\x1a\n"),
        ".jpg": content.startswith(b"\xff\xd8\xff"),
        ".jpeg": content.startswith(b"\xff\xd8\xff"),
        ".bmp": content.startswith(b"BM"),
        ".webp": len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP",
    }
    if suffix not in _MIME or not signatures.get(suffix, False):
        raise AdapterFailure("unsupported or corrupted image", code="invalid_reference_media")
    mime = _MIME[suffix]
    return f"data:{mime};base64,{base64.b64encode(content).decode('ascii')}"


def _payload(job: Mapping[str, Any], *, token: str) -> dict[str, Any]:
    params = job.get("parameters", {})
    if not isinstance(params, Mapping):
        raise ValueError("parameters is invalid")
    duration = params.get("duration")
    if not isinstance(duration, int) or isinstance(duration, bool) or not (2 <= duration <= 30):
        raise AdapterFailure("duration must be an integer in [2, 30]", detail="duration out of range")
    resolution = str(params.get("resolution", "720P")).upper()
    if resolution not in ("480P", "720P", "1080P"):
        raise AdapterFailure("unsupported resolution", detail="resolution must be 480P/720P/1080P")
    ratio = str(params.get("ratio", "adaptive"))
    if ratio not in ("adaptive", "21:9", "16:9", "4:3", "1:1", "3:4", "9:16"):
        ratio = "adaptive"
    prompt = job.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt is required")

    media: list[dict[str, str]] = []
    paths = _reference_paths(job)
    if paths:
        roles = _binding_roles(job, len(paths))
        media = [{"type": role, "url": _inline_image(path)} for role, path in zip(roles, paths)]

    return {
        "model": os.environ.get("WAN3_MODEL", DEFAULT_MODEL),
        "input": {"prompt": prompt.strip(), **({"media": media} if media else {})},
        "parameters": {
            "resolution": resolution,
            "ratio": ratio,
            "duration": duration,
            "prompt_extend": False,   # 提示词已由短句模型按方言写好，不再让平台改写
            "audio": True,
        },
    }


def _record_handle(job: Mapping[str, Any], task_id: str) -> None:
    """拿到远端任务号后、轮询前原子落盘：断连后靠它 collect，绝不重投。"""
    destination = job.get("handle_path")
    if not isinstance(destination, str) or not destination:
        return
    try:
        path = Path(destination)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"provider_job_id": task_id}, handle, ensure_ascii=True)
        os.replace(temporary, path)
    except OSError:
        return


def _collect_target(job: Mapping[str, Any]) -> str | None:
    value = job.get("collect_provider_job_id")
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not _PUBLIC_ID.fullmatch(value):
        raise ValueError("collect_provider_job_id is invalid")
    return value


def _download(job: Mapping[str, Any], url: str) -> Path:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise AdapterFailure("output URL is invalid", code="invalid_output_url")
    output_root = job.get("output_root")
    if not isinstance(output_root, str) or not Path(output_root).is_dir():
        raise ValueError("output_root is invalid")
    path = Path(output_root) / "result.mp4"
    size = 0
    try:
        with urllib.request.urlopen(url, timeout=180) as resp, path.open("xb") as handle:
            while chunk := resp.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_OUTPUT_BYTES:
                    raise AdapterFailure("output is too large", code="output_too_large")
                handle.write(chunk)
    except AdapterFailure:
        path.unlink(missing_ok=True)
        raise
    except urllib.error.HTTPError:
        path.unlink(missing_ok=True)
        raise AdapterFailure("output download failed", code="download_failed",
                             retryable=True) from None
    except (TimeoutError, socket.timeout, urllib.error.URLError, OSError):
        path.unlink(missing_ok=True)
        raise AdapterFailure("output download failed", category="network",
                             code="network_error", retryable=True) from None
    if size == 0:
        path.unlink(missing_ok=True)
        raise AdapterFailure("output is empty", code="empty_output")
    with path.open("rb") as handle:
        if handle.read(64)[4:8] != b"ftyp":
            path.unlink(missing_ok=True)
            raise AdapterFailure("output is not an mp4", code="invalid_output_media")
    return path


def _poll(job: Mapping[str, Any], *, base: str, token: str, task_id: str,
          interval: float, timeout: float) -> tuple[Path, str]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        document, rid = _request_json(f"{base}/api/v1/tasks/{urllib.parse.quote(task_id, safe='')}",
                                      token=token, method="GET")
        _check_error(document, rid=rid)
        output = document.get("output")
        if not isinstance(output, Mapping):
            raise AdapterFailure("missing task output", code="invalid_response", request_id=rid)
        status = str(output.get("task_status", "")).upper()
        if status == "SUCCEEDED":
            url = output.get("video_url")
            if not isinstance(url, str) or not url:
                raise AdapterFailure("succeeded without a video URL", code="missing_video_url",
                                     request_id=rid)
            return _download(job, url), task_id
        if status in TERMINAL_FAILURES:
            raise AdapterFailure("video task failed", category="provider",
                                 code="task_" + status.lower(), request_id=rid)
        if status not in ("PENDING", "RUNNING"):
            raise AdapterFailure("unknown task status", code="unknown_task_status", request_id=rid)
        time.sleep(interval)
    raise AdapterFailure("polling timed out", category="timeout", code="task_poll_timeout",
                         request_id=task_id, retryable=True)


def run(job: Mapping[str, Any]) -> dict[str, Any]:
    base, token = _base_url(), _token()
    try:
        interval = float(os.environ.get("WAN3_POLL_INTERVAL", "15"))
        timeout = float(os.environ.get("WAN3_TIMEOUT_SECONDS", "1800"))
    except ValueError:
        raise AdapterFailure("invalid polling configuration", category="configuration",
                             code="invalid_polling_config", detail="polling env must be numbers") from None
    if interval <= 0 or timeout <= 0:
        raise AdapterFailure("invalid polling configuration", category="configuration",
                             code="invalid_polling_config", detail="polling env must be positive")

    task_id = _collect_target(job)
    if task_id is not None:
        # collect：只查既有任务，绝不重新提交（重投 = 重复计费）
        source, rid = _poll(job, base=base, token=token, task_id=task_id,
                            interval=interval, timeout=timeout)
    else:
        document, rid = _request_json(
            f"{base}/api/v1/services/aigc/video-generation/video-synthesis",
            token=token, body=_payload(job, token=token), async_header=True,
        )
        _check_error(document, rid=rid)
        output = document.get("output")
        task_id = output.get("task_id") if isinstance(output, Mapping) else None
        if not isinstance(task_id, str) or not _PUBLIC_ID.fullmatch(task_id):
            raise AdapterFailure("missing task id", code="missing_task_id", request_id=rid)
        # 计费点已过：先把 id 落盘再轮询
        _record_handle(job, task_id)
        source, rid = _poll(job, base=base, token=token, task_id=task_id,
                            interval=interval, timeout=timeout)

    target = job.get("outputs", ["result.mp4"])[0]
    return {"outputs": [{"target": target, "source": str(source)}], "provider_job_id": task_id}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wan3 video adapter (stdin/stdout JSON)")
    parser.parse_args(argv)
    try:
        job = json.load(sys.stdin)
        if not isinstance(job, dict):
            raise ValueError("job must be an object")
        json.dump(run(job), sys.stdout, ensure_ascii=True)
        return 0
    except AdapterFailure as exc:
        json.dump({"error": exc.public()}, sys.stdout, ensure_ascii=True)
        return 1
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        json.dump({"error": {"provider": PROVIDER, "category": "invalid_request",
                             "code": "invalid_job", "request_id": None,
                             "retryable": False, "submitted": False, "detail": None}},
                  sys.stdout, ensure_ascii=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
