"""管理员 key 池批1：加密存储/指派隔离/欠费不串扰/旧任务同key轮询/
未指派回落global/回落关拦截/普通账号403不见明文/账本标签。
全部 tmp + mock，零真实付费调用。"""
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest  # noqa: E402

from app import costs, key_pool, media, pd_video  # noqa: E402
from app.config import settings  # noqa: E402

GLOBAL_ARK = "global-ark-key-0000"
GLOBAL_CI = "global-ciyuan-key-0000"


@pytest.fixture()
def pool(tmp_path, monkeypatch):
    monkeypatch.setattr(key_pool, "_STORE_PATH", tmp_path / "key_pool.json")
    monkeypatch.setattr(key_pool, "_MASTER_PATH", tmp_path / "master.key")
    monkeypatch.setattr(settings, "ark_api_key", GLOBAL_ARK)
    monkeypatch.setattr(settings, "ciyuanart_api_key", GLOBAL_CI)
    monkeypatch.setattr(pd_video.video_concurrency,
                        "CIYUAN_FIRST_POLL_DELAY_SECONDS", 0)
    return tmp_path


def _add_assign(label, channel, secret, account):
    rec = key_pool.add_key(label, channel, secret, actor="boss")
    key_pool.assign(account, channel, rec["id"], actor="boss")
    return rec


# ---------------- 存储/掩码/审计 ----------------

def test_encrypted_storage_masked_and_audit(pool):
    rec = _add_assign("Ark-1", "ark", "sk-ark-secret-abcd", "alice")
    assert rec["tail"] == "abcd" and rec["masked"] == "…abcd"
    assert "sk-ark-secret" not in json.dumps(rec)
    raw = (pool / "key_pool.json").read_text(encoding="utf-8")
    assert "sk-ark-secret-abcd" not in raw          # 落盘只有密文
    state = key_pool.public_state()
    assert "sk-ark-secret" not in json.dumps(state)  # 接口数据源无明文/密文
    assert "cipher" not in json.dumps(state)
    assert state["keys"][0]["assigned_accounts"] == ["alice"]
    actions = [a["action"] for a in state["audit"]]
    assert "add_key" in actions and "assign" in actions
    assert all(a["actor"] == "boss" for a in state["audit"])
    # 标签唯一/global 保留/通道校验
    with pytest.raises(key_pool.KeyPoolError):
        key_pool.add_key("Ark-1", "ark", "x", actor="boss")
    with pytest.raises(key_pool.KeyPoolError):
        key_pool.add_key("global", "ark", "x", actor="boss")
    with pytest.raises(key_pool.KeyPoolError):
        key_pool.assign("alice", "ciyuan", rec["id"], actor="boss")


# ---------------- 隔离：A/B 不串 ----------------

def test_resolve_isolation_and_text_channels(pool, monkeypatch):
    _add_assign("Ark-A", "ark", "ark-key-A-1111", "alice")
    _add_assign("Ark-B", "ark", "ark-key-B-2222", "bob")
    ra = key_pool.resolve("alice", "ark", GLOBAL_ARK)
    rb = key_pool.resolve("bob", "ark", GLOBAL_ARK)
    assert (ra.key, ra.label) == ("ark-key-A-1111", "Ark-A")
    assert (rb.key, rb.label) == ("ark-key-B-2222", "Ark-B")
    monkeypatch.setattr(settings, "text_provider", "ark")
    monkeypatch.setattr(settings, "llm_api_key", "silicon-global")
    monkeypatch.setattr(settings, "llm_base_url",
                        "https://api.siliconflow.cn/v1")
    chans = settings.text_channels(account="alice")
    assert chans[0]["provider"] == "ark"
    assert chans[0]["api_key"] == "ark-key-A-1111"
    assert chans[0]["key_label"] == "Ark-A" and chans[0]["account"] == "alice"
    assert chans[1]["key_label"] == "global"      # 硅基兜底保留全局
    chans_b = settings.text_channels(account="bob")
    assert chans_b[0]["api_key"] == "ark-key-B-2222"


class _Resp:
    def __init__(self, status=200, data=None, content=b"mp4", headers=None,
                 text=""):
        self.status_code = status
        self._data = data or {}
        self.content = content
        self.headers = headers or {}
        self.text = text

    def json(self):
        return self._data


class _CiyuanClient:
    """mock 次元：记录每次请求的 Authorization；fail_keys 里的 key 提交 401。"""

    def __init__(self, fail_keys=()):
        self.seen = []
        self.fail_keys = set(fail_keys)

    def post(self, url, headers=None, json=None):
        auth = (headers or {}).get("Authorization", "")
        self.seen.append(("post", auth))
        if any(k in auth for k in self.fail_keys):
            return _Resp(401, text="insufficient balance 余额不足")
        return _Resp(200, {"id": "task-1"})

    def get(self, url, headers=None):
        auth = (headers or {}).get("Authorization", "")
        self.seen.append(("get", auth))
        if url.startswith("http") and "/videos/" not in url \
                and "/tasks/" not in url:
            return _Resp(200, content=b"fake-mp4")
        return _Resp(200, {"status": "completed",
                           "result_url": "https://cdn.example/x.mp4"})


def test_ciyuan_isolation_and_balance_no_cross(pool, tmp_path):
    _add_assign("次元-A", "ciyuan", "ci-key-A-1111", "alice")
    _add_assign("次元-B", "ciyuan", "ci-key-B-2222", "bob")
    payload = {"model": "RXMF-seedance2.5-flash", "prompt": "x"}
    # A 的 key 欠费 401：只停 A，报错明示
    client = _CiyuanClient(fail_keys=("ci-key-A-1111",))
    with pytest.raises(ValueError):
        pd_video.run_ciyuan_video(client, payload, tmp_path / "a.mp4",
                                  account="alice")
    assert client.seen and all("ci-key-A-1111" in a for _m, a in client.seen)
    # B 不受影响，用 B 自己的 key 提交+轮询成功
    client_b = _CiyuanClient(fail_keys=("ci-key-A-1111",))
    refs = []
    res = pd_video.run_ciyuan_video(
        client_b, payload, tmp_path / "b.mp4", account="bob",
        progress_cb=lambda **kw: refs.append(kw))
    assert res["task_id"] == "task-1" and res["key_label"] == "次元-B"
    assert all("ci-key-B-2222" in a for _m, a in client_b.seen if a)
    submit_ref = next(r for r in refs if r.get("phase") == "submitting")
    assert submit_ref["account"] == "bob"
    assert submit_ref["key_label"] == "次元-B" and submit_ref["key_id"]


def test_seedream_uses_assigned_key_and_ledger_label(pool, tmp_path,
                                                      monkeypatch):
    _add_assign("Ark-A", "ark", "ark-key-A-1111", "alice")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    seen = {}

    class _ImgResp:
        status_code = 200

        def json(self):
            return {"data": [{"url": "https://cdn.example/i.jpeg"}]}

    def fake_post(url, json=None, headers=None, timeout=None):
        seen["auth"] = (headers or {}).get("Authorization", "")
        return _ImgResp()

    import requests
    monkeypatch.setattr(requests, "post", fake_post)
    monkeypatch.setattr(media, "_download_image_bytes",
                        lambda url, timeout=60: b"jpeg-bytes")
    job = media.run_image("一只猫", pid="proj1", account="alice",
                          out_dir=tmp_path / "img", shot="IMG-1")
    assert seen["auth"] == "Bearer ark-key-A-1111"
    assert job["account"] == "alice" and job["key_label"] == "Ark-A"
    assert json.loads(job["params_json"])["key_label"] == "Ark-A"


# ---------------- 旧任务同 key 轮询 ----------------

def test_old_task_polls_with_submit_key_after_reassign(pool, tmp_path):
    rec_a = _add_assign("次元-A", "ciyuan", "ci-key-A-1111", "alice")
    rec_b = key_pool.add_key("次元-B", "ciyuan", "ci-key-B-2222", actor="boss")
    ref = key_pool.resolve("alice", "ciyuan", GLOBAL_CI).ref()
    # 管理员改指派到 B 后，旧任务仍用 A 的 key 轮询
    key_pool.assign("alice", "ciyuan", rec_b["id"], actor="boss")
    client = _CiyuanClient()
    pd_video.poll_ciyuan_video(client, "task-old", tmp_path / "o.mp4",
                               key_ref=ref)
    assert client.seen and all("ci-key-A-1111" in a
                               for _m, a in client.seen if a)
    # key 被删：明示报错，不换 key、不重生
    key_pool.delete_key(rec_a["id"], actor="boss")
    with pytest.raises(ValueError, match="已被管理员删除"):
        pd_video.poll_ciyuan_video(_CiyuanClient(), "task-old",
                                   tmp_path / "o2.mp4", key_ref=ref)
    with pytest.raises(key_pool.KeyPoolError):
        key_pool.resolve_ref(ref, "ciyuan", GLOBAL_CI)


def test_old_task_key_rotated_explicit_error(pool, tmp_path):
    rec = _add_assign("次元-A", "ciyuan", "ci-key-A-1111", "alice")
    ref = key_pool.resolve("alice", "ciyuan", GLOBAL_CI).ref()
    key_pool.update_key(rec["id"], secret="ci-key-A-9999", actor="boss")
    with pytest.raises(ValueError, match="已被管理员更换"):
        pd_video.poll_ciyuan_video(_CiyuanClient(), "task-old",
                                   tmp_path / "o.mp4", key_ref=ref)
    # 批1前旧任务（无引用）用全局 key，不拿当前指派查
    client = _CiyuanClient()
    pd_video.poll_ciyuan_video(client, "task-legacy", tmp_path / "l.mp4")
    assert all(GLOBAL_CI in a for _m, a in client.seen if a)


# ---------------- 回落开关 ----------------

def test_unassigned_fallback_global_and_off_blocks(pool, tmp_path,
                                                   monkeypatch):
    r = key_pool.resolve("carol", "ark", GLOBAL_ARK)
    assert (r.key, r.label, r.source) == (GLOBAL_ARK, "global", "global")
    key_pool.set_fallback(False, actor="boss")
    with pytest.raises(key_pool.KeyPoolError, match="全局回落已关闭"):
        key_pool.resolve("carol", "ark", GLOBAL_ARK)
    # Seedream 生成前拦截（不发请求）
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    with pytest.raises(media.MediaError, match="全局回落已关闭"):
        media.run_image("一只猫", pid="proj1", account="carol",
                        out_dir=tmp_path / "img", shot="IMG-1")
    # 次元提交前拦截
    client = _CiyuanClient()
    with pytest.raises(ValueError, match="全局回落已关闭"):
        pd_video.run_ciyuan_video(client, {"model": "m"},
                                  tmp_path / "x.mp4", account="carol")
    assert client.seen == []
    # 文本：方舟通道下线，硅基全局兜底保留（不静默用全局方舟）
    monkeypatch.setattr(settings, "text_provider", "ark")
    monkeypatch.setattr(settings, "llm_api_key", "silicon-global")
    monkeypatch.setattr(settings, "llm_base_url",
                        "https://api.siliconflow.cn/v1")
    chans = settings.text_channels(account="carol")
    assert "ark" not in [c["provider"] for c in chans]
    assert chans and chans[0]["provider"] == "siliconflow"
    assert all(c["api_key"] != GLOBAL_ARK for c in chans)


def test_assigned_key_deleted_blocks_not_global(pool):
    rec = _add_assign("Ark-A", "ark", "ark-key-A-1111", "alice")
    key_pool.delete_key(rec["id"], actor="boss")
    with pytest.raises(key_pool.KeyPoolError, match="已被管理员删除"):
        key_pool.resolve("alice", "ark", GLOBAL_ARK)


# ---------------- 账本标签 ----------------

def test_ledger_account_key_label_and_old_rows(pool, tmp_path):
    db = tmp_path / "media.db"
    assert costs.record_text("p1", "EP001", "script", "ark",
                             "deepseek-v4-1-flash-261017",
                             {"prompt": 1000, "completion": 500},
                             db_path=db, account="alice", key_label="Ark-A")
    conn = sqlite3.connect(db)
    row = conn.execute("SELECT account, key_label FROM text_costs").fetchone()
    assert row == ("alice", "Ark-A")
    agg = costs.aggregate(
        [{"pid": "p1", "provider": "seedance-2.5", "model": "m",
          "node_type": "segment", "suite": "api", "status": "succeeded",
          "seconds": 10, "price": 0.17, "cost": 1.7, "params_json": "{}",
          "account": "bob", "key_label": "次元-B"},
         {"pid": "p1", "provider": "seedance-2.5", "model": "m",
          "node_type": "segment", "suite": "api", "status": "succeeded",
          "seconds": 10, "price": 0.17, "cost": 1.7, "params_json": "{}"}],
        [{"status": "succeeded", "prompt_tokens": 1, "completion_tokens": 1,
          "cost": 0.5, "account": "alice", "key_label": "Ark-A"}])
    by = agg["by_key_label"]
    assert by["次元-B"]["accounts"]["bob"]["total"] == 1.7
    assert by["Ark-A"]["accounts"]["alice"]["count"] == 1
    assert by["未记录（旧账）"]["count"] == 1   # 旧行不冒充 global


# ---------------- 管理员接口 ----------------

@pytest.fixture()
def api_env(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    monkeypatch.setattr(key_pool, "_STORE_PATH", tmp_path / "key_pool.json")
    monkeypatch.setattr(key_pool, "_MASTER_PATH", tmp_path / "master.key")
    from fastapi.testclient import TestClient
    from app import main, users, web_common
    users.create_user("boss", "boss-pass-1", "admin")
    users.create_user("alice", "alice-pass", "user")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE",
                        tmp_path / "sessions.json")
    return TestClient(main.app)


def _login(c, u, p):
    c.post("/api/logout")
    r = c.post("/api/login", json={"username": u, "password": p})
    assert r.status_code == 200, r.text


def test_admin_api_masked_and_normal_user_403(api_env):
    c = api_env
    _login(c, "alice", "alice-pass")
    assert c.get("/api/admin/key-pool").status_code == 403
    assert c.post("/api/admin/key-pool/keys", json={
        "label": "Ark-X", "channel": "ark",
        "secret": "sk-should-not-save-7777"}).status_code == 403
    assert c.put("/api/admin/key-pool/fallback",
                 json={"enabled": False}).status_code == 403
    _login(c, "boss", "boss-pass-1")
    r = c.post("/api/admin/key-pool/keys", json={
        "label": "Ark-1", "channel": "ark", "secret": "sk-ark-secret-abcd"})
    assert r.status_code == 200, r.text
    assert "sk-ark-secret" not in r.text and r.json()["tail"] == "abcd"
    key_id = r.json()["id"]
    r = c.put("/api/admin/key-pool/assignments", json={
        "account": "alice", "channel": "ark", "key_id": key_id})
    assert r.status_code == 200 and r.json()["key_label"] == "Ark-1"
    state = c.get("/api/admin/key-pool")
    assert state.status_code == 200
    assert "sk-ark-secret" not in state.text
    assert state.json()["fallback_enabled"] is True
    assert state.json()["assignments"] == {"alice": {"ark": key_id}}
    # 普通账号仍看不到任何 key 信息
    _login(c, "alice", "alice-pass")
    assert c.get("/api/admin/key-pool").status_code == 403


# ---------------- 批2：探活（mock，零费用） ----------------

def test_probe_secret_and_key_mocked_no_plaintext(pool, monkeypatch):
    seen = []

    def fake_http(url, secret):
        seen.append((url, secret))
        return 200 if secret.endswith("good") else 401

    monkeypatch.setattr(key_pool, "_probe_http", fake_http)
    ok = key_pool.probe_secret("ark", "sk-probe-good", actor="boss")
    assert ok["ok"] is True and ok["status"] == 200 and ok["tail"] == "good"
    assert seen[0][0].endswith("/models")          # 零费用模型列表，不生成
    bad = key_pool.probe_secret("ciyuan", "sk-probe-bad1", actor="boss")
    assert bad["ok"] is False and bad["status"] == 401
    assert "sk-probe" not in json.dumps([ok, bad])
    rec = key_pool.add_key("Ark-P", "ark", "sk-pool-good", actor="boss")
    out = key_pool.probe_key(rec["id"], actor="boss")
    assert out["ok"] is True and out["label"] == "Ark-P"
    assert "sk-pool" not in json.dumps(out)
    state = key_pool.public_state()
    assert "sk-probe" not in json.dumps(state)     # 审计只尾号/结果
    assert "sk-pool" not in json.dumps(state)
    actions = [a["action"] for a in state["audit"]]
    assert actions.count("probe_secret") == 2 and "probe_key" in actions
    # 网络失败明示未判定，不抛错不含明文
    def boom(url, secret):
        raise OSError("down")
    monkeypatch.setattr(key_pool, "_probe_http", boom)
    out = key_pool.probe_secret("ark", "sk-probe-good", actor="boss")
    assert out["ok"] is False and out["status"] is None
    assert "未判定" in out["message"]


def test_probe_api_admin_only(api_env, monkeypatch):
    monkeypatch.setattr(key_pool, "_probe_http", lambda url, secret: 200)
    c = api_env
    _login(c, "alice", "alice-pass")
    assert c.post("/api/admin/key-pool/probe", json={
        "channel": "ark", "secret": "sk-x-good"}).status_code == 403
    _login(c, "boss", "boss-pass-1")
    r = c.post("/api/admin/key-pool/probe", json={
        "channel": "ark", "secret": "sk-x-good"})
    assert r.status_code == 200 and r.json()["ok"] is True
    assert "sk-x-good" not in r.text
    r = c.post("/api/admin/key-pool/keys", json={
        "label": "Ark-1", "channel": "ark", "secret": "sk-ark-good"})
    key_id = r.json()["id"]
    r = c.post(f"/api/admin/key-pool/keys/{key_id}/probe")
    assert r.status_code == 200 and r.json()["ok"] is True
    assert "sk-ark" not in r.text


# ---------------- 批2：就绪提示账号化 ----------------

def test_readiness_account_aware_global_empty_assigned(pool, monkeypatch):
    from app import create_video
    monkeypatch.setattr(settings, "ark_api_key", "")
    monkeypatch.setattr(settings, "ciyuanart_api_key", "")
    monkeypatch.setattr(settings, "volcengine_image_configured", False)
    _add_assign("Ark-A", "ark", "ark-key-A-1111", "alice")
    _add_assign("次元-A", "ciyuan", "ci-key-A-1111", "alice")
    # 全局空但已指派：创作页模型/预览、④通道、文本下拉都不误灰
    assert create_video.models_payload("alice")["models"]["seedance-2.5"]["ready"]
    assert create_video.image_models_payload("alice")["models"]["volcengine"]["ready"]
    prev = create_video.preview(account="alice", prompt="x",
                                model="seedance-2.5", mode="text_to_video",
                                duration=5, aspect="16:9", resolution="480P",
                                image_count=0)
    assert prev["ready"] is True
    chans = {c["provider"]: c for c in media.image_channels("alice")}
    assert chans["volcengine"]["configured"] is True
    opts = {o["id"]: o for o in settings.text_channel_options("alice")}
    assert opts["ark"]["configured"] is True
    # 未指派 + 回落关：不误报可用
    key_pool.set_fallback(False, actor="boss")
    assert not create_video.models_payload("carol")["models"]["seedance-2.5"]["ready"]
    assert not create_video.image_models_payload("carol")["models"]["volcengine"]["ready"]
    chans = {c["provider"]: c for c in media.image_channels("carol")}
    assert chans["volcengine"]["configured"] is False
    opts = {o["id"]: o for o in settings.text_channel_options("carol")}
    assert opts["ark"]["configured"] is False
    # account=None 全局口径不变（全局空 = 未配置）
    assert not create_video.models_payload()["models"]["seedance-2.5"]["ready"]
    chans = {c["provider"]: c for c in media.image_channels()}
    assert chans["volcengine"]["configured"] is False


def test_health_account_aware(api_env, monkeypatch):
    monkeypatch.setattr(settings, "ark_api_key", "")
    monkeypatch.setattr(settings, "ciyuanart_api_key", "")
    monkeypatch.setattr(settings, "volcengine_image_configured", False)
    monkeypatch.setattr(settings, "ciyuanart_configured", False)
    _add_assign("Ark-A", "ark", "ark-key-A-1111", "alice")
    _add_assign("次元-A", "ciyuan", "ci-key-A-1111", "alice")
    c = api_env
    _login(c, "alice", "alice-pass")
    h = c.get("/api/health").json()
    assert h["video"]["seedance-2.5"]["key_configured"] is True
    assert h["image"]["volcengine"]["enabled"] is True
    # 未指派管理员 + 回落关：health 不误报已配置
    key_pool.set_fallback(False, actor="boss")
    _login(c, "boss", "boss-pass-1")
    h = c.get("/api/health").json()
    assert h["video"]["seedance-2.5"]["key_configured"] is False
    assert h["image"]["volcengine"]["enabled"] is False


def test_admin_ui_entry_and_endpoints_wired():
    web = Path(__file__).resolve().parent.parent / "web"
    js = (web / "adapter-account.js").read_text(encoding="utf-8")
    assert "acctKeyPoolBtn" in js and "keyPoolAdminDialog" in js
    # 入口只在管理员分支渲染
    assert "sess.role === 'admin'" in js.split("acctKeyPoolBtn")[0][-200:]
    for ep in ("/api/admin/key-pool", "/api/admin/key-pool/keys",
               "/api/admin/key-pool/assignments",
               "/api/admin/key-pool/fallback", "/api/admin/key-pool/probe",
               "/probe"):
        assert ep in js, ep
    assert "探活" in js and "审计" in js and "未指派" in js
    html = (web / "index.html").read_text(encoding="utf-8")
    assert "adapter-account.js?v=20261222-keypool2" in html
