import unittest
from unittest.mock import MagicMock, patch
import sys
import numpy as np

# Mock modules before importing backend
sys.modules['pygame'] = MagicMock()
sys.modules['pygame.mixer'] = MagicMock()
sys.modules['soundfile'] = MagicMock()

from sml.core.backend import AudioBackend

class TestSampleRate(unittest.TestCase):
    def setUp(self):
        self.backend = AudioBackend(sample_rate=44100)
        # Reset mocks
        sys.modules['pygame'].mixer.init.reset_mock()
        sys.modules['pygame'].mixer.quit.reset_mock()

    def test_load_audio_same_rate(self):
        # Mock sf.read to return 44100 Hz
        sys.modules['soundfile'].read.return_value = (np.zeros((1000, 2)), 44100)
        
        self.backend.load_audio("test.mp3")
        
        # Should NOT call quit/init
        sys.modules['pygame'].mixer.quit.assert_not_called()
        sys.modules['pygame'].mixer.init.assert_not_called()
        self.assertEqual(self.backend.sample_rate, 44100)

    def test_load_audio_different_rate(self):
        # Mock sf.read to return 48000 Hz
        sys.modules['soundfile'].read.return_value = (np.zeros((1000, 2)), 48000)
        
        self.backend.load_audio("test_48k.mp3")
        
        # Should call quit and init
        sys.modules['pygame'].mixer.quit.assert_called_once()
        sys.modules['pygame'].mixer.init.assert_called_once_with(frequency=48000, size=-16, channels=2, buffer=1024)
        self.assertEqual(self.backend.sample_rate, 48000)

if __name__ == '__main__':
    unittest.main()
