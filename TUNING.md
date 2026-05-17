# Tuning Guide

This document is written so an AI assistant (in claude.ai or anywhere else)
can pick up a stalled or misbehaving detector and improve it without having
to reverse-engineer the project first.

## If you're an AI just brought into this project

1. **Read `README.md` and `ARCHITECTURE.md` first.** Five minutes. They tell
   you the goals, the file layout, and how the signal flows.
2. **Read `CHANGELOG.md`** to see what has already been tried so you don't
   repeat experiments that failed.
3. **Read this file.** It maps symptoms to specific parameters and code
   locations.
4. **Run `python calibrate.py` first** before making any changes. Establish
   the current baseline. After every change, run it again.
5. **Update `CHANGELOG.md`** with what you changed, the metric before and
   after, and a short rationale.

## The mental model

The detector has two stages:

**Stage 1 — Onset detection** (find candidates). Driven by the high-pass
filter and the rolling-energy threshold. Tune this when the detector is
missing real pops entirely (low *recall*).

**Stage 2 — Classification** (decide which candidates are real pops).
Driven by attack time, duration, spectral flatness, broadband ratio.
Tune this when the detector is finding things it shouldn't (low *precision*),
or rejecting things it should accept.

Whenever you're unsure which stage is the problem, run with `--diagnostic`:

```powershell
python detect_pops.py "path\to\night.wav" --diagnostic --replace
```

This dumps every candidate that was found, with its measured features and,
for rejected ones, the rejection reason. You can then see whether a missed
pop never made it to candidate (Stage 1 fault) or was found-but-rejected
(Stage 2 fault).

## Where parameters live

All tunables are in `config.yaml`. The detector reads them at runtime;
**you should not need to edit Python files** for routine tuning. If a
fix requires algorithm changes, that's a bigger deal — document it
loudly in CHANGELOG.md.

Key parameters at a glance:

| Parameter | Default | Affects | Direction |
|-----------|---------|---------|-----------|
| `preprocessing.highpass_cutoff_hz` | 2000 | Recall + voice rejection | Lower → more recall, more voice. Higher → less voice, may miss dull pops. |
| `preprocessing.highpass_order` | 4 | Steepness of filter | Rarely tuned. |
| `detection.frame_size_ms` | 5 | Time resolution | Rarely tuned. |
| `detection.hop_size_ms` | 2 | Time resolution | Rarely tuned. |
| `detection.noise_floor_window_s` | 3.0 | Adaptation speed | Lower → adapts faster, may track real pops. Higher → more stable. |
| `detection.noise_floor_percentile` | 20 | Robustness to spikes | Lower → more robust to dense activity. |
| `detection.threshold_factor` | 8.0 | Sensitivity | Lower → more sensitive, more false positives. |
| `detection.min_event_gap_ms` | 30 | Merge distance | Lower → counts very close pops separately. |
| `detection.max_attack_ms` | 8 | Pop sharpness required | Lower → strict (real pops only). Higher → accept softer onsets. |
| `detection.min_duration_ms` | 2 | Reject artifacts | Rarely tuned. |
| `detection.max_duration_ms` | 150 | Reject sustained sounds | Lower → strict; reject coughs/sighs. |
| `detection.min_spectral_flatness` | 0.20 | Reject tonal/voice | Higher → strictly broadband only. |
| `detection.min_broadband_ratio` | 1.0 | Reject mid-heavy/voice | Higher → require strong high-band content. |

---

## Common symptoms → what to change

### Symptom: "calibrate.py says pop windows are being missed (low recall)"

Reading: low `pop_windows_caught / pop_windows_total`.

Try in this order, one at a time, re-running `calibrate.py` after each:

1. **Lower `detection.threshold_factor`** (e.g. 8.0 → 6.0 → 4.0). Most
   common fix. If pops are quiet relative to the room, the threshold may
   be too strict.
2. **Lower `preprocessing.highpass_cutoff_hz`** (e.g. 2000 → 1500 → 1000).
   If pops in your space have a "thud" character with more mid-band
   content, the high-pass is throwing the signal away. Trade-off: lower
   cutoff lets more voice through, which Stage 2 then has to reject.
3. **Raise `detection.max_attack_ms`** (e.g. 8 → 12 → 20). If a real pop
   was found as a candidate but rejected for slow attack, it'll show up
   in `--diagnostic` output. This means your pops have softer onsets
   than the default assumes.
4. **Lower `detection.min_spectral_flatness`** (e.g. 0.20 → 0.10 → 0.05).
   If diagnostic shows real pops being rejected for "not broadband
   enough", they may have more tonal content than expected (e.g. resonant
   ringing from wood).
5. **Lower `detection.min_broadband_ratio`** (e.g. 1.0 → 0.5 → 0.25). Same
   reason as flatness — pops with significant mid-band energy.

### Symptom: "calibrate.py says talking is being flagged as pops"

Reading: high `detections_in_not_pop_windows` where those windows are
labeled as voice/talking.

Try in this order:

1. **Raise `preprocessing.highpass_cutoff_hz`** (e.g. 2000 → 2500 → 3000).
   Voice fundamentals are below ~400 Hz, formants up to ~3 kHz. Pushing
   the cutoff higher removes more of it.
2. **Raise `detection.min_spectral_flatness`** (e.g. 0.20 → 0.35 → 0.50).
   Voice has formant structure; pops do not. Higher threshold strictly
   rejects tonal sounds.
3. **Raise `detection.min_broadband_ratio`** (e.g. 1.0 → 1.5 → 2.0).
   Voice energy concentrates in the mid band even after high-pass; this
   rejects mid-heavy events.
4. **Lower `detection.max_attack_ms`** (e.g. 8 → 5 → 3). Real pops have
   very fast onsets. Voice plosives/sibilants are slower. The risk: also
   rejects soft real pops.
5. **Lower `detection.max_duration_ms`** (e.g. 150 → 80 → 50). Voice
   events tend to ring longer.

### Symptom: "Movement/footsteps being flagged"

Footsteps and physical movement have lots of low/mid energy and slow attacks.

1. **Raise `preprocessing.highpass_cutoff_hz`** — movement is mostly
   low-frequency.
2. **Raise `detection.min_broadband_ratio`** — movement is mid-heavy.
3. **Lower `detection.max_attack_ms`** — movement onsets are slower.

### Symptom: "Multi-pops are detected as one event"

If a true rapid burst (several distinct pops within ~1 second) is being
counted as a single event:

1. **Lower `detection.min_event_gap_ms`** (e.g. 30 → 15 → 5). Default
   refractory period may be merging them.

But beware: too low here will cause one real pop with reverb to be split
into multiple "events". Validate by ear in Audacity.

### Symptom: "Lots of random detections in stretches that should be silent"

Either the noise floor estimation is broken or the threshold is too low.

1. **Raise `detection.threshold_factor`** (e.g. 8 → 12).
2. Check whether the WAV has any unusual content (whistling fan, etc.).
3. **Increase `detection.noise_floor_window_s`** (3.0 → 5.0). A longer
   window resists being temporarily depressed by quiet stretches.

---

## Algorithm changes (heavier surgery)

If none of the above is helping, the problem may be deeper than parameters.
Candidates for algorithm work, in rough order of complexity:

1. **Add a new feature.** E.g. *crest factor* (peak / RMS) of the event
   window. Pops have very high crest factor; voice does not. Implement
   in `popanalyzer/features.py`, surface in `detect.py`, expose threshold
   in `config.yaml`.

2. **Use spectral flux instead of time-domain energy for onset detection.**
   `librosa.onset.onset_strength` is the reference implementation. More
   computationally expensive but better at finding onsets in the presence
   of background noise.

3. **Use a learned classifier.** Take the existing feature vectors and the
   labeled YAML files, train a simple classifier (logistic regression,
   small random forest). The features.py output is already a feature
   vector; you just need labels.

4. **Stereo-based rejection.** Attic pops should be incoherent between L/R
   (they originate from a specific location). Voice from a nearby person
   is also incoherent. But fan/HVAC noise is often spatially diffuse.
   Worth exploring only if simpler fixes fail.

Document algorithm changes clearly in CHANGELOG.md. Bump `DETECTOR_VERSION`
in `popanalyzer/__init__.py`.

---

## Workflow for a tuning iteration

```powershell
# 1. Establish baseline
python calibrate.py
#    → record the numbers from output in CHANGELOG.md

# 2. Edit config.yaml (single parameter at a time, ideally)

# 3. Re-run detection on labeled nights only
python detect_pops.py "labels\night_2026-01-14.wav" --replace
python detect_pops.py "labels\night_2026-01-21.wav" --replace

# 4. Re-run calibration
python calibrate.py
#    → record new numbers in CHANGELOG.md

# 5. Spot-check: open one of the night WAVs in Audacity, import the
#    label file from test_outputs/, listen to a sampling of detections.
#    File → Import → Labels → pick the .txt file.
```

When numbers and ears agree the detector is good, the user will say so.
Then run `reset_db.py` to clear it and process the full archive.

---

## Finalizing (when calibration is approved)

When the user signs off on a detector configuration:

1. Bump `DETECTOR_VERSION` in `popanalyzer/__init__.py` if any algorithm
   changes were made (parameter-only changes don't strictly require a
   bump but are nicer with one).
2. Add a "LOCKED" entry to CHANGELOG.md with the final config snapshot.
3. Suggest the user move the db to its permanent location (the user
   said outputs eventually go elsewhere; ask them where).
4. Update README.md status from 🟡 Calibrating to 🟢 Production.
