import os
import sys

# Parse args early just to get app identity
import argparse

temp_parser = argparse.ArgumentParser(add_help=False)
temp_parser.add_argument("--name", "-n", default="VisualizerPlayer")
temp_parser.add_argument("--icon", "-i", default=None)
temp_parser.add_argument("--desktop-entry", "-e", default=None)
early_args, _ = temp_parser.parse_known_args()

# Set SDL environment variables (controls app appearance in system volume controls)
# Reference: https://wiki.libsdl.org/SDL3/CategoryHints

os.environ["SDL_APP_NAME"] = early_args.name
os.environ["SDL_AUDIO_DEVICE_STREAM_NAME"] = ""

if early_args.icon:
    os.environ["SDL_AUDIO_DEVICE_APP_ICON_NAME"] = early_args.icon
elif not early_args.desktop_entry:
    os.environ["SDL_AUDIO_DEVICE_APP_ICON_NAME"] = "multimedia-player"


import curses
from .core.visualizer import VisualizerConfig, AudioVisualizer
from .core.player import AudioPlayer
from .core.events import EventManager, PlayerEvent
from .ui.curses_ui import CursesVisualizer
from .platform.linux.capture import SystemAudioCapture

# Platform-specific media control imports
if sys.platform.startswith("linux"):
    try:
        from .platform.linux.mpris_dbus import MPRIS2Service as PlatformMediaControl

        HAS_PLATFORM_CONTROL = True
        PLATFORM_NAME = "Linux (MPRIS2)"
    except ImportError:
        HAS_PLATFORM_CONTROL = False
        PLATFORM_NAME = "Linux"
elif sys.platform == "darwin":
    try:
        from .platform.macos.media_control import (
            MacOSMediaControl as PlatformMediaControl,
        )

        HAS_PLATFORM_CONTROL = True
        PLATFORM_NAME = "macOS"
    except ImportError:
        HAS_PLATFORM_CONTROL = False
        PLATFORM_NAME = "macOS"
elif sys.platform == "win32":
    try:
        from .platform.windows.media_control import (
            WindowsMediaControl as PlatformMediaControl,
        )

        HAS_PLATFORM_CONTROL = True
        PLATFORM_NAME = "Windows"
    except ImportError:
        HAS_PLATFORM_CONTROL = False
        PLATFORM_NAME = "Windows"
else:
    HAS_PLATFORM_CONTROL = False
    PLATFORM_NAME = "Unknown"

# Android check
try:
    from jnius import autoclass

    IS_ANDROID = True
    from .platform.android.capture import AndroidAudioCapture
    from .platform.android.media_control import (
        AndroidMediaControl as PlatformMediaControl,
    )

    HAS_PLATFORM_CONTROL = True
    PLATFORM_NAME = "Android"
except ImportError:
    IS_ANDROID = False


def wire_media_controls(player, event_manager, app_name="SMLVisualizer"):
    """
    Wire platform-specific media controls to the player.
    """
    if not HAS_PLATFORM_CONTROL:
        return None

    try:
        # Create platform-specific control
        if sys.platform.startswith("linux"):
            media_control = PlatformMediaControl(
                bus_name_suffix=app_name.replace(" ", "")
            )
        else:
            media_control = PlatformMediaControl()

        # Wire callbacks
        media_control.on_play = player.play
        media_control.on_pause = player.pause
        media_control.on_play_pause = player.play_pause
        media_control.on_stop = player.stop
        media_control.on_next = player.next_track
        media_control.on_previous = player.previous_track
        media_control.on_volume_change = player.set_volume
        media_control.on_get_position = lambda: int(
            player.backend.get_position() * 1000000
        )
        media_control.log_events = True

        if sys.platform.startswith("linux"):
            media_control.on_set_position = (
                lambda track_id, pos_us: player.backend.seek(
                    pos_us / 1000000.0, dsp_chain=player.dsp_chain
                )
            )
            media_control.on_seek = lambda offset_us: player.seek(offset_us / 1000.0)

        # Wire events
        def update_metadata(meta):
            duration_ms = meta.get("length", 0)
            duration_us = int(duration_ms * 1000)

            media_control.update_metadata(
                title=meta.get("title", "Unknown"),
                artist=meta.get("artist", "Unknown Artist"),
                album=meta.get("album", "Unknown Album"),
                duration_us=duration_us,
                track_id=meta.get("track_id"),
                **{
                    k: v
                    for k, v in meta.items()
                    if k not in ["title", "artist", "album", "length", "track_id"]
                },
            )

        event_manager.subscribe(PlayerEvent.METADATA_UPDATED, update_metadata)
        event_manager.subscribe(
            PlayerEvent.PLAY, lambda _: media_control.update_playback_status("Playing")
        )
        event_manager.subscribe(
            PlayerEvent.PAUSE, lambda _: media_control.update_playback_status("Paused")
        )
        event_manager.subscribe(
            PlayerEvent.STOP, lambda _: media_control.update_playback_status("Stopped")
        )
        event_manager.subscribe(
            PlayerEvent.VOLUME, lambda vol: media_control.update_volume(vol)
        )
        event_manager.subscribe(
            PlayerEvent.POSITION, lambda pos: media_control.update_position(pos)
        )

        return media_control

    except Exception as e:
        print(
            f"Failed to initialize {PLATFORM_NAME} media controls: {e}", file=sys.stderr
        )
        return None


def main():
    parser = argparse.ArgumentParser(
        description="SML Visualizer - Audio Player & Visualizer"
    )

    # Mode selection
    parser.add_argument(
        "--capture",
        action="store_true",
        help="Capture audio (system audio on desktop, microphone on Android)",
    )
    parser.add_argument(
        "--list-devices",
        action="store_true",
        help="List all available audio devices (Desktop only)",
    )
    parser.add_argument("files", nargs="*", help="Audio files to play")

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
    parser.add_argument(
        "--fps", type=int, default=60, help="Visualizer refresh rate (default: 60)"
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
    parser.add_argument(
        "--no-media-controls", action="store_true", help="Disable OS media controls"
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

    # Handle --list-devices
    if args.list_devices:
        if IS_ANDROID:
            print("Device listing not supported on Android")
        else:
            SystemAudioCapture.list_devices()
        return

    # Initialize Config
    config = VisualizerConfig(
        num_bars=args.bars,
        lower_cutoff=args.lower_cutoff,
        higher_cutoff=args.higher_cutoff,
        sensitivity=args.sensitivity,
        noise_reduction=args.noise_reduction,
    )

    visualizer = AudioVisualizer(config)
    event_manager = EventManager()

    # Mode Logic
    if args.capture:
        # Capture Mode
        if IS_ANDROID:
            capturer = AndroidAudioCapture(visualizer)
        else:
            capturer = SystemAudioCapture(visualizer, device_index=args.device)

        if args.show:
            curses_viz = CursesVisualizer(
                config, mirror=not args.no_mirror, smooth=not args.no_smooth
            )
            capturer.visualizer_callback = curses_viz.update_bars
            curses.wrapper(lambda stdscr: curses_viz.run(stdscr, capturer.run))
        else:
            # Console output
            capturer.visualizer_callback = lambda bars: print(bars, flush=True)
            capturer.run()

    elif args.files:
        # Player Mode
        player = AudioPlayer(
            args.files,
            visualizer,
            event_manager,
            app_name=args.name,
            app_icon=args.icon,
            desktop_entry=args.desktop_entry,
        )

        # Wire OS media controls
        media_control = None
        if not args.no_media_controls:
            media_control = wire_media_controls(
                player, event_manager, app_name=args.name
            )

        if args.show:
            # Full-featured player UI
            from .ui.curses_ui import PlayerUI

            player_ui = PlayerUI(
                config, player, fps=args.fps, mirror=not args.no_mirror
            )

            curses.wrapper(player_ui.run)

            if media_control:
                media_control.cleanup()
        else:
            # Console mode
            player.visualizer_callback = lambda bars: print(bars, flush=True)

            player.load_track(0)
            player.play()

            try:
                import time

                while True:
                    time.sleep(0.1)
            except KeyboardInterrupt:
                player.quit()
                if media_control:
                    media_control.cleanup()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
