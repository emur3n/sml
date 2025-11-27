# SML - Simple Media Library

Cross-platform audio visualization and playback library with OS media control integration.

## Features

- **Modular Architecture**: Independent components you compose together
- **Cross-Platform**: Linux, macOS, Windows, Android/Kivy
- **Real-time Visualization**: FFT-based frequency analysis  
- **OS Integration**: MPRIS2 (Linux), MediaSession (Android), native controls (macOS/Windows)
- **DSP Support**: Apply audio effects via pluggable DSP chain
- **Event System**: Pub/sub for player state changes

## Installation

```bash
pip install -e .
```

## Quick Start

### Basic Player (No OS Integration)

```bash
python -m sml song.mp3
```

### With OS Media Controls (Recommended)

The reference player automatically enables OS integration:

```bash
# Linux: Enables MPRIS2 (use media keys, playerctl)
python -m sml song.mp3

# Disable if needed
python -m sml --no-media-controls song.mp3
```

### System Audio Capture

```bash
python -m sml  --capture --show
```

## Library Usage

### Building a Custom Player

```python
from sml import AudioVisualizer, VisualizerConfig, EventManager
from sml.core.backend import AudioBackend

# Create components
backend = AudioBackend()
visualizer = AudioVisualizer(VisualizerConfig())

# Load and play
backend.load_audio("song.mp3")
backend.play_audio()
```

### With OS Media Controls (Linux/MPRIS2)

```python
from sml import AudioPlayer, AudioVisualizer, VisualizerConfig, Event Manager
from sml.platform.linux.mpris_dbus import MPRIS2Service

# Create player
player = AudioPlayer(["song.mp3"], visualizer, EventManager())

# Create MPRIS2 service (independent)
mpris = MPRIS2Service(bus_name_suffix="MyPlayer")

# Wire them together
mpris.on_play = player.play
mpris.on_pause = player.pause
# ... etc

# Wire events
player.events.subscribe(PlayerEvent.METADATA_UPDATED, 
                        lambda meta: mpris.update_metadata(**meta))
```

See `src/sml/core/player.py` for example of reference implementation.

## Architecture

### Core Components (Independent)

- `AudioBackend`: Audio file loading and playback (pygame/soundfile)
- `AudioVisualizer`: FFT and frequency analysis  
- `DSPChain`: Audio effect processing
- `EventManager`: Pub/sub event system

### Platform Components (Optional)

- Linux: `MPRIS2Service` (D-Bus), `SystemAudioCapture` (PulseAudio)
- Android: `AndroidMediaControl` (MediaSession), `AndroidAudioCapture`
- macOS/Windows: Stubs for future implementation

### Reference Implementation

`AudioPlayer` in `core/player.py` demonstrates basic usage.  
`__main__.py` shows proper OS media control integration.

## Documentation

- `DSP.md`: DSP Guide
- `ANDROID_INTEGRATION.md`: Kivy/Android guide
- `API.md`: General API usage and development guide

## Requirements

- Python 3.7+
- pygame
- numpy
- soundfile
- **Linux**: dbus-python, PyGObject (for MPRIS2)
- **Android**: jnius (auto-provided by Kivy)

## License

GNU GENERAL PUBLIC LICENSE Version 2
