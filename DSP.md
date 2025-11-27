# Audio DSP System Guide

`sml_visualizer` includes a powerful Digital Signal Processing (DSP) engine that allows you to apply real-time audio effects.

## Basic Usage

The DSP system is built around the `DSPChain` class, which processes audio through a series of `Effect` nodes.

```python
from sml_visualizer.core.dsp import DSPChain, ParametricEQ, ConvolutionEffect

# Create a chain
chain = DSPChain()

# Add effects
eq = ParametricEQ()
eq.set_preset("Bass Booster")
chain.add_effect(eq)

# Apply to player
player.play(dsp_chain=chain)
```

## Parametric Equalizer

The `ParametricEQ` is the most versatile effect for shaping tone. It consists of multiple "bands", each targeting a specific frequency.

### Configuration

You can configure bands manually by passing a list of dictionaries:

```python
bands = [
    # Low Shelf / Bass Boost
    {"f": 60, "q": 1.0, "gain_db": 6.0},
    
    # Cut Mids
    {"f": 1000, "q": 2.0, "gain_db": -3.0},
    
    # Boost Highs
    {"f": 8000, "q": 1.0, "gain_db": 4.0}
]

eq = ParametricEQ(bands=bands)
```

- **f**: Frequency in Hz.
- **q**: Quality factor (width of the band). Higher Q = narrower band.
- **gain_db**: Gain in decibels. Positive to boost, negative to cut.

### Presets

The EQ comes with built-in presets for common scenarios:

- **"Bass Booster"**: Enhances low frequencies.
- **"Vocal"**: Boosts presence range (3-5kHz) and cuts mud (200Hz).
- **"Metal"**: "Scooped" mids (boost bass/treble, cut mids).
- **"Flat"**: No change.

```python
eq.set_preset("Metal")
```

## Advanced Effects

### Convolution Reverb (`ConvolutionEffect`)

Applies realistic reverb or cabinet simulation using an Impulse Response (IR) file.

```python
import soundfile as sf
from sml_visualizer.core.dsp import ConvolutionEffect

# Load IR file
ir_data, sr = sf.read("hall_reverb.wav")

# Create effect
reverb = ConvolutionEffect(ir_data)
chain.add_effect(reverb)
```

### Dynamics (`Limiter`, `Compressor`)

Control the dynamic range of the audio.

```python
from sml_visualizer.core.dsp import Limiter, Compressor

# Compressor: Even out volume levels
comp = Compressor(threshold_db=-20.0, ratio=4.0)
chain.add_effect(comp)

# Limiter: Prevent clipping (put this last!)
limiter = Limiter(threshold_db=-1.0)
chain.add_effect(limiter)
```

### Delay / Echo (`Delay`)

Adds a feedback delay line.

```python
from sml_visualizer.core.dsp import Delay

# 500ms delay with 50% feedback
delay = Delay(time_s=0.5, feedback=0.5, mix=0.3)
chain.add_effect(delay)
```

### Pitch Shifter (`PitchShifter`)

Changes the pitch (and speed) of the audio.

```python
from sml_visualizer.core.dsp import PitchShifter

# Shift down 2 semitones
shifter = PitchShifter(semitones=-2.0)
chain.add_effect(shifter)
```
