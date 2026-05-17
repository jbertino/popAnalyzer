#!/usr/bin/env python3
"""
Run the pop detector on one or more WAV files.

Usage:
    python detect_pops.py path/to/night_2026-01-14.wav
    python detect_pops.py "C:\\AtticAudio\\night_*.wav"
    python detect_pops.py path/to/file.wav --replace
    python detect_pops.py path/to/file.wav --diagnostic
    python detect_pops.py path/to/file.wav --config alternate_config.yaml
"""

import argparse
import csv
import datetime as dt
import glob
import sys
from pathlib import Path

# Make 'popanalyzer' importable when running this script directly.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from popanalyzer import DETECTOR_VERSION
from popanalyzer.detect import detect_pops_in_file
from popanalyzer.db import connect, delete_pops_for_file, insert_pops, insert_run
from popanalyzer.io import write_audacity_labels
from popanalyzer.utils import (
    load_config, parse_night_filename, night_clock_time,
    resolve_output_path, format_time,
)


def expand_paths(patterns):
    """Expand glob patterns into a list of Paths."""
    out = []
    for pat in patterns:
        p = Path(pat)
        # If the pattern has glob chars, use glob; otherwise treat as direct path
        if any(c in str(p) for c in "*?[]"):
            for match in glob.glob(str(p)):
                out.append(Path(match))
        else:
            out.append(p)
    return out


def process_file(audio_path: Path, config: dict, replace: bool, diagnostic: bool,
                  project_root: Path):
    print(f"\n=== {audio_path.name} ===")

    try:
        night_date = parse_night_filename(audio_path)
    except ValueError as e:
        print(f"  ! {e}")
        return

    night_str = night_date.isoformat()
    start_hour = config['recording']['start_hour']

    db_path = resolve_output_path(config['io']['database_path'], project_root)
    labels_dir = resolve_output_path(config['io']['labels_dir'], project_root)
    diag_dir = resolve_output_path(config['io']['diagnostic_dir'], project_root)

    conn = connect(db_path)

    audio_file_key = str(audio_path)
    existing = conn.execute(
        "SELECT COUNT(*) FROM pops WHERE audio_file = ?", (audio_file_key,)
    ).fetchone()[0]
    if existing > 0:
        if replace:
            n = delete_pops_for_file(conn, audio_file_key)
            print(f"  - replaced: deleted {n} prior pops for this file")
        else:
            print(f"  ! {existing} pops already exist for this file. "
                  f"Use --replace to overwrite. Skipping.")
            conn.close()
            return

    print(f"  Detecting... (this may take a few minutes for a full night)")
    started = dt.datetime.now()
    events, candidates = detect_pops_in_file(audio_path, config)
    finished = dt.datetime.now()

    accepted = [e for e in events if e.accepted]
    rejected = [e for e in events if not e.accepted]

    print(f"  Candidates: {len(events)}")
    print(f"  Accepted:   {len(accepted)}")
    print(f"  Rejected:   {len(rejected)}")
    print(f"  Time:       {(finished - started).total_seconds():.1f}s")

    # Wall-clock times for accepted events
    clock_times = [
        night_clock_time(night_date, e.file_offset_sec, start_hour=start_hour)
        for e in accepted
    ]

    insert_pops(conn, night_str, audio_file_key, accepted, clock_times,
                DETECTOR_VERSION)
    insert_run(conn, audio_file_key, night_str, DETECTOR_VERSION,
               config, len(accepted), len(events), started, finished)

    # Write Audacity labels for accepted events
    label_path = labels_dir / f"night_{night_str}_labels.txt"
    labels = [
        (e.file_offset_sec, e.file_offset_sec + 0.05,
         f"{e.peak_db:.0f}dB pop")
        for e in accepted
    ]
    write_audacity_labels(label_path, labels)
    print(f"  Wrote Audacity labels: {label_path}")

    # Diagnostic dump
    if diagnostic:
        diag_path = diag_dir / f"diagnostic_{night_str}.csv"
        diag_path.parent.mkdir(parents=True, exist_ok=True)
        with open(diag_path, 'w', newline='', encoding='utf-8') as f:
            w = csv.writer(f)
            w.writerow([
                "file_offset_sec", "clock_time", "accepted", "rejection_reason",
                "peak_db", "attack_ms", "duration_ms",
                "spectral_flatness", "spectral_centroid_hz", "broadband_ratio",
                "band_low", "band_mid", "band_high", "band_very_high",
            ])
            for e in events:
                w.writerow([
                    f"{e.file_offset_sec:.4f}",
                    night_clock_time(night_date, e.file_offset_sec, start_hour),
                    int(e.accepted),
                    e.rejection_reason or "",
                    f"{e.peak_db:.2f}", f"{e.attack_ms:.2f}", f"{e.duration_ms:.2f}",
                    f"{e.spectral_flatness:.4f}", f"{e.spectral_centroid_hz:.1f}",
                    f"{e.broadband_ratio:.3f}",
                    f"{e.band_low:.3e}", f"{e.band_mid:.3e}",
                    f"{e.band_high:.3e}", f"{e.band_very_high:.3e}",
                ])
        print(f"  Wrote diagnostic CSV: {diag_path}")

        # Also write Audacity labels for rejected candidates (different file)
        rej_label_path = labels_dir / f"night_{night_str}_rejected_labels.txt"
        rej_labels = [
            (e.file_offset_sec, e.file_offset_sec + 0.05,
             f"REJ {e.rejection_reason}")
            for e in rejected
        ]
        write_audacity_labels(rej_label_path, rej_labels)
        print(f"  Wrote rejected-candidate labels: {rej_label_path}")

    conn.close()


def main():
    ap = argparse.ArgumentParser(
        description="Detect pop sounds in overnight WAV files.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    ap.add_argument("paths", nargs="+", help="WAV files or glob patterns")
    ap.add_argument("-c", "--config", default=None,
                    help="Path to config.yaml (default: project-root config.yaml)")
    ap.add_argument("--replace", action="store_true",
                    help="Delete prior detections for each file before re-running")
    ap.add_argument("--diagnostic", action="store_true",
                    help="Also dump CSV and Audacity labels for rejected candidates")
    args = ap.parse_args()

    project_root = Path(__file__).resolve().parent
    config = load_config(args.config)

    files = expand_paths(args.paths)
    if not files:
        print("No files matched.", file=sys.stderr)
        sys.exit(1)

    print(f"Detector version: {DETECTOR_VERSION}")
    print(f"Project root: {project_root}")
    print(f"Files: {len(files)}")

    for f in files:
        if not f.exists():
            print(f"\n!! Not found: {f}", file=sys.stderr)
            continue
        process_file(f, config, args.replace, args.diagnostic, project_root)

    print("\nDone.")


if __name__ == "__main__":
    main()
