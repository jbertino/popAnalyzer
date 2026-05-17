# Architecture

A guide to the codebase: what each piece does, how signals flow through, and
where decisions get made.

## Signal flow

```
night_YYYY-MM-DD.wav  (44.1 kHz, 16-bit, stereo, up to ~6 hours)
        │
        ▼
[popanalyzer.io.read_wav_chunked]
   Reads file in 10-minute chunks with 2-second overlap.
   Yields float32 audio in [-1, 1].
        │
        ▼
[popanalyzer.features.to_mono]
   Average the two channels. Sony's stereo mics are physically close so
   averaging is fine; this could change if we ever wanted to use stereo
   imaging info (e.g. to localize pops L/R).
        │
        ▼
[popanalyzer.features.highpass_filter]
   4th-order Butterworth high-pass. Default cutoff: 2000 Hz.
   PURPOSE: Strip away breathing, voice fundamentals, footsteps, mumbling.
   Pops are broadband and survive; sustained low/mid sounds are crushed.
        │
        ▼
[popanalyzer.features.short_time_energy]
   Energy per 5 ms frame, hopping every 2 ms.
   Output is a 1-D array of energy values at ~500 Hz frame rate.
        │
        ▼
[popanalyzer.detect.compute_noise_floor]
   Rolling 20th-percentile of energy over a 3-second window.
   PURPOSE: Adaptive baseline. The detector is sensitive relative to local
   conditions, so a noisy fan or warm air ducts don't break it.
        │
        ▼
[popanalyzer.detect.find_candidate_onsets]
   Frames where energy > noise_floor * threshold_factor (default 8x).
   Adjacent candidates within min_event_gap_ms (30 ms) are merged.
        │
        ▼
[popanalyzer.detect.characterize_event]
   For each candidate:
     1. Locate exact peak frame.
     2. Measure attack time (how quickly energy rose into the peak).
     3. Measure event duration (peak ± half-power points).
     4. FFT a 100 ms window around peak. Compute:
        - Spectral flatness (broadband = ~0.3, tonal = <0.05)
        - Spectral centroid (Hz, weighted average frequency)
        - Band energies: 100-500, 500-2k, 2k-6k, 6k-15k Hz
        - Broadband ratio: (2k-6k + 6k-15k) / (500-2k)
     5. Compute peak amplitude in dB FS.
        │
        ▼
[popanalyzer.detect.classify_event]
   Apply rejection rules using config:
     - attack_ms ≤ max_attack_ms (else: too slow to be a pop)
     - duration_ms ≤ max_duration_ms (else: too sustained)
     - duration_ms ≥ min_duration_ms (else: probably artifact)
     - spectral_flatness ≥ min_spectral_flatness (else: too tonal, like voice)
     - broadband_ratio ≥ min_broadband_ratio (else: too mid-heavy, like voice)
   Each rejected event keeps its rejection reason for diagnostic mode.
        │
        ▼
[popanalyzer.db.insert_pops]
   Surviving events go into the SQLite `pops` table with all features.
   The full config used for the run is stored in `detector_runs` for
   reproducibility.
        │
        ▼
[detect_pops.py writes Audacity labels]
   One label per surviving pop:
     <peak_time_sec>\t<peak_time_sec + 0.05>\t<peak_db> dB
   Audacity can import this via File → Import → Labels.
```

## Why this approach

**High-pass + time-domain energy** is the classic transient-detection pipeline.
It exploits the asymmetry that pops are short broadband bursts while sleep
sounds are sustained and mostly low-frequency. The high-pass does most of
the work.

**Spectral checks at each peak** catch what slips through. Talking after
the 2 kHz high-pass is mostly sibilants (s, sh, t, f), which have:
  - Slower attacks than real pops (~10-20 ms vs ~1-3 ms)
  - Lower spectral flatness (formant structure remains)
  - Mid-band-heavy energy distribution

**Adaptive noise floor** matters because attic recordings have variable
backgrounds — HVAC cycling, wind, etc. A fixed threshold either misses
quiet pops or false-triggers in noisy stretches.

**Per-event spectral analysis (not full STFT)** is a deliberate optimization.
A full STFT of 6 hours of audio is wasteful when you only need spectral
features at ~10-100 actual event locations.

## File-by-file

### `popanalyzer/io.py`
Audio loading. Wraps `soundfile` to yield chunks with overlap. Also has
helpers for writing Audacity label files.

### `popanalyzer/features.py`
Pure signal processing: filtering, energy envelope, FFT-based spectral
features. No detection logic, no config dependence. Easy to test in
isolation.

### `popanalyzer/detect.py`
The detection pipeline itself. Imports from `features.py`. Knows about
the config. Returns events with all their measurements.

### `popanalyzer/db.py`
SQLite schema and CRUD. The schema is versioned via a `schema_version`
table so future migrations are possible.

### `popanalyzer/utils.py`
Time parsing (`"4:30:36"` → 16236.0 seconds), wall-clock conversion
(file offset + recording start → clock time), file-name parsing.

### `detect_pops.py`
CLI entry point. Globs files, calls into `detect.py`, writes to db,
writes label file. Supports `--diagnostic` (also dump rejected candidates),
`--replace` (delete prior detections for this file first), `--config`
(use an alternate config.yaml).

### `calibrate.py`
CLI for the calibration check. Reads label YAMLs, queries the db, computes
metrics (recall on pop windows, false positives in not_pop windows),
prints a report. Optionally writes Audacity label files for the ground
truth itself so you can visually compare in Audacity.

### `reset_db.py`
Drops and recreates the pops db. Asks for confirmation.

### `config.yaml`
Every tunable parameter lives here. The detector imports it; no hardcoded
constants in the algorithm code. TUNING.md maps symptoms to parameters.

### `labels/*.yaml`
Ground truth. One file per labeled night. Intervals classified as
`pop_window` (at least one detection expected inside) or `not_pop`
(no detections expected inside). See an existing file for format.

## Database schema

```sql
CREATE TABLE pops (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    night TEXT NOT NULL,              -- '2026-01-14'
    audio_file TEXT NOT NULL,         -- absolute or UNC path
    file_offset_sec REAL NOT NULL,    -- seconds from start of audio file
    clock_time TEXT NOT NULL,         -- 'HH:MM:SS' wall-clock estimate
    peak_db REAL NOT NULL,            -- dB FS, negative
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

CREATE INDEX idx_pops_night ON pops(night);
CREATE INDEX idx_pops_offset ON pops(night, file_offset_sec);
CREATE INDEX idx_pops_peak_db ON pops(peak_db);

CREATE TABLE detector_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    audio_file TEXT NOT NULL,
    night TEXT NOT NULL,
    detector_version TEXT NOT NULL,
    config_snapshot_json TEXT NOT NULL,   -- full config used
    pop_count INTEGER NOT NULL,
    candidates_before_filter INTEGER NOT NULL,
    started_at TIMESTAMP NOT NULL,
    finished_at TIMESTAMP NOT NULL
);

CREATE TABLE schema_version (
    version INTEGER PRIMARY KEY
);
```

## Versioning

`popanalyzer/__init__.py` defines `DETECTOR_VERSION`. Bump it whenever the
detection algorithm or default config changes meaningfully — every pop in
the db records the version that detected it, so we can tell after the fact
which detector found what.
