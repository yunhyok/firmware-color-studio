"""Cross Processing: a Custom Image whose gamma curve goes through one firmware tone table per colour channel.

The cameras build a Cross Processing picture from another Custom Image and its settings (the
three presets use Muted) and then send the common gamma curve through three tone tables, one
for each of R, G and B.  The tables give grey a colour, so these looks need the enhanced
profile format.  docs/cross-processing.md has the firmware addresses; tools/check_cross.py
compares this module with the original code.
"""
from functools import lru_cache, partial
import json

import numpy as np

from . import k3ii_engine, q7_engine
from .engine import PACK_DIRECTORY, SLIDERS
from .gold import _hardware, _interpolate

MODES = ("cross-processing-1", "cross-processing-2", "cross-processing-3")
LABELS = {mode: f"Cross Processing Preset {mode[-1]}" for mode in MODES}
_TONE = ("key", "contrast", "highlight", "shadow")


@lru_cache(maxsize=None)
def _data(directory):
    data = json.loads((directory / "cross-processing.json").read_text(encoding="utf-8"))
    return data["base_mode"], data["presets"], np.array(data["tables"], dtype=np.int64)


def add_modes(engine, directory):
    """Give the engine one mode per preset: its base Custom Image with every setting fixed at the preset's value."""
    base, presets, _ = _data(directory)
    for mode, preset in zip(MODES, presets):
        fixed = {name: preset.get(name, 0) for name in SLIDERS}
        engine.modes[mode] = {**engine.modes[base], "sliders": fixed, "toning": False,
                              "factory_settings": {**fixed, "toning": preset["toning"] or None}}
    return engine


def k3iii_camera(engine, mode, tables, color_space="srgb", toning=0, **settings):
    """K-3 Mark III: `mode` with the tone tables `tables` (three of 0..2) for R, G and B; the hardware's final tables."""
    camera = engine.camera(mode, color_space, toning=toning, **settings)
    common = engine.gamma(mode, **{name: settings[name] for name in _TONE if name in settings})
    channels = _interpolate(_data(PACK_DIRECTORY)[2][list(tables)], common)
    camera.curves = _hardware(channels, color_space)[2].astype(np.float64)
    camera.curve_max = 1023.0
    return camera


def k3ii_camera(engine, mode, tables, color_space="srgb", toning=0, **settings):
    """K-3 II: the same tables and lookup as the K-3 Mark III, on the 256-point curve the firmware expands."""
    camera = engine.camera(mode, color_space, toning=toning, **settings)
    common = engine.gamma(mode, **{name: settings[name] for name in _TONE if name in settings})
    camera.curves = _interpolate(_data(k3ii_engine.PACK_DIRECTORY)[2][list(tables)], common).astype(np.float64)
    return camera


def q7_camera(engine, mode, tables, color_space="srgb", toning=0, **settings):
    """Q7: 4096-entry tables addressed by the common curve's output, in the curves and in the 9 x 9 x 9 table."""
    camera = engine.camera(mode, color_space, toning=toning, **settings)
    lookup = _data(q7_engine.PACK_DIRECTORY)[2][list(tables)]
    basic, nodes = camera.table                 # the nodes hold the common curve's output
    camera.table = (basic, np.stack([lookup[k][nodes[..., k].astype(np.int64)] for k in range(3)], axis=-1).astype(np.float64))
    camera.curves = np.stack([lookup[k][camera.curves[k].astype(np.int64)] for k in range(3)]).astype(np.float64)
    return camera


def _preset(camera, directory, index, engine, settings=None, color_space="srgb", runtime=None):
    base, presets, _ = _data(directory)
    preset = presets[index]
    return camera(engine, base, preset["rgb_tables"], color_space, toning=preset["toning"],
                  **{name: preset[name] for name in SLIDERS if name in preset})


def modes(camera, directory):
    """Custom Image name -> camera builder of each preset, as profiles._CameraPack.enhanced_modes wants them."""
    return {mode: partial(_preset, camera, directory, index) for index, mode in enumerate(MODES)}
