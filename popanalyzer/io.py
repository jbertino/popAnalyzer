"""Audio loading and Audacity label writing."""

from pathlib import Path
from typing import Iterator, Tuple, List
import numpy as np
import soundfile as sf


def read_wav_chunked(
    path: Path,
    chunk_seconds: float,
    overlap_seconds: float,
) -> Iterator[Tuple[float, np.ndarray, int]]:
    """
    Yield (chunk_start_sec, audio, sample_rate) for sequential overlapping
    chunks of a WAV file. Audio is float32 in [-1, 1], shape (n_samples, n_channels).

    The last chunk is whatever's left and may be shorter than chunk_seconds.
    """
    path = Path(path)
    info = sf.info(str(path))
    sr = info.samplerate
    total = info.frames

    chunk_frames = int(round(chunk_seconds * sr))
    overlap_frames = int(round(overlap_seconds * sr))
    if overlap_frames >= chunk_frames:
        raise ValueError("overlap_seconds must be less than chunk_seconds")
    step_frames = chunk_frames - overlap_frames

    start = 0
    while start < total:
        n = min(chunk_frames, total - start)
        audio, _ = sf.read(
            str(path), start=start, frames=n,
            dtype='float32', always_2d=True,
        )
        yield start / sr, audio, sr
        if start + chunk_frames >= total:
            break
        start += step_frames


def get_audio_info(path: Path) -> dict:
    """Return basic info about a WAV file."""
    info = sf.info(str(path))
    return {
        'sample_rate': info.samplerate,
        'channels': info.channels,
        'frames': info.frames,
        'duration_seconds': info.frames / info.samplerate,
        'format': info.format,
        'subtype': info.subtype,
    }


def write_audacity_labels(
    path: Path,
    labels: List[Tuple[float, float, str]],
) -> None:
    """
    Write an Audacity label file.

    labels: list of (start_sec, end_sec, label_text) tuples.

    Format is tab-separated: start\tend\tlabel, one per line.
    Audacity opens via File → Import → Labels.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        for start, end, text in labels:
            # Sanitize tabs/newlines from labels
            text = text.replace('\t', ' ').replace('\n', ' ').replace('\r', ' ')
            f.write(f"{start:.6f}\t{end:.6f}\t{text}\n")
