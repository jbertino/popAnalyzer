# NEXT_STEPS.md — handoff for the next session

**Read this first if you're an AI assistant being brought into this project in a new
claude.ai conversation. Read in this order: this file → README.md → TUNING.md →
ARCHITECTURE.md → CHANGELOG.md. Together they should let you continue without
re-deriving anything.**

---

## Where we are right now

**Project status:** detector is BUILT and tested against synthetic audio. It has NOT
yet been run against the user's real overnight WAV files. That is the immediate next
step.

**What works (verified):**
- Stage 1 — `combine_nights.py` (lives outside this project): combines split
  Sony ICD-UX570 recordings into per-night WAV files and trims to the 23:00–05:00
  window. Confirmed working on the user's machine; their files exist at
  `\\NAS_OF_DEATH\Tino_Share\AtticAudio\Nights\night_YYYY-MM-DD.wav`.
- Stage 2 — this project — detector pipeline:
  - High-pass at 2 kHz → energy envelope → adaptive noise floor (rolling 20th
    percentile, 3 s window) → threshold-relative candidate detection → per-event
    spectral analysis (flatness, broadband ratio, attack time) → accept/reject.
  - SQLite database with one row per accepted pop, full spectral features stored.
  - Audacity label files written so the user can audit detections by ear.
  - `--diagnostic` mode dumps every candidate (accepted and rejected) with reasons.
- Synthetic validation: 60-second WAV with 10 planted pops (8 loud + 2 quiet), fake
  snoring (15–22 s), fake talking (28–33 s). Detector found 10/10 planted pops with
  0 false positives. Voice candidates were rejected for the right reasons (mid-heavy
  spectrum, slow attack). Details in CHANGELOG.md.

**What doesn't exist yet (deliberately deferred until detector is locked in):**
- Query / counting tools.
- Multi-pop classifier (distinct phenomenon from loose temporal clusters — flagged
  but not built).
- Highlight reel generator (isolated pops with padding + clusters played through).
- Before/after date comparison.
- Loudness bucketing.
- Plots.

---

## The user's hard constraints (don't re-litigate these)

1. **Accuracy >> speed.** Long-running thorough analysis is fine. Don't propose
   "fast" approximations to save time.
2. **Labeled time windows are SEARCH RANGES, not exact pop counts or times.** The
   user did NOT exhaustively label nights. A pop_window in `labels/*.yaml` means
   "at least one real pop is somewhere in this range." Detector is correct if it
   finds ≥1 detection inside. Do NOT compute precision based on "expected pop
   count" — those numbers in the descriptions are minimums.
3. **"Multi-pop" is a distinct phenomenon** from loose temporal clusters. A
   multi-pop is a rapid burst of distinct pops within ~1–3 seconds. The labels
   file marks these with `is_multipop: true`. Detector should produce multiple
   detections inside a multi-pop window. The count/highlight tools (not yet built)
   need to treat multi-pops differently from loose clusters.
4. **Documentation matters.** Every tuning iteration must update CHANGELOG.md so
   future sessions don't repeat experiments. Algorithm changes must bump
   `DETECTOR_VERSION` in `popanalyzer/__init__.py`.

---

## Immediate next steps for the user

These run on the user's Windows machine (PowerShell 7):

```powershell
cd C:\Users\jbert\source\popAnalyzer

# 1) Install dependencies (one-time)
python -m pip install -r requirements.txt

# 2) Run the detector on both labeled nights, with --diagnostic
#    so we get rejection-reason data for tuning.
python detect_pops.py "\\NAS_OF_DEATH\Tino_Share\AtticAudio\Nights\night_2026-01-14.wav" --diagnostic
python detect_pops.py "\\NAS_OF_DEATH\Tino_Share\AtticAudio\Nights\night_2026-01-21.wav" --diagnostic

# 3) Run calibration to see how the defaults perform
python calibrate.py
```

**Outputs land in `test_outputs/`:**
- `pops.db` — SQLite database
- `night_*_labels.txt` — Audacity labels for accepted detections
- `night_*_rejected_labels.txt` — Audacity labels for rejected candidates (with reasons)
- `diagnostic_*.csv` — every candidate, all features, accept/reject status
- `night_*_ground_truth.txt` — Audacity labels for the human-labeled intervals

**Spot-check in Audacity:**
1. Open `night_2026-01-14.wav` in Audacity.
2. File → Import → Labels → pick `test_outputs\night_2026-01-14_labels.txt`.
3. Also import `night_2026-01-14_ground_truth.txt` to see the labeled intervals.
4. Click each label, listen, decide: is it a pop or not?

---

## Then come back here with the results

Share with the new claude.ai session:
- The full output of `python calibrate.py`.
- A description of what you heard during Audacity spot-checks (e.g. "the detector
  caught the 4:30:36 pops but they sound quieter than I'd labeled", or "I heard
  several flagged detections that were actually footsteps").
- If there's talking on 2026-01-21 that you've now located, the time range.

The next session should then:
1. Read NEXT_STEPS.md (this file) → README.md → TUNING.md → ARCHITECTURE.md → CHANGELOG.md.
2. Look at the calibration output you paste in.
3. Use TUNING.md's symptom→parameter table to propose `config.yaml` edits.
4. Make one parameter change at a time, re-run, log to CHANGELOG.md, repeat.
5. When numbers and ears agree, advise the user to run `python reset_db.py` and
   process the full archive. Then begin building the query tools.

---

## Known gotchas

- **`labels/night_2026-01-21.yaml` has a TODO**: the user mentioned that they and
  their partner woke up and were talking near the end of the recording, but the
  exact time range isn't labeled yet. Without it, calibration can confirm pops
  were caught but can't confirm voice was rejected. Ask the user to add it.
- **`labels/night_2026-05-17.yaml` is synthetic test data**, not the user's data.
  Delete it once it's no longer useful — or keep it as a format reference. It
  will always show 5/5 in calibration if the detector runs on the synthetic file.
- **The SQLite numpy-BLOB bug** has been fixed in `popanalyzer/db.py` (`insert_pops`
  now casts to native Python types). If you ever see `TypeError: unsupported format
  string passed to bytes.__format__` again from this db, check that any new
  insertion paths also cast numpy scalars.
- **The database is at `test_outputs/pops.db`** while calibrating. The user said
  they want outputs to eventually move elsewhere once the detector is locked in.
  Ask them where when the time comes.
- **`--replace`** on `detect_pops.py` deletes prior detections for that file before
  re-running. Use it during tuning iterations so you don't double-count.

---

## File map (quick reference)

```
popAnalyzer/
├── README.md            Overview, quick-start commands
├── TUNING.md            Symptom→parameter mapping. THE tuning bible.
├── ARCHITECTURE.md      Signal flow, file-by-file, DB schema
├── CHANGELOG.md         Every tuning iteration, before/after numbers
├── NEXT_STEPS.md        ← you are here
├── config.yaml          ALL tunable parameters
├── requirements.txt     numpy, scipy, soundfile, pyyaml
├── detect_pops.py       CLI: run detector on WAVs
├── calibrate.py         CLI: compare detections to labels, report metrics
├── reset_db.py          CLI: wipe the database
├── popanalyzer/         Library
│   ├── __init__.py      DETECTOR_VERSION = "0.1.0"
│   ├── io.py            Audio loading, label-file writing
│   ├── features.py      Signal processing primitives
│   ├── detect.py        The detection pipeline
│   ├── db.py            SQLite schema and helpers
│   └── utils.py         Time parsing, filename parsing, config loading
└── labels/
    ├── night_2026-01-14.yaml
    ├── night_2026-01-21.yaml  (has a TODO for talking range)
    └── night_2026-05-17.yaml  (synthetic test data)
```
