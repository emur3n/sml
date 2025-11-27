# Android / Kivy Integration Guide

This library is designed to work seamlessly within a Kivy application on Android. It provides native Android media controls (MediaSession) to allow control from the lock screen, notification shade, and bluetooth headsets.

## Prerequisites

- **Kivy**: Your app must be built with Kivy.
- **Buildozer**: You likely use Buildozer to package your app.
- **Permissions**: You need `RECORD_AUDIO` for the visualizer and `FOREGROUND_SERVICE` (if playing in background).

## 1. Quick Start: The Reference Player

If you just want a working player that automatically hooks into your app, use the reference `AudioPlayer`.

```python
from sml_visualizer import AudioPlayer, VisualizerConfig, AudioVisualizer, EventManager

# Initialize components
config = VisualizerConfig()
visualizer = AudioVisualizer(config)
event_manager = EventManager()

# The player automatically detects if it's running on Android
# and hooks into the current Activity's MediaSession
player = AudioPlayer(
    playlist=["/sdcard/Music/song.mp3"],
    visualizer=visualizer,
    event_manager=event_manager
)

player.play()
```

### How Activity Hooking Works
When you initialize `AudioPlayer` on Android, it uses `jnius` to find the current running Activity (`org.kivy.android.PythonActivity.mActivity`). It then creates a `MediaSession` attached to that Activity. This allows the OS to know that your app is playing media.

---

## 2. Building Your Own `MyCustomPlayer`

For a real app, you likely want to build your own player class to handle your specific logic (playlists, UI updates, etc.) while using `sml_visualizer`'s powerful backend.

Here is a complete example of a custom player that:
1. Uses `AudioBackend` for playback.
2. Binds to Android's `MediaSession` for lock screen controls.
3. Handles Play/Pause/Next/Prev events from the OS.

```python
from sml_visualizer.core.backend import AudioBackend, PlaybackState
from sml_visualizer.platform.android.media_control import AndroidMediaControl
from sml_visualizer.core.media_control import PlaybackStatus
from jnius import autoclass, PythonJavaClass, java_method

class MediaSessionCallback(PythonJavaClass):
    """Handles events from Android (Lock screen, Headset buttons)"""
    __javainterfaces__ = ['android/media/session/MediaSession$Callback']
    __javacontext__ = 'app'

    def __init__(self, player):
        super().__init__()
        self.player = player

    @java_method('()V')
    def onPlay(self):
        print("Android: Play command received")
        self.player.play()

    @java_method('()V')
    def onPause(self):
        print("Android: Pause command received")
        self.player.pause()

    @java_method('()V')
    def onSkipToNext(self):
        print("Android: Next command received")
        self.player.next()

    @java_method('()V')
    def onSkipToPrevious(self):
        print("Android: Prev command received")
        self.player.prev()

class MyCustomPlayer:
    def __init__(self, context=None):
        # 1. Initialize Audio Backend
        self.backend = AudioBackend()
        
        # 2. Initialize Android Media Control
        # If context is None, it automatically finds the current Activity
        self.media_control = AndroidMediaControl(context=context)
        
        # 3. Setup MediaSession Callback
        self.callback = MediaSessionCallback(self)
        self.media_control.media_session.setCallback(self.callback)
        self.media_control.media_session.setActive(True)
        
        self.playlist = []
        self.current_index = 0

    def load_track(self, filepath):
        if self.backend.load_audio(filepath):
            # Update Android Metadata (Title, Artist, Duration)
            # In a real app, extract this info from the file tags
            self.media_control.update_metadata(
                title="My Song Title",
                artist="My Artist",
                album="My Album",
                duration_ms=int(self.backend.duration * 1000)
            )

    def play(self):
        if self.backend.state == PlaybackState.PAUSED:
            self.backend.resume()
        else:
            self.backend.play()
            
        # Update Android State to PLAYING
        self.media_control.update_playback_status(PlaybackStatus.PLAYING)

    def pause(self):
        self.backend.pause()
        # Update Android State to PAUSED
        self.media_control.update_playback_status(PlaybackStatus.PAUSED)

    def next(self):
        # Implement your playlist logic
        print("Next track...")

    def prev(self):
        # Implement your playlist logic
        print("Previous track...")
```

---

## 3. Background Playback (The Right Way)

If you want music to keep playing when the user minimizes your app or turns off the screen, you **MUST** run your player in a Foreground Service.

### Step 1: Create `service.py`

This script will run in a separate process.

```python
from time import sleep
from jnius import autoclass
from my_custom_player import MyCustomPlayer

def run_service():
    # 1. Get the Service Context
    # This is critical! We hook into the Service, not the Activity.
    PythonService = autoclass('org.kivy.android.PythonService')
    service_context = PythonService.mService
    
    # 2. Initialize our player with the Service Context
    player = MyCustomPlayer(context=service_context)
    
    # 3. Load and Play
    player.load_track("/sdcard/Music/background_song.mp3")
    player.play()
    
    # 4. Keep the service alive
    while True:
        sleep(1)

if __name__ == '__main__':
    run_service()
```

### Step 2: Configure `buildozer.spec`

Tell Buildozer about your service and permissions.

```ini
[app]
# ...
requirements = python3,kivy,numpy,jnius,sml_visualizer

# Required for background audio
android.permissions = RECORD_AUDIO, INTERNET, FOREGROUND_SERVICE, WAKE_LOCK

# Define the service
# Syntax: name:path_to_file
android.services = music_player:service.py
```

### Step 3: Start the Service from your App

In your main Kivy app (`main.py`), start the service.

```python
from kivy.app import App
from kivy.utils import platform

class MusicApp(App):
    def on_start(self):
        if platform == 'android':
            from android import mActivity
            context = mActivity.getApplicationContext()
            SERVICE_NAME = str(context.getPackageName()) + '.ServiceMusic_player'
            service = autoclass(SERVICE_NAME)
            service.start(mActivity, '')
```

### Important Notes for Background Playback

1.  **Context is King**: When running in a service, you must pass the `Service` context to `AndroidMediaControl`. If you use the `Activity` context, the OS might kill your media session when the app is minimized.
2.  **Foreground Notification**: Android requires a Foreground Service to show a persistent notification. `AndroidMediaControl` (via `MediaSession`) helps with this, but you might need to explicitly call `startForeground` in your service if the media notification isn't sufficient for your specific Android version requirements.
3.  **Wakelocks**: The `WAKE_LOCK` permission ensures the CPU keeps running even if the screen is off.
