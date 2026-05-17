# Changelog

Every time the detector is tuned (config changes, algorithm changes), add
an entry here. Include the calibration numbers before and after the change
so future readers can see what worked.

Format:

```
## YYYY-MM-DD — short title

Change: what was changed (config keys, code files).

Reason: why (which symptom you were addressing).

Before calibrate.py results:
  - pop_windows_caught: X / Y
  - false_pos_in_not_pop_windows: Z
  - detections_outside_labeled_windows: W

After:
  - pop_windows_caught: X / Y
  - false_pos_in_not_pop_windows: Z
  - detections_outside_labeled_windows: W

Notes: anything noticed in spot-checks (Audacity audit), unexpected
behavior, things to follow up on.
```

---

## 2026-05-17 — Initial configuration

Detector built from scratch. Defaults chosen from transient-detection
literature and the user's description of the recording environment:

  - highpass_cutoff_hz: 2000
  - threshold_factor: 8.0
  - max_attack_ms: 8
  - max_duration_ms: 150
  - min_spectral_flatness: 0.20
  - min_broadband_ratio: 1.0

Synthetic test (60-sec WAV with planted broadband transients, fake snoring,
fake voice) results:
  - 10/10 planted pops detected (8 loud + 2 quiet)
  - 0 candidates raised by the snoring region (high-pass eliminated it)
  - 2 candidates raised by the voice region, both correctly rejected
    (one for mid-heavy spectrum, one for slow attack)
  - Pop features: flatness 0.84–0.87, broadband_ratio 5–13, attack 4–6 ms
  - Voice features: flatness 0.38, broadband_ratio 0.10, attack 52 ms

Bug fixed: numpy scalar values (from energy/frame indexing) were being
written to SQLite as BLOBs, corrupting later reads. Now explicitly cast
to Python float/str before insertion in `popanalyzer/db.py:insert_pops`.

Calibration against actual user-labeled nights (2026-01-14, 2026-01-21)
NOT YET RUN — user needs to run the detector on those WAV files first.
See README.md "Quick start" for the commands.
