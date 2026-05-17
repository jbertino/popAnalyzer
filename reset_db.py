#!/usr/bin/env python3
"""
Wipe the pops database. Used after calibration is locked in so the full
archive can be re-processed from scratch.

Usage:
    python reset_db.py
    python reset_db.py --yes              # skip confirmation
    python reset_db.py --config alt.yaml
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from popanalyzer.db import reset_database
from popanalyzer.utils import load_config, resolve_output_path


def main():
    ap = argparse.ArgumentParser(description="Reset the pops database.")
    ap.add_argument("-c", "--config", default=None)
    ap.add_argument("-y", "--yes", action="store_true",
                    help="Skip confirmation prompt")
    args = ap.parse_args()

    project_root = Path(__file__).resolve().parent
    config = load_config(args.config)
    db_path = resolve_output_path(config['io']['database_path'], project_root)

    if not db_path.exists():
        print(f"No database at {db_path}. Nothing to do.")
        return

    if not args.yes:
        print(f"This will WIPE all pops from: {db_path}")
        ans = input("Type 'yes' to confirm: ").strip().lower()
        if ans != 'yes':
            print("Aborted.")
            return

    reset_database(db_path)
    print(f"Database reset: {db_path}")


if __name__ == "__main__":
    main()
