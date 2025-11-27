from abc import ABC, abstractmethod
from typing import Optional, Callable, Dict, Any
from enum import Enum

class PlaybackStatus(Enum):
    PLAYING = "Playing"
    PAUSED = "Paused"
    STOPPED = "Stopped"

class MediaControl(ABC):
    """Abstract base class for platform-specific media controls"""

    def __init__(self):
        self.on_play: Optional[Callable] = None
        self.on_pause: Optional[Callable] = None
        self.on_next: Optional[Callable] = None
        self.on_previous: Optional[Callable] = None
        self.on_seek: Optional[Callable[[float], None]] = None
        self.on_stop: Optional[Callable] = None

    def set_callbacks(
        self,
        on_play: Optional[Callable] = None,
        on_pause: Optional[Callable] = None,
        on_next: Optional[Callable] = None,
        on_previous: Optional[Callable] = None,
        on_seek: Optional[Callable[[float], None]] = None,
        on_stop: Optional[Callable] = None,
    ):
        """Set callbacks for media events"""
        self.on_play = on_play
        self.on_pause = on_pause
        self.on_next = on_next
        self.on_previous = on_previous
        self.on_seek = on_seek
        self.on_stop = on_stop

    @abstractmethod
    def update_metadata(self, title: str, artist: str, album: str, duration_ms: int, art_url: Optional[str] = None):
        """Update track metadata display"""
        pass

    @abstractmethod
    def update_playback_status(self, status: PlaybackStatus):
        """Update playback status (Playing/Paused/Stopped)"""
        pass

    @abstractmethod
    def update_position(self, position_ms: int):
        """Update current playback position"""
        pass
    
    def cleanup(self):
        """Cleanup resources"""
        pass
