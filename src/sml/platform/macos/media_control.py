"""
macOS Media Control Integration

Uses MPNowPlayingInfoCenter and MPRemoteCommandCenter for native media controls.
Appears in Control Center, Lock Screen, and responds to media keys.

Usage:
    control = MacOSMediaControl()
    control.on_play = player.play
    control.on_pause = player.pause
    control.update_metadata(title="Song", artist="Artist")
"""

import sys

#TODO: Verify, AI generated code, i don't own a mac
try:
    from Foundation import NSObject
    from MediaPlayer import (
        MPNowPlayingInfoCenter,
        MPMediaItemPropertyTitle,
        MPMediaItemPropertyArtist,
        MPMediaItemPropertyAlbumTitle,
        MPMediaItemPropertyPlaybackDuration,
        MPRemoteCommandCenter,
        MPRemoteCommandHandlerStatus,
        MPNowPlayingInfoPropertyElapsedPlaybackTime,
        MPNowPlayingInfoPropertyPlaybackRate,
    )

    HAS_MEDIAPLAYER = True
except ImportError:
    HAS_MEDIAPLAYER = False
    print("Warning: MediaPlayer framework not available. Install with: pip install pyobjc-framework-MediaPlayer",
          file=sys.stderr)


class MacOSMediaControl:
    """
    macOS native media control integration.
    
    Uses MPNowPlayingInfoCenter for metadata display and
    MPRemoteCommandCenter for media key handling.
    """

    def __init__(self):
        if not HAS_MEDIAPLAYER:
            print("macOS MediaPlayer not available - media controls disabled", file=sys.stderr)
            return

        self.now_playing = MPNowPlayingInfoCenter.defaultCenter()
        self.command_center = MPRemoteCommandCenter.sharedCommandCenter()

        # Callbacks
        self.on_play = None
        self.on_pause = None
        self.on_play_pause = None
        self.on_stop = None
        self.on_next = None
        self.on_previous = None
        self.on_seek = None

        # Current state
        self._is_playing = False
        self._position = 0.0

        # Setup command handlers
        self._setup_commands()

        print("macOS media controls initialized", file=sys.stderr)

    def _setup_commands(self):
        """Setup media key command handlers"""
        if not HAS_MEDIAPLAYER:
            return

        # Play command
        def handle_play(event):
            print("macOS: Play command", file=sys.stderr, flush=True)
            if self.on_play:
                self.on_play()
            self._is_playing = True
            self._update_playback_rate()
            return MPRemoteCommandHandlerStatus.Success

        self.command_center.playCommand().addTargetWithHandler_(handle_play)

        # Pause command
        def handle_pause(event):
            print("macOS: Pause command", file=sys.stderr, flush=True)
            if self.on_pause:
                self.on_pause()
            self._is_playing = False
            self._update_playback_rate()
            return MPRemoteCommandHandlerStatus.Success

        self.command_center.pauseCommand().addTargetWithHandler_(handle_pause)

        # Toggle play/pause
        def handle_toggle(event):
            print("macOS: Toggle play/pause", file=sys.stderr, flush=True)
            if self.on_play_pause:
                self.on_play_pause()
            else:
                if self._is_playing and self.on_pause:
                    self.on_pause()
                elif not self._is_playing and self.on_play:
                    self.on_play()
            self._is_playing = not self._is_playing
            self._update_playback_rate()
            return MPRemoteCommandHandlerStatus.Success

        self.command_center.togglePlayPauseCommand().addTargetWithHandler_(handle_toggle)

        # Next track
        def handle_next(event):
            print("macOS: Next track", file=sys.stderr, flush=True)
            if self.on_next:
                self.on_next()
            return MPRemoteCommandHandlerStatus.Success

        self.command_center.nextTrackCommand().addTargetWithHandler_(handle_next)

        # Previous track
        def handle_previous(event):
            print("macOS: Previous track", file=sys.stderr, flush=True)
            if self.on_previous:
                self.on_previous()
            return MPRemoteCommandHandlerStatus.Success

        self.command_center.previousTrackCommand().addTargetWithHandler_(handle_previous)

        # Enable commands
        self.command_center.playCommand().setEnabled_(True)
        self.command_center.pauseCommand().setEnabled_(True)
        self.command_center.togglePlayPauseCommand().setEnabled_(True)
        self.command_center.nextTrackCommand().setEnabled_(True)
        self.command_center.previousTrackCommand().setEnabled_(True)

    def update_metadata(self, title=None, artist=None, album=None,
                        duration_ms=None, art_url=None, **kwargs):
        """
        Update now playing metadata.
        
        Args:
            title: Track title
            artist: Artist name
            album: Album name
            duration_ms: Duration in milliseconds
            art_url: Album art URL (not used on macOS - would need NSImage)
        """
        if not HAS_MEDIAPLAYER:
            return

        info = {}

        if title:
            info[MPMediaItemPropertyTitle] = title
        if artist:
            if isinstance(artist, list):
                info[MPMediaItemPropertyArtist] = ", ".join(artist)
            else:
                info[MPMediaItemPropertyArtist] = artist
        if album:
            info[MPMediaItemPropertyAlbumTitle] = album
        if duration_ms:
            info[MPMediaItemPropertyPlaybackDuration] = duration_ms / 1000.0  # Convert to seconds

        # Add playback position and rate
        info[MPNowPlayingInfoPropertyElapsedPlaybackTime] = self._position
        info[MPNowPlayingInfoPropertyPlaybackRate] = 1.0 if self._is_playing else 0.0

        self.now_playing.setNowPlayingInfo_(info)

    def update_playback_status(self, status):
        """
        Update playback status.
        
        Args:
            status: "Playing", "Paused", or "Stopped"
        """
        if not HAS_MEDIAPLAYER:
            return

        self._is_playing = (status == "Playing")
        self._update_playback_rate()

    def _update_playback_rate(self):
        """Update the playback rate in now playing info"""
        if not HAS_MEDIAPLAYER:
            return

        info = self.now_playing.nowPlayingInfo()
        if info:
            info = dict(info)  # Make mutable copy
            info[MPNowPlayingInfoPropertyPlaybackRate] = 1.0 if self._is_playing else 0.0
            self.now_playing.setNowPlayingInfo_(info)

    def update_position(self, position_ms):
        """
        Update playback position.
        
        Args:
            position_ms: Position in milliseconds
        """
        if not HAS_MEDIAPLAYER:
            return

        self._position = position_ms / 1000.0  # Convert to seconds

        # Update in now playing info
        info = self.now_playing.nowPlayingInfo()
        if info:
            info = dict(info)
            info[MPNowPlayingInfoPropertyElapsedPlaybackTime] = self._position
            self.now_playing.setNowPlayingInfo_(info)

    def cleanup(self):
        """Cleanup resources"""
        if HAS_MEDIAPLAYER:
            self.now_playing.setNowPlayingInfo_(None)
