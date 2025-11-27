import sys
import time
import numpy as np
from typing import Optional, Callable
from ...core.visualizer import AudioVisualizer

HAS_PYAUDIO = False
try:
    import pyaudio

    HAS_PYAUDIO = True
except ImportError:
    class _PyAudioStub:
        def __getattr__(self, name):
            raise RuntimeError("pygame is not installed")


    pygame = _PyAudioStub()
    pass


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

        for i in range(pa.get_device_count()):
            info = pa.get_device_info_by_index(i)
            print(f"Device {i}: {info['name']}")
            print(f"  Channels: In={info['maxInputChannels']}, Out={info['maxOutputChannels']}")

        pa.terminate()

    def _find_default_capture_device(self) -> Optional[int]:
        """Find the default system audio capture device"""
        # (Simplified version of original logic)
        if self.is_linux:
            for i in range(self.pyaudio.get_device_count()):
                info = self.pyaudio.get_device_info_by_index(i)
                name = info["name"].lower()
                if info["maxInputChannels"] > 0 and "monitor" in name:
                    return i
        return None

    def start(self):
        """Start capturing system audio"""
        if self.device_index is None:
            self.device_index = self._find_default_capture_device()

        if self.device_index is None:
            print("Error: No suitable capture device found", file=sys.stderr)
            return False

        try:
            device_info = self.pyaudio.get_device_info_by_index(self.device_index)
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
            return True
        except Exception as e:
            print(f"Error opening audio stream: {e}", file=sys.stderr)
            return False

    def _audio_callback(self, in_data, frame_count, time_info, status):
        """Process captured audio"""
        audio_data = np.frombuffer(in_data, dtype=np.int16)
        audio_float = audio_data.astype(np.float32) / 32768.0
        channels = 2 if len(audio_float) == frame_count * 2 else 1
        bars = self.visualizer.process_frame(audio_float, channels)

        if self.visualizer_callback:
            self.visualizer_callback(bars)

        return in_data, pyaudio.paContinue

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
