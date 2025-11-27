import sys
import numpy as np
import threading
import time
from typing import Optional
from enum import Enum
from .dsp import DSPChain


class PlaybackState(Enum):
    STOPPED = "stopped"
    PLAYING = "playing"
    PAUSED = "paused"


# Audio file loading
try:
    import soundfile as sf
except ImportError:
    sf = None

HAS_PYGAME = False
try:
    import pygame

    HAS_PYGAME = True
except ImportError:
    class _PygameStub:
        def __getattr__(self, name):
            raise RuntimeError("pygame is not installed")


    pygame = _PygameStub()


class AudioBackend:
    """Cross-platform audio playback backend using pygame"""

    def __init__(self, sample_rate: int = 48000):
        # Initialize pygame mixer (only once, on first AudioBackend instance)
        # This allows SDL environment variables to be set before initialization
        if HAS_PYGAME and not pygame.mixer.get_init():
            pygame.mixer.init(frequency=48000, size=-16, channels=2, buffer=1024)

        self.sample_rate = sample_rate
        self.audio_data = None
        self.channels = 2
        self.duration = 0.0  # Duration in seconds
        self.volume = 1.0

        # Playback state
        self.state = PlaybackState.STOPPED
        self.position = 0.0  # Position in seconds
        self.current_sound = None

        # Position tracking
        self.playback_start_time = 0.0  # Time when playback started
        self.playback_start_pos = 0.0  # Position where playback started
        self._position_lock = threading.Lock()
        self._position_thread = None
        self._stop_position_thread = threading.Event()

        # Playback buffer lock (for visualizer chunk reading)
        self._playback_buffer_lock = threading.Lock()

        # Processed audio data (after DSP)
        self.processed_pcm = None
        self.current_playback_pcm = None
        self.current_playback_start_sample = 0

        # For visualizer sampling
        self.chunk_size = 2048

        # Start position tracking thread
        self._start_position_thread()

        # Store last DSP chain for resuming after seek
        self.last_dsp_chain = None

        # Crossfade state
        self.next_raw_pcm = None
        self.next_duration = 0.0
        self.crossfade_duration = 5.0  # Default 5 seconds
        self.crossfade_active = False
        self.current_channel = None
        self.next_channel = None
        self.next_playback_start_time = 0.0  # Virtual start time for next track
        self.next_playback_pcm = None
        self.next_playback_start_sample = None  # Might have some issues here
        self.raw_pcm = None

    def load_audio(self, filepath: str) -> bool:
        """Load an audio file"""
        if not sf:
            print("Error: soundfile required for file playback", file=sys.stderr)
            return False

        try:
            # Load audio file using soundfile
            # sf.read returns (data, samplerate)
            # data is float64 by default, shape (frames, channels)
            data, samplerate = sf.read(filepath, dtype='float32')

            # Check for sample rate change
            if samplerate != self.sample_rate:
                print(f"Sample rate changed: {self.sample_rate} -> {samplerate} Hz", file=sys.stderr)
                self.sample_rate = samplerate
                
                if HAS_PYGAME:
                    try:
                        # Re-initialize mixer with new sample rate
                        pygame.mixer.quit()
                        pygame.mixer.init(frequency=self.sample_rate, size=-16, channels=2, buffer=1024)
                    except Exception as e:
                        print(f"Error re-initializing pygame mixer: {e}", file=sys.stderr)

            # Ensure stereo
            if len(data.shape) == 1:
                # Mono to stereo
                data = np.column_stack((data, data))
            elif data.shape[1] > 2:
                # Take first 2 channels
                data = data[:, :2]

            self.channels = 2
            self.duration = len(data) / samplerate

            # Store raw PCM (float32, -1.0 to 1.0)
            # Flatten for easier slicing/processing if needed, but keeping as (N, 2) is often easier for DSP.
            # However, existing code might expect flattened or specific format.
            # Visualizer expects interleaved or separate?
            # Visualizer `process_frame` expects: "PCM data as numpy array (interleaved if stereo)"
            # So we should flatten it.
            self.raw_pcm = data.flatten()

            # Initially processed is same as raw
            self.processed_pcm = self.raw_pcm.copy()

            # We don't store "audio_data" as pydub object anymore.
            # We just use raw_pcm.
            self.audio_data = True

            return True

        except Exception as e:
            print(f"Error loading audio: {e}", file=sys.stderr)
            return False

    def stage_track(self, filepath: str) -> bool:
        """Stage a track for crossfading"""
        if not sf:
            return False

        try:
            data, samplerate = sf.read(filepath, dtype='float32')

            if len(data.shape) == 1:
                data = np.column_stack((data, data))
            elif data.shape[1] > 2:
                data = data[:, :2]

            self.next_raw_pcm = data.flatten()
            self.next_duration = len(data) / samplerate
            return True
        except Exception as e:
            print(f"Error staging track: {e}", file=sys.stderr)
            return False

    def play_audio(self, start_ms: float = 0.0, dsp_chain: Optional[DSPChain] = None, channel=None):
        """Start audio playback using pygame with optional seeking and DSP"""
        if (self.audio_data or self.next_raw_pcm) and HAS_PYGAME:
            # Determine which PCM to use
            # If channel is provided, we might be playing next track
            target_pcm = self.raw_pcm
            if channel and channel == self.next_channel:
                target_pcm = self.next_raw_pcm

            if target_pcm is None:
                return None

            # Calculate start sample
            start_sample = int((start_ms / 1000.0) * self.sample_rate * self.channels)

            # Ensure even for stereo alignment
            if start_sample % 2 != 0:
                start_sample -= 1

            start_sample = max(0, min(start_sample, len(target_pcm)))

            # Apply DSP if provided
            if dsp_chain:
                segment_pcm = target_pcm[start_sample:]
                processed_segment = dsp_chain.process(segment_pcm, self.sample_rate)
                processed_segment = processed_segment * self.volume

                with self._playback_buffer_lock:
                    if channel is not None and channel == self.next_channel:
                        self.next_playback_pcm = processed_segment
                        self.next_playback_start_sample = start_sample
                    else:
                        self.current_playback_pcm = processed_segment
                        self.current_playback_start_sample = start_sample

            else:
                segment_pcm = target_pcm[start_sample:] * self.volume

                with self._playback_buffer_lock:
                    if channel is not None and channel == self.next_channel:
                        self.next_playback_pcm = segment_pcm
                        self.next_playback_start_sample = start_sample
                    else:
                        self.current_playback_pcm = segment_pcm
                        self.current_playback_start_sample = start_sample

            # Convert to int16
            # Use the correct buffer
            pcm_to_play = self.next_playback_pcm if (
                    channel is not None and channel == self.next_channel) else self.current_playback_pcm
            audio_data_int16 = (pcm_to_play * 32767).astype(np.int16)

            # Create Sound from buffer
            raw_audio = audio_data_int16.tobytes()
            sound = pygame.mixer.Sound(buffer=raw_audio)

            if channel:
                channel.play(sound)
            else:
                # Find a free channel
                channel = pygame.mixer.find_channel()
                if channel:
                    channel.play(sound)
                    if self.current_channel is None:
                        self.current_channel = channel

            return sound

        return None

    def set_volume(self, volume: float):
        """Set volume level (0.0 to 1.0)"""
        self.volume = max(0.0, min(1.0, volume))
        # Restart playback if playing to apply volume change
        if self.state == PlaybackState.PLAYING:
            self.seek(self.position)

    def play(self, start_pos: float = None, dsp_chain: Optional[DSPChain] = None):
        """Start playback from current or specified position"""
        self.last_dsp_chain = dsp_chain
        if self.audio_data is None:
            return False

        if start_pos is not None:
            self.position = max(0.0, min(self.duration, start_pos))

        # Start audio playback
        self.current_sound = self.play_audio(start_ms=self.position * 1000, dsp_chain=dsp_chain)

        if self.current_sound:
            self.state = PlaybackState.PLAYING
            with self._position_lock:
                self.playback_start_time = time.time()
                self.playback_start_pos = self.position
            return True
        return False

    def pause(self):
        """Pause playback"""
        if self.state == PlaybackState.PLAYING and HAS_PYGAME:
            pygame.mixer.pause()
            # Update position to current before pausing
            with self._position_lock:
                elapsed = time.time() - self.playback_start_time
                self.position = self.playback_start_pos + elapsed
            self.state = PlaybackState.PAUSED
            return True
        return False

    def resume(self):
        """Resume paused playback"""
        if self.state == PlaybackState.PAUSED and HAS_PYGAME:
            # If we have a valid paused sound, unpause it
            if self.current_sound:
                pygame.mixer.unpause()
                self.state = PlaybackState.PLAYING
                with self._position_lock:
                    self.playback_start_time = time.time()
                    self.playback_start_pos = self.position
                return True
            else:
                # If current_sound is None (e.g. we seeked while paused), 
                # we need to restart playback from the new position
                return self.play(self.position, self.last_dsp_chain)
        return False

    def stop(self):
        """Stop playback"""
        if HAS_PYGAME:
            pygame.mixer.stop()
        self.state = PlaybackState.STOPPED
        self.position = 0.0
        self.current_sound = None
        return True

    def seek(self, position_seconds: float, dsp_chain: Optional[DSPChain] = None):
        """Seek to specific position in seconds"""
        self.last_dsp_chain = dsp_chain
        if self.audio_data is None:
            return False

        target_pos = max(0.0, min(self.duration, position_seconds))

        # If playing, restart from new position
        if self.state == PlaybackState.PLAYING:
            # Hold position lock during the entire operation to prevent
            # position_update_loop from overwriting position or stopping playback
            # while we are restarting it.

            # Let's change state to PAUSED temporarily to stop update_loop
            # This needs to be done under the lock to prevent race conditions with the update loop
            with self._position_lock:
                previous_state = self.state
                self.state = PlaybackState.PAUSED
                self.position = target_pos  # Update position immediately for consistency
                if HAS_PYGAME:
                    pygame.mixer.stop()

            # Now we can do slow stuff (DSP) outside the _position_lock
            self.current_sound = self.play_audio(start_ms=target_pos * 1000, dsp_chain=dsp_chain)

            # Restore state and update tracking
            with self._position_lock:
                self.state = previous_state  # Should be PLAYING
                self.playback_start_time = time.time()
                self.playback_start_pos = target_pos
                self.position = target_pos  # Ensure position is set to target_pos after restart

        else:
            # Even if not playing, update the tracking variables for when play resumes

            # If paused, we need to invalidate the current sound so resume() restarts it
            # from the new position instead of unpausing the old buffer
            if self.state == PlaybackState.PAUSED:
                if HAS_PYGAME:
                    pygame.mixer.stop()
                self.current_sound = None

            with self._position_lock:
                self.position = target_pos
                self.playback_start_time = time.time()
                self.playback_start_pos = target_pos

        return True

    def get_position(self) -> float:
        """Get current playback position in seconds (thread-safe)"""
        with self._position_lock:
            if self.state == PlaybackState.PLAYING:
                elapsed = time.time() - self.playback_start_time
                return min(self.playback_start_pos + elapsed, self.duration)
            return self.position

    def _start_position_thread(self):
        """Start dedicated position tracking thread for accuracy"""

        def position_update_loop():
            while not self._stop_position_thread.is_set():
                if self.state == PlaybackState.PLAYING:
                    with self._position_lock:
                        elapsed = time.time() - self.playback_start_time
                        self.position = self.playback_start_pos + elapsed

                        # Crossfade Logic
                        remaining = self.duration - self.position
                        if (self.next_raw_pcm is not None and
                                remaining <= self.crossfade_duration and
                                not self.crossfade_active and
                                HAS_PYGAME):

                            # Start crossfade
                            print(f"Starting crossfade. Remaining: {remaining:.2f}s")
                            self.crossfade_active = True

                            # Reserve a channel for next track
                            # We need to find a channel that isn't the current one
                            # But pygame.mixer.find_channel() might return current if not busy?
                            # Actually play_audio calls find_channel.

                            # We need to manually manage channels for crossfade
                            if self.current_channel is None:
                                # Should have been set by play_audio
                                pass

                            # Start next track on new channel
                            # We need to create a new channel object or let play_audio find one
                            # But we need to track it.

                            # Force play_audio to find a new channel We need to set volume to 0 initially
                            # But play_audio applies volume at PCM level. So we might need to adjust logic there or here.

                            # Hmmm, for crossfade, we want to control volume via Channel.set_volume because
                            # re-generating PCM every frame is too slow. So probably use Channel volume for crossfade.

                            # Start next track
                            self.next_channel = pygame.mixer.Channel(1)  # Force channel 1? No, risky.
                            # Just let mixer find one.

                            # We need to play next track from 0 ut play_audio uses self.volume for PCM scaling.
                            # probably temporarily set self.volume to 1.0 for PCM and use channel volume for mixing?
                            # Or just accept that we are mixing PCM scaled by master volume.

                            # Let's play next track
                            # We need to store it so we can swap later
                            self.next_sound = self.play_audio(start_ms=0, dsp_chain=self.last_dsp_chain)

                            # Find which channel it picked?
                            # play_audio doesn't return channel.
                            # We updated play_audio to handle channel.

                            # Let's try to find a free channel first
                            self.next_channel = pygame.mixer.find_channel(force=True)
                            if self.next_channel:
                                self.next_sound = self.play_audio(start_ms=0, dsp_chain=self.last_dsp_chain,
                                                                  channel=self.next_channel)
                                self.next_playback_start_time = time.time()

                        if self.crossfade_active and self.current_channel and self.next_channel:
                            # Update volumes
                            # We need to use channel volumes for smooth fade
                            # But our PCM is already scaled by self.volume.So we just need to scale 0..1 relative to that.

                            # Fade out current
                            # Linear fade
                            fade_progress = 1.0 - (remaining / self.crossfade_duration)
                            fade_progress = max(0.0, min(1.0, fade_progress))

                            vol_current = 1.0 - fade_progress
                            vol_next = fade_progress

                            self.current_channel.set_volume(vol_current)
                            self.next_channel.set_volume(vol_next)

                        # Check if track ended (or crossfade complete)
                        if self.position >= self.duration:
                            if self.crossfade_active:
                                # Swap tracks
                                print("Crossfade complete. Swapping tracks.")
                                self.raw_pcm = self.next_raw_pcm
                                self.duration = self.next_duration
                                self.current_channel = self.next_channel
                                self.current_sound = self.next_sound

                                # Reset next
                                self.next_raw_pcm = None
                                self.next_channel = None
                                self.next_sound = None
                                self.crossfade_active = False

                                # Compensate position
                                # We are now 'fade_progress' into the new track?
                                # No, we are exactly at 'crossfade_duration' into the new track 
                                # (since we ended the old one).
                                # Actually, if we overlapped by 5s, and old track ended,
                                # we are at 5s in new track.

                                self.position = self.crossfade_duration
                                self.playback_start_pos = self.position
                                self.playback_start_time = time.time()

                                # Reset volumes
                                if self.current_channel:
                                    self.current_channel.set_volume(1.0)

                            else:
                                self.state = PlaybackState.STOPPED
                                self.position = self.duration

                time.sleep(0.01)  # Update every 10ms for accuracy

        self._position_thread = threading.Thread(target=position_update_loop, daemon=True)
        self._position_thread.start()

    def cleanup(self):
        """Cleanup resources"""
        self._stop_position_thread.set()
        if self._position_thread:
            self._position_thread.join(timeout=1.0)
        if HAS_PYGAME:
            pygame.mixer.quit()

    def get_chunk_at_position(self, position_ms: float) -> Optional[np.ndarray]:
        """Get audio chunk at specific position for visualizer"""
        # Use lock to ensure we don't read while seek is updating the buffer
        with self._playback_buffer_lock:
            # We should read from the currently playing processed buffer
            if not hasattr(self, "current_playback_pcm") or self.current_playback_pcm is None:
                return None

            # Calculate position relative to the start of the current playback segment
            # position_ms is absolute track time
            # current_playback_start_sample is the absolute sample index where playback started

            abs_sample_index = int((position_ms / 1000.0) * self.sample_rate * self.channels)
            rel_sample_index = abs_sample_index - self.current_playback_start_sample

            # If position is out of bounds, return silence instead of None
            # This prevents visualizer freeze during seeks
            if rel_sample_index < 0:
                # Position before current buffer - return silence
                return np.zeros(self.chunk_size * self.channels, dtype=np.float32)

            if rel_sample_index >= len(self.current_playback_pcm):
                # Position after current buffer - return silence
                return np.zeros(self.chunk_size * self.channels, dtype=np.float32)

            chunk_end = rel_sample_index + self.chunk_size * self.channels

            if chunk_end > len(self.current_playback_pcm):
                # Partial chunk at end - pad with zeros
                available = self.current_playback_pcm[rel_sample_index:]
                padding = np.zeros(chunk_end - len(self.current_playback_pcm), dtype=np.float32)
                chunk = np.concatenate([available, padding])
                return chunk

            chunk = self.current_playback_pcm[rel_sample_index:chunk_end]
            chunk_final = chunk if len(chunk) > 0 else np.zeros(self.chunk_size * self.channels, dtype=np.float32)

            # Mix with next track if crossfading
            if self.crossfade_active and hasattr(self, 'next_playback_pcm') and self.next_playback_pcm is not None:
                # Calculate position in next track
                # We started next track when remaining = crossfade_duration
                # So next_pos = crossfade_duration - remaining
                remaining = self.duration - (position_ms / 1000.0)
                next_pos_s = self.crossfade_duration - remaining

                if next_pos_s > 0:
                    # Get chunk from next track
                    abs_sample_next = int(next_pos_s * self.sample_rate * self.channels)
                    rel_sample_next = abs_sample_next - getattr(self, 'next_playback_start_sample', 0)

                    if 0 <= rel_sample_next < len(self.next_playback_pcm):
                        chunk_end_next = rel_sample_next + self.chunk_size * self.channels
                        chunk_next = self.next_playback_pcm[rel_sample_next:chunk_end_next]

                        if len(chunk_next) == len(chunk_final):
                            # Mix based on fade progress
                            fade_progress = 1.0 - (remaining / self.crossfade_duration)
                            fade_progress = max(0.0, min(1.0, fade_progress))

                            chunk_final = chunk_final * (1.0 - fade_progress) + chunk_next * fade_progress

            return chunk_final
