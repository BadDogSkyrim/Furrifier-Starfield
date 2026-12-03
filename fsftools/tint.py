"""Laying tint layers on a face texture, as the chargen face and the Creation Kit's FaceGen do. One
compositor for FaceGen (an NPC's face) and sf_tintbake (crowd-head variants).

Layers go on bottom first, blending in linear space:

- a colour texture is laid on by its own alpha (opaque without one);
- a mask, a layer given a colour, paints the colour through its red. FaceGen gives every
  one-channel layer a colour, its NNAM, so an NNAM of 0 paints black.

Each layer has a strength, a multiplier on its alpha, which is then clipped at opaque: an NPC's
INTV gives it (layer_strength); a crowd variant's layers are all at full strength.
"""
from typing import Iterable, Optional, Sequence, Tuple

import numpy as np

# INTV at which a tint layer is laid on as its texture paints it. Measured on the CK's bake of the
# hyena male preset, derm at INTV 53: strength 0.8406, i.e. 53/63, not 53/64; at 64 (the presets'
# usual) the CK lays the texture on exactly as painted (the 00005999/00003A09 fixtures).
FULL_INTENSITY = 63

_LINEAR = np.where(np.arange(256) / 255.0 <= 0.04045, (np.arange(256) / 255.0) / 12.92,
                   ((np.arange(256) / 255.0 + 0.055) / 1.055) ** 2.4).astype(np.float32)


def layer_strength(intensity: int) -> float:
    """How strongly a tint layer at this INTV goes on: a multiplier on its alpha, which is then
    clipped at opaque. Up to 64, INTV/63 capped at 1 (the CK's bakes above). Past 64 there's no cap:
    vanilla's own bakes fit INTV/64 up to 128 (60 NPCs, 2026-12-01: 88 -> 1.40, 128 -> 2.00)."""
    return min(1.0, intensity / FULL_INTENSITY) if intensity <= 64 else intensity / 64


def srgb_to_linear(a) -> np.ndarray:
    """sRGB 0..1 to linear, exactly: for colours."""
    a = np.asarray(a, np.float32)
    return np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4).astype(np.float32)


def image_to_linear(a: np.ndarray) -> np.ndarray:
    """An image's sRGB 0..1 to linear, through a table of the 256 levels a texture holds: a face's
    worth of pixels per layer, so the power is computed once per level, not per pixel."""
    return _LINEAR[np.rint(np.clip(a, 0, 1) * 255).astype(np.uint8)]


def linear_to_srgb(a) -> np.ndarray:
    a = np.clip(a, 0, 1)
    return np.where(a <= 0.0031308, a * 12.92, 1.055 * np.power(a, 1 / 2.4) - 0.055).astype(np.float32)


def nnam_linear(nnam: bytes) -> Tuple[float, float, float]:
    """An NPC's or AVMD's NNAM colour as linear rgb: its bytes are x, B, G, R, already linear (x
    isn't an alpha)."""
    return nnam[3] / 255, nnam[2] / 255, nnam[1] / 255


def sized(image: np.ndarray, h: int, w: int) -> np.ndarray:
    """The image at h x w, bilinear, as the CK scales a layer to the face."""
    if image.shape[:2] == (h, w):
        return image
    from PIL import Image
    return np.stack([np.asarray(Image.fromarray(image[..., i]).resize((w, h), Image.BILINEAR))
                     for i in range(image.shape[-1])], axis=-1).astype(np.float32)


# A layer: (image H x W x C, 0..1; its colour as linear rgb, or None for a colour texture; strength).
Layer = Tuple[np.ndarray, Optional[Sequence[float]], float]


def lay(base: np.ndarray, layers: Iterable[Layer]) -> np.ndarray:
    """`layers` over `base` (H x W x 3, linear), bottom first. Returns linear."""
    out = base
    h, w = out.shape[:2]
    for image, color, strength in layers:
        image = sized(image, h, w)
        if color is not None:                       # a mask: its colour through its red
            alpha = np.minimum(image[..., :1] * strength, 1.0)
            paint = np.asarray(color, np.float32)
        else:                                       # a colour texture, by its alpha if it has one
            alpha = image[..., 3:4] if image.shape[-1] == 4 else np.ones((h, w, 1), np.float32)
            alpha = np.minimum(alpha * strength, 1.0)
            rgb = image[..., :3] if image.shape[-1] >= 3 else np.repeat(image[..., :1], 3, axis=-1)
            paint = image_to_linear(rgb)
        out = out * (1 - alpha) + paint * alpha
    return out
