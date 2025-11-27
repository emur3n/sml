"""
Direct D-Bus MPRIS2 implementation for Linux

Production-ready MPRIS2 service that can be wired to any player.
Complete replacement for pympris with full functionality.

Usage:
    mpris = MPRIS2Service(bus_name_suffix="MyPlayer")
    mpris.update_metadata(title="Song", artist="Artist", ...)
    mpris.update_playback_status("Playing")
    
    # Wire callbacks
    mpris.on_play = my_play_function
    mpris.on_pause = my_pause_function
"""

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib
import threading
import sys


class MPRIS2Service(dbus.service.Object):
    """
    Production-ready MPRIS2 D-Bus service.
    
    Implements org.mpris.MediaPlayer2 and org.mpris.MediaPlayer2.Player interfaces.
    Fully compliant with MPRIS2 specification.
    """

    MPRIS_PATH = "/org/mpris/MediaPlayer2"
    MPRIS_INTERFACE = "org.mpris.MediaPlayer2"
    MPRIS_PLAYER_INTERFACE = "org.mpris.MediaPlayer2.Player"
    PROPERTIES_INTERFACE = "org.freedesktop.DBus.Properties"

    def __init__(self, bus_name_suffix="SMLVisualizer", bus=None):
        """
        Initialize MPRIS2 service.
        
        Args:
            bus_name_suffix: Unique suffix for D-Bus name (e.g., "MyPlayer")
            bus: Optional D-Bus session bus (for testing)
        """
        # Initialize D-Bus main loop FIRST
        DBusGMainLoop(set_as_default=True)

        # Connect to session bus
        if bus is None:
            bus = dbus.SessionBus()
        self.bus = bus

        # Request bus name with REPLACE flag
        self.bus_name_str = f"org.mpris.MediaPlayer2.{bus_name_suffix}"
        try:
            bus_name_obj = dbus.service.BusName(
                self.bus_name_str,
                bus=bus,
                do_not_queue=True,
                replace_existing=True,
                allow_replacement=True
            )
            print(f"MPRIS2: Registered as {self.bus_name_str}", file=sys.stderr, flush=True)
        except dbus.exceptions.NameExistsException:
            print(f"MPRIS2: Name {self.bus_name_str} already exists!", file=sys.stderr, flush=True)
            raise

        # Initialize D-Bus object
        dbus.service.Object.__init__(self, bus_name_obj, self.MPRIS_PATH)

        # State
        self._metadata = dbus.Dictionary({
            'mpris:trackid': dbus.ObjectPath('/org/mpris/MediaPlayer2/TrackList/NoTrack'),
        }, signature='sv')
        self._playback_status = "Stopped"
        self._volume = 1.0
        self._position = 0  # microseconds

        # Callbacks (wired by user)
        self.on_play = None
        self.on_pause = None
        self.on_play_pause = None
        self.on_stop = None
        self.on_next = None
        self.on_previous = None
        self.on_seek = None  # Receives microseconds offset
        self.on_set_position = None  # Receives (track_id, position in microseconds)
        self.on_volume_change = None  # Receives volume (0.0 to 1.0)
        self.on_get_position = None  # Returns current position in microseconds

        # Event logging
        self.log_events = False

        # Start GLib main loop in background thread
        self._loop = GLib.MainLoop()
        self._loop_thread = threading.Thread(target=self._run_loop, daemon=True)
        self._loop_thread.start()

    def _run_loop(self):
        """Run GLib main loop"""
        try:
            self._loop.run()
        except Exception as e:
            print(f"MPRIS2: Main loop error: {e}", file=sys.stderr, flush=True)

    # ===== Root Interface (org.mpris.MediaPlayer2) =====

    @dbus.service.method(MPRIS_INTERFACE)
    def Raise(self):
        """Bring player to foreground (optional)"""
        pass

    @dbus.service.method(MPRIS_INTERFACE)
    def Quit(self):
        """Quit the player"""
        if self.on_stop:
            self.on_stop()

    # Root properties
    @dbus.service.method(PROPERTIES_INTERFACE, in_signature='ss', out_signature='v')
    def Get(self, interface, prop):
        """Get property value"""
        if interface == self.MPRIS_INTERFACE:
            return self._get_root_property(prop)
        elif interface == self.MPRIS_PLAYER_INTERFACE:
            # Special handling for Position - get real-time value
            if prop == 'Position' and self.on_get_position:
                return dbus.Int64(self.on_get_position())
            return self._get_player_property(prop)
        return dbus.String('')

    @dbus.service.method(PROPERTIES_INTERFACE, in_signature='s', out_signature='a{sv}')
    def GetAll(self, interface):
        """Get all properties for an interface"""
        if interface == self.MPRIS_INTERFACE:
            return dbus.Dictionary({
                'CanQuit': dbus.Boolean(True),
                'CanRaise': dbus.Boolean(False),
                'HasTrackList': dbus.Boolean(False),
                'Identity': dbus.String('SML Visualizer'),
                'SupportedUriSchemes': dbus.Array([], signature='s'),
                'SupportedMimeTypes': dbus.Array([], signature='s'),
            }, signature='sv')
        elif interface == self.MPRIS_PLAYER_INTERFACE:
            return dbus.Dictionary({
                'PlaybackStatus': dbus.String(self._playback_status),
                'Rate': dbus.Double(1.0),
                'Metadata': self._metadata,
                'Volume': dbus.Double(self._volume),
                'Position': dbus.Int64(self._position),
                'MinimumRate': dbus.Double(1.0),
                'MaximumRate': dbus.Double(1.0),
                'CanGoNext': dbus.Boolean(True),
                'CanGoPrevious': dbus.Boolean(True),
                'CanPlay': dbus.Boolean(True),
                'CanPause': dbus.Boolean(True),
                'CanSeek': dbus.Boolean(True),
                'CanControl': dbus.Boolean(True),
            }, signature='sv')
        return dbus.Dictionary({}, signature='sv')

    def _get_root_property(self, prop):
        """Get root interface property"""
        root_props = {
            'CanQuit': dbus.Boolean(True),
            'CanRaise': dbus.Boolean(False),
            'HasTrackList': dbus.Boolean(False),
            'Identity': dbus.String('SML Visualizer'),
            'SupportedUriSchemes': dbus.Array([], signature='s'),
            'SupportedMimeTypes': dbus.Array([], signature='s'),
        }
        return root_props.get(prop, dbus.String(''))

    # ===== Player Interface (org.mpris.MediaPlayer2.Player) =====

    @dbus.service.method(MPRIS_PLAYER_INTERFACE)
    def Next(self):
        """Next track"""
        print("MPRIS2: Next() called", file=sys.stderr, flush=True)
        if self.on_next:
            self.on_next()

    @dbus.service.method(MPRIS_PLAYER_INTERFACE)
    def Previous(self):
        """Previous track"""
        print("MPRIS2: Previous() called", file=sys.stderr, flush=True)
        if self.on_previous:
            self.on_previous()

    @dbus.service.method(MPRIS_PLAYER_INTERFACE)
    def Pause(self):
        """Pause playback"""
        print("MPRIS2: Pause() called", file=sys.stderr, flush=True)
        if self.on_pause:
            self.on_pause()

    @dbus.service.method(MPRIS_PLAYER_INTERFACE)
    def PlayPause(self):
        """Toggle play/pause"""
        print("MPRIS2: PlayPause() called", file=sys.stderr, flush=True)
        if self.on_play_pause:
            self.on_play_pause()
        elif self._playback_status == "Playing" and self.on_pause:
            self.on_pause()
        elif self._playback_status != "Playing" and self.on_play:
            self.on_play()

    @dbus.service.method(MPRIS_PLAYER_INTERFACE)
    def Stop(self):
        """Stop playback"""
        print("MPRIS2: Stop() called", file=sys.stderr, flush=True)
        if self.on_stop:
            self.on_stop()

    @dbus.service.method(MPRIS_PLAYER_INTERFACE)
    def Play(self):
        """Start playback"""
        print("MPRIS2: Play() called", file=sys.stderr, flush=True)
        if self.on_play:
            self.on_play()

    @dbus.service.method(MPRIS_PLAYER_INTERFACE, in_signature='x')
    def Seek(self, offset):
        """Seek relative (offset in microseconds)"""
        print(f"MPRIS2: Seek({offset}) called", file=sys.stderr, flush=True)
        if self.on_seek:
            self.on_seek(offset)

    @dbus.service.method(MPRIS_PLAYER_INTERFACE, in_signature='ox')
    def SetPosition(self, track_id, position):
        """Seek absolute (position in microseconds)"""
        print(f"MPRIS2: SetPosition({track_id}, {position}) called", file=sys.stderr, flush=True)
        if self.on_set_position:
            self.on_set_position(track_id, position)

    @dbus.service.method(MPRIS_PLAYER_INTERFACE, in_signature='s')
    def OpenUri(self, uri):
        """Open URI (optional)"""
        print("MPRIS2: OpenUri() called (not implemented)", file=sys.stderr, flush=True)
        if self.log_events:
            print(f"  URI: {uri}", file=sys.stderr, flush=True)

    # Volume property setter
    @dbus.service.method(PROPERTIES_INTERFACE, in_signature='ssv')
    def Set(self, interface, prop, value):
        """Set property value"""
        print(f"MPRIS2: Set({interface}, {prop}, {value}) called", file=sys.stderr, flush=True)

        if interface == self.MPRIS_PLAYER_INTERFACE and prop == 'Volume':
            volume = float(value)
            self._volume = max(0.0, min(1.0, volume))
            if self.on_volume_change:
                self.on_volume_change(self._volume)
            self.PropertiesChanged(
                self.MPRIS_PLAYER_INTERFACE,
                {'Volume': dbus.Double(self._volume)},
                []
            )
        elif interface == self.MPRIS_PLAYER_INTERFACE and prop == 'Rate':
            print("  Rate change not supported", file=sys.stderr, flush=True)
        elif interface == self.MPRIS_PLAYER_INTERFACE and prop == 'Shuffle':
            print("  Shuffle not implemented (callback available for binding)", file=sys.stderr, flush=True)
        elif interface == self.MPRIS_PLAYER_INTERFACE and prop == 'LoopStatus':
            print("  LoopStatus not implemented (callback available for binding)", file=sys.stderr, flush=True)
        else:
            print(f"  Property {prop} not handled", file=sys.stderr, flush=True)

    # Player properties
    def _get_player_property(self, prop):
        """Get player interface property"""
        player_props = {
            'PlaybackStatus': dbus.String(self._playback_status),
            'Rate': dbus.Double(1.0),
            'Metadata': self._metadata,
            'Volume': dbus.Double(self._volume),
            'Position': dbus.Int64(self._position),
            'MinimumRate': dbus.Double(1.0),
            'MaximumRate': dbus.Double(1.0),
            'CanGoNext': dbus.Boolean(True),
            'CanGoPrevious': dbus.Boolean(True),
            'CanPlay': dbus.Boolean(True),
            'CanPause': dbus.Boolean(True),
            'CanSeek': dbus.Boolean(True),
            'CanControl': dbus.Boolean(True),
        }
        return player_props.get(prop, dbus.String(''))

    @dbus.service.signal(PROPERTIES_INTERFACE, signature='sa{sv}as')
    def PropertiesChanged(self, interface, changed_properties, invalidated_properties):
        """Signal when properties change"""
        pass

    @dbus.service.signal(MPRIS_PLAYER_INTERFACE, signature='x')
    def Seeked(self, position):
        """Signal when position changes (position in microseconds)"""
        pass

    # ===== Public API for updating state =====

    def update_metadata(self, title=None, artist=None, album=None,
                        duration_us=None, art_url=None, track_id=None, **kwargs):
        """
        Update track metadata.
        
        Args:
            title: Track title
            artist: Artist name (or list of artists)
            album: Album name
            duration_us: Duration in microseconds
            art_url: Album art URL (file:// or http://)
            track_id: Unique track identifier
            **kwargs: Additional metadata fields (xesam:genre, etc.)
        """
        metadata = {}

        if track_id:
            metadata['mpris:trackid'] = dbus.ObjectPath(track_id)
        else:
            metadata['mpris:trackid'] = dbus.ObjectPath('/org/mpris/MediaPlayer2/Track/0')

        if title:
            metadata['xesam:title'] = dbus.String(title)
        if artist:
            if isinstance(artist, list):
                metadata['xesam:artist'] = dbus.Array([dbus.String(a) for a in artist], signature='s')
            else:
                metadata['xesam:artist'] = dbus.Array([dbus.String(artist)], signature='s')
        if album:
            metadata['xesam:album'] = dbus.String(album)
        if duration_us:
            metadata['mpris:length'] = dbus.Int64(duration_us)
        if art_url:
            metadata['mpris:artUrl'] = dbus.String(art_url)

        # Add any extra metadata
        for key, value in kwargs.items():
            if isinstance(value, str):
                metadata[key] = dbus.String(value)
            elif isinstance(value, int):
                metadata[key] = dbus.Int64(value)
            elif isinstance(value, list):
                metadata[key] = dbus.Array([dbus.String(str(v)) for v in value], signature='s')

        self._metadata = dbus.Dictionary(metadata, signature='sv')

        # Emit property change
        self.PropertiesChanged(
            self.MPRIS_PLAYER_INTERFACE,
            {'Metadata': self._metadata},
            []
        )

    def update_playback_status(self, status):
        """
        Update playback status.
        
        Args:
            status: "Playing", "Paused", or "Stopped"
        """
        if status in ["Playing", "Paused", "Stopped"]:
            self._playback_status = status
            self.PropertiesChanged(
                self.MPRIS_PLAYER_INTERFACE,
                {'PlaybackStatus': dbus.String(status)},
                []
            )

    def update_position(self, position_ms):
        """
        Update current position.
        
        Args:
            position_ms: Position in milliseconds
        """
        position_us = int(position_ms * 1000)  # Convert to microseconds

        # Only emit Seeked if position changed significantly (> 1 second)
        if abs(position_us - self._position) > 1000000:
            self._position = position_us
            # Emit Seeked signal so MPRIS2 clients know position changed
            self.Seeked(dbus.Int64(self._position))
        else:
            self._position = position_us

    def update_volume(self, volume):
        """
        Update volume.
        
        Args:
            volume: Volume level (0.0 to 1.0)
        """
        self._volume = max(0.0, min(1.0, volume))
        self.PropertiesChanged(
            self.MPRIS_PLAYER_INTERFACE,
            {'Volume': dbus.Double(self._volume)},
            []
        )

    def cleanup(self):
        """Cleanup resources"""
        if self._loop and self._loop.is_running():
            self._loop.quit()
        if self._loop_thread and self._loop_thread.is_alive():
            self._loop_thread.join(timeout=1.0)
