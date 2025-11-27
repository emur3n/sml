"""
Windows Media Control Integration

Uses SystemMediaTransportControls for native Windows media controls.
Appears in Windows 10/11 media overlay and responds to media keys.

Usage:
    control = WindowsMediaControl()
    control.on_play = player.play
    control.on_pause = player.pause
    control.update_metadata(title="Song", artist="Artist")
"""

import sys
import asyncio
import threading

#TODO: Verify AI generated code, i don't own a windows machine
try:
    from winsdk.windows.media import (
        SystemMediaTransportControls,
        SystemMediaTransportControlsButton,
        MediaPlaybackStatus,
    )
    from winsdk.windows.media.playback import MediaPlayer
    from winsdk.windows.storage.streams import RandomAccessStreamReference

    HAS_WINDOWS_MEDIA = True
except ImportError:
    HAS_WINDOWS_MEDIA = False
    print("Warning: winsdk not available. Install with: pip install winsdk", file=sys.stderr)


class WindowsMediaControl:
    """
    Windows native media control integration.
    
    Uses SystemMediaTransportControls for Windows 10/11 media overlay
    and media key handling.
    """

    def __init__(self):
        if not HAS_WINDOWS_MEDIA:
            print("Windows media controls not available - install winsdk", file=sys.stderr)
            self.smtc = None
            return

        try:
            # Create MediaPlayer to get SystemMediaTransportControls
            self.media_player = MediaPlayer()
            self.smtc = self.media_player.system_media_transport_controls

            # Enable controls
            self.smtc.is_enabled = True
            self.smtc.is_play_enabled = True
            self.smtc.is_pause_enabled = True
            self.smtc.is_stop_enabled = True
            self.smtc.is_next_enabled = True
            self.smtc.is_previous_enabled = True

            # Callbacks
            self.on_play = None
            self.on_pause = None
            self.on_play_pause = None
            self.on_stop = None
            self.on_next = None
            self.on_previous = None

            # Setup event handlers
            self._setup_handlers()

            # Event loop for async operations
            self._loop = asyncio.new_event_loop()
            self._loop_thread = threading.Thread(target=self._run_loop, daemon=True)
            self._loop_thread.start()

            print("Windows media controls initialized", file=sys.stderr)
        except Exception as e:
            print(f"Failed to initialize Windows media controls: {e}", file=sys.stderr)
            self.smtc = None

    def _run_loop(self):
        """Run async event loop"""
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def _setup_handlers(self):
        """Setup media key event handlers"""
        if not self.smtc:
            return

        def on_button_pressed(sender, args):
            """Handle media button press events"""
            button = args.button
            print(f"Windows: Button pressed - {button}", file=sys.stderr, flush=True)

            if button == SystemMediaTransportControlsButton.PLAY:
                if self.on_play:
                    self.on_play()
            elif button == SystemMediaTransportControlsButton.PAUSE:
                if self.on_pause:
                    self.on_pause()
            elif button == SystemMediaTransportControlsButton.STOP:
                if self.on_stop:
                    self.on_stop()
            elif button == SystemMediaTransportControlsButton.NEXT:
                if self.on_next:
                    self.on_next()
            elif button == SystemMediaTransportControlsButton.PREVIOUS:
                if self.on_previous:
                    self.on_previous()

        self.smtc.add_button_pressed(on_button_pressed)

    def update_metadata(self, title=None, artist=None, album=None,
                        duration_ms=None, art_url=None, **kwargs):
        """
        Update media metadata.
        
        Args:
            title: Track title
            artist: Artist name
            album: Album name  
            duration_ms: Duration in milliseconds (not used - Windows handles this differently)
            art_url: Album art URL (file:// path)
        """
        if not self.smtc:
            return

        try:
            updater = self.smtc.display_updater
            updater.type = 0  # Music type

            music_properties = updater.music_properties

            if title:
                music_properties.title = title
            if artist:
                if isinstance(artist, list):
                    music_properties.artist = ", ".join(artist)
                else:
                    music_properties.artist = artist
            if album:
                music_properties.album_title = album

            # Update thumbnail if art_url provided
            if art_url and art_url.startswith("file://"):
                try:
                    # Convert file:// URL to local path
                    path = art_url[7:]  # Remove file://
                    updater.thumbnail = RandomAccessStreamReference.create_from_file(path)
                except:
                    pass  # Silently fail if thumbnail can't be set

            # Apply update
            updater.update()
        except Exception as e:
            print(f"Failed to update Windows media metadata: {e}", file=sys.stderr)

    def update_playback_status(self, status):
        """
        Update playback status.
        
        Args:
            status: "Playing", "Paused", or "Stopped"
        """
        if not self.smtc:
            return

        try:
            if status == "Playing":
                self.smtc.playback_status = MediaPlaybackStatus.PLAYING
            elif status == "Paused":
                self.smtc.playback_status = MediaPlaybackStatus.PAUSED
            elif status == "Stopped":
                self.smtc.playback_status = MediaPlaybackStatus.STOPPED
            else:
                self.smtc.playback_status = MediaPlaybackStatus.CLOSED
        except Exception as e:
            print(f"Failed to update Windows playback status: {e}", file=sys.stderr)

    def update_position(self, position_ms):
        """
        Update playback position.
        
        Note: Windows SMTC doesn't have a simple position update API.
        Position is typically handled through timeline properties which
        require more complex setup.
        """
        pass  # Not implemented - Windows handles this differently

    def cleanup(self):
        """Cleanup resources"""
        if self.smtc:
            self.smtc.is_enabled = False
        if hasattr(self, '_loop') and self._loop:
            self._loop.call_soon_threadsafe(self._loop.stop)
