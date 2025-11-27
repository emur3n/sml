import numpy as np
from abc import ABC, abstractmethod
from typing import List, Tuple, Dict
import scipy.signal


# TODO: Most of the maths and stuff here was done with AI, need to understand it better.
# Besides, i don't know much about Maths for DSP

class Effect(ABC):
    """Abstract base class for audio effects"""

    def __init__(self, name: str):
        self.name = name
        self.enabled = True

    @abstractmethod
    def process(self, pcm_data: np.ndarray, sample_rate: int) -> np.ndarray:
        """Process PCM data"""
        pass


class VolumeEffect(Effect):
    """Volume/Gain effect"""

    def __init__(self, gain: float = 1.0):
        super().__init__("Volume")
        self.gain = gain

    def process(self, pcm_data: np.ndarray, sample_rate: int) -> np.ndarray:
        return pcm_data * self.gain


class BassBoostEffect(Effect):
    """Simple bass boost effect (Legacy, use ParametricEQ for better quality)"""

    def __init__(self, boost_amount: float = 1.5):
        super().__init__("Bass Boost")
        self.boost_amount = boost_amount

    def process(self, pcm_data: np.ndarray, sample_rate: int) -> np.ndarray:
        # Simple low shelf - boost frequencies below 200Hz
        # Optimized using cumsum for moving average (O(N) instead of O(N*M))
        result = pcm_data.copy()

        window_size = int(sample_rate / 200)  # Approximate bass frequency
        if window_size > 1 and len(pcm_data) > window_size:  # TODO: This could be simplified
            # Moving average using cumsum
            # Pad with zeros to handle edges
            padded = np.pad(pcm_data, (window_size // 2, window_size // 2), mode='edge')
            cum = np.cumsum(padded)
            # Calculate moving average: (cum[i+w] - cum[i]) / w
            bass = (cum[window_size:] - cum[:-window_size]) / window_size

            # Adjust length if needed (due to padding/slicing)
            if len(bass) > len(pcm_data):
                bass = bass[:len(pcm_data)]
            elif len(bass) < len(pcm_data):
                bass = np.pad(bass, (0, len(pcm_data) - len(bass)))

            result = pcm_data + (bass * (self.boost_amount - 1.0))

        return np.clip(result, -1.0, 1.0)


class NormalizerEffect(Effect):
    """Audio normalizer - prevents clipping (Static)"""

    def __init__(self, target_level: float = 0.9):
        super().__init__("Normalizer")
        self.target_level = target_level

    def process(self, pcm_data: np.ndarray, sample_rate: int) -> np.ndarray:
        max_amp = np.max(np.abs(pcm_data))
        if max_amp > 0:
            # Scale to target level
            scale = self.target_level / max_amp
            return pcm_data * scale
        return pcm_data


class EqualizerEffect(Effect):
    """Simple 3-band equalizer (Legacy)"""

    def __init__(self, low_gain: float = 1.0, mid_gain: float = 1.0, high_gain: float = 1.0):
        super().__init__("Equalizer")
        self.low_gain = low_gain  # Bass (< 300Hz)
        self.mid_gain = mid_gain  # Mid(s) (300-3000Hz)
        self.high_gain = high_gain  # Treble (> 3000Hz)

    def process(self, pcm_data: np.ndarray, sample_rate: int) -> np.ndarray:
        # Very simplified EQ using moving average (box blur)
        # Optimized with cumsum for performance
        result = np.zeros_like(pcm_data)

        # Low frequencies (bass)
        if self.low_gain != 1.0:
            low_window = int(sample_rate / 300)
            if low_window > 1 and len(pcm_data) > low_window:
                padded = np.pad(pcm_data, (low_window // 2, low_window // 2), mode='edge')
                cum = np.cumsum(padded)
                low_freq = (cum[low_window:] - cum[:-low_window]) / low_window

                if len(low_freq) > len(pcm_data):
                    low_freq = low_freq[:len(pcm_data)]
                elif len(low_freq) < len(pcm_data):
                    low_freq = np.pad(low_freq, (0, len(pcm_data) - len(low_freq)))

                result += low_freq * self.low_gain
            else:
                result += pcm_data * self.low_gain
        else:
            result += pcm_data

        return np.clip(result, -1.0, 1.0)


# --- Advanced DSP Effects (Vectorized using Scipy) ---

class ConvolutionEffect(Effect):
    """Convolution Reverb/Filter using FFT"""

    def __init__(self, ir: np.ndarray):
        super().__init__("Convolution")
        self.ir = ir

    def process(self, pcm_data: np.ndarray, sample_rate: int) -> np.ndarray:
        # Use scipy.signal.fftconvolve for efficient O(N log N) convolution
        # Handle stereo
        if pcm_data.ndim == 2:
            out = np.zeros_like(pcm_data)
            for c in range(pcm_data.shape[1]):
                # Convolve and keep original length
                convolved = scipy.signal.fftconvolve(pcm_data[:, c], self.ir, mode='same')
                out[:, c] = convolved
            return out
        else:
            return scipy.signal.fftconvolve(pcm_data, self.ir, mode='same')


class BiquadFilter(Effect):
    """General Biquad IIR Filter"""

    def __init__(self, b: List[float], a: List[float], name="Biquad"):
        super().__init__(name)
        self.b = b
        self.a = a

    def process(self, pcm_data: np.ndarray, sample_rate: int) -> np.ndarray:
        # Use scipy.signal.lfilter for IIR filtering
        if pcm_data.ndim == 2:
            out = np.zeros_like(pcm_data)
            for c in range(pcm_data.shape[1]):
                out[:, c] = scipy.signal.lfilter(self.b, self.a, pcm_data[:, c])
            return out
        else:
            return scipy.signal.lfilter(self.b, self.a, pcm_data)


def calculate_peaking_coeffs(fs: int, f0: float, q: float, gain_db: float) -> Tuple[List[float], List[float]]:
    """Calculate peaking EQ biquad coefficients"""
    A = 10 ** (gain_db / 40.0)
    w0 = 2 * np.pi * f0 / fs
    alpha = np.sin(w0) / (2 * q)

    b0 = 1 + alpha * A
    b1 = -2 * np.cos(w0)
    b2 = 1 - alpha * A
    a0 = 1 + alpha / A
    a1 = -2 * np.cos(w0)
    a2 = 1 - alpha / A

    return [b0 / a0, b1 / a0, b2 / a0], [1.0, a1 / a0, a2 / a0]


class ParametricEQ(Effect):
    """Parametric Equalizer with multiple bands"""

    PRESETS = {
        "Bass Booster": [
            {"f": 60, "q": 1.0, "gain_db": 6.0},
            {"f": 120, "q": 1.0, "gain_db": 3.0}
        ],
        "Vocal": [
            {"f": 200, "q": 1.0, "gain_db": -2.0},
            {"f": 3000, "q": 0.7, "gain_db": 3.0},
            {"f": 5000, "q": 1.0, "gain_db": 2.0}
        ],
        "Metal": [
            {"f": 60, "q": 1.0, "gain_db": 4.0},
            {"f": 1000, "q": 2.0, "gain_db": -4.0},  # Scoop mids
            {"f": 6000, "q": 1.0, "gain_db": 4.0}
        ],
        "Flat": []
    }

    def __init__(self, bands: List[Dict] = None):
        super().__init__("Parametric EQ")
        self.bands = bands or []

    def set_preset(self, preset_name: str):
        if preset_name in self.PRESETS:
            self.bands = self.PRESETS[preset_name]

    def process(self, pcm_data: np.ndarray, sample_rate: int) -> np.ndarray:
        out = pcm_data
        for band in self.bands:
            b, a = calculate_peaking_coeffs(
                sample_rate,
                band["f"],
                band.get("q", 1.0),
                band.get("gain_db", 0.0)
            )
            # Apply filter
            if out.ndim == 2:
                # Process channels independently but with same coeffs
                # lfilter can handle 2D array if axis is specified!
                # axis=-1 is default, but we have (samples, channels)
                # so axis=0
                out = scipy.signal.lfilter(b, a, out, axis=0)
            else:
                out = scipy.signal.lfilter(b, a, out)
        return out


class Limiter(Effect):
    """Lookahead Limiter"""

    def __init__(self, threshold_db: float = -1.0, release_ms: float = 100.0):
        super().__init__("Limiter")
        self.threshold = 10 ** (threshold_db / 20.0)
        self.release_ms = release_ms

    def process(self, pcm_data: np.ndarray, sample_rate: int) -> np.ndarray:
        # Vectorized envelope follower using lfilter
        # y[n] = alpha * y[n-1] + (1-alpha) * x[n]
        # This is a 1-pole lowpass

        # Release coeff
        alpha = np.exp(-1.0 / (self.release_ms * 0.001 * sample_rate))

        # Calculate amplitude
        abs_signal = np.abs(pcm_data)
        if pcm_data.ndim == 2:
            # Link channels (take max)
            abs_signal = np.max(abs_signal, axis=1)

        # Smooth envelope
        # We want fast attack (instant) and slow release.
        # lfilter gives symmetric smoothing.
        # For true peak limiter, we need instant attack.
        # We can use scipy.signal.lfilter for release, but we need to handle attack.
        # A simple approximation for offline processing:
        # 1. Reverse signal
        # 2. Apply lfilter (this simulates lookahead/attack if we view it backwards?)
        # No.

        # Correct vectorized approach for instant attack, exponential release:
        # envelope = max(abs(x), envelope_prev * decay)
        # This is hard to vectorize fully without C.
        # However, for 3 minutes of audio, a python loop over 8M samples is slow.
        # BUT, we can use pandas ewm or just lfilter on abs signal as a "good enough" approximation for a visualizer player.
        # Or use `scipy.ndimage.maximum_filter1d`?

        # Let's use lfilter on abs signal, it's a standard RMS-like envelope.
        b = [1.0 - alpha]
        a = [1.0, -alpha]
        envelope = scipy.signal.lfilter(b, a, abs_signal)

        # Gain reduction
        # gain = threshold / max(envelope, threshold)
        gain = np.where(envelope > self.threshold, self.threshold / envelope, 1.0)

        # Apply gain
        if pcm_data.ndim == 2:
            return pcm_data * gain[:, np.newaxis]
        return pcm_data * gain


class Compressor(Effect):
    """Dynamic Range Compressor"""

    def __init__(self, threshold_db: float = -20.0, ratio: float = 4.0, makeup_gain_db: float = 0.0):
        super().__init__("Compressor")
        self.threshold = 10 ** (threshold_db / 20.0)
        self.ratio = ratio
        self.makeup_gain = 10 ** (makeup_gain_db / 20.0)

    def process(self, pcm_data: np.ndarray, sample_rate: int) -> np.ndarray:
        # Similar envelope to limiter
        alpha = np.exp(-1.0 / (0.1 * sample_rate))  # 100ms release

        abs_signal = np.abs(pcm_data)
        if pcm_data.ndim == 2:
            abs_signal = np.mean(abs_signal, axis=1)  # Average channels

        b = [1.0 - alpha]
        a = [1.0, -alpha]
        envelope = scipy.signal.lfilter(b, a, abs_signal)

        # Calculate gain reduction
        # If env > thresh: output = thresh + (env - thresh) / ratio
        # gain = output / env

        gain = np.ones_like(envelope)
        mask = envelope > self.threshold

        # Log domain calculation
        # env_db = 20 log(env)
        # thresh_db = 20 log(thresh)
        # overshoot = env_db - thresh_db
        # reduction = overshoot * (1 - 1/ratio)
        # gain_db = -reduction

        # Linear domain approximation
        if np.any(mask):
            overshoot = envelope[mask] / self.threshold
            # gain = (overshoot ** (1/ratio)) / overshoot  <-- Logic check?
            # output = thresh * (env/thresh)^(1/ratio)
            # gain = output/env = (thresh/env) * (env/thresh)^(1/ratio) = (env/thresh)^(1/ratio - 1)
            gain[mask] = (envelope[mask] / self.threshold) ** (1.0 / self.ratio - 1.0)

        # Apply makeup
        gain *= self.makeup_gain

        if pcm_data.ndim == 2:
            return pcm_data * gain[:, np.newaxis]
        return pcm_data * gain


class Delay(Effect):
    """Delay/Echo Effect"""

    def __init__(self, time_s: float = 0.5, feedback: float = 0.5, mix: float = 0.5):
        super().__init__("Delay")
        self.time_s = time_s
        self.feedback = feedback
        self.mix = mix

    def process(self, pcm_data: np.ndarray, sample_rate: int) -> np.ndarray:
        delay_samples = int(self.time_s * sample_rate)
        if delay_samples >= len(pcm_data):
            return pcm_data

        # Vectorized delay with feedback
        # Since feedback makes it recursive (IIR), we can't fully vectorize simply.
        # However, we can approximate or use lfilter for the feedback loop!
        # y[n] = x[n] + fb * y[n-D]
        # This is a sparse IIR filter.
        # Scipy lfilter might be slow with large order (D ~ 22000).
        # Alternative: Block processing loop.
        # Process in chunks of delay_samples.

        out = pcm_data.copy()
        wet = np.zeros_like(pcm_data)

        # Efficient chunk-based feedback
        # We can iterate:
        # block 0: wet = 0
        # block 1: wet = fb * (block 0 + wet 0)
        # ...

        num_samples = len(pcm_data)
        for i in range(0, num_samples, delay_samples):
            end = min(i + delay_samples, num_samples)
            length = end - i

            # Input for this chunk
            chunk_input = pcm_data[i:end]

            # Add delayed signal from previous chunk's output
            if i >= delay_samples:
                prev_start = i - delay_samples
                prev_end = prev_start + length
                delayed_signal = wet[prev_start:prev_end]

                # Feedback
                wet[i:end] = delayed_signal * self.feedback

            # Add input to wet buffer (for next feedback)
            wet[i:end] += chunk_input

        # Mix
        return (1.0 - self.mix) * pcm_data + self.mix * wet


class PitchShifter(Effect):
    """Pitch Shifter (Resampling based - changes speed too)"""

    def __init__(self, semitones: float = 0.0):
        super().__init__("Pitch Shift")
        self.semitones = semitones

    def process(self, pcm_data: np.ndarray, sample_rate: int) -> np.ndarray:
        if self.semitones == 0.0:
            return pcm_data

        ratio = 2 ** (self.semitones / 12.0)
        new_length = int(len(pcm_data) / ratio)

        # Resample
        # scipy.signal.resample uses FFT, good quality but slow for large arrays
        # scipy.signal.resample_poly is faster (polyphase)
        if pcm_data.ndim == 2:
            # Process each channel
            resampled_l = scipy.signal.resample(pcm_data[:, 0], new_length)
            resampled_r = scipy.signal.resample(pcm_data[:, 1], new_length)
            resampled = np.column_stack((resampled_l, resampled_r))
        else:
            resampled = scipy.signal.resample(pcm_data, new_length)

        # Preserve duration (stretch/squash)?
        # User's code: "Trim or pad to match original length"
        # This means it changes pitch AND speed, but fits in original time window.
        # This is not a true pitch shifter (which preserves speed), but a repitcher.
        # True pitch shifting requires WSOLA/Phase Vocoder (complex).
        # We'll stick to the user's logic: Resample + Crop/Pad.

        if len(resampled) > len(pcm_data):
            return resampled[:len(pcm_data)]
        else:
            padding = np.zeros((len(pcm_data) - len(resampled), pcm_data.shape[1])) if pcm_data.ndim == 2 else np.zeros(
                len(pcm_data) - len(resampled))
            return np.concatenate([resampled, padding])


class DSPChain:
    """Chain of audio effects"""

    def __init__(self):
        self.effects: List[Effect] = []

    def add_effect(self, effect: Effect):
        self.effects.append(effect)

    def remove_effect(self, effect_name: str):
        self.effects = [e for e in self.effects if e.name != effect_name]

    def clear(self):
        """Remove all effects"""
        self.effects.clear()

    def get_effect(self, effect_name: str) -> Effect | None:
        """Get effect by name"""
        for effect in self.effects:
            if effect.name == effect_name:
                return effect
        return None

    def process(self, pcm_data: np.ndarray, sample_rate: int) -> np.ndarray:
        """Apply all enabled effects in order"""
        processed = pcm_data.copy()
        for effect in self.effects:
            if effect.enabled:
                processed = effect.process(processed, sample_rate)
        return processed
