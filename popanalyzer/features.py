"""
Signal processing primitives: filtering, energy envelope, spectral features.

No detection logic here — these are reusable building blocks.
"""

from dataclasses import dataclass
from typing import Tuple
import numpy as np
from scipy import signal as scisig


def design_highpass(cutoff_hz: float, sample_rate: int, order: int = 4):
    """Design a Butterworth high-pass filter. Returns SOS coefficients."""
    return scisig.butter(order, cutoff_hz, btype='highpass',
                          fs=sample_rate, output='sos')


def apply_filter(sos, audio: np.ndarray) -> np.ndarray:
    """Apply an SOS filter to a 1-D audio array."""
    return scisig.sosfilt(sos, audio).astype(np.float32)


def to_mono(audio: np.ndarray) -> np.ndarray:
    """
    Convert stereo to mono by averaging channels.

    audio: (n_samples,) or (n_samples, n_channels) -> (n_samples,)
    """
    if audio.ndim == 1:
        return audio
    return audio.mean(axis=1).astype(np.float32)


def short_time_energy(
    audio: np.ndarray,
    frame_samples: int,
    hop_samples: int,
) -> np.ndarray:
    """
    Energy per frame: sum(samples^2) over each frame.

    Uses cumulative-sum trick for O(N) rather than O(N*frame) performance.
    Returns a 1-D array of length floor((len(audio) - frame_samples) / hop_samples) + 1.
    """
    if len(audio) < frame_samples:
        return np.array([], dtype=np.float64)
    sq = audio.astype(np.float64) ** 2
    # Cumulative sum with leading zero so we can subtract
    cs = np.concatenate(([0.0], np.cumsum(sq)))
    n_frames = (len(audio) - frame_samples) // hop_samples + 1
    starts = np.arange(n_frames) * hop_samples
    return cs[starts + frame_samples] - cs[starts]


def rolling_percentile(
    arr: np.ndarray,
    window_size: int,
    percentile: float = 20.0,
) -> np.ndarray:
    """
    Rolling percentile over `arr`, with reflection padding at edges.

    Used to estimate a noise floor from the energy envelope. The percentile
    (default 20) is robust to transient spikes while tracking the quiet
    background.
    """
    if window_size < 1:
        raise ValueError("window_size must be >= 1")
    # Make window odd for symmetric centering
    if window_size % 2 == 0:
        window_size += 1
    from scipy.ndimage import percentile_filter
    return percentile_filter(arr.astype(np.float64), percentile=percentile,
                              size=window_size, mode='reflect')


@dataclass
class SpectralFeatures:
    """Spectral features measured at a single point in time."""
    flatness: float           # 0 (tonal) to 1 (white noise)
    centroid_hz: float        # weighted average frequency
    band_low: float           # energy 100-500 Hz
    band_mid: float           # energy 500-2000 Hz
    band_high: float          # energy 2000-6000 Hz
    band_very_high: float     # energy 6000-15000 Hz

    @property
    def broadband_ratio(self) -> float:
        """High-band energy relative to mid-band. Pops: high; voice: low."""
        if self.band_mid <= 1e-20:
            return float('inf')
        return (self.band_high + self.band_very_high) / self.band_mid


def spectral_features(
    audio_window: np.ndarray,
    sample_rate: int,
    highpass_cutoff_hz: float,
) -> SpectralFeatures:
    """
    Compute spectral features for a short window around an event peak.

    Flatness and centroid are computed over the band above highpass_cutoff_hz
    (since everything below has been filtered out and would skew the stats).
    Band energies are absolute (computed on the unfiltered FFT bins).
    """
    n = len(audio_window)
    if n < 16:
        return SpectralFeatures(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    # Hann window for a clean FFT
    window = np.hanning(n).astype(np.float32)
    spec = np.fft.rfft(audio_window * window)
    freqs = np.fft.rfftfreq(n, d=1.0 / sample_rate)
    mag = np.abs(spec)
    power = mag * mag

    # Flatness & centroid over the post-highpass band only
    mask = freqs >= highpass_cutoff_hz
    if mask.sum() >= 2:
        m_band = mag[mask] + 1e-12
        # Geometric mean / arithmetic mean
        log_mean = np.mean(np.log(m_band))
        arith_mean = np.mean(m_band)
        flatness = float(np.exp(log_mean) / arith_mean) if arith_mean > 0 else 0.0
        f_band = freqs[mask]
        weight = mag[mask]
        denom = weight.sum()
        centroid = float((f_band * weight).sum() / denom) if denom > 0 else 0.0
    else:
        flatness = 0.0
        centroid = 0.0

    def band_energy(low: float, high: float) -> float:
        m = (freqs >= low) & (freqs < high)
        return float(power[m].sum())

    return SpectralFeatures(
        flatness=flatness,
        centroid_hz=centroid,
        band_low=band_energy(100, 500),
        band_mid=band_energy(500, 2000),
        band_high=band_energy(2000, 6000),
        band_very_high=band_energy(6000, 15000),
    )


def peak_amplitude_db(audio_window: np.ndarray) -> float:
    """Peak |sample| in the window, converted to dB FS. Range: about -120 to 0."""
    if len(audio_window) == 0:
        return -120.0
    peak = float(np.max(np.abs(audio_window)))
    if peak <= 0:
        return -120.0
    return 20.0 * float(np.log10(peak))
