import numpy as np
from dataclasses import dataclass
from typing import List, Tuple


@dataclass
class VisualizerConfig:
    """Configuration for the audio visualizer"""
    sample_rate: int = 48000
    num_bars: int = 14
    lower_cutoff: int = 50
    higher_cutoff: int = 10000
    sensitivity: float = 100.0
    noise_reduction: float = 0.77
    autosens: bool = True
    max_value: int = 1000
    min_value: int = 10


class AudioVisualizer:
    """Core visualizer engine that processes PCM frames into frequency bands"""

    def __init__(self, config: VisualizerConfig):
        self.config = config
        self.sample_rate = config.sample_rate
        self.num_bars = config.num_bars

        # FFT configuration
        self.fft_size = 2048
        self.hop_size = self.fft_size // 4

        # Create frequency bands
        self.freq_bands = self._create_frequency_bands()

        # Smoothing buffers
        self.prev_magnitudes = [np.zeros(self.num_bars), np.zeros(self.num_bars)]
        self.peak_values = [np.zeros(self.num_bars), np.zeros(self.num_bars)]

        # Auto-sensitivity
        self.max_magnitude = 1.0

        # Window function for FFT
        self.window = np.hanning(self.fft_size)

    def _create_frequency_bands(self) -> List[Tuple[float, float]]:
        """Create logarithmic frequency bands"""
        min_freq = self.config.lower_cutoff
        max_freq = min(self.config.higher_cutoff, int(self.sample_rate / 2))  # self.sample_rate/2 shouldn't be FLOAT ??
                                                                         # Float sample rate wouldn't exist right ?

        # Logarithmic spacing
        log_min = np.log10(min_freq)
        log_max = np.log10(max_freq)
        log_bands = np.logspace(log_min, log_max, self.num_bars + 1)

        bands = []
        for i in range(self.num_bars):
            bands.append((log_bands[i], log_bands[i + 1]))

        return bands

    def _freq_to_bin(self, freq: float) -> int:
        """Convert frequency to FFT bin index"""
        return int(freq * self.fft_size / self.sample_rate)

    def process_frame(self, pcm_data: np.ndarray, channels: int = 2) -> List[List[int]]:
        """
        Process PCM frame and return frequency band magnitudes

        Args:
            pcm_data: PCM data as numpy array (interleaved if stereo)
            channels: Number of channels (1=mono, 2=stereo)

        Returns:
            [[channel1_bars], [channel2_bars]] with values from min_value to max_value
        """
        if len(pcm_data) < self.fft_size * channels:
            # Pad if needed
            target_len = self.fft_size * channels
            pcm_data = np.pad(pcm_data, (0, target_len - len(pcm_data)))

        # Separate channels
        if channels == 2:
            channel1 = pcm_data[0::2][: self.fft_size]
            channel2 = pcm_data[1::2][: self.fft_size]
        else:
            channel1 = pcm_data[: self.fft_size]
            channel2 = channel1.copy()

        # Process each channel
        result = []
        for ch_idx, channel_data in enumerate([channel1, channel2]):
            bars = self._process_channel(channel_data, ch_idx)
            result.append(bars)

        return result

    def _process_channel(self, channel_data: np.ndarray, ch_idx: int) -> List[int]:
        """Process a single channel through FFT and frequency band analysis"""
        # Apply window
        windowed = channel_data * self.window

        # Compute FFT
        fft_result = np.fft.rfft(windowed)
        magnitudes = np.abs(fft_result)

        # Convert to frequency bands
        bar_values = []
        for freq_low, freq_high in self.freq_bands:
            bin_low = self._freq_to_bin(freq_low)
            bin_high = self._freq_to_bin(freq_high)
            bin_high = max(bin_high, bin_low + 1)

            # Average magnitude in this frequency band
            band_mag = np.mean(magnitudes[bin_low:bin_high])
            bar_values.append(band_mag)

        bar_values = np.array(bar_values)

        # Auto-sensitivity adjustment
        if self.config.autosens:
            current_max = np.max(bar_values)
            if current_max > self.max_magnitude:
                self.max_magnitude = current_max * 1.1
            else:
                # Slow decay
                self.max_magnitude *= 0.999

        # Normalize
        if self.max_magnitude > 0:
            bar_values = bar_values / self.max_magnitude

        # Apply sensitivity
        bar_values = bar_values * (self.config.sensitivity / 100.0)

        # Apply noise reduction (smoothing)
        smoothing = self.config.noise_reduction
        bar_values = (
                smoothing * self.prev_magnitudes[ch_idx] + (1 - smoothing) * bar_values
        )
        self.prev_magnitudes[ch_idx] = bar_values.copy()

        # Peak hold
        self.peak_values[ch_idx] = np.maximum(
            self.peak_values[ch_idx] * 0.95, bar_values
        )
        bar_values = self.peak_values[ch_idx]

        # Clamp and scale to output range
        bar_values = np.clip(bar_values, 0, 1)
        bar_values = (
                bar_values * (self.config.max_value - self.config.min_value)
                + self.config.min_value
        )

        return [int(v) for v in bar_values]
