"""SQLite schema and helpers for the pops database."""

import json
import sqlite3
import datetime as dt
from pathlib import Path
from typing import Iterable, List, Optional

from .detect import Event


SCHEMA_VERSION = 1


_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS pops (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    night TEXT NOT NULL,
    audio_file TEXT NOT NULL,
    file_offset_sec REAL NOT NULL,
    clock_time TEXT NOT NULL,
    peak_db REAL NOT NULL,
    attack_ms REAL NOT NULL,
    duration_ms REAL NOT NULL,
    spectral_flatness REAL NOT NULL,
    spectral_centroid_hz REAL NOT NULL,
    broadband_ratio REAL NOT NULL,
    band_low_energy REAL NOT NULL,
    band_mid_energy REAL NOT NULL,
    band_high_energy REAL NOT NULL,
    band_very_high_energy REAL NOT NULL,
    detector_version TEXT NOT NULL,
    detected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_pops_night ON pops(night);
CREATE INDEX IF NOT EXISTS idx_pops_offset ON pops(night, file_offset_sec);
CREATE INDEX IF NOT EXISTS idx_pops_peak_db ON pops(peak_db);

CREATE TABLE IF NOT EXISTS detector_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    audio_file TEXT NOT NULL,
    night TEXT NOT NULL,
    detector_version TEXT NOT NULL,
    config_snapshot_json TEXT NOT NULL,
    pop_count INTEGER NOT NULL,
    candidates_before_filter INTEGER NOT NULL,
    started_at TIMESTAMP NOT NULL,
    finished_at TIMESTAMP NOT NULL
);
"""


def connect(db_path: Path) -> sqlite3.Connection:
    """Open (and initialize if necessary) the pops database."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.executescript(_SCHEMA_SQL)
    # Record schema version if absent
    row = conn.execute("SELECT version FROM schema_version LIMIT 1").fetchone()
    if row is None:
        conn.execute("INSERT INTO schema_version (version) VALUES (?)",
                     (SCHEMA_VERSION,))
    conn.commit()
    return conn


def reset_database(db_path: Path) -> None:
    """Drop and recreate all tables. The database file itself is kept."""
    db_path = Path(db_path)
    if db_path.exists():
        conn = sqlite3.connect(str(db_path))
        conn.executescript("""
            DROP TABLE IF EXISTS pops;
            DROP TABLE IF EXISTS detector_runs;
            DROP TABLE IF EXISTS schema_version;
        """)
        conn.commit()
        conn.close()
    # Reconnect to recreate schema
    conn = connect(db_path)
    conn.close()


def delete_pops_for_file(conn: sqlite3.Connection, audio_file: str) -> int:
    """Delete all pops previously detected for this audio file. Returns count."""
    cur = conn.execute("DELETE FROM pops WHERE audio_file = ?", (audio_file,))
    conn.commit()
    return cur.rowcount


def insert_pops(
    conn: sqlite3.Connection,
    night: str,
    audio_file: str,
    events: Iterable[Event],
    clock_times: Iterable[str],
    detector_version: str,
) -> int:
    """
    Insert accepted events into the pops table. Returns inserted count.
    Pass clock_times in same order as events.
    """
    rows = []
    for ev, clock in zip(events, clock_times):
        if not ev.accepted:
            continue
        # Cast to native Python types — numpy scalars get stored as BLOBs
        # by sqlite3 otherwise, which corrupts later reads.
        rows.append((
            str(night), str(audio_file),
            float(ev.file_offset_sec), str(clock),
            float(ev.peak_db), float(ev.attack_ms), float(ev.duration_ms),
            float(ev.spectral_flatness), float(ev.spectral_centroid_hz),
            float(ev.broadband_ratio),
            float(ev.band_low), float(ev.band_mid),
            float(ev.band_high), float(ev.band_very_high),
            str(detector_version),
        ))
    conn.executemany("""
        INSERT INTO pops (
            night, audio_file, file_offset_sec, clock_time,
            peak_db, attack_ms, duration_ms,
            spectral_flatness, spectral_centroid_hz, broadband_ratio,
            band_low_energy, band_mid_energy, band_high_energy, band_very_high_energy,
            detector_version
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, rows)
    conn.commit()
    return len(rows)


def insert_run(
    conn: sqlite3.Connection,
    audio_file: str,
    night: str,
    detector_version: str,
    config: dict,
    pop_count: int,
    candidates_before_filter: int,
    started_at: dt.datetime,
    finished_at: dt.datetime,
) -> None:
    conn.execute("""
        INSERT INTO detector_runs (
            audio_file, night, detector_version, config_snapshot_json,
            pop_count, candidates_before_filter, started_at, finished_at
        ) VALUES (?,?,?,?,?,?,?,?)
    """, (
        audio_file, night, detector_version, json.dumps(config),
        pop_count, candidates_before_filter,
        started_at.isoformat(), finished_at.isoformat(),
    ))
    conn.commit()


def pops_for_night(
    conn: sqlite3.Connection,
    night: str,
) -> List[sqlite3.Row]:
    """Return all pop rows for a given night, sorted by file_offset_sec."""
    conn.row_factory = sqlite3.Row
    rows = conn.execute("""
        SELECT * FROM pops WHERE night = ? ORDER BY file_offset_sec
    """, (night,)).fetchall()
    return list(rows)
