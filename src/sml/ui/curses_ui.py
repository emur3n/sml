import curses
import threading
import time
import numpy as np
from typing import List, Optional, Callable
from ..core.visualizer import VisualizerConfig
from ..core.backend import PlaybackState


class PlayerUI:
    """
    Full-featured curses-based player UI.
    
    Displays:
    - Media metadata (title, artist, album, duration)
    - Player status and controls
    - Progress/seek bar
    - Visualizer at bottom
    - DSP controls (volume, effects)
    """
    
    def __init__(self, config: VisualizerConfig, player, fps: int = 60, mirror: bool = True):
        self.config = config
        self.player = player
        self.fps = fps
        self.frame_time = 1.0 / fps
        self.mirror = mirror
        self.stdscr = None
        self.running = False
        
        # Visualizer state
        self.current_bars = None
        self.smoothed_bars = None
        self.lock = threading.Lock()
        self.colors_initialized = False
        
        # UI State
        self.show_help = False
        self.dsp_menu_open = False
        self.selected_dsp_item = 0
        
    def _init_colors(self):
        """Initialize color pairs"""
        if not self.colors_initialized and curses.has_colors():
            curses.start_color()
            curses.use_default_colors()
            curses.init_pair(1, curses.COLOR_GREEN, -1)     # Low bars
            curses.init_pair(2, curses.COLOR_YELLOW, -1)    # Mid bars
            curses.init_pair(3, curses.COLOR_RED, -1)       # High bars
            curses.init_pair(4, curses.COLOR_CYAN, -1)      # Info text
            curses.init_pair(5, curses.COLOR_MAGENTA, -1)   # Header
            curses.init_pair(6, curses.COLOR_WHITE, -1)     # Normal
            curses.init_pair(7, curses.COLOR_BLUE, -1)      # Background highlight
            self.colors_initialized = True
    
    def update_bars(self, bars: List[List[int]]):
        """Update visualizer bars (called by player callback)"""
        with self.lock:
            self.current_bars = bars
    
    def _get_color_for_height(self, ratio: float) -> int:
        """Get color based on bar height ratio"""
        if ratio > 0.7: return curses.color_pair(3)  # Red
        elif ratio > 0.4: return curses.color_pair(2)  # Yellow
        else: return curses.color_pair(1)  # Green
    
    def _draw_header(self, stdscr):
        """Draw header with app title"""
        try:
            width = curses.COLS
            title = "♪ SML Audio Player ♪"
            stdscr.addstr(0, (width - len(title)) // 2, title, 
                         curses.color_pair(5) | curses.A_BOLD)
        except: pass
    
    def _draw_metadata(self, stdscr, y_start=2):
        """Draw media metadata"""
        meta = self.player.get_metadata()
        try:
            stdscr.addstr(y_start, 2, "Title:  ", curses.color_pair(4))
            stdscr.addstr(meta.get('title', 'Unknown'))
            
            stdscr.addstr(y_start + 1, 2, "Artist: ", curses.color_pair(4))
            stdscr.addstr(meta.get('artist', 'Unknown'))
            
            stdscr.addstr(y_start + 2, 2, "Album:  ", curses.color_pair(4))
            stdscr.addstr(meta.get('album', 'Unknown'))
        except: pass
        return y_start + 3
    
    def _draw_status(self, stdscr, y_pos):
        """Draw player status and controls"""
        # Status
        state_map = {
            PlaybackState.PLAYING: ("▶ Playing", curses.color_pair(2)),
            PlaybackState.PAUSED: ("⏸ Paused", curses.color_pair(3)),
            PlaybackState.STOPPED: ("⏹ Stopped", curses.color_pair(6)),
        }
        
        status_text, status_color = state_map.get(self.player.backend.state, ("Unknown", curses.color_pair(6)))
        
        try:
            stdscr.addstr(y_pos, 2, "Status: ", curses.color_pair(4))
            stdscr.addstr(status_text, status_color | curses.A_BOLD)
            
            # Volume
            vol_pct = int(self.player.volume * 100)
            stdscr.addstr(y_pos, curses.COLS - 20, f"Volume: {vol_pct:3d}%", curses.color_pair(4))
        except: pass
        return y_pos + 1
    
    def _draw_controls(self, stdscr, y_pos):
        """Draw control hints"""
        controls = "[Space]=Play/Pause  [N]=Next  [P]=Prev  [↑↓]=Volume  [←→]=Seek  [D]=DSP  [Q]=Quit"
        try:
            stdscr.addstr(y_pos, (curses.COLS - len(controls)) // 2, controls, curses.color_pair(4))
        except: pass
        return y_pos + 1
    
    def _draw_progress_bar(self, stdscr, y_pos):
        """Draw progress bar"""
        if self.player.backend.duration <= 0:
            return y_pos
        
        # Get position and duration in seconds from backend
        position = self.player.backend.get_position()
        duration = self.player.backend.duration
        
        try:
            # Progress bar
            bar_width = curses.COLS - 10 # Adjust bar width to screen width
            if bar_width < 20: return y_pos # Ensure minimum width
            
            progress = min(1.0, position / duration) if duration > 0 else 0
            filled_width = int(bar_width * progress)
            
            bar = "█" * filled_width + "░" * (bar_width - filled_width)
            stdscr.addstr(y_pos, 5, bar[:bar_width], curses.color_pair(2))
            
            # Time display
            current_time = f"{int(position // 60):02d}:{int(position % 60):02d}"
            total_time = f"{int(duration // 60):02d}:{int(duration % 60):02d}"
            time_str = f"{current_time} / {total_time}"
            stdscr.addstr(y_pos + 1, (curses.COLS - len(time_str)) // 2, time_str, curses.color_pair(4))
        except: pass
        return y_pos + 2
    
    def _format_time(self, seconds):
        """Format seconds to MM:SS"""
        mins = int(seconds // 60)
        secs = int(seconds % 60)
        return f"{mins:02d}:{secs:02d}"
    
    def _draw_dsp_controls(self, stdscr, y_pos):
        """Draw DSP controls (when enabled)"""
        if not self.dsp_menu_open:
            return y_pos
        
        try:
            stdscr.addstr(y_pos, 2, "─── DSP Controls ───", curses.color_pair(5) | curses.A_BOLD)
            y_pos += 1
            
            # Show active effects
            if self.player.dsp_chain.effects:
                for effect in self.player.dsp_chain.effects:
                    status = "✓" if effect.enabled else "✗"
                    if hasattr(effect, 'gain'):
                        gain_db = int(20 * np.log10(effect.gain)) if effect.gain > 0 else -60
                        stdscr.addstr(y_pos, 4, f"{status} {effect.name}: {gain_db:+3d} dB", curses.color_pair(6))
                    elif hasattr(effect, 'boost_amount'):
                        stdscr.addstr(y_pos, 4, f"{status} {effect.name}: {effect.boost_amount:.1f}x", curses.color_pair(6))
                    else:
                        stdscr.addstr(y_pos, 4, f"{status} {effect.name}", curses.color_pair(6))
                    y_pos += 1
            else:
                stdscr.addstr(y_pos, 4, "No effects active", curses.color_pair(6))
                y_pos += 1
            
            stdscr.addstr(y_pos, 4, "[1]Vol [2]Bass [3]Norm [4]EQ [5]Dly [6]Ptch [7]Cmp [R]Reset [D]Close", curses.color_pair(4))
        except: pass
        return y_pos + 1
    
    def _draw_visualizer(self, stdscr, y_start, height):
        """Draw visualizer bars at bottom"""
        with self.lock:
            if self.current_bars is None:
                return
            bars = [ch.copy() for ch in self.current_bars]
        
        left_channel, right_channel = bars
        
        # Resample to match config.num_bars if needed
        if len(left_channel) != self.config.num_bars:
            # Simple resampling
            left_channel = np.interp(
                np.linspace(0, len(left_channel) - 1, self.config.num_bars),
                np.arange(len(left_channel)),
                left_channel
            ).astype(int).tolist()
            right_channel = np.interp(
                np.linspace(0, len(right_channel) - 1, self.config.num_bars),
                np.arange(len(right_channel)),
                right_channel
            ).astype(int).tolist()
        
        # Smoothing
        if self.smoothed_bars is None or len(self.smoothed_bars[0]) != self.config.num_bars:
            self.smoothed_bars = [left_channel.copy(), right_channel.copy()]
        
        smooth_factor = 0.6
        for i in range(len(left_channel)):
            self.smoothed_bars[0][i] = int(smooth_factor * self.smoothed_bars[0][i] + 
                                          (1 - smooth_factor) * left_channel[i])
            self.smoothed_bars[1][i] = int(smooth_factor * self.smoothed_bars[1][i] + 
                                          (1 - smooth_factor) * right_channel[i])
        
        left_channel = self.smoothed_bars[0]
        right_channel = self.smoothed_bars[1]
        
        # Scale to available height
        max_bar_height = height - 1
        left_heights = [int((v / self.config.max_value) * max_bar_height) for v in left_channel]
        right_heights = [int((v / self.config.max_value) * max_bar_height) for v in right_channel]
        
        # In mirror mode, right channel bars face away from center (reverse order)
        # In no-mirror mode, both channels face the same direction (same order)
        if self.mirror:
            right_heights.reverse()
        
        # Calculate bar positions
        # Make bars fill the entire width like CAVA
        total_bars = len(left_channel) + len(right_channel)
        
        # Use almost the entire terminal width (leave small margins)
        available_width = curses.COLS - 2
        
        # Calculate bar width to fill the entire width
        # Each bar gets an equal portion of the available width
        bar_width = max(1, available_width // total_bars)
        
        # Calculate actual total width used
        total_width_used = bar_width * total_bars
        
        # Center the bars if there's leftover space
        start_x = (curses.COLS - total_width_used) // 2
        
        # Calculate the center position for the divider
        # Place it exactly in the middle of the terminal
        center_x = curses.COLS // 2
        
        # Calculate how many bars fit on each side
        left_bar_count = len(left_channel)
        right_bar_count = len(right_channel)
        
        # Left channel bars end right before the center divider
        left_start_x = center_x - (left_bar_count * bar_width)
        
        # Right channel bars start right after the center divider
        right_start_x = center_x + 1
        
        # Draw bars (centered vertically)
        # In mirror mode, left bars grow right, right bars grow left
        # In no-mirror mode, all bars grow in the same direction (right)
        for i, h in enumerate(left_heights):
            self._draw_bar_centered(stdscr, left_start_x + i * bar_width, y_start, h, bar_width, max_bar_height, height, grow_right=True)
        
        # Center divider
        try:
            for y in range(y_start, y_start + height):
                if y < curses.LINES:
                    stdscr.addstr(y, center_x, "│", curses.color_pair(5))
        except: pass
        
        # Right channel
        for i, h in enumerate(right_heights):
            # In mirror mode, right bars grow left (away from center)
            # In no-mirror mode, right bars also grow right (same as left)
            grow_right = not self.mirror
            self._draw_bar_centered(stdscr, right_start_x + i * bar_width, y_start, h, bar_width, max_bar_height, height, grow_right=grow_right)
        
        # Channel labels
        try:
            stdscr.addstr(y_start + height, left_start_x, "L", curses.color_pair(4) | curses.A_BOLD)
            stdscr.addstr(y_start + height, curses.COLS - 2, "R", curses.color_pair(4) | curses.A_BOLD)
        except: pass
    
    def _draw_bar_centered(self, stdscr, x, y_start, height, bar_width, max_height, total_height, grow_right=True):
        """Draw a single vertical bar centered in the available space with background
        
        Args:
            grow_right: If True, bar grows to the right. If False, grows to the left.
                       This creates the mirror effect where bars face away from center.
        """
        if height < 0: height = 0
        if height > max_height: height = max_height
        
        # Center the bar vertically
        y_center = y_start + total_height // 2
        half_height = height // 2
        
        # Draw background for the entire bar column first
        # Use a dimmed color for background
        bg_char = "░"  # Light shade for background
        for y in range(y_start, y_start + total_height):
            if 0 <= y < curses.LINES:
                if grow_right:
                    if 0 <= x < curses.COLS - bar_width:
                        try:
                            stdscr.addstr(y, x, bg_char * bar_width, curses.color_pair(1) | curses.A_DIM)
                        except: pass
                else:
                    x_left = x - bar_width + 1
                    if 0 <= x_left < curses.COLS:
                        try:
                            stdscr.addstr(y, x_left, bg_char * bar_width, curses.color_pair(1) | curses.A_DIM)
                        except: pass
        
        # Now draw the actual bar on top
        # Use better block characters: ▁▂▃▄▅▆▇█
        bar_char = "█"  # Full block for bars
        
        for i in range(height):
            if i < half_height:
                # Draw upward from center
                y = y_center - i - 1
            else:
                # Draw downward from center
                y = y_center + (i - half_height)
            
            if 0 <= y < curses.LINES:
                ratio = i / max_height if max_height > 0 else 0
                color = self._get_color_for_height(ratio)
                
                # Draw bar in the appropriate direction
                if grow_right:
                    # Normal: grow to the right
                    if 0 <= x < curses.COLS - bar_width:
                        try:
                            stdscr.addstr(y, x, bar_char * bar_width, color)
                        except: pass
                else:
                    # Mirrored: grow to the left
                    x_left = x - bar_width + 1
                    if 0 <= x_left < curses.COLS:
                        try:
                            stdscr.addstr(y, x_left, bar_char * bar_width, color)
                        except: pass

    
    def _draw_bar(self, stdscr, x, y_start, height, bar_width, max_height):
        """Draw a single vertical bar"""
        if height < 0: height = 0
        if height > max_height: height = max_height
        
        # Draw from bottom up
        for i in range(height):
            y = y_start + max_height - i - 1
            if 0 <= y < curses.LINES and 0 <= x < curses.COLS - bar_width:
                ratio = i / max_height if max_height > 0 else 0
                color = self._get_color_for_height(ratio)
                try:
                    stdscr.addstr(y, x, "█" * bar_width, color)
                except: pass
    
    def _handle_key(self, key):
        """Handle keyboard input"""
        if key == ord(' '):
            # Play/pause
            self.player.play_pause()
        elif key == ord('n') or key == ord('N'):
            # Next track
            self.player.next_track()
        elif key == ord('p') or key == ord('P'):
            # Previous track
            self.player.previous_track()
        elif key == curses.KEY_UP:
            # Volume up
            self.player.set_volume(min(1.0, self.player.volume + 0.05))
        elif key == curses.KEY_DOWN:
            # Volume down
            self.player.set_volume(max(0.0, self.player.volume - 0.05))
        elif key == curses.KEY_RIGHT:
            # Seek forward
            self.player.seek(5000)  # 5 seconds
        elif key == curses.KEY_LEFT:
            # Seek backward
            self.player.seek(-5000)
        elif key == ord('d') or key == ord('D'):
            # Toggle DSP menu
            self.dsp_menu_open = not self.dsp_menu_open
        elif key == ord('q') or key == ord('Q'):
            # Quit
            self.running = False
            return False
        elif self.dsp_menu_open:
            # DSP controls
            from ..core.dsp import (
                VolumeEffect, BassBoostEffect, NormalizerEffect, 
                ParametricEQ, Delay, PitchShifter, Compressor
            )
            
            if key == ord('1'):
                # Toggle volume effect
                vol_effect = self.player.dsp_chain.get_effect("Volume")
                if vol_effect:
                    self.player.dsp_chain.remove_effect("Volume")
                else:
                    self.player.dsp_chain.add_effect(VolumeEffect(1.2))
                self.player.update_dsp()
            elif key == ord('2'):
                # Toggle bass boost (Legacy)
                bass_effect = self.player.dsp_chain.get_effect("Bass Boost")
                if bass_effect:
                    self.player.dsp_chain.remove_effect("Bass Boost")
                else:
                    self.player.dsp_chain.add_effect(BassBoostEffect(1.5))
                self.player.update_dsp()
            elif key == ord('3'):
                # Toggle normalizer
                norm_effect = self.player.dsp_chain.get_effect("Normalizer")
                if norm_effect:
                    self.player.dsp_chain.remove_effect("Normalizer")
                else:
                    self.player.dsp_chain.add_effect(NormalizerEffect(0.9))
                self.player.update_dsp()
            elif key == ord('4'):
                # Cycle EQ Presets
                eq = self.player.dsp_chain.get_effect("Parametric EQ")
                presets = ["Flat", "Bass Booster", "Vocal", "Metal"]
                
                if not eq:
                    # Create new EQ starting with Bass Booster
                    eq = ParametricEQ()
                    eq.set_preset("Bass Booster")
                    eq.current_preset_idx = 1 # Hack to track state
                    self.player.dsp_chain.add_effect(eq)
                else:
                    # Cycle to next preset
                    current_idx = getattr(eq, 'current_preset_idx', 0)
                    next_idx = (current_idx + 1) % len(presets)
                    preset_name = presets[next_idx]
                    
                    if preset_name == "Flat":
                        self.player.dsp_chain.remove_effect("Parametric EQ")
                    else:
                        eq.set_preset(preset_name)
                        eq.current_preset_idx = next_idx
                self.player.update_dsp()
            elif key == ord('5'):
                # Toggle Delay (Echo)
                delay = self.player.dsp_chain.get_effect("Delay")
                if delay:
                    self.player.dsp_chain.remove_effect("Delay")
                else:
                    self.player.dsp_chain.add_effect(Delay(time_s=0.5, feedback=0.5, mix=0.4))
                self.player.update_dsp()
            elif key == ord('6'):
                # Toggle Pitch Shift (Slow & Low)
                shifter = self.player.dsp_chain.get_effect("Pitch Shift")
                if shifter:
                    self.player.dsp_chain.remove_effect("Pitch Shift")
                else:
                    self.player.dsp_chain.add_effect(PitchShifter(semitones=-2.0))
                self.player.update_dsp()
            elif key == ord('7'):
                # Toggle Compressor (Radio Style)
                comp = self.player.dsp_chain.get_effect("Compressor")
                if comp:
                    self.player.dsp_chain.remove_effect("Compressor")
                else:
                    self.player.dsp_chain.add_effect(Compressor(threshold_db=-20.0, ratio=4.0, makeup_gain_db=5.0))
                self.player.update_dsp()
            elif key == ord('+') or key == ord('='):
                # Increase volume effect gain
                vol_effect = self.player.dsp_chain.get_effect("Volume")
                if vol_effect:
                    vol_effect.gain = min(2.0, vol_effect.gain + 0.1)
                    self.player.update_dsp()
            elif key == ord('-') or key == ord('_'):
                # Decrease volume effect gain
                vol_effect = self.player.dsp_chain.get_effect("Volume")
                if vol_effect:
                    vol_effect.gain = max(0.1, vol_effect.gain - 0.1)
                    self.player.update_dsp()
            elif key == ord('r') or key == ord('R'):
                # Reset DSP
                self.player.dsp_chain.clear()
                self.player.update_dsp()
        
        return True
    
    def run(self, stdscr):
        """Main UI loop"""
        self.stdscr = stdscr
        self.running = True
        curses.curs_set(0)  # Hide cursor
        stdscr.nodelay(1)   # Non-blocking input
        self._init_colors()
        
        # Wire visualizer callback
        self.player.visualizer_callback = self.update_bars
        
        # Load and play first track
        self.player.load_track(0)
        self.player.play()
        
        try:
            while self.running:
                stdscr.clear()
                height = curses.LINES
                
                # Calculate layout
                y = 0
                y = self._draw_header(stdscr) or 0
                y += 1
                y = self._draw_metadata(stdscr, y)
                y += 1
                y = self._draw_status(stdscr, y)
                y += 1
                y = self._draw_controls(stdscr, y)
                y += 1
                y = self._draw_progress_bar(stdscr, y)
                y += 1
                y = self._draw_dsp_controls(stdscr, y)
                y += 1
                
                # Visualizer at bottom (use remaining space)
                viz_height = height - y - 2
                if viz_height > 5:
                    self._draw_visualizer(stdscr, y, viz_height)
                
                stdscr.refresh()
                
                # Handle input
                try:
                    key = stdscr.getch()
                    if key != -1:
                        if not self._handle_key(key):
                            break
                except: pass
                
                time.sleep(self.frame_time)
        
        except KeyboardInterrupt:
            pass
        finally:
            self.running = False
            self.player.quit()


class CursesVisualizer:
    """Simplified visualizer for capture mode"""
    
    def __init__(self, config: VisualizerConfig, mirror: bool = True, smooth: bool = True):
        self.config = config
        self.mirror = mirror
        self.smooth = smooth
        self.stdscr = None
        self.running = False
        self.current_bars = None
        self.smoothed_bars = None
        self.lock = threading.Lock()
        self.colors_initialized = False

    def _init_colors(self):
        if not self.colors_initialized and curses.has_colors():
            curses.start_color()
            curses.use_default_colors()
            curses.init_pair(1, curses.COLOR_GREEN, -1)
            curses.init_pair(2, curses.COLOR_YELLOW, -1)
            curses.init_pair(3, curses.COLOR_RED, -1)
            curses.init_pair(4, curses.COLOR_CYAN, -1)
            curses.init_pair(5, curses.COLOR_MAGENTA, -1)
            self.colors_initialized = True

    def _get_color_for_height(self, height: float, max_height: float) -> int:
        ratio = height / max_height if max_height > 0 else 0
        if ratio > 0.8: return curses.color_pair(3)
        elif ratio > 0.5: return curses.color_pair(2)
        else: return curses.color_pair(1)

    def update_bars(self, bars: List[List[int]]):
        with self.lock:
            self.current_bars = bars

    def _draw_vertical_bar(self, stdscr, x, y_center, height, bar_width, max_height):
        if height < 0: height = 0
        if height > max_height: height = max_height
        half_height = height // 2
        y_start = y_center - half_height
        y_end = y_center + (height - half_height)
        
        for y in range(y_start, y_end):
            if 0 <= y < curses.LINES - 1 and 0 <= x < curses.COLS - bar_width:
                color = self._get_color_for_height(y - y_start + 1, height)
                try:
                    stdscr.addstr(y, x, "█" * bar_width, color)
                except curses.error:
                    pass

    def _draw_frame(self, stdscr, info_text: str = ""):
        with self.lock:
            if self.current_bars is None: return
            bars = self.current_bars.copy()

        stdscr.clear()
        height, width = stdscr.getmaxyx()
        left_channel = bars[0]
        right_channel = bars[1]
        
        # Smoothing
        if self.smooth:
            if self.smoothed_bars is None:
                self.smoothed_bars = [left_channel.copy(), right_channel.copy()]
            smooth_factor = 0.6
            for i in range(len(left_channel)):
                self.smoothed_bars[0][i] = int(smooth_factor * self.smoothed_bars[0][i] + (1 - smooth_factor) * left_channel[i])
                self.smoothed_bars[1][i] = int(smooth_factor * self.smoothed_bars[1][i] + (1 - smooth_factor) * right_channel[i])
            left_channel = self.smoothed_bars[0]
            right_channel = self.smoothed_bars[1]

        max_bar_height = height - 4
        left_heights = [int((v / self.config.max_value) * max_bar_height) for v in left_channel]
        right_heights = [int((v / self.config.max_value) * max_bar_height) for v in right_channel]
        
        if self.mirror: right_heights.reverse()

        total_bars = len(left_channel) * 2
        bar_width = max(1, (width - 5) // total_bars)
        start_x = (width - (total_bars * bar_width + 1)) // 2
        y_base = height // 2

        # Draw Header
        try:
            stdscr.addstr(0, 2, "♪ Audio Visualizer ♪", curses.color_pair(5) | curses.A_BOLD)
            if info_text:
                stdscr.addstr(0, width - len(info_text) - 2, info_text, curses.color_pair(5))
        except: pass

        # Draw Bars
        for i, h in enumerate(left_heights):
            self._draw_vertical_bar(stdscr, start_x + i * bar_width, y_base, h, bar_width, max_bar_height)
        
        center_x = start_x + len(left_channel) * bar_width
        try:
            stdscr.addstr(y_base, center_x, "│", curses.color_pair(5))
        except: pass

        for i, h in enumerate(right_heights):
            self._draw_vertical_bar(stdscr, center_x + 1 + i * bar_width, y_base, h, bar_width, max_bar_height)

        stdscr.refresh()

    def run(self, stdscr, data_source_func: Callable, info_callback: Optional[Callable] = None):
        self.stdscr = stdscr
        self.running = True
        curses.curs_set(0)
        stdscr.nodelay(1)
        self._init_colors()

        data_thread = threading.Thread(target=data_source_func, daemon=True)
        data_thread.start()

        try:
            while self.running:
                try:
                    key = stdscr.getch()
                    if key == ord("q"): break
                except: pass

                info = info_callback() if info_callback else ""
                self._draw_frame(stdscr, info)
                time.sleep(0.016)
        except KeyboardInterrupt:
            pass
        finally:
            self.running = False
