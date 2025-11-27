from typing import Callable, Dict, List, Any
from enum import Enum


class PlayerEvent(Enum):
    PLAY = "play"
    PAUSE = "pause"
    STOP = "stop"
    SEEK = "seek"
    VOLUME = "volume"
    TRACK_CHANGED = "track_changed"
    METADATA_UPDATED = "metadata_updated"
    ERROR = "error"
    POSITION = "position"  # Periodic position updates


class EventManager:
    """Simple Pub/Sub event manager"""

    def __init__(self):
        self._subscribers: Dict[PlayerEvent, List[Callable]] = {}

    def subscribe(self, event: PlayerEvent, callback: Callable[[Any], None]):
        """Subscribe to an event"""
        if event not in self._subscribers:
            self._subscribers[event] = []
        self._subscribers[event].append(callback)

    def unsubscribe(self, event: PlayerEvent, callback: Callable[[Any], None]):
        """Unsubscribe from an event"""
        if event in self._subscribers and callback in self._subscribers[event]:
            self._subscribers[event].remove(callback)

    def emit(self, event: PlayerEvent, data: Any = None):
        """Emit an event to all subscribers"""
        if event in self._subscribers:
            for callback in self._subscribers[event]:
                try:
                    callback(data)
                except Exception as e:
                    print(f"Error in event handler for {event}: {e}")
