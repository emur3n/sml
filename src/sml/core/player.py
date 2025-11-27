"""Audio Player - Reference Implementation"""
import logging
import sys
import os
import traceback
from pathlib import Path
from typing import List
import threading
import time

from .visualizer import AudioVisualizer
from .backend import AudioBackend, PlaybackState
from .dsp import DSPChain
from .events import EventManager, PlayerEvent

HAS_PULSECTL = False

try:
    import pulsectl

    HAS_PULSECTL = True
except ImportError:
    class _PulsectlStub:
        def __getattr__(self, name):
            raise RuntimeError("Pulsectl is not installed")
    pygame = _PulsectlStub()


class AudioPlayer:
    """
    Reference audio player implementation.

    This is a SIMPLE EXAMPLE showing how to use the core components.
    For production use, create your own player class with custom logic.

    The player is DECOUPLED from media controls - you wire them yourself.

    Example:
        player = AudioPlayer(files, visualizer, event_manager)
        player.play()
        from sml_visualizer.platform.linux.mpris_dbus import MPRIS2Service
        mpris = MPRIS2Service("MyPlayer")
        mpris.on_play = player.play
        mpris.on_pause = player.pause
        player.events.subscribe(PlayerEvent.METADATA_UPDATED,
                               lambda meta: mpris.update_metadata(**meta))
    """

    def __init__(
            self,
            playlist: List[str],
            visualizer: AudioVisualizer,
            event_manager: EventManager,
            app_name: str = "VisualizerPlayer",
            app_icon: str = None,
            desktop_entry: str = None,
    ):
        """
        Initialize audio player.

        Args:
            playlist: List of audio file paths
            visualizer: AudioVisualizer instance
            event_manager: EventManager instance for pub/sub
            app_name: Application name (for display purposes)
            app_icon: Icon name (e.g. audio-player)
            desktop_entry: Desktop entry ID (e.g. org.myapp.Player)
        """
        self.playlist = playlist
        self.visualizer = visualizer
        self.events = event_manager
        self.app_name = app_name
        self.app_icon = app_icon
        self.desktop_entry = desktop_entry

        # Setup PulseAudio properties (XDG)
        # SDL environment variables handle app name, but pulsectl is needed for icon
        if os.environ.get("SMLP_USE_PULSECTL", "0") == "1":
            self._setup_pulseaudio_props()

        # Playback state
        self.current_index = 0
        self.volume = 1.0

        # Audio backend (owns playback state and position)
        self.backend = AudioBackend(sample_rate=visualizer.sample_rate)

        # DSP
        self.dsp_chain = DSPChain()

        # Threading
        self.update_thread = None
        self.stop_flag = threading.Event()

        # Visualizer callback
        self.visualizer_callback = None

        # Start update thread for visualizer and MPRIS updates
        self._start_update_thread()

    def load_track(self, index: int) -> bool:
        """Load a track from the playlist"""
        if index < 0 or index >= len(self.playlist):
            return False

        filepath = self.playlist[index]
        if self.backend.load_audio(filepath):
            # Sync visualizer sample rate with backend
            if hasattr(self.visualizer, 'update_sample_rate'):
                self.visualizer.update_sample_rate(self.backend.sample_rate)

            self.current_index = index

            self.events.emit(PlayerEvent.TRACK_CHANGED, filepath)

            # Update metadata
            meta = self.get_metadata()
            self.events.emit(PlayerEvent.METADATA_UPDATED, meta)

            return True
        self.events.emit(PlayerEvent.ERROR, f"Failed to load {filepath}")
        return False

    def stage_next_track(self, index: int) -> bool:
        """Stage a track for crossfading"""
        if index < 0 or index >= len(self.playlist):
            return False

        filepath = self.playlist[index]
        if self.backend.stage_track(filepath):
            return True
        return False

    def play(self):
        """Start playback"""
        if self.backend.audio_data is None:
            if not self.load_track(self.current_index):
                return

        # Delegate to backend
        if self.backend.play(dsp_chain=self.dsp_chain):
            self.events.emit(PlayerEvent.PLAY)
            # Update stream name in PulseAudio
            self._update_pulseaudio_stream_name()

    def pause(self):
        """Pause playback"""
        if self.backend.pause():
            self.events.emit(PlayerEvent.PAUSE)

    def play_pause(self):
        """Toggle play/pause"""
        if self.backend.state == PlaybackState.PLAYING:
            self.pause()
        elif self.backend.state == PlaybackState.PAUSED:
            if self.backend.resume():
                self.events.emit(PlayerEvent.PLAY)
        else:
            self.play()

    def stop(self):
        """Stop playback"""
        if self.backend.stop():
            self.events.emit(PlayerEvent.STOP)

    def next_track(self):
        """Play next track"""
        next_index = self.current_index + 1
        if next_index < len(self.playlist):
            was_playing = self.backend.state == PlaybackState.PLAYING
            self.stop()
            if self.load_track(next_index) and was_playing:
                self.play()

    def previous_track(self):
        """Play previous track"""
        pos_seconds = self.backend.get_position()
        if pos_seconds > 3.0:  # More than 3 seconds in
            self.set_position(0.0)
        else:
            prev_index = self.current_index - 1
            if prev_index >= 0:
                was_playing = self.backend.state == PlaybackState.PLAYING
                self.stop()
                if self.load_track(prev_index) and was_playing:
                    self.play()

    def seek(self, offset_ms: float):
        """Seek relative (offset in milliseconds)"""
        current_pos = self.backend.get_position()  # Get position in seconds
        new_pos = current_pos + (offset_ms / 1000.0)  # Convert ms to seconds
        self.set_position(new_pos)

    def set_position(self, position_seconds: float):
        """Seek to absolute position (in seconds)"""
        if self.backend.seek(position_seconds, dsp_chain=self.dsp_chain):
            self.events.emit(PlayerEvent.SEEK, position_seconds)

    def set_volume(self, volume: float):
        """Set volume"""
        self.volume = max(0.0, min(1.0, volume))
        # Backend handles volume change and playback restart
        self.backend.set_volume(self.volume)
        self.events.emit(PlayerEvent.VOLUME, self.volume)

    def update_dsp(self):
        """Trigger DSP update (restart playback if playing)"""
        if self.backend.state == PlaybackState.PLAYING:
            current_pos = self.backend.get_position()
            self.backend.seek(current_pos, dsp_chain=self.dsp_chain)

    def get_metadata(self):
        """Get current track metadata"""
        if self.current_index >= len(self.playlist):
            return {}

        filepath = self.playlist[self.current_index]
        filename = Path(filepath).stem

        return {
            "title": filename,
            "artist": "Unknown Artist",
            "album": "Unknown Album",
            "length": int(
                self.backend.duration * 1000
            ),  # Convert seconds to milliseconds
            "track_id": f"/org/mpris/MediaPlayer2/Track/{self.current_index}",
        }

    def quit(self):
        """Cleanup"""
        self.stop()
        self.stop_flag.set()

        if self.update_thread:
            self.update_thread.join(timeout=1.0)

        # Cleanup backend
        self.backend.cleanup()

    def _start_update_thread(self):
        """Start thread for visualizer and periodic MPRIS updates (position tracking is in backend)"""

        def update_loop():
            last_position_update = 0
            while not self.stop_flag.is_set():
                if self.backend.state == PlaybackState.PLAYING:
                    # Get current position from backend
                    position = self.backend.get_position()
                    current_time = time.time() * 1000

                    # Update position to media controls every second
                    if current_time - last_position_update > 1000:
                        self.events.emit(
                            PlayerEvent.POSITION, position * 1000
                        )  # Convert to ms
                        last_position_update = current_time

                    # Get audio chunk for visualizer
                    chunk = self.backend.get_chunk_at_position(
                        position * 1000
                    )  # Convert to ms
                    if chunk is not None and len(chunk) > 0:
                        bars = self.visualizer.process_frame(
                            chunk, self.backend.channels
                        )

                        if self.visualizer_callback:
                            self.visualizer_callback(bars)

                time.sleep(0.0167)  # ~60 FPS for visualizer

        self.update_thread = threading.Thread(target=update_loop, daemon=True)
        self.update_thread.start()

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

        # Application name (fallback or override)
        os.environ["PULSE_PROP_application.name"] = self.app_name

        # Icon name (can be overridden by desktop entry)
        if self.app_icon:
            os.environ["PULSE_PROP_application.icon_name"] = self.app_icon
        elif not self.desktop_entry:
            os.environ["PULSE_PROP_application.icon_name"] = "multimedia-player"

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
            except Exception as ex:
                logging.error(f"Uncaught exception: {ex}, traceback: {traceback.format_exc()}")
                # Silently fail if can't set,
                # TODO: Shouldn't be doing that, maybe track all expected exceptions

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
                        break
        except Exception as ex:
            logging.error(f"Uncaught exception: {ex}, traceback: {traceback.format_exc()}")
            # Silently fail if can't set,
            # TODO: Shouldn't be doing that, maybe track all expected exceptions
