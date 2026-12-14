"""公共工具：路径、JSON、日志、ffmpeg 定位、SQLite 台账。"""
from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent           # muse-toutiao/
DATA = ROOT / "data"
OUT = ROOT / "out"
PKG = ROOT / "publish_pkg"
for d in (DATA, OUT, PKG):
    d.mkdir(parents=True, exist_ok=True)

for _s in (sys.stdout, sys.stderr):          # Windows 控制台默认 cp1252，中文日志会被吞
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # pragma: no cover
        pass

log = logging.getLogger("muse")
if not log.handlers:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-5s %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,
    )


def read_json(path: Path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, obj) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ffmpeg_exe() -> str:
    """按优先级找 ffmpeg，方便换机器：环境变量 > 系统 PATH > imageio-ffmpeg > 报错。"""
    for env in ("COMPOSE_FFMPEG", "FFMPEG_BINARY"):
        v = os.environ.get(env)
        if v and Path(v).exists():
            return v
    if shutil.which("ffmpeg"):
        return shutil.which("ffmpeg")
    for p in (ROOT.parent / ".pylibs" / "imageio_ffmpeg" / "binaries" / "ffmpeg-win-x86_64-v9.0.2.exe",):
        if p.exists():
            return str(p)
    try:
        for cand in (ROOT.parent / ".pylibs",):
            if cand.exists():
                sys.path.insert(0, str(cand))
        import imageio_ffmpeg  # noqa: WPS433

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # pragma: no cover - 环境兜底
        return "ffmpeg"


# ---------------------------------------------------------------- 台账（状态机）
SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id          TEXT PRIMARY KEY,
    account     TEXT NOT NULL,
    track       TEXT NOT NULL DEFAULT 'vertical',
    stage       TEXT NOT NULL,              -- s0..s6 / done / failed
    status      TEXT NOT NULL,              -- pending|running|pass|blocked|failed
    score       REAL DEFAULT 0,
    payload     TEXT,                       -- 预留：选题/脚本快照
    fail_reason TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stats (
    id         TEXT NOT NULL,
    day        TEXT NOT NULL,
    views      INTEGER DEFAULT 0,
    plays      INTEGER DEFAULT 0,
    finish     REAL DEFAULT 0,              -- 完播率 0..1
    likes      INTEGER DEFAULT 0,
    comments   INTEGER DEFAULT 0,
    fans       INTEGER DEFAULT 0,
    income     REAL DEFAULT 0,
    PRIMARY KEY (id, day)
);
-- 分发台账：哪个作品发到了哪些平台、勾了首发/原创没有。
-- 首发激励是"72 小时独家"，靠这张表才能机械地判冲突，而不是靠记忆。
CREATE TABLE IF NOT EXISTS distributions (
    id                TEXT NOT NULL,
    channel           TEXT NOT NULL,        -- toutiao | xigua | douyin
    published_at      TEXT NOT NULL,
    declared_first    INTEGER DEFAULT 0,
    declared_original INTEGER DEFAULT 0,
    url               TEXT,
    PRIMARY KEY (id, channel)
);
"""


def record_distribution(job_id: str, channel: str, published_at: str = "",
                        declared_first: bool = False, declared_original: bool = False,
                        url: str = "") -> None:
    with db() as conn:
        conn.execute(
            """INSERT INTO distributions (id, channel, published_at, declared_first,
                                          declared_original, url)
               VALUES (?,?,?,?,?,?)
               ON CONFLICT(id, channel) DO UPDATE SET published_at=excluded.published_at,
                   declared_first=excluded.declared_first,
                   declared_original=excluded.declared_original, url=excluded.url""",
            (job_id, channel, published_at or now(), int(declared_first),
             int(declared_original), url),
        )


def distributions_of(job_id: str) -> list[dict]:
    with db() as conn:
        rows = conn.execute("SELECT * FROM distributions WHERE id=?", (job_id,)).fetchall()
    return [dict(r) for r in rows]


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(ROOT / "data" / "jobs.db")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def upsert_job(job_id: str, account: str, stage: str, status: str,
               track: str = "vertical", score: float = 0, payload=None,
               fail_reason: str = "") -> None:
    with db() as conn:
        conn.execute(
            """INSERT INTO jobs (id, account, track, stage, status, score, payload,
                                 fail_reason, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET stage=excluded.stage,
                   status=excluded.status, score=excluded.score,
                   payload=excluded.payload, fail_reason=excluded.fail_reason,
                   updated_at=excluded.updated_at""",
            (job_id, account, track, stage, status, score,
             json.dumps(payload, ensure_ascii=False) if payload else None,
             fail_reason, now(), now()),
        )
