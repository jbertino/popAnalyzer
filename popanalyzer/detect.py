"""
The pop-detection pipeline. Reads config, processes audio, classifies events.
"""

from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Iterator, List, Optional, Tuple
import numpy as np

from . import features
from .io import read_wav_chunked


@dataclass
class Event:
    """A candidate or accepted pop event."""
    file_offset_sec: float        # peak time, seconds from start of file
    peak_db: float
    attack_ms: float
    duration_ms: float
    spectral_flatness: float
    spectral_centroid_hz: float
    broadband_ratio: float
    band_low: float
    band_mid: float
    band_high: float
    band_very_high: float
    accepted: bool = True
    rejection_reason: Optional[str] = None


def _find_event_extent(
    energy: np.ndarray,
    peak_idx: int,
    baseline: float,
    half_power_threshold: float,
) -> Tuple[int, int]:
    """
    From a peak in the energy envelope, walk backward and forward to find
    where the event drops back near baseline.

    Returns (onset_idx, offset_idx) inclusive frame indices.
    """
    threshold = max(baseline * 1.5, energy[peak_idx] * half_power_threshold)

    # Walk back
    i = peak_idx
    while i > 0 and energy[i] > threshold:
        i -= 1
    onset = i

    # Walk forward
    j = peak_idx
    while j < len(energy) - 1 and energy[j] > threshold:
        j += 1
    offset = j

    return onset, offset


def detect_in_chunk(
    audio_mono: np.ndarray,
    sample_rate: int,
    config: dict,
    chunk_offset_sec: float = 0.0,
) -> List[Event]:
    """
    Run the full detector on one chunk of mono audio.

    Returns a list of Events (both accepted and rejected) with file_offset_sec
    set relative to the start of the original file (using chunk_offset_sec).
    """
    pre = config['preprocessing']
    det = config['detection']

    # 1. High-pass filter
    sos = features.design_highpass(
        pre['highpass_cutoff_hz'], sample_rate, pre['highpass_order']
    )
    filtered = features.apply_filter(sos, audio_mono)

    # 2. Short-time energy on the filtered signal
    frame_samples = max(1, int(round(det['frame_size_ms'] * sample_rate / 1000)))
    hop_samples = max(1, int(round(det['hop_size_ms'] * sample_rate / 1000)))
    energy = features.short_time_energy(filtered, frame_samples, hop_samples)
    if len(energy) == 0:
        return []

    # 3. Rolling noise floor
    floor_window_frames = max(3, int(
        det['noise_floor_window_s'] * 1000.0 / det['hop_size_ms']
    ))
    noise_floor = features.rolling_percentile(
        energy, floor_window_frames, det['noise_floor_percentile']
    )
    # Avoid divide-by-zero and absurdly low floors. Floor below ~1e-10 means
    # essentially silence; anything above will look infinitely loud. Clamp.
    noise_floor = np.maximum(noise_floor, 1e-10)

    # 4. Candidate frames: energy above floor * factor
    threshold = noise_floor * det['threshold_factor']
    above = energy > threshold
    if not above.any():
        return []

    # 5. Group consecutive above-threshold frames into candidate events.
    # Then enforce a refractory period between events.
    edges = np.diff(above.astype(np.int8))
    starts = np.where(edges == 1)[0] + 1
    ends = np.where(edges == -1)[0] + 1
    # Handle edge cases where the signal is above-threshold at the very start
    # or very end of the chunk.
    if above[0]:
        starts = np.concatenate(([0], starts))
    if above[-1]:
        ends = np.concatenate((ends, [len(above)]))

    if len(starts) == 0:
        return []

    refractory_frames = max(1, int(det['min_event_gap_ms'] / det['hop_size_ms']))

    # Find peak of each above-threshold run, then merge close peaks
    raw_peaks = []
    for s, e in zip(starts, ends):
        if e <= s:
            continue
        local = energy[s:e]
        peak_idx = s + int(np.argmax(local))
        raw_peaks.append(peak_idx)

    # Merge peaks within refractory period (keep the louder one)
    merged_peaks: List[int] = []
    for p in raw_peaks:
        if merged_peaks and (p - merged_peaks[-1]) < refractory_frames:
            if energy[p] > energy[merged_peaks[-1]]:
                merged_peaks[-1] = p
        else:
            merged_peaks.append(p)

    # 6. Characterize each event
    events: List[Event] = []
    spec_window_samples = int(0.1 * sample_rate)  # 100 ms window for FFT
    half_spec = spec_window_samples // 2

    for peak_frame in merged_peaks:
        peak_sample = peak_frame * hop_samples + frame_samples // 2

        # Find extent in the energy envelope
        baseline = float(noise_floor[peak_frame])
        onset_frame, offset_frame = _find_event_extent(
            energy, peak_frame, baseline, half_power_threshold=0.5
        )
        # Attack: onset → peak
        attack_frames = max(1, peak_frame - onset_frame)
        attack_ms = attack_frames * det['hop_size_ms']
        # Duration: onset → offset
        duration_frames = max(1, offset_frame - onset_frame)
        duration_ms = duration_frames * det['hop_size_ms']

        # Spectral window: prefer to use the unfiltered audio centered on the peak,
        # because filtering changes the spectrum and band-energy comparisons want
        # the original signal. But the highpassed band-energy measurements should
        # still be meaningful since the filter is steep above the cutoff.
        spec_start = max(0, peak_sample - half_spec)
        spec_end = min(len(audio_mono), spec_start + spec_window_samples)
        spec_chunk = audio_mono[spec_start:spec_end]

        spec_feats = features.spectral_features(
            spec_chunk, sample_rate, pre['highpass_cutoff_hz']
        )

        peak_db = features.peak_amplitude_db(spec_chunk)

        # Apply rejection criteria
        reason = None
        if attack_ms > det['max_attack_ms']:
            reason = f"attack too slow ({attack_ms:.1f} > {det['max_attack_ms']} ms)"
        elif duration_ms < det['min_duration_ms']:
            reason = f"too short ({duration_ms:.1f} < {det['min_duration_ms']} ms)"
        elif duration_ms > det['max_duration_ms']:
            reason = f"too long ({duration_ms:.1f} > {det['max_duration_ms']} ms)"
        elif spec_feats.flatness < det['min_spectral_flatness']:
            reason = (f"too tonal (flatness {spec_feats.flatness:.3f} < "
                      f"{det['min_spectral_flatness']})")
        elif spec_feats.broadband_ratio < det['min_broadband_ratio']:
            reason = (f"mid-heavy (broadband ratio {spec_feats.broadband_ratio:.2f} "
                      f"< {det['min_broadband_ratio']})")

        events.append(Event(
            file_offset_sec=chunk_offset_sec + peak_sample / sample_rate,
            peak_db=peak_db,
            attack_ms=attack_ms,
            duration_ms=duration_ms,
            spectral_flatness=spec_feats.flatness,
            spectral_centroid_hz=spec_feats.centroid_hz,
            broadband_ratio=spec_feats.broadband_ratio,
            band_low=spec_feats.band_low,
            band_mid=spec_feats.band_mid,
            band_high=spec_feats.band_high,
            band_very_high=spec_feats.band_very_high,
            accepted=(reason is None),
            rejection_reason=reason,
        ))

    return events


def detect_pops_in_file(
    audio_path: Path,
    config: dict,
) -> Tuple[List[Event], int]:
    """
    Run the detector on a whole WAV file. Returns (events, total_candidates).

    Events whose peak time falls in the overlap zone between chunks are
    deduplicated: each chunk only commits events from its "primary" region.
    """
    audio_path = Path(audio_path)
    io_cfg = config['io']
    chunk_sec = io_cfg['chunk_seconds']
    overlap_sec = io_cfg['overlap_seconds']

    all_events: List[Event] = []
    total_candidates = 0
    prev_chunk_committed_to: float = 0.0

    for chunk_start_sec, audio, sr in read_wav_chunked(
        audio_path, chunk_sec, overlap_sec
    ):
        mono = features.to_mono(audio)
        chunk_events = detect_in_chunk(mono, sr, config, chunk_offset_sec=chunk_start_sec)
        total_candidates += len(chunk_events)

        # Define commit range: from prev_chunk_committed_to to (chunk_end - overlap/2),
        # except the last chunk commits to its actual end.
        chunk_end_sec = chunk_start_sec + len(mono) / sr
        # Is this likely the last chunk?
        # We don't truly know until the generator stops; use a conservative rule:
        # commit up to chunk_end - overlap/2, but never less than where we are.
        commit_end = chunk_end_sec - overlap_sec / 2

        for ev in chunk_events:
            if prev_chunk_committed_to <= ev.file_offset_sec < commit_end:
                all_events.append(ev)

        prev_chunk_committed_to = commit_end

    # Handle events near the end of the last chunk that fell into the buffer
    # zone but no later chunk exists to claim them. We re-run detection on
    # the very last chunk and accept its tail.
    # Simpler approach: just dedupe by file_offset_sec proximity at the end.
    # The loop above will have missed events in the last `overlap_sec/2`.
    # Re-fetch the last chunk and pick up its tail.
    info_audio = read_wav_chunked(audio_path, chunk_sec, overlap_sec)
    # Drain to the last chunk
    last_chunk = None
    for tup in info_audio:
        last_chunk = tup
    if last_chunk is not None:
        chunk_start_sec, audio, sr = last_chunk
        mono = features.to_mono(audio)
        tail_events = detect_in_chunk(mono, sr, config, chunk_offset_sec=chunk_start_sec)
        chunk_end_sec = chunk_start_sec + len(mono) / sr
        tail_start = chunk_end_sec - overlap_sec / 2
        for ev in tail_events:
            if ev.file_offset_sec >= tail_start:
                # Make sure we don't duplicate one already added
                if not all_events or abs(all_events[-1].file_offset_sec - ev.file_offset_sec) > 0.01:
                    all_events.append(ev)
                    total_candidates += 1

    # Final sort by time
    all_events.sort(key=lambda e: e.file_offset_sec)
    return all_events, total_candidates
