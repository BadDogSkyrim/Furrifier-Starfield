"""Painting a joined mesh's texture from its parts' (uv_transfer's PAINT stage), and the image and
colour files it reads and writes: numpy and Pillow, no Blender. uv_transfer.py makes the map (in
Blender: write_map) and is the command line; sf_tintbake and FaceGen use this directly."""
import io
import math
import struct
import zlib

import numpy as np


def _uv_linear(src, tgt):
    """Per triangle, the 2x2 map taking source-UV edges to target-UV edges, or None if flat."""
    Es = np.stack([src[:, 1] - src[:, 0], src[:, 2] - src[:, 0]], axis=-1)
    Et = np.stack([tgt[:, 1] - tgt[:, 0], tgt[:, 2] - tgt[:, 0]], axis=-1)
    ok = np.abs(np.linalg.det(Es)) > 1e-14
    A = np.zeros_like(Es)
    A[ok] = Et[ok] @ np.linalg.inv(Es[ok])
    return A, ok


def _rotations(A):
    """The rotation (or reflection) part of each 2x2 map: the nearest orthogonal matrix."""
    U, _S, Vt = np.linalg.svd(A)
    return U @ Vt


def read_map(path):
    with np.load(path) as f:
        return {k: f[k] for k in f.files}


def _pyramid(img):
    """The image and successive half-size copies (2x2 averages), down to 1 pixel."""
    levels = [img]
    while min(levels[-1].shape[:2]) > 1:
        a = levels[-1]
        h, w = a.shape[0] // 2 * 2, a.shape[1] // 2 * 2
        a = a[:h, :w]
        levels.append((a[0::2, 0::2] + a[1::2, 0::2] + a[0::2, 1::2] + a[1::2, 1::2]) / 4)
    return levels


def _bilinear(img, u, v):
    """Sample img (top row first) at UVs (v up), wrapping like a game texture."""
    h, w = img.shape[:2]
    x = np.mod(u, 1.0) * w - 0.5
    y = np.mod(1.0 - v, 1.0) * h - 0.5
    x0, y0 = np.floor(x), np.floor(y)
    fx, fy = (x - x0)[:, None], (y - y0)[:, None]
    x0, y0 = x0.astype(int) % w, y0.astype(int) % h
    x1, y1 = (x0 + 1) % w, (y0 + 1) % h
    return ((img[y0, x0] * (1 - fx) + img[y0, x1] * fx) * (1 - fy)
            + (img[y1, x0] * (1 - fx) + img[y1, x1] * fx) * fy)


def _fit_channels(a, c):
    """Grey -> RGB, RGB -> RGBA (alpha 1), as needed to reach c channels."""
    if a.shape[-1] == c:
        return a
    if a.shape[-1] in (1, 2) and c >= 3:
        a = np.concatenate([a[..., :1]] * 3 + ([a[..., 1:2]] if a.shape[-1] == 2 else []), -1)
    if a.shape[-1] < c:
        a = np.concatenate([a, np.ones(a.shape[:-1] + (c - a.shape[-1],), a.dtype)], -1)
    return a[..., :c]


def paint(m, textures, size=None, normal=False, opengl=False, pad=16, background=None):
    """Paint the joined mesh's texture from one texture per part.

    textures: {part name: image array (rows top first, H x W x C, 0..1) or a flat colour tuple}.
    Returns the image as an array, size x size x C."""
    names = [str(n) for n in m['parts']]
    missing = [n for n in names if n not in textures]
    if missing:
        raise ValueError("no texture given for part(s): " + ", ".join(missing))
    extra = [n for n in textures if n not in names]
    if extra:
        raise ValueError("not a part in this map: " + ", ".join(extra))

    arrays = {n: (t if t.ndim == 3 else t[..., None]).astype(np.float32)
              for n, t in textures.items() if isinstance(t, np.ndarray)}
    if size is None:
        if not arrays:
            raise ValueError("every part is a flat colour: give --size")
        size = max(max(a.shape[:2]) for a in arrays.values())
    c = max([a.shape[-1] for a in arrays.values()]
            + [len(t) for t in textures.values() if not isinstance(t, np.ndarray)])
    if normal:
        c = max(c, 3)
    pyr = {n: _pyramid(_fit_channels(a, c)) for n, a in arrays.items()}
    flat = {n: _fit_channels(np.array(t, np.float32)[None], c)[0]
            for n, t in textures.items() if not isinstance(t, np.ndarray)}

    if background is None:
        background = (0.5, 0.5, 1.0, 1.0) if normal else (0.0, 0.0, 0.0, 1.0)
    out = np.empty((size, size, c), np.float32)
    out[:] = _fit_channels(np.array(background, np.float32)[None], c)[0]
    filled = np.zeros((size, size), bool)

    tgt, src, part = m['tgt_uv'], m['src_uv'], m['part']
    A, ok = _uv_linear(src, tgt)
    R = _rotations(A)
    P = np.empty_like(tgt)
    P[..., 0] = tgt[..., 0] * size
    P[..., 1] = (1.0 - tgt[..., 1]) * size
    green = 1.0 if opengl else -1.0

    for t in range(len(part)):
        (x0, y0), (x1, y1), (x2, y2) = P[t]
        d = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(d) < 1e-12:
            continue
        xa = max(int(math.floor(min(x0, x1, x2) - 0.5)), 0)
        xb = min(int(math.ceil(max(x0, x1, x2) - 0.5)), size - 1)
        ya = max(int(math.floor(min(y0, y1, y2) - 0.5)), 0)
        yb = min(int(math.ceil(max(y0, y1, y2) - 0.5)), size - 1)
        if xa > xb or ya > yb:
            continue
        gy, gx = np.mgrid[ya:yb + 1, xa:xb + 1]
        cx, cy = gx + 0.5, gy + 0.5
        l0 = ((y1 - y2) * (cx - x2) + (x2 - x1) * (cy - y2)) / d
        l1 = ((y2 - y0) * (cx - x2) + (x0 - x2) * (cy - y2)) / d
        l2 = 1.0 - l0 - l1
        inside = (l0 >= -1e-6) & (l1 >= -1e-6) & (l2 >= -1e-6)
        if not inside.any():
            continue
        iy, ix = gy[inside], gx[inside]
        name = names[part[t]]
        if name in flat:
            out[iy, ix] = flat[name]
            filled[iy, ix] = True
            continue
        S = src[t]
        uv = l0[inside, None] * S[0] + l1[inside, None] * S[1] + l2[inside, None] * S[2]
        levels = pyr[name]
        h, w = levels[0].shape[:2]
        src_px = abs((S[1, 0] - S[0, 0]) * (S[2, 1] - S[0, 1])
                     - (S[2, 0] - S[0, 0]) * (S[1, 1] - S[0, 1])) * w * h
        ratio = math.sqrt(src_px / abs(d)) if src_px > 0 else 1.0
        level = min(max(int(math.floor(math.log2(ratio))), 0) if ratio > 1 else 0,
                    len(levels) - 1)
        px = _bilinear(levels[level], uv[:, 0], uv[:, 1])
        if normal and ok[t]:
            nx = px[:, 0] * 2 - 1
            ny = (px[:, 1] * 2 - 1) * green          # in UV space, v up
            r = R[t]
            rx, ry = r[0, 0] * nx + r[0, 1] * ny, r[1, 0] * nx + r[1, 1] * ny
            nz = np.sqrt(np.clip(1 - rx * rx - ry * ry, 0, 1))
            px = px.copy()
            px[:, 0], px[:, 1], px[:, 2] = (rx + 1) / 2, (ry * green + 1) / 2, (nz + 1) / 2
        out[iy, ix] = px
        filled[iy, ix] = True

    _dilate(out, filled, pad)
    return out


def _dilate(out, filled, steps):
    """Extend filled pixels outward `steps` times, each new pixel the mean of its filled
    4-neighbours, so mipmaps don't pull background in at island edges."""
    for _ in range(steps):
        if filled.all():
            return
        acc = np.zeros_like(out)
        cnt = np.zeros(filled.shape, np.float32)
        for sl_to, sl_from in (((slice(1, None), slice(None)), (slice(None, -1), slice(None))),
                               ((slice(None, -1), slice(None)), (slice(1, None), slice(None))),
                               ((slice(None), slice(1, None)), (slice(None), slice(None, -1))),
                               ((slice(None), slice(None, -1)), (slice(None), slice(1, None)))):
            f = filled[sl_from]
            acc[sl_to] += out[sl_from] * f[..., None]
            cnt[sl_to] += f
        new = ~filled & (cnt > 0)
        out[new] = acc[new] / cnt[new][:, None]
        filled |= new


# Pillow decodes the block-compressed DDS formats but not their sRGB twins; the blocks are the
# same, so relabel those in memory.
_SRGB_TO_LINEAR = {29: 28, 72: 71, 75: 74, 78: 77, 91: 87, 93: 88, 99: 98}


def _plain_dds(b: bytes):
    """An uncompressed DDS's top mip as uint8 H x W x C, or None for any other kind. Pillow decodes
    these a byte at a time, which was most of FaceGen's texture loading; the values are Pillow's
    (tests/test_uv_transfer.py compares):
    - DX10 RGBA8 (DXGI 28, 29) and R8 (61);
    - a legacy header's 8-bit red (vanilla's face masks), which Pillow reads as RGB with green and
      blue 0."""
    if len(b) < 128 or b[:4] != b'DDS ':
        return None
    h, w = struct.unpack_from('<II', b, 12)
    pf_flags, fourcc, bits, rmask, gmask, bmask, amask = struct.unpack_from('<I4sIIIII', b, 80)
    if pf_flags & 0x4 and fourcc == b'DX10':
        channels = {28: 4, 29: 4, 61: 1}.get(struct.unpack_from('<I', b, 128)[0])
        if channels is None or len(b) < 148 + h * w * channels:
            return None
        return np.frombuffer(b, np.uint8, h * w * channels, 148).reshape(h, w, channels)
    if pf_flags == 0x40 and bits == 8 and (rmask, gmask, bmask, amask) == (0xFF, 0, 0, 0) \
            and len(b) >= 128 + h * w:
        out = np.zeros((h, w, 3), np.uint8)
        out[..., 0] = np.frombuffer(b, np.uint8, h * w, 128).reshape(h, w)
        return out
    return None


def load_image(path):
    """An image file as float32, rows top first, H x W x C, 0..1."""
    from PIL import Image
    if path.lower().endswith('.dds'):
        b = bytearray(open(path, 'rb').read())
        plain = _plain_dds(b)
        if plain is not None:
            return (plain.astype(np.float64) / 255.0).astype(np.float32)
        if b[84:88] == b'DX10':
            fmt = struct.unpack_from('<I', b, 128)[0]
            if fmt in _SRGB_TO_LINEAR:
                struct.pack_into('<I', b, 128, _SRGB_TO_LINEAR[fmt])
        im = Image.open(io.BytesIO(bytes(b)))
    else:
        im = Image.open(path)
    im.load()
    if im.mode in ('I;16', 'I;16B', 'I;16L', 'I'):
        a = np.asarray(im, np.float64) / 65535.0
    else:
        if im.mode not in ('L', 'LA', 'RGB', 'RGBA'):
            im = im.convert('RGBA' if 'transparency' in im.info else 'RGB')
        a = np.asarray(im, np.float64) / 255.0
    if a.ndim == 2:
        a = a[..., None]
    return a.astype(np.float32)


def _png_chunk(kind, data):
    return (struct.pack('>I', len(data)) + kind + data
            + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff))


def save_image(a, path, bits=8):
    """Write H x W x C (0..1) as PNG: grey, grey+alpha, RGB or RGBA, 8 or 16 bits."""
    a = np.clip(a, 0, 1)
    h, w, c = a.shape
    if bits == 8:
        from PIL import Image
        mode = {1: 'L', 2: 'LA', 3: 'RGB', 4: 'RGBA'}[c]
        px = np.round(a * 255).astype(np.uint8)
        Image.fromarray(px[..., 0] if c == 1 else px, mode).save(path)
        return
    px = np.round(a * 65535).astype('>u2')
    rows = np.concatenate([np.zeros((h, 1), np.uint8), px.reshape(h, -1).view(np.uint8)], axis=1)
    color_type = {1: 0, 2: 4, 3: 2, 4: 6}[c]
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n')
        f.write(_png_chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 16, color_type, 0, 0, 0)))
        f.write(_png_chunk(b'IDAT', zlib.compress(rows.tobytes(), 6)))
        f.write(_png_chunk(b'IEND', b''))


def parse_flat(spec):
    """'#rrggbb', '#rrggbbaa' or '#gg' -> a tuple of 0..1 floats."""
    h = spec.lstrip('#')
    if len(h) not in (2, 6, 8) or any(ch not in '0123456789abcdefABCDEF' for ch in h):
        raise ValueError(f"not a colour: {spec}")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in range(0, len(h), 2))
