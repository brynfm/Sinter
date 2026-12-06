"""sRGB -> OKLCH (Ottosson's matrices) for the gradient-hue check; stdlib only."""
from __future__ import annotations

import math


def _srgb_to_linear(value: float) -> float:
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def _cube_root(value: float) -> float:
    """math.cbrt is Python 3.11+; Sinter's floor is 3.10."""
    return math.copysign(abs(value) ** (1 / 3), value)


def srgb_to_oklch(red: float, green: float, blue: float) -> tuple[float, float, float]:
    """sRGB 0..1 -> (lightness 0..1, chroma, hue degrees 0..360). Hue of a grey is 0 (meaningless)."""
    red, green, blue = (_srgb_to_linear(channel) for channel in (red, green, blue))
    long_cone = _cube_root(0.4122214708 * red + 0.5363325363 * green + 0.0514459929 * blue)
    medium_cone = _cube_root(0.2119034982 * red + 0.6806995451 * green + 0.1073969566 * blue)
    short_cone = _cube_root(0.0883024619 * red + 0.2817188376 * green + 0.6299787005 * blue)
    lightness = 0.2104542553 * long_cone + 0.7936177850 * medium_cone - 0.0040720468 * short_cone
    a = 1.9779984951 * long_cone - 2.4285922050 * medium_cone + 0.4505937099 * short_cone
    b = 0.0259040371 * long_cone + 0.7827717662 * medium_cone - 0.8086757660 * short_cone
    chroma = math.hypot(a, b)
    hue = math.degrees(math.atan2(b, a)) % 360 if chroma > 1e-7 else 0.0
    return lightness, chroma, hue
