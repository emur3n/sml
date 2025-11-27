import logging
import sys
import time
import numpy as np
from typing import Optional, Callable
from ...core.visualizer import AudioVisualizer

# Android audio support
IS_ANDROID = False
try:
    from jnius import autoclass

    IS_ANDROID = True
    AudioRecord = autoclass("android.media.AudioRecord")
    AudioFormat = autoclass("android.media.AudioFormat")
    MediaRecorder = autoclass("android.media.MediaRecorder")
except Exception as ex:
    AudioRecord = None
    AudioFormat = None
    MediaRecorder = None
    logging.error(f"Failed to import Android audio capture: {ex}")


class AndroidAudioCapture:
    """Capture audio from Android microphone or internal audio"""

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
        self.channel_config = AudioFormat.CHANNEL_IN_STEREO
        self.audio_format = AudioFormat.ENCODING_PCM_16BIT

        if capture_system_audio:
            try:
                self.audio_source = MediaRecorder.AudioSource.PLAYBACK
            except:
                self.audio_source = MediaRecorder.AudioSource.MIC
        else:
            self.audio_source = MediaRecorder.AudioSource.MIC

        self.buffer_size = AudioRecord.getMinBufferSize(
            self.sample_rate, self.channel_config, self.audio_format
        ) * 2

        self.audio_record = AudioRecord(
            self.audio_source,
            self.sample_rate,
            self.channel_config,
            self.audio_format,
            self.buffer_size,
        )

    def start(self):
        """Start capturing"""
        try:
            self.audio_record.startRecording()
            self.running = True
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

        from array import array
        buffer = array("h", [0] * (self.buffer_size // 2))

        try:
            while self.running:
                bytes_read = self.audio_record.read(buffer, 0, len(buffer))
                if bytes_read > 0:
                    audio_data = np.array(buffer[:bytes_read], dtype=np.int16)
                    audio_float = audio_data.astype(np.float32) / 32768.0
                    bars = self.visualizer.process_frame(audio_float, 2)
                    if self.visualizer_callback:
                        self.visualizer_callback(bars)
                time.sleep(0.001)
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()
