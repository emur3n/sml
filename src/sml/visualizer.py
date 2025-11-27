#!/usr/bin/env python3
"""
Audio Player with Visualizer - Cross-platform (Desktop + Android/Kivy)
- MPRIS2 integration for Linux desktop
- System audio capture (PipeWire/PulseAudio on Linux, WASAPI on Windows)
- pygame/SDL2 audio backend (works on Android via Kivy)
- Real-time frequency visualization output
- Playlist support with next/previous
- Volume control and seek functionality
"""

import os
import numpy as np
import sys

import threading
import time
from dataclasses import dataclass
from typing import List, Tuple, Optional, Callable
import argparse
from pathlib import Path
from enum import Enum
import platform
import curses

# Audio file loading


try:
    from pydub import AudioSegment
except ImportError:
    class _AudioSegmentStub:
        def __getattr__(self, name):
            raise RuntimeError("pygame is not installed")


    AudioSegment = _AudioSegmentStub()

# Audio playback - pygame works on both desktop and Android
HAS_PYGAME = False
try:
    # Set SDL audio name BEFORE pygame init (for PulseAudio/PipeWire)
    # if "SDL_AUDIO_DEVICE_NAME" not in os.environ:
    #     os.environ["SDL_AUDIO_DEVICE_NAME"] = "VisualizerPlayer"

    import pygame

    # pygame.mixer.init() is now handled by AudioBackend
    HAS_PYGAME = True
except ImportError:
    class _PygameStub:
        def __getattr__(self, name):
            raise RuntimeError("pygame is not installed")


    pygame = _PygameStub()

# PulseAudio/PipeWire integration (Linux)
HAS_PULSECTL = False
try:
    import pulsectl

    HAS_PULSECTL = True
except ImportError:
    class _PulsectlStub:
        def __getattr__(self, name):
            raise RuntimeError("pygame is not installed")


    pulsectl = _PulsectlStub()

# Audio capture
HAS_PYAUDIO = False
try:
    import pyaudio

    HAS_PYAUDIO = True
except ImportError:
    class _PyAudioStub:
        def __getattr__(self, name):
            raise RuntimeError("pygame is not installed")


    pyaudio = _PyAudioStub()

# Android audio support
IS_ANDROID = False
try:
    from jnius import autoclass

    IS_ANDROID = True
    # Android classes
    AudioRecord = autoclass("android.media.AudioRecord")
    AudioFormat = autoclass("android.media.AudioFormat")
    MediaRecorder = autoclass("android.media.MediaRecorder")
except:
    AudioRecord = None
    AudioFormat = None
    MediaRecorder = None

# MPRIS2 support (Linux only)
HAS_MPRIS = False
try:
    from pympris import MediaPlayer2, PlaybackStatus, Metadata

    HAS_MPRIS = True
except ImportError:
    pass


class PlaybackState(Enum):
    STOPPED = 0
    PLAYING = 1
    PAUSED = 2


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
        max_freq = min(self.config.higher_cutoff, self.sample_rate / 2)

        # Logarithmic spacing
        log_min = np.log10(min_freq)
        log_max = np.log10(max_freq)
        log_bands = np.logspace(log_min, log_max, self.num_bars + 1)

        bands = []
        for i in range(self.num_bars):
            bands.append((log_bands[i], log_bands[i + 1]))

        return bands

    def update_sample_rate(self, sample_rate: int):
        """Update sample rate and recalculate frequency bands"""
        if self.sample_rate != sample_rate:
            self.sample_rate = sample_rate
            self.config.sample_rate = sample_rate
            self.freq_bands = self._create_frequency_bands()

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


class CursesVisualizer:
    """Terminal-based visualizer using curses"""

    def __init__(
            self, config: VisualizerConfig, mirror: bool = True, smooth: bool = True
    ):
        self.config = config
        self.mirror = mirror
        self.smooth = smooth
        self.stdscr = None
        self.running = False
        self.current_bars = None
        self.peak_hold = None
        self.smoothed_bars = None
        self.lock = threading.Lock()

        # Colors
        self.colors_initialized = False

    def _init_colors(self):
        """Initialize color pairs"""
        if not self.colors_initialized and curses.has_colors():
            curses.start_color()
            curses.use_default_colors()

            # Color pairs: (pair_id, foreground, background)
            curses.init_pair(1, curses.COLOR_GREEN, -1)  # Low frequencies
            curses.init_pair(2, curses.COLOR_YELLOW, -1)  # Mid frequencies
            curses.init_pair(3, curses.COLOR_RED, -1)  # High frequencies
            curses.init_pair(4, curses.COLOR_CYAN, -1)  # Peak indicators
            curses.init_pair(5, curses.COLOR_MAGENTA, -1)  # Headers

            self.colors_initialized = True

    def _get_color_for_height(self, height: float, max_height: float) -> int:
        """Get color based on bar height"""
        ratio = height / max_height if max_height > 0 else 0

        if ratio > 0.8:
            return curses.color_pair(3)  # Red for high
        elif ratio > 0.5:
            return curses.color_pair(2)  # Yellow for mid
        else:
            return curses.color_pair(1)  # Green for low

    def _draw_bar(
            self,
            stdscr,
            x: int,
            y: int,
            height: int,
            max_height: int,
            bar_width: int = 2,
            show_peak: bool = True,
            peak_y: Optional[int] = None,
    ):
        """Draw a single frequency bar"""
        if height < 0:
            height = 0
        if height > max_height:
            height = max_height

        # Draw bar from bottom to top
        for i in range(height):
            bar_y = y + max_height - i - 1
            if 0 <= bar_y < curses.LINES - 1:
                color = self._get_color_for_height(i + 1, max_height)
                try:
                    # Draw bar
                    bar_char = "█" * bar_width
                    stdscr.addstr(bar_y, x, bar_char, color)
                except curses.error:
                    pass

        # Draw peak indicator
        if show_peak and peak_y is not None and 0 <= peak_y < curses.LINES - 1:
            try:
                peak_char = "▀" * bar_width
                stdscr.addstr(peak_y, x, peak_char, curses.color_pair(4))
            except curses.error:
                pass

    def _draw_header(self, stdscr, info_text: str = ""):
        """Draw header with info"""
        try:
            header = "♪ Audio Visualizer ♪"
            stdscr.addstr(0, 2, header, curses.color_pair(5) | curses.A_BOLD)

            if info_text:
                max_x = curses.COLS - 2
                info_x = max_x - len(info_text)
                if info_x > len(header) + 4:
                    stdscr.addstr(0, info_x, info_text, curses.color_pair(5))
        except curses.error:
            pass

    def _draw_footer(self, stdscr):
        """Draw footer with controls"""
        try:
            footer = "Press 'q' to quit"
            stdscr.addstr(curses.LINES - 1, 2, footer, curses.color_pair(5))
        except curses.error:
            pass

    def update_bars(self, bars: List[List[int]]):
        """Update bar data (called from audio callback)"""
        with self.lock:
            self.current_bars = bars

    def _draw_frame(self, stdscr, info_text: str = ""):
        """Draw a single frame of the visualizer"""
        with self.lock:
            if self.current_bars is None:
                return

            bars = self.current_bars.copy()

        # Clear screen
        stdscr.clear()

        # Calculate dimensions
        height, width = stdscr.getmaxyx()

        # Get bar data
        left_channel = bars[0]
        right_channel = bars[1]
        num_bars = len(left_channel)

        # Apply smoothing
        if self.smooth:
            if self.smoothed_bars is None:
                self.smoothed_bars = [left_channel.copy(), right_channel.copy()]

            # Smooth with previous frame
            smooth_factor = 0.6
            for i in range(num_bars):
                self.smoothed_bars[0][i] = int(
                    smooth_factor * self.smoothed_bars[0][i]
                    + (1 - smooth_factor) * left_channel[i]
                )
                self.smoothed_bars[1][i] = int(
                    smooth_factor * self.smoothed_bars[1][i]
                    + (1 - smooth_factor) * right_channel[i]
                )

            left_channel = self.smoothed_bars[0]
            right_channel = self.smoothed_bars[1]

        # Normalize bar values to height
        max_value = self.config.max_value
        max_bar_height = height - 4  # Leave room for header and footer

        # Calculate bar heights
        left_heights = [int((v / max_value) * max_bar_height) for v in left_channel]
        right_heights = [int((v / max_value) * max_bar_height) for v in right_channel]

        # Mirror mode: right channel is mirrored version of left
        if self.mirror:
            # right_heights = left_heights.copy()
            right_heights.reverse()

        # Calculate bar width to use full terminal width
        # Reserve space: 2 for margins, 1 for separator, 2 for labels
        usable_width = width - 5
        total_bars = num_bars * 2  # Both channels
        bar_width = max(1, usable_width // total_bars)

        # Recalculate to center and use maximum space
        actual_total_width = total_bars * bar_width + 1  # +1 for separator
        start_x = (width - actual_total_width) // 2

        # Draw header
        try:
            header = "♪ Audio Visualizer ♪"
            header_x = (width - len(header)) // 2
            stdscr.addstr(
                0, max(0, header_x), header, curses.color_pair(5) | curses.A_BOLD
            )

            if info_text:
                info_x = (width - len(info_text)) // 2
                stdscr.addstr(1, max(0, info_x), info_text, curses.color_pair(5))
        except curses.error:
            pass

        # Draw bars in single line (mirrored stereo)
        y_base = height // 2  # Center vertically

        # Draw left channel (left to center)
        for i, bar_height in enumerate(left_heights):
            x = start_x + i * bar_width
            self._draw_vertical_bar(
                stdscr, x, y_base, bar_height, bar_width, max_bar_height
            )

        # Draw separator
        center_x = start_x + num_bars * bar_width
        try:
            for dy in range(-max_bar_height // 2, max_bar_height // 2 + 1):
                y = y_base + dy
                if 0 <= y < height - 1 and 0 <= center_x < width:
                    stdscr.addstr(
                        y, center_x, "│", curses.color_pair(5) | curses.A_BOLD
                    )
        except curses.error:
            pass

        # Draw right channel (center to right, mirrored)
        for i, bar_height in enumerate(right_heights):
            x = center_x + 1 + i * bar_width
            if x < width - bar_width:
                self._draw_vertical_bar(
                    stdscr, x, y_base, bar_height, bar_width, max_bar_height
                )

        # Draw channel labels at the edges
        try:
            label_y = height // 2
            if 0 <= label_y < height - 1:
                # Left label
                if start_x > 1:
                    stdscr.addstr(
                        label_y, start_x - 2, "L", curses.color_pair(5) | curses.A_BOLD
                    )
                # Right label
                right_edge = center_x + 1 + num_bars * bar_width
                if right_edge + 1 < width:
                    stdscr.addstr(
                        label_y,
                        right_edge + 1,
                        "R",
                        curses.color_pair(5) | curses.A_BOLD,
                    )
        except curses.error:
            pass

        # Draw footer
        try:
            footer = "Press 'q' to quit"
            if self.mirror:
                footer += " | Mirror: ON"
            if self.smooth:
                footer += " | Smooth: ON"
            footer_x = (width - len(footer)) // 2
            stdscr.addstr(height - 1, max(0, footer_x), footer, curses.color_pair(5))
        except curses.error:
            pass

        # Refresh
        stdscr.refresh()

    def _draw_vertical_bar(
            self,
            stdscr,
            x: int,
            y_center: int,
            height: int,
            bar_width: int,
            max_height: int,
    ):
        """Draw a vertical bar centered at y_center"""
        if height < 0:
            height = 0
        if height > max_height:
            height = max_height

        # Calculate start and end positions (centered)
        half_height = height // 2
        y_start = y_center - half_height
        y_end = y_center + (height - half_height)

        # Bar characters by intensity
        chars = [" ", "▁", "▂", "▃", "▄", "▅", "▆", "▇", "█"]

        for y in range(y_start, y_end):
            if 0 <= y < curses.LINES - 1 and 0 <= x < curses.COLS - bar_width:
                # Calculate position in bar (0 = bottom, 1 = top)
                pos = (y - y_start) / max(1, height - 1)

                # Get color based on position
                color = self._get_color_for_height(y - y_start + 1, height)

                try:
                    # Draw bar character
                    bar_char = "█" * bar_width
                    stdscr.addstr(y, x, bar_char, color)
                except curses.error:
                    pass

    def run(
            self,
            stdscr,
            data_source_func: Callable,
            info_callback: Optional[Callable] = None,
    ):
        """Main visualization loop"""
        self.stdscr = stdscr
        self.running = True

        # Setup curses
        curses.curs_set(0)  # Hide cursor
        stdscr.nodelay(1)  # Non-blocking input
        stdscr.timeout(16)  # ~60 FPS

        # Initialize colors
        self._init_colors()

        # Start data source in separate thread
        data_thread = threading.Thread(target=data_source_func, daemon=True)
        data_thread.start()

        try:
            while self.running:
                # Check for quit key
                try:
                    key = stdscr.getch()
                    if key == ord("q") or key == ord("Q"):
                        break
                except:
                    pass

                # Get info text if callback provided
                info_text = ""
                if info_callback:
                    info_text = info_callback()

                # Draw frame
                self._draw_frame(stdscr, info_text)

                # Small sleep
                time.sleep(0.016)  # ~60 FPS

        except KeyboardInterrupt:
            pass
        finally:
            self.running = False

    def stop(self):
        """Stop the visualizer"""
        self.running = False


class AndroidAudioCapture:
    """Capture audio from Android microphone or internal audio (requires Android 10+)"""

    def __init__(
            self,
            visualizer: AudioVisualizer,
            visualizer_callback: Optional[Callable] = None,
            capture_system_audio: bool = False,
    ):
        self.visualizer = visualizer
        self.visualizer_callback = visualizer_callback
        self.capture_system_audio = capture_system_audio

        if not IS_ANDROID:
            raise RuntimeError("Android audio capture only works on Android")

        self.running = False
        self.sample_rate = visualizer.sample_rate

        # Audio configuration
        self.channel_config = AudioFormat.CHANNEL_IN_STEREO
        self.audio_format = AudioFormat.ENCODING_PCM_16BIT

        # Determine audio source
        if capture_system_audio:
            # Android 10+ (API 29+): Capture internal audio (like screen recorders do)
            # Requires RECORD_AUDIO permission + MediaProjection API
            try:
                # Try to use PLAYBACK capture (Android 10+)
                self.audio_source = MediaRecorder.AudioSource.PLAYBACK
                print("Using PLAYBACK audio source (system audio)", file=sys.stderr)
            except:
                print(
                    "Warning: PLAYBACK source not available (need Android 10+)",
                    file=sys.stderr,
                )
                print("Falling back to microphone", file=sys.stderr)
                self.audio_source = MediaRecorder.AudioSource.MIC
        else:
            self.audio_source = MediaRecorder.AudioSource.MIC

        # Calculate buffer size
        self.buffer_size = AudioRecord.getMinBufferSize(
            self.sample_rate, self.channel_config, self.audio_format
        )

        # Double buffer size for better performance
        self.buffer_size *= 2

        # Create AudioRecord
        try:
            self.audio_record = AudioRecord(
                self.audio_source,
                self.sample_rate,
                self.channel_config,
                self.audio_format,
                self.buffer_size,
            )

            # Check if initialized successfully
            if self.audio_record.getState() != AudioRecord.STATE_INITIALIZED:
                raise Exception("AudioRecord not initialized properly")

            print(f"Android Audio Initialized", file=sys.stderr)
            print(f"Sample rate: {self.sample_rate} Hz", file=sys.stderr)
            print(f"Buffer size: {self.buffer_size}", file=sys.stderr)
            print(
                f"Source: {'System Audio' if capture_system_audio else 'Microphone'}",
                file=sys.stderr,
            )
        except Exception as e:
            print(f"Error initializing AudioRecord: {e}", file=sys.stderr)
            if capture_system_audio:
                print("Falling back to microphone...", file=sys.stderr)
                self.audio_source = MediaRecorder.AudioSource.MIC
                self.audio_record = AudioRecord(
                    self.audio_source,
                    self.sample_rate,
                    self.channel_config,
                    self.audio_format,
                    self.buffer_size,
                )

    def start(self):
        """Start capturing audio from microphone or system"""
        try:
            self.audio_record.startRecording()
            self.running = True
            source_name = "system audio" if self.capture_system_audio else "microphone"
            print(
                f"🎤 Capturing from {source_name}... (Press Ctrl+C to stop)\n",
                file=sys.stderr,
            )
            return True
        except Exception as e:
            print(f"Error starting Android audio capture: {e}", file=sys.stderr)
            return False

    def stop(self):
        """Stop capturing"""
        self.running = False
        if self.audio_record:
            try:
                self.audio_record.stop()
                self.audio_record.release()
            except:
                pass

    def run(self):
        """Run capture loop"""
        if not self.start():
            return

        # Create buffer for reading audio
        from array import array

        buffer = array("h", [0] * (self.buffer_size // 2))  # 16-bit samples

        try:
            while self.running:
                # Read audio data
                bytes_read = self.audio_record.read(buffer, 0, len(buffer))

                if bytes_read > 0:
                    # Convert to numpy array
                    audio_data = np.array(buffer[:bytes_read], dtype=np.int16)
                    audio_float = audio_data.astype(np.float32) / 32768.0

                    # Process through visualizer (stereo)
                    bars = self.visualizer.process_frame(audio_float, 2)

                    # Output or callback
                    if self.visualizer_callback:
                        self.visualizer_callback(bars)
                    else:
                        print(bars, flush=True)

                time.sleep(0.001)  # Small delay to prevent CPU hogging

        except KeyboardInterrupt:
            pass
        finally:
            self.stop()


class SystemAudioCapture:
    """Capture system audio output (what's playing on speakers)"""

    def __init__(
            self,
            visualizer: AudioVisualizer,
            device_index: Optional[int] = None,
            visualizer_callback: Optional[Callable] = None,
    ):
        self.visualizer = visualizer
        self.device_index = device_index
        self.visualizer_callback = visualizer_callback

        if not HAS_PYAUDIO:
            raise RuntimeError("pyaudio required for system audio capture")

        self.pyaudio = pyaudio.PyAudio()
        self.stream = None
        self.running = False
        self.thread = None

        # Determine best capture method
        self.is_linux = sys.platform.startswith("linux")
        self.is_windows = sys.platform.startswith("win")

    @staticmethod
    def list_devices():
        """List all available audio devices"""
        if not HAS_PYAUDIO:
            print("Error: pyaudio required", file=sys.stderr)
            return

        pa = pyaudio.PyAudio()

        print("\n" + "=" * 70)
        print("Available Audio Devices:")
        print("=" * 70)

        # Get default devices
        try:
            default_input = pa.get_default_input_device_info()["index"]
        except:
            default_input = None

        try:
            default_output = pa.get_default_output_device_info()["index"]
        except:
            default_output = None

        # Track good candidates for system audio capture
        capture_candidates = []

        for i in range(pa.get_device_count()):
            info = pa.get_device_info_by_index(i)

            default_marker = ""
            if i == default_input:
                default_marker += " [DEFAULT INPUT]"
            if i == default_output:
                default_marker += " [DEFAULT OUTPUT]"

            # Device type
            device_type = []
            if info["maxInputChannels"] > 0:
                device_type.append("INPUT")
            if info["maxOutputChannels"] > 0:
                device_type.append("OUTPUT")

            # Check if good for system capture
            name_lower = info["name"].lower()
            host_api = pa.get_host_api_info_by_index(info["hostApi"])["name"]
            is_capture_candidate = False
            capture_reason = ""

            if info["maxInputChannels"] > 0:
                if "monitor" in name_lower:
                    is_capture_candidate = True
                    capture_reason = "✓ PulseAudio/PipeWire Monitor"
                elif (
                        "speaker" in name_lower and host_api == "JACK Audio Connection Kit"
                ):
                    is_capture_candidate = True
                    capture_reason = "✓ JACK Speaker (good for capture)"
                elif "sink" in name_lower and host_api == "JACK Audio Connection Kit":
                    is_capture_candidate = True
                    capture_reason = "✓ JACK Sink (good for capture)"
                elif (
                        name_lower in ["pipewire", "pulse"] and info["maxInputChannels"] > 0
                ):
                    is_capture_candidate = True
                    capture_reason = "✓ System audio device"

            if is_capture_candidate:
                capture_candidates.append(i)

            print(f"\nDevice {i}: {info['name']}{default_marker}")
            if capture_reason:
                print(f"  >>> {capture_reason} <<<")
            print(f"  Type: {'/'.join(device_type)}")
            print(
                f"  Channels: In={info['maxInputChannels']}, Out={info['maxOutputChannels']}"
            )
            print(f"  Sample Rate: {info['defaultSampleRate']} Hz")
            print(f"  Host API: {host_api}")

        print("\n" + "=" * 70)
        print("\nFor system audio capture:")

        if capture_candidates:
            print("\n✓ RECOMMENDED DEVICES for --capture:")
            for idx in capture_candidates:
                info = pa.get_device_info_by_index(idx)
                print(f"  --device {idx}  ({info['name']})")
        else:
            if sys.platform.startswith("linux"):
                print("  ⚠ No monitor/loopback devices found automatically")
                print("  - For PulseAudio/PipeWire: look for 'monitor' devices")
                print("  - For JACK: look for 'Speaker' or 'Sink' devices")
                print("  - You may need to create a loopback device")
            elif sys.platform.startswith("win"):
                print("  - Use WASAPI loopback device")
                print("  - Look for devices with 'Stereo Mix' or 'Wave Out Mix'")
                print("  - Or enable 'Stereo Mix' in Windows sound settings")
            elif sys.platform.startswith("darwin"):
                print(
                    "  - macOS requires additional software like BlackHole or Soundflower"
                )

        print("=" * 70 + "\n")

        pa.terminate()

    def _find_default_capture_device(self) -> Optional[int]:
        """Find the default system audio capture device"""

        if self.is_linux:
            candidates = []

            # Search for various loopback/monitor devices
            for i in range(self.pyaudio.get_device_count()):
                info = self.pyaudio.get_device_info_by_index(i)
                name = info["name"].lower()
                host_api = self.pyaudio.get_host_api_info_by_index(info["hostApi"])[
                    "name"
                ]

                # Skip if no input channels
                if info["maxInputChannels"] == 0:
                    continue

                score = 0

                # PulseAudio/PipeWire monitor devices (highest priority)
                if "monitor" in name:
                    score = 100
                    print(
                        f"Found PulseAudio/PipeWire monitor: {info['name']}",
                        file=sys.stderr,
                    )

                # JACK devices - look for speaker/sink outputs
                elif host_api == "JACK Audio Connection Kit":
                    if "speaker" in name:
                        score = 90
                        print(
                            f"Found JACK speaker device: {info['name']}",
                            file=sys.stderr,
                        )
                    elif "sink" in name or "easy effects sink" in name:
                        score = 85
                        print(
                            f"Found JACK sink device: {info['name']}", file=sys.stderr
                        )
                    elif (
                            "output" in name
                            and info["maxInputChannels"] > 0
                            and info["maxOutputChannels"] > 0
                    ):
                        score = 80
                        print(
                            f"Found JACK loopback device: {info['name']}",
                            file=sys.stderr,
                        )

                # PipeWire/Pulse generic devices
                elif name in ["pipewire", "pulse"]:
                    score = 70
                    print(f"Found {name} device: {info['name']}", file=sys.stderr)

                # Loopback devices
                elif "loopback" in name:
                    score = 60

                if score > 0:
                    candidates.append((score, i, info))

            # Return highest priority device
            if candidates:
                candidates.sort(reverse=True, key=lambda x: x[0])
                best = candidates[0]
                print(f"Selected device: {best[2]['name']}", file=sys.stderr)
                return best[1]

            print(
                "Warning: No suitable capture device found automatically",
                file=sys.stderr,
            )
            print(
                "You may need to specify device manually with --device", file=sys.stderr
            )
            print("\nSuggested devices for your system:", file=sys.stderr)

            # Show suggestions based on what we found
            for i in range(self.pyaudio.get_device_count()):
                info = self.pyaudio.get_device_info_by_index(i)
                name = info["name"].lower()
                host_api = self.pyaudio.get_host_api_info_by_index(info["hostApi"])[
                    "name"
                ]

                if info["maxInputChannels"] > 0:
                    if (
                            "speaker" in name
                            or "sink" in name
                            or "pipewire" in name
                            or "pulse" in name
                    ):
                        print(f"  Try: --device {i}  ({info['name']})", file=sys.stderr)

        elif self.is_windows:
            # Look for WASAPI loopback
            for i in range(self.pyaudio.get_device_count()):
                info = self.pyaudio.get_device_info_by_index(i)
                name = info["name"].lower()

                # Look for stereo mix or loopback
                if (
                        "stereo mix" in name or "wave out" in name or "loopback" in name
                ) and info["maxInputChannels"] > 0:
                    print(f"Found loopback device: {info['name']}", file=sys.stderr)
                    return i

            print("Warning: No WASAPI loopback device found", file=sys.stderr)
            print("Enable 'Stereo Mix' in Windows sound settings", file=sys.stderr)

        return None

    def start(self):
        """Start capturing system audio"""
        if self.device_index is None:
            self.device_index = self._find_default_capture_device()

            if self.device_index is None:
                print("Error: No suitable capture device found", file=sys.stderr)
                print("Use --list-devices to see available devices", file=sys.stderr)
                return False

        # Get device info
        try:
            device_info = self.pyaudio.get_device_info_by_index(self.device_index)
            print(f"\nCapturing from: {device_info['name']}", file=sys.stderr)
            print(
                f"Sample rate: {int(device_info['defaultSampleRate'])} Hz",
                file=sys.stderr,
            )
            print(f"Channels: {device_info['maxInputChannels']}", file=sys.stderr)
        except Exception as e:
            print(
                f"Error: Invalid device index {self.device_index}: {e}", file=sys.stderr
            )
            return False

        # Open stream
        try:
            self.stream = self.pyaudio.open(
                format=pyaudio.paInt16,
                channels=min(2, device_info["maxInputChannels"]),
                rate=int(device_info["defaultSampleRate"]),
                input=True,
                input_device_index=self.device_index,
                frames_per_buffer=1024,
                stream_callback=self._audio_callback,
            )

            self.running = True
            self.stream.start_stream()

            print(
                "🎵 Capturing system audio... (Press Ctrl+C to stop)\n", file=sys.stderr
            )
            return True

        except Exception as e:
            print(f"Error opening audio stream: {e}", file=sys.stderr)
            return False

    def _audio_callback(self, in_data, frame_count, time_info, status):
        """Process captured audio"""
        if status:
            print(f"Stream status: {status}", file=sys.stderr)

        # Convert to numpy array
        audio_data = np.frombuffer(in_data, dtype=np.int16)
        audio_float = audio_data.astype(np.float32) / 32768.0

        # Get number of channels
        channels = 2 if len(audio_float) == frame_count * 2 else 1

        # Process through visualizer
        bars = self.visualizer.process_frame(audio_float, channels)

        # Output or callback
        if self.visualizer_callback:
            self.visualizer_callback(bars)
        else:
            print(bars, flush=True)

        return (in_data, pyaudio.paContinue)

    def stop(self):
        """Stop capturing"""
        self.running = False

        if self.stream:
            self.stream.stop_stream()
            self.stream.close()

        if self.pyaudio:
            self.pyaudio.terminate()

    def run(self):
        """Run capture loop"""
        if not self.start():
            return

        try:
            while self.running:
                time.sleep(0.1)
        except KeyboardInterrupt:
            pass

        self.stop()


class AudioBackend:
    """Cross-platform audio playback backend using pygame"""

    def __init__(self, sample_rate: int = 48000):
        self.sample_rate = sample_rate
        self.audio_data = None
        self.channels = 2
        self.duration = 0.0
        self.volume = 1.0

        # For visualizer sampling
        self.current_chunk = None
        self.chunk_size = 2048

    def load_audio(self, filepath: str) -> bool:
        """Load an audio file"""
        if not AudioSegment:
            print("Error: pydub required for file playback", file=sys.stderr)
            return False

        try:
            # Load audio file
            audio = AudioSegment.from_file(filepath)

            # Convert to required format
            audio = audio.set_frame_rate(self.sample_rate)
            audio = audio.set_sample_width(2)  # 16-bit
            audio = audio.set_channels(2)  # Stereo

            # Store as pygame Sound
            self.audio_data = audio
            self.channels = 2
            self.duration = len(audio) / 1000.0  # pydub uses milliseconds

            # Get raw PCM for visualizer
            pcm_data = np.array(audio.get_array_of_samples(), dtype=np.int16)
            self.raw_pcm = pcm_data.astype(np.float32) / 32768.0

            return True

        except Exception as e:
            print(f"Error loading audio: {e}", file=sys.stderr)
            return False

    def play_audio(self):
        """Start audio playback using pygame"""
        if self.audio_data and HAS_PYGAME:
            # Export to temporary bytes
            raw_audio = self.audio_data.raw_data
            sound = pygame.mixer.Sound(buffer=raw_audio)
            sound.set_volume(self.volume)
            sound.play()
            return sound
        return None

    def get_chunk_at_position(self, position_ms: float) -> Optional[np.ndarray]:
        """Get audio chunk at specific position for visualizer"""
        if not hasattr(self, "raw_pcm") or self.raw_pcm is None:
            return None

        pos_samples = int((position_ms / 1000.0) * self.sample_rate * self.channels)
        chunk_end = pos_samples + self.chunk_size * self.channels

        if pos_samples >= len(self.raw_pcm):
            return None

        chunk = self.raw_pcm[pos_samples:chunk_end]
        return chunk if len(chunk) > 0 else None


class AudioPlayer:
    """Audio player with visualizer output and optional MPRIS2"""

    def __init__(
            self,
            playlist: List[str],
            visualizer: AudioVisualizer,
            app_name: str = "VisualizerPlayer",
            app_icon: str = None,
            desktop_entry: str = None,
            visualizer_callback: Optional[Callable] = None,
    ):
        self.playlist = playlist
        self.visualizer = visualizer
        self.app_name = app_name
        self.app_icon = app_icon
        self.desktop_entry = desktop_entry
        self.visualizer_callback = visualizer_callback

        # Set PulseAudio/PipeWire application properties BEFORE pygame init
        self._setup_pulseaudio_props()

        # Playback state
        self.current_index = 0
        self.state = PlaybackState.STOPPED
        self.volume = 1.0
        self.position = 0.0  # Position in milliseconds
        self.duration = 0.0

        # Audio backend
        self.backend = AudioBackend(sample_rate=visualizer.sample_rate)
        self.current_sound = None

        # Threading
        self.update_thread = None
        self.lock = threading.Lock()
        self.stop_flag = threading.Event()

        # MPRIS2 (Linux only)
        self.mpris = None
        if HAS_MPRIS and sys.platform.startswith("linux"):
            self._setup_mpris()

        # Start update thread for visualizer
        self._start_update_thread()

    def _setup_pulseaudio_props(self):
        """Setup PulseAudio/PipeWire application properties using XDG standards"""
        if not sys.platform.startswith("linux"):
            return

        # XDG Desktop Entry (preferred method)
        if self.desktop_entry:
            os.environ["PULSE_PROP_application.id"] = self.desktop_entry
            # Remove .desktop suffix if present
            if self.desktop_entry.endswith(".desktop"):
                desktop_id = self.desktop_entry[:-8]
            else:
                desktop_id = self.desktop_entry
            os.environ["PULSE_PROP_application.id"] = desktop_id
            print(f"Using desktop entry: {desktop_id}", file=sys.stderr)

        # Application name (fallback or override)
        os.environ["PULSE_PROP_application.name"] = self.app_name

        # Icon name (can be overridden by desktop entry)
        if self.app_icon:
            os.environ["PULSE_PROP_application.icon_name"] = self.app_icon
        elif not self.desktop_entry:
            os.environ["PULSE_PROP_application.icon_name"] = "audio-player"

        # Process info
        os.environ["PULSE_PROP_application.process.binary"] = sys.argv[0]

        # Try to set via pulsectl if available
        if HAS_PULSECTL:
            try:
                with pulsectl.Pulse(self.app_name) as pulse:
                    # Find our application
                    for sink_input in pulse.sink_input_list():
                        if (
                                "python"
                                in sink_input.proplist.get(
                            "application.process.binary", ""
                        ).lower()
                        ):
                            # Update properties
                            pulse.sink_input_set_property(
                                sink_input.index, "application.name", self.app_name
                            )
                            if self.desktop_entry:
                                desktop_id = self.desktop_entry.replace(".desktop", "")
                                pulse.sink_input_set_property(
                                    sink_input.index, "application.id", desktop_id
                                )
                            if self.app_icon:
                                pulse.sink_input_set_property(
                                    sink_input.index,
                                    "application.icon_name",
                                    self.app_icon,
                                )
                            print(f"Set PulseAudio app properties", file=sys.stderr)
            except Exception as e:
                pass  # Silently fail if can't set

    def _update_pulseaudio_stream_name(self):
        """Update PulseAudio stream name after playback starts"""
        if not HAS_PULSECTL or not sys.platform.startswith("linux"):
            return

        try:
            with pulsectl.Pulse(self.app_name) as pulse:
                # Find pygame's sink input
                for sink_input in pulse.sink_input_list():
                    props = sink_input.proplist
                    app_name = props.get("application.name", "")

                    # Look for SDL or our app
                    if (
                            "SDL" in app_name
                            or "python"
                            in props.get("application.process.binary", "").lower()
                    ):
                        # Update properties with XDG standards
                        pulse.sink_input_set_property(
                            sink_input.index, "application.name", self.app_name
                        )
                        pulse.sink_input_set_property(
                            sink_input.index, "media.name", self.app_name
                        )

                        # Set desktop entry ID (XDG standard)
                        if self.desktop_entry:
                            desktop_id = self.desktop_entry.replace(".desktop", "")
                            pulse.sink_input_set_property(
                                sink_input.index, "application.id", desktop_id
                            )

                        # Set icon
                        if self.app_icon:
                            pulse.sink_input_set_property(
                                sink_input.index, "application.icon_name", self.app_icon
                            )

                        print(
                            f"✓ Updated PulseAudio stream with XDG properties",
                            file=sys.stderr,
                        )
                        break
        except Exception as e:
            pass  # Silently fail

    def _setup_mpris(self):
        """Initialize MPRIS2 interface (Linux only)"""
        try:
            self.mpris = MediaPlayer2(self.app_name, adapter=self._get_mpris_adapter())
            self.mpris.register()
            print(f"MPRIS2 registered as: {self.app_name}", file=sys.stderr)
        except Exception as e:
            print(f"Warning: MPRIS2 setup failed: {e}", file=sys.stderr)
            self.mpris = None

    def _get_mpris_adapter(self):
        """Create MPRIS adapter with callbacks"""

        class Adapter:
            def __init__(self, player):
                self.player = player

            def Root_Raise(self):
                pass

            def Root_Quit(self):
                self.player.quit()

            def Player_Next(self):
                self.player.next_track()

            def Player_Previous(self):
                self.player.previous_track()

            def Player_Pause(self):
                self.player.pause()

            def Player_PlayPause(self):
                self.player.play_pause()

            def Player_Stop(self):
                self.player.stop()

            def Player_Play(self):
                self.player.play()

            def Player_Seek(self, offset):
                self.player.seek(offset / 1000.0)

            def Player_SetPosition(self, track_id, position):
                self.player.set_position(position / 1000.0)

            def Player_OpenUri(self, uri):
                pass

            def get_playback_status(self):
                if self.player.state == PlaybackState.PLAYING:
                    return "Playing"
                elif self.player.state == PlaybackState.PAUSED:
                    return "Paused"
                return "Stopped"

            def get_rate(self):
                return 1.0

            def get_metadata(self):
                return self.player.get_metadata()

            def get_volume(self):
                return self.player.volume

            def set_volume(self, volume):
                self.player.set_volume(volume)

            def get_position(self):
                return int(self.player.position * 1000)

            def get_can_go_next(self):
                return self.player.current_index < len(self.player.playlist) - 1

            def get_can_go_previous(self):
                return self.player.current_index > 0

            def get_can_play(self):
                return True

            def get_can_pause(self):
                return True

            def get_can_seek(self):
                return True

            def get_can_control(self):
                return True

        return Adapter(self)

    def get_metadata(self):
        """Get current track metadata"""
        if self.current_index >= len(self.playlist):
            return {}

        filepath = self.playlist[self.current_index]
        filename = Path(filepath).stem

        metadata = {
            "mpris:trackid": f"/org/mpris/MediaPlayer2/Track/{self.current_index}",
            "xesam:title": filename,
            "xesam:artist": ["Unknown Artist"],
            "xesam:album": "Unknown Album",
            "mpris:length": int(self.duration * 1000),
            "mpris:artUrl": "file:///tmp/cover.png",
        }

        return metadata

    def load_track(self, index: int) -> bool:
        """Load a track from the playlist"""
        if index < 0 or index >= len(self.playlist):
            return False

        filepath = self.playlist[index]

        print(f"\nLoading: {filepath}", file=sys.stderr)

        if self.backend.load_audio(filepath):
            self.current_index = index
            self.duration = self.backend.duration * 1000
            self.position = 0.0

            print(f"Duration: {self.duration / 1000:.2f} seconds", file=sys.stderr)

            if self.mpris:
                self.mpris.update_property("Metadata", self.get_metadata())

            return True

        return False

    def _start_update_thread(self):
        """Start thread for updating position and visualizer"""

        def update_loop():
            while not self.stop_flag.is_set():
                if self.state == PlaybackState.PLAYING:
                    with self.lock:
                        # Update position
                        if self.current_sound and HAS_PYGAME:
                            if not pygame.mixer.get_busy():
                                self.next_track()

                        # Get audio chunk for visualizer
                        chunk = self.backend.get_chunk_at_position(self.position)
                        if chunk is not None and len(chunk) > 0:
                            bars = self.visualizer.process_frame(
                                chunk, self.backend.channels
                            )

                            if self.visualizer_callback:
                                self.visualizer_callback(bars)
                            else:
                                print(bars, flush=True)

                        self.position += 16.67

                        if self.mpris:
                            self.mpris.update_property(
                                "Position", int(self.position * 1000)
                            )

                time.sleep(0.0167)

        self.update_thread = threading.Thread(target=update_loop, daemon=True)
        self.update_thread.start()

    def play(self):
        """Start playback - THIS SECTION PLAYS THE AUDIO"""
        with self.lock:
            if self.backend.audio_data is None:
                if not self.load_track(self.current_index):
                    return

            if HAS_PYGAME:
                pygame.mixer.stop()

            self.current_sound = self.backend.play_audio()
            self.state = PlaybackState.PLAYING

            # Update PulseAudio stream name after playback starts
            threading.Thread(target=self._delayed_pa_update, daemon=True).start()

            if self.mpris:
                self.mpris.update_property("PlaybackStatus", "Playing")

            print("▶ Playing", file=sys.stderr)

    def _delayed_pa_update(self):
        """Update PulseAudio properties after a delay (wait for stream to appear)"""
        time.sleep(0.5)  # Wait for pygame to create the audio stream
        self._update_pulseaudio_stream_name()

    def pause(self):
        """Pause playback"""
        with self.lock:
            if HAS_PYGAME:
                pygame.mixer.pause()

            self.state = PlaybackState.PAUSED

            if self.mpris:
                self.mpris.update_property("PlaybackStatus", "Paused")

            print("⏸ Paused", file=sys.stderr)

    def play_pause(self):
        """Toggle play/pause"""
        if self.state == PlaybackState.PLAYING:
            self.pause()
        else:
            if self.state == PlaybackState.PAUSED and HAS_PYGAME:
                pygame.mixer.unpause()
                self.state = PlaybackState.PLAYING
                if self.mpris:
                    self.mpris.update_property("PlaybackStatus", "Playing")
                print("▶ Playing", file=sys.stderr)
            else:
                self.play()

    def stop(self):
        """Stop playback"""
        with self.lock:
            if HAS_PYGAME:
                pygame.mixer.stop()

            self.state = PlaybackState.STOPPED
            self.position = 0.0
            self.current_sound = None

            if self.mpris:
                self.mpris.update_property("PlaybackStatus", "Stopped")

            print("⏹ Stopped", file=sys.stderr)

    def next_track(self):
        """Play next track"""
        next_index = self.current_index + 1
        if next_index < len(self.playlist):
            was_playing = self.state == PlaybackState.PLAYING
            self.stop()
            if self.load_track(next_index) and was_playing:
                self.play()
            print(
                f"⏭ Next: {Path(self.playlist[self.current_index]).name}",
                file=sys.stderr,
            )

    def previous_track(self):
        """Play previous track"""
        if self.position > 3000:
            self.set_position(0.0)
        else:
            prev_index = self.current_index - 1
            if prev_index >= 0:
                was_playing = self.state == PlaybackState.PLAYING
                self.stop()
                if self.load_track(prev_index) and was_playing:
                    self.play()
                print(
                    f"⏮ Previous: {Path(self.playlist[self.current_index]).name}",
                    file=sys.stderr,
                )

    def seek(self, offset_ms: float):
        """Seek relative"""
        with self.lock:
            new_pos = max(0, min(self.duration, self.position + offset_ms))
            self.set_position(new_pos)

    def set_position(self, position_ms: float):
        """Seek absolute"""
        with self.lock:
            self.position = max(0, min(self.duration, position_ms))

            if self.state == PlaybackState.PLAYING:
                self.stop()
                self.play()

            print(f"⏩ Position: {self.position / 1000:.2f}s", file=sys.stderr)

    def set_volume(self, volume: float):
        """Set volume"""
        with self.lock:
            self.volume = max(0.0, min(1.0, volume))
            self.backend.volume = self.volume

            if self.current_sound and HAS_PYGAME:
                self.current_sound.set_volume(self.volume)

            print(f"🔊 Volume: {self.volume * 100:.0f}%", file=sys.stderr)

    def quit(self):
        """Cleanup"""
        self.stop()
        self.stop_flag.set()

        if self.update_thread:
            self.update_thread.join(timeout=1.0)

        if self.mpris:
            self.mpris.unregister()

        if HAS_PYGAME:
            pygame.mixer.quit()

    def run(self):
        """Main run loop"""
        print(f"\n{'=' * 60}", file=sys.stderr)
        print(f"Audio Player with Visualizer", file=sys.stderr)
        print(f"App Name: {self.app_name}", file=sys.stderr)
        print(f"Platform: {sys.platform}", file=sys.stderr)
        print(f"{'=' * 60}", file=sys.stderr)
        print(f"\nPlaylist ({len(self.playlist)} tracks):", file=sys.stderr)
        for i, track in enumerate(self.playlist):
            print(f"  {i + 1}. {Path(track).name}", file=sys.stderr)
        print(f"\n{'=' * 60}", file=sys.stderr)

        if HAS_MPRIS:
            print(
                "MPRIS2 enabled - control via plasma widget/media keys", file=sys.stderr
            )

        print("Visualizer data output to stdout", file=sys.stderr)
        print(f"{'=' * 60}\n", file=sys.stderr)

        # Load and play first track
        if self.load_track(0):
            self.play()

        # Keep alive
        try:
            while not self.stop_flag.is_set():
                time.sleep(0.1)
        except KeyboardInterrupt:
            pass

        self.quit()


def main():
    parser = argparse.ArgumentParser(
        description="Audio Player with System Audio Capture and Visualizer",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # List available audio devices (Desktop only)
  python visualizer_player.py --list-devices

  # Capture system audio (Desktop: auto-detect monitor/loopback device)
  python visualizer_player.py --capture

  # Capture from microphone (Android or Desktop)
  python visualizer_player.py --capture --mic

  # Capture from specific device (Desktop only)
  python visualizer_player.py --capture --device 5

  # Play audio files
  python visualizer_player.py song1.mp3 song2.ogg

  # Show terminal visualizer
  python visualizer_player.py --capture --show --bars 20
        """,
    )

    # Mode selection
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--capture",
        action="store_true",
        help="Capture audio (system audio on desktop, microphone on Android)",
    )
    mode_group.add_argument(
        "--list-devices",
        action="store_true",
        help="List all available audio devices (Desktop only)",
    )
    mode_group.add_argument("files", nargs="*", help="Audio files to play")

    # Capture options
    parser.add_argument(
        "--device",
        "-d",
        type=int,
        help="Audio device index for capture (Desktop only, use --list-devices)",
    )
    parser.add_argument(
        "--mic",
        action="store_true",
        help="Force microphone input (works on both Desktop and Android)",
    )

    # Visualizer display
    parser.add_argument(
        "--show",
        action="store_true",
        help="Show curses-based terminal visualizer (instead of printing data)",
    )
    parser.add_argument(
        "--no-mirror",
        action="store_true",
        help="Disable mirrored stereo visualization (show separate L/R channels)",
    )
    parser.add_argument(
        "--no-smooth",
        action="store_true",
        help="Disable frame smoothing for visualizer",
    )

    # Player options
    parser.add_argument(
        "--name",
        "-n",
        default="VisualizerPlayer",
        help="Application name for MPRIS2 and PulseAudio (default: VisualizerPlayer)",
    )
    parser.add_argument(
        "--icon",
        "-i",
        default=None,
        help="Application icon name (e.g., audio-player, multimedia-player)",
    )
    parser.add_argument(
        "--desktop-entry",
        "-e",
        default=None,
        help="Desktop entry ID (e.g., org.myapp.MusicPlayer or myapp.desktop)",
    )

    # Visualizer options
    parser.add_argument(
        "--bars",
        "-b",
        type=int,
        default=14,
        help="Number of frequency bars (default: 14)",
    )
    parser.add_argument(
        "--sensitivity", type=float, default=100.0, help="Sensitivity (default: 100)"
    )
    parser.add_argument(
        "--lower-cutoff",
        type=int,
        default=50,
        help="Lower frequency cutoff in Hz (default: 50)",
    )
    parser.add_argument(
        "--higher-cutoff",
        type=int,
        default=10000,
        help="Higher frequency cutoff in Hz (default: 10000)",
    )
    parser.add_argument(
        "--noise-reduction",
        type=float,
        default=0.77,
        help="Noise reduction/smoothing 0-1 (default: 0.77)",
    )

    args = parser.parse_args()

    # List devices mode
    if args.list_devices:
        SystemAudioCapture.list_devices()
        return

    # Create visualizer config
    config = VisualizerConfig(
        num_bars=args.bars,
        sensitivity=args.sensitivity,
        lower_cutoff=args.lower_cutoff,
        higher_cutoff=args.higher_cutoff,
        noise_reduction=args.noise_reduction,
    )

    # Create visualizer
    visualizer = AudioVisualizer(config)

    # Capture mode
    if args.capture:
        # Check if we're on Android or should use microphone
        use_mic = args.mic or IS_ANDROID

        if use_mic:
            # Microphone capture (Android or Desktop)
            print("\n" + "=" * 60, file=sys.stderr)
            print("Microphone Capture Mode", file=sys.stderr)
            print("=" * 60, file=sys.stderr)
            print("Capturing audio from microphone", file=sys.stderr)
            print("=" * 60 + "\n", file=sys.stderr)

            if IS_ANDROID:
                # Android microphone capture
                if args.show:
                    curses_viz = CursesVisualizer(
                        config, mirror=not args.no_mirror, smooth=not args.no_smooth
                    )
                    capturer = AndroidAudioCapture(
                        visualizer,
                        visualizer_callback=curses_viz.update_bars,
                        capture_system_audio=not args.mic,  # Try system audio if not explicitly mic
                    )

                    def get_info():
                        return "🎤 Microphone"

                    try:
                        curses.wrapper(
                            lambda stdscr: curses_viz.run(
                                stdscr, capturer.run, info_callback=get_info
                            )
                        )
                    except KeyboardInterrupt:
                        pass
                    finally:
                        capturer.stop()
                else:
                    capturer = AndroidAudioCapture(
                        visualizer,
                        capture_system_audio=not args.mic,  # Try system audio if not explicitly mic
                    )
                    capturer.run()
            else:
                # Desktop microphone capture via PyAudio
                if not HAS_PYAUDIO:
                    print(
                        "Error: pyaudio required for microphone capture",
                        file=sys.stderr,
                    )
                    sys.exit(1)

                # Use default input device
                if args.show:
                    curses_viz = CursesVisualizer(
                        config, mirror=not args.no_mirror, smooth=not args.no_smooth
                    )
                    capturer = SystemAudioCapture(
                        visualizer,
                        device_index=None,  # Will use default input
                        visualizer_callback=curses_viz.update_bars,
                    )

                    # Override device finding to use default mic
                    try:
                        pa = capturer.pyaudio
                        default_input = pa.get_default_input_device_info()
                        capturer.device_index = default_input["index"]
                        print(
                            f"Using microphone: {default_input['name']}",
                            file=sys.stderr,
                        )
                    except:
                        print("Error: No default microphone found", file=sys.stderr)
                        sys.exit(1)

                    def get_info():
                        return "🎤 Microphone"

                    try:
                        curses.wrapper(
                            lambda stdscr: curses_viz.run(
                                stdscr, capturer.run, info_callback=get_info
                            )
                        )
                    except KeyboardInterrupt:
                        pass
                    finally:
                        capturer.stop()
                else:
                    capturer = SystemAudioCapture(visualizer, device_index=None)
                    # Use default mic
                    try:
                        pa = capturer.pyaudio
                        default_input = pa.get_default_input_device_info()
                        capturer.device_index = default_input["index"]
                        print(
                            f"Using microphone: {default_input['name']}",
                            file=sys.stderr,
                        )
                    except:
                        print("Error: No default microphone found", file=sys.stderr)
                        sys.exit(1)
                    capturer.run()
        else:
            # System audio capture (Desktop only)
            if IS_ANDROID:
                print(
                    "Note: For system audio on Android, don't use --mic flag",
                    file=sys.stderr,
                )
                print(
                    "Android 10+ supports internal audio capture (like screen recorders)",
                    file=sys.stderr,
                )
                print(
                    "Requires: RECORD_AUDIO permission + foreground service",
                    file=sys.stderr,
                )
                sys.exit(1)

            print("\n" + "=" * 60, file=sys.stderr)
            print("System Audio Capture Mode", file=sys.stderr)
            print("=" * 60, file=sys.stderr)
            print("Capturing audio output from your system", file=sys.stderr)
            print(
                "This will visualize whatever is playing on your speakers",
                file=sys.stderr,
            )
            print("=" * 60 + "\n", file=sys.stderr)

            if args.show:
                curses_viz = CursesVisualizer(
                    config, mirror=not args.no_mirror, smooth=not args.no_smooth
                )
                capturer = SystemAudioCapture(
                    visualizer,
                    device_index=args.device,
                    visualizer_callback=curses_viz.update_bars,
                )

                def get_info():
                    device_info = capturer.pyaudio.get_device_info_by_index(
                        capturer.device_index
                    )
                    return f"Device: {device_info['name'][:30]}"

                try:
                    curses.wrapper(
                        lambda stdscr: curses_viz.run(
                            stdscr, capturer.run, info_callback=get_info
                        )
                    )
                except KeyboardInterrupt:
                    pass
                finally:
                    capturer.stop()
            else:
                capturer = SystemAudioCapture(visualizer, device_index=args.device)
                capturer.run()
        return

    # Player mode
    if not args.files:
        parser.print_help()
        print(
            "\nError: Provide audio files or use --capture for system audio",
            file=sys.stderr,
        )
        sys.exit(1)

    # Validate files
    playlist = [f for f in args.files if os.path.exists(f)]

    if not playlist:
        print("Error: No valid audio files provided", file=sys.stderr)
        sys.exit(1)

    if args.show:
        # Curses visualizer mode for player
        curses_viz = CursesVisualizer(
            config, mirror=not args.no_mirror, smooth=not args.no_smooth
        )
        player = AudioPlayer(
            playlist,
            visualizer,
            app_name=args.name,
            app_icon=args.icon,
            desktop_entry=args.desktop_entry,
            visualizer_callback=curses_viz.update_bars,
        )

        # Info callback for display
        def get_info():
            if player.current_index < len(player.playlist):
                filename = Path(player.playlist[player.current_index]).name
                status = (
                    "▶"
                    if player.state == PlaybackState.PLAYING
                    else "⏸"
                    if player.state == PlaybackState.PAUSED
                    else "⏹"
                )
                return f"{status} {filename[:30]}"
            return ""

        # Run in curses
        try:
            curses.wrapper(
                lambda stdscr: curses_viz.run(
                    stdscr,
                    lambda: player.run() if not player.stop_flag.is_set() else None,
                    info_callback=get_info,
                )
            )
        except KeyboardInterrupt:
            pass
        finally:
            player.quit()
    else:
        # Console output mode
        player = AudioPlayer(
            playlist,
            visualizer,
            app_name=args.name,
            app_icon=args.icon,
            desktop_entry=args.desktop_entry,
        )
        player.run()


if __name__ == "__main__":
    main()
