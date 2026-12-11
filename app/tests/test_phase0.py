"""2.0 第0期：media_jobs 迁移、版本命名、配置同步。本地 mock，不计费。"""
import sqlite3, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import media
from app.config import settings


def test_media_jobs_migration(tmp_path, monkeypatch):
    db = tmp_path / "media.db"
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE media_jobs (id TEXT PRIMARY KEY, pid TEXT NOT NULL, ep TEXT NOT NULL,
      shot TEXT NOT NULL, provider TEXT NOT NULL, model TEXT, resolution TEXT, seconds INTEGER,
      price REAL, cost REAL, status TEXT NOT NULL, provider_job_id TEXT, handle_path TEXT,
      output_path TEXT, error TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL)""")
    conn.execute("INSERT INTO media_jobs VALUES ('old1','p','EP001','SHOT-1','wan3',NULL,NULL,5,0,0,'succeeded',NULL,NULL,NULL,NULL,1,1)")
    conn.commit(); conn.close()
    monkeypatch.setattr(media, "_DB_PATH", db)
    media.init_db(); media.init_db()  # 幂等
    row = media.get_job("old1")
    assert row["suite"] == "api" and row["version"] == 1 and row["selected"] == 0
    media._record_job(id="mt1", pid="p", ep="EP001", shot="SHOT-1", provider="muse",
                      status="pending", suite="muse", version=2, node_type="shot",
                      node_id="SHOT-1", task_file=".muse-tasks/mt1.json", created_at=2)
    assert media.get_job("mt1")["suite"] == "muse"


def test_versioned_output_path(tmp_path):
    p, v = media.versioned_output_path(tmp_path, "REF-CHAR-01", ".png")
    assert (p.name, v) == ("REF-CHAR-01_v1.png", 1)
    p.write_bytes(b"x")
    (tmp_path / "LEGACY.jpeg").write_bytes(b"x")  # 旧同名视为 v1
    p2, v2 = media.versioned_output_path(tmp_path, "LEGACY", "jpeg")
    assert (p2.name, v2) == ("LEGACY_v2.jpeg", 2)


def test_env_example_synced():
    text = (Path(__file__).resolve().parent.parent / ".env.example").read_text(encoding="utf-8")
    for var in ["VIDEO_PROVIDER", "DASHSCOPE_API_KEY", "WAN3_MODEL", "MINIMAX_SPEECH_URL",
                "MINIMAX_IMAGE_URL", "GENERATION_SUITE_DEFAULT", "FFMPEG_DIR", "MAX_TURNS_PER_STAGE"]:
        assert var in text, var
    assert settings.default_suite in ("api", "muse")
