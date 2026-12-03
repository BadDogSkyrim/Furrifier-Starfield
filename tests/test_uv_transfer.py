"""The tests of uv_transfer, moved here from PyNifly's pynifly_tests.py with the script.
Each test keeps its PyNifly name and style (assert TT.is_*)."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import fsftools  # noqa: F401,E402 -- puts pyn and esplib on the path
from pyn.pynifly import NifFile  # noqa: E402,F401

import tt as TT  # noqa: E402

FIXTURES = str(ROOT / 'tests' / 'fixtures' / 'pynifly')
OUT = str(ROOT / 'tests' / 'out')
os.makedirs(OUT, exist_ok=True)


@TT.requires_assets('SF')
def TEST_UV_TRANSFER_IMAGE_IO():
    """uv_transfer reads the textures it's given and writes what it paints.

    Starfield colour textures are sRGB block-compressed DDS, which Pillow refuses outright; the
    blocks are the same as the plain formats, so the reader relabels them. 16-bit PNG output,
    used for normals, is written by hand since Pillow can't write it."""
    import numpy as np
    import uv_transfer as U

    crowd = os.path.join(TT.SF_ASSETS, 'textures', 'actors', 'human', 'crowd')
    color = U.load_image(os.path.join(crowd, 'crowd_af_md1_color.dds'))   # BC1 sRGB
    assert TT.is_eq(color.shape[:2], (1024, 1024), "sRGB colour DDS read")
    assert TT.is_true(0.05 < color[..., :3].mean() < 0.95, f"with real pixels: {color.mean():.3f}")
    ao = U.load_image(os.path.join(crowd, 'crowd_af_md1_ao.dds'))
    assert TT.is_eq(ao.shape, (1024, 1024, 1), "single-channel DDS read as one channel")

    # 16-bit round trip: grey exactly (Pillow reads it at 16 bits), RGB to 8-bit precision.
    os.makedirs(OUT, exist_ok=True)
    ramp = (np.arange(64 * 64, dtype=np.float32) / (64 * 64 - 1)).reshape(64, 64, 1)
    U.save_image(ramp, os.path.join(OUT, r"TEST_UV_TRANSFER_grey16.png"), bits=16)
    back = U.load_image(os.path.join(OUT, r"TEST_UV_TRANSFER_grey16.png"))
    assert TT.is_true(np.abs(back - ramp).max() < 1 / 65535 + 1e-7, "16-bit grey round trip")
    rgb = np.concatenate([ramp, ramp[::-1], ramp[:, ::-1]], axis=-1)
    U.save_image(rgb, os.path.join(OUT, r"TEST_UV_TRANSFER_rgb16.png"), bits=16)
    back = U.load_image(os.path.join(OUT, r"TEST_UV_TRANSFER_rgb16.png"))
    assert TT.is_true(np.abs(back - rgb).max() < 1 / 255 + 1e-6, "16-bit RGB round trip")

    # Flat colours, and every part accounted for.
    assert TT.is_eq(U.parse_flat('#ff8000'), (1.0, 128 / 255, 0.0), "flat colour")
    assert TT.is_eq(U.parse_flat('#80'), (128 / 255,), "flat grey")
    m = {'parts': np.array(['Head', 'Eye']), 'part': np.zeros(0, np.int16),
         'tgt_uv': np.zeros((0, 3, 2)), 'src_uv': np.zeros((0, 3, 2))}
    for textures, why in (({'Head': (1, 1, 1)}, "a part left out"),
                          ({'Head': (1, 1, 1), 'Eye': (1, 1, 1), 'Ear': (1, 1, 1)}, "a stray part")):
        try:
            U.paint(m, textures, size=8)
            assert False, f"{why} must be refused"
        except ValueError:
            pass


def TEST_UV_TRANSFER_CLI_PAINT():
    """`uv_transfer.py paint` paints from the command line even where a `bpy` module imports.

    Bad Dog's Python has a stray `bpy` folder in site-packages, an empty namespace package. The
    script took "bpy imports" to mean "running in Blender" and tried to build a map from the
    Blender selection instead of painting."""
    import subprocess
    import numpy as np
    scripts = str(ROOT)
    sys.path.insert(0, scripts)
    import uv_transfer as U

    work = os.path.abspath(os.path.join(OUT, r"TEST_UV_TRANSFER_CLI"))
    os.makedirs(os.path.join(work, 'bpy'), exist_ok=True)     # the stray namespace package
    mp = os.path.join(work, 'one.uvmap.npz')
    tri = np.array([[[0, 0], [1, 0], [0, 1]]], np.float64)
    U.write_map(mp, {'parts': np.array(['Part']), 'part': np.zeros(1, np.int16),
                     'tgt_uv': tri, 'src_uv': tri, 'target': np.array('Joined')})
    out = os.path.join(work, 'painted.png')
    if os.path.exists(out):
        os.remove(out)

    env = dict(os.environ, PYTHONPATH=work)
    r = subprocess.run([sys.executable, os.path.join(scripts, 'uv_transfer.py'), 'paint',
                        '--map', mp, '--out', out, '--part', 'Part=#ff0000', '--size', '8'],
                       env=env, capture_output=True, text=True)
    assert TT.is_eq(r.returncode, 0, f"paint ran: {r.stderr.strip()[-300:]}")
    img = U.load_image(out)
    assert TT.is_eq(tuple(np.round(img[7, 0, :3], 3)), (1.0, 0.0, 0.0),
                    "the triangle's corner pixel is painted")


def TEST_UV_TRANSFER_UV_HELPERS_AGREE():
    """uv_transfer (inside Blender) and fsftools.uvpaint (painting) each keep a copy of the UV
    helpers: the Blender side can't count on FSFTools being on the path. They must stay the same."""
    import numpy as np
    import uv_transfer as U
    from fsftools import uvpaint
    rng = np.random.default_rng(1)
    src, tgt = rng.random((20, 3, 2)), rng.random((20, 3, 2))
    a, ok = U._uv_linear(src, tgt)
    b, ok2 = uvpaint._uv_linear(src, tgt)
    assert TT.is_true(np.array_equal(a, b) and np.array_equal(ok, ok2), "_uv_linear agrees")
    assert TT.is_true(np.array_equal(U._rotations(a), uvpaint._rotations(b)), "_rotations agrees")


@TT.requires_assets('SF')
def TEST_UV_TRANSFER_PLAIN_DDS_AS_PILLOW():
    """Uncompressed face textures are read with numpy (Pillow decodes them a byte at a time); the
    values must be Pillow's: a DX10 RGBA colour and a legacy 8-bit mask, which Pillow reads as RGB."""
    import io
    import struct
    import numpy as np
    from PIL import Image
    from fsftools import uvpaint
    faces = os.path.join(TT.SF_ASSETS, 'textures', 'actors', 'human', 'faces', 'chargen')
    for name in ('fct_cheeks_mask.dds', 'female_af_md1_sk0_color.dds'):
        path = os.path.join(faces, name)
        b = bytearray(open(path, 'rb').read())
        assert TT.is_true(uvpaint._plain_dds(bytes(b)) is not None, f"{name} takes the numpy path")
        if b[84:88] == b'DX10' and struct.unpack_from('<I', b, 128)[0] in uvpaint._SRGB_TO_LINEAR:
            struct.pack_into('<I', b, 128, uvpaint._SRGB_TO_LINEAR[struct.unpack_from('<I', b, 128)[0]])
        im = Image.open(io.BytesIO(bytes(b)))
        im.load()
        want = np.asarray(im, np.float64) / 255.0
        want = (want[..., None] if want.ndim == 2 else want).astype(np.float32)
        assert TT.is_true(np.array_equal(uvpaint.load_image(path), want), f"{name} as Pillow reads it")
