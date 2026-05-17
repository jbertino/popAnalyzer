#!/usr/bin/env python3
"""
Compare detector output against labeled ground truth.

Reads every labels/*.yaml, queries the pops database for matching nights,
and reports calibration metrics:

  - For each pop_window in the labels: did at least one detection fall inside?
  - For each not_pop interval: how many detections fell inside?
  - Detections outside any labeled interval: count and timestamps
    (these are unknown — could be unlabeled real pops or false positives;
    spot-check them in Audacity)

Also writes Audacity label files for the ground-truth intervals so you can
visually compare your detections vs your labels in Audacity.

Usage:
    python calibrate.py
    python calibrate.py --label-dir labels --config config.yaml
"""

import argparse
import sys
from pathlib import Path
from typing import List, Dict
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from popanalyzer.db import connect, pops_for_night
from popanalyzer.io import write_audacity_labels
from popanalyzer.utils import (
    load_config, parse_time, resolve_output_path, format_time,
)


def load_label_file(path: Path) -> dict:
    """Load one labels YAML, normalize time fields to seconds."""
    with open(path, 'r') as f:
        data = yaml.safe_load(f)

    for interval in data.get('intervals', []):
        interval['_start_sec'] = parse_time(interval['start'])
        interval['_end_sec'] = parse_time(interval['end'])
    return data


def calibrate_night(night_data: dict, pop_rows: list) -> dict:
    """
    Compute calibration metrics for one night.

    Returns dict with:
      - pop_windows_total, pop_windows_caught, missed_pop_windows
      - not_pop_intervals_total, not_pop_intervals_with_detections
      - detections_inside_not_pop_total
      - detections_outside_labeled (count + list of (time, peak_db))
    """
    night = night_data['night']
    intervals = night_data.get('intervals', [])

    pop_windows = [i for i in intervals if i['kind'] == 'pop_window']
    not_pop_intervals = [i for i in intervals if i['kind'] == 'not_pop']

    # For each pop_window: count detections inside
    pop_window_results = []
    for w in pop_windows:
        s, e = w['_start_sec'], w['_end_sec']
        hits = [r for r in pop_rows if s <= r['file_offset_sec'] <= e]
        pop_window_results.append({
            'interval': w,
            'detection_count': len(hits),
            'caught': len(hits) >= w.get('expected_min', 1),
            'detections': hits,
        })

    # For each not_pop interval: count detections inside (these are false positives)
    not_pop_results = []
    for w in not_pop_intervals:
        s, e = w['_start_sec'], w['_end_sec']
        hits = [r for r in pop_rows if s <= r['file_offset_sec'] <= e]
        not_pop_results.append({
            'interval': w,
            'detection_count': len(hits),
            'detections': hits,
        })

    # Detections outside any labeled interval
    labeled = [(i['_start_sec'], i['_end_sec']) for i in intervals]
    outside = []
    for r in pop_rows:
        t = r['file_offset_sec']
        if not any(s <= t <= e for s, e in labeled):
            outside.append(r)

    return {
        'night': night,
        'total_detections': len(pop_rows),
        'pop_window_results': pop_window_results,
        'not_pop_results': not_pop_results,
        'outside': outside,
    }


def print_report(report: dict):
    print(f"\n=== Night {report['night']} ===")
    print(f"  Total detections: {report['total_detections']}")

    print(f"\n  Pop windows (expected to contain detections):")
    caught = 0
    for r in report['pop_window_results']:
        iv = r['interval']
        mark = "✓" if r['caught'] else "✗"
        if r['caught']:
            caught += 1
        desc = iv.get('description', '(no description)')
        print(f"    {mark} {iv['start']}–{iv['end']}  "
              f"detected={r['detection_count']}  ({desc})")
    print(f"    → {caught} / {len(report['pop_window_results'])} pop windows "
          f"caught")

    print(f"\n  Not-pop intervals (expected to contain NO detections):")
    fp_total = 0
    for r in report['not_pop_results']:
        iv = r['interval']
        mark = "✓" if r['detection_count'] == 0 else "✗"
        fp_total += r['detection_count']
        sub = iv.get('subkind', '')
        desc = iv.get('description', '')
        print(f"    {mark} {iv['start']}–{iv['end']}  "
              f"false_positives={r['detection_count']}  "
              f"{sub} {desc}".rstrip())
    print(f"    → {fp_total} false positives in not_pop intervals total")

    print(f"\n  Detections outside any labeled interval: {len(report['outside'])}")
    if report['outside']:
        print(f"    (These could be unlabeled real pops, or unlabeled false "
              f"positives.")
        print(f"     Spot-check in Audacity — import the labels .txt to see "
              f"all detections.)")
        # Show first 10
        for r in report['outside'][:10]:
            print(f"    - t={format_time(float(r['file_offset_sec']))}  "
                  f"peak={float(r['peak_db']):.1f} dB  "
                  f"attack={float(r['attack_ms']):.1f}ms")
        if len(report['outside']) > 10:
            print(f"    ... and {len(report['outside']) - 10} more")


def write_ground_truth_labels(night_data: dict, labels_dir: Path):
    """Write an Audacity labels file with ground-truth intervals for this night."""
    labels = []
    for iv in night_data.get('intervals', []):
        s, e = iv['_start_sec'], iv['_end_sec']
        if iv['kind'] == 'pop_window':
            text = f"GT pop_window: {iv.get('description', '')}"
        else:
            sub = iv.get('subkind', 'not_pop')
            text = f"GT {sub}: {iv.get('description', '')}"
        labels.append((s, e, text.strip()))
    out_path = labels_dir / f"night_{night_data['night']}_ground_truth.txt"
    write_audacity_labels(out_path, labels)
    return out_path


def main():
    ap = argparse.ArgumentParser(description="Calibrate detector against labels.")
    ap.add_argument("-c", "--config", default=None)
    ap.add_argument("-l", "--label-dir", default="labels",
                    help="Directory containing labels/*.yaml files")
    args = ap.parse_args()

    project_root = Path(__file__).resolve().parent
    config = load_config(args.config)

    label_dir = Path(args.label_dir)
    if not label_dir.is_absolute():
        label_dir = project_root / label_dir
    label_files = sorted(label_dir.glob("night_*.yaml"))
    if not label_files:
        print(f"No label files found in {label_dir}", file=sys.stderr)
        sys.exit(1)

    db_path = resolve_output_path(config['io']['database_path'], project_root)
    if not db_path.exists():
        print(f"Database not found: {db_path}\n"
              f"Run detect_pops.py first.", file=sys.stderr)
        sys.exit(1)
    conn = connect(db_path)
    labels_dir = resolve_output_path(config['io']['labels_dir'], project_root)

    print(f"Reading labels from: {label_dir}")
    print(f"Reading database:    {db_path}")
    print(f"Found {len(label_files)} labeled night(s)")

    # Roll-up totals
    total_pop_windows = 0
    total_pop_windows_caught = 0
    total_fp = 0
    total_outside = 0
    total_detections = 0

    for lf in label_files:
        night_data = load_label_file(lf)
        pop_rows = pops_for_night(conn, night_data['night'])
        # Convert sqlite3.Row to dict-like access by attribute
        pop_rows = [dict(r) for r in pop_rows]

        report = calibrate_night(night_data, pop_rows)
        print_report(report)

        total_detections += report['total_detections']
        total_pop_windows += len(report['pop_window_results'])
        total_pop_windows_caught += sum(1 for r in report['pop_window_results'] if r['caught'])
        total_fp += sum(r['detection_count'] for r in report['not_pop_results'])
        total_outside += len(report['outside'])

        gt_path = write_ground_truth_labels(night_data, labels_dir)
        print(f"\n  Wrote ground-truth labels for Audacity: {gt_path}")

    print("\n" + "=" * 60)
    print("OVERALL CALIBRATION SUMMARY")
    print("=" * 60)
    print(f"  Total detections (across all labeled nights): {total_detections}")
    print(f"  Pop windows caught:        {total_pop_windows_caught} / {total_pop_windows}")
    print(f"  False positives in not_pop intervals: {total_fp}")
    print(f"  Detections outside any labeled interval: {total_outside}")
    print("\n  See TUNING.md for parameter changes to address any issues.")

    conn.close()


if __name__ == "__main__":
    main()
