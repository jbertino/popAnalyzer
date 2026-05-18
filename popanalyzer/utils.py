"""Small utilities: time parsing, filename parsing, config loading."""

import re
import datetime as dt
from pathlib import Path
from typing import Union

import yaml


_TIME_RE = re.compile(r'^(?:(\d+):)?(\d{1,2}):(\d{2}(?:\.\d+)?)$')


def parse_time(s: str) -> float:
    """
    Parse a time string into seconds.

    Accepts: 'SS', 'MM:SS', 'HH:MM:SS', with optional decimal on seconds.
    Examples:
        '4:30:36'   -> 16236.0
        '58:05'     ->  3485.0
        '5:46:54.5' -> 20814.5
        '30'        ->    30.0
    """
    if isinstance(s, (int, float)):
        return float(s)
    s = str(s).strip()
    # Pure seconds?
    if ':' not in s:
        return float(s)
    m = _TIME_RE.match(s)
    if not m:
        raise ValueError(f"Cannot parse time: {s!r}")
    h, mm, ss = m.groups()
    return (int(h or 0) * 3600) + (int(mm) * 60) + float(ss)


def format_time(seconds: float) -> str:
    """Format seconds as 'H:MM:SS.s'."""
    if seconds < 0:
        return "-" + format_time(-seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:06.3f}"


_NIGHT_FNAME_RE = re.compile(r'^night_(\d{4})-(\d{2})-(\d{2})\.wav$', re.IGNORECASE)


def parse_night_filename(path: Union[str, Path]) -> dt.date:
    """
    Extract the night date from a file path like night_2026-01-14.wav.
    Raises ValueError if the name doesn't match.
    """
    name = Path(path).name
    m = _NIGHT_FNAME_RE.match(name)
    if not m:
        raise ValueError(
            f"Filename {name!r} doesn't match night_YYYY-MM-DD.wav. "
            f"Use combine_nights.py to generate properly-named files."
        )
    y, mo, d = (int(x) for x in m.groups())
    return dt.date(y, mo, d)


def night_clock_time(night_date: dt.date, file_offset_sec: float,
                     start_hour: int = 23) -> str:
    """
    Convert file offset to wall-clock time string, assuming the recording
    started at `start_hour` on `night_date`.

    Example: night 2026-01-14, offset 4:30:36 (16236s), start_hour 23
             → 03:30:36 (early morning of 2026-01-15)
    """
    start_dt = dt.datetime.combine(night_date, dt.time(start_hour, 0))
    target_dt = start_dt + dt.timedelta(seconds=file_offset_sec)
    return target_dt.strftime("%H:%M:%S")


def load_config(path: Union[str, Path] = None) -> dict:
    """Load config.yaml. Defaults to project-root/config.yaml."""
    if path is None:
        path = Path(__file__).resolve().parent.parent / "config.yaml"
    path = Path(path)
    with open(path, 'r') as f:
        return yaml.safe_load(f)


def resolve_output_path(rel_or_abs: str, project_root: Path = None) -> Path:
    """Resolve a path from config: absolute stays absolute, relative
    becomes project_root-relative."""
    p = Path(rel_or_abs)
    if p.is_absolute():
        return p
    if project_root is None:
        project_root = Path(__file__).resolve().parent.parent
    return project_root / p
