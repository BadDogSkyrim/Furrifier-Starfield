"""Compress a tree of PNG texture sources into DDS, picking the format from the filename suffix.

    python sf_texconv.py "C:\\...\\textures\\actors\\FSFCanine"
    python sf_texconv.py TREE --dry-run
    python sf_texconv.py TREE --color-format BC3_UNORM --force
    python sf_texconv.py TREE --size 1k

    *_color.png      -> BC7_UNORM_SRGB  (change with --color-format)
    *_normal.png     -> BC5_SNORM
    *_ao.png         -> BC4_UNORM
    *_rough.png      -> BC4_UNORM
    *_metal.png      -> BC4_UNORM
    *_mask.png       -> BC4_UNORM
    *_opacity.png, *_transmissive.png, *_height.png, *_id.png -> BC4_UNORM
    *_emissive.png   -> BC1_UNORM_SRGB
    *_derm_color.png -> R8G8B8A8_UNORM_SRGB, one mip (uncompressed; the game insists)

Under a `chargen` or `postblenddetails` folder the face-customization textures are
uncompressed, as all 748 vanilla ones are, and their headers are rewritten to match Bethesda's:

    *_color.png      -> R8G8B8A8_UNORM_SRGB, one mip
    *_normal.png     -> R8G8B8A8_SNORM, one mip, legacy (non-DX10) header
    *_ao/_rough/_metal/_mask.png -> R8_UNORM, one mip, legacy header

A face normal must not be BC5 there: BC5 keeps only X and Y and has the shader rebuild Z, so
any part of the map where x^2+y^2 > 1 loses Z and flattens. Vanilla's signed format stores it.

Suffixes match regardless of case. Each .dds is written next to its .png, which is left alone.
Other PNGs are ignored. A .dds that is already newer than its .png is skipped unless --force,
unless --size asks for dimensions it doesn't have, or unless it was written in a format these
rules no longer choose.

--size caps the longest side of the output at 512, 1k, 2k or 4k. It only ever shrinks: a source
already within the cap is converted at its own size. Aspect ratio is preserved.

Pixel values go through unchanged -- the texture author is responsible for getting them right
for the game. In particular normal maps are NOT green-flipped: Starfield wants DirectX (-Y)
normals, so a Blender (OpenGL) bake must be flipped before it gets here. The one conversion
that does happen is the one the format requires: BC5_SNORM stores unsigned PNG values remapped
to [-1, 1], so a flat 128 becomes 0.

The work is done by Microsoft's texconv (DirectXTex), found via --texconv, the TEXCONV
environment variable, PATH, or a copy under C:\\Modding\\Tools.

Exit code is 1 if any texture failed to convert.
"""

import argparse
import os
import sys

from fsftools.texconv import (  # noqa: F401 -- the library, here for the tools and tests that read it as sf_texconv
    DEFAULT_COLOR_FORMAT,
    SIZES,
    Spec,
    SUFFIX_FORMATS,
    FACE_DIRS,
    FACE_FORMATS,
    DDS_MAGIC,
    VANILLA_FLAGS,
    VANILLA_CAPS,
    VANILLA_DEPTH,
    VANILLA_ALPHA_MODE,
    DDPF_RGB,
    DDPF_BUMPDUDV,
    OFF_FLAGS,
    OFF_HEIGHT,
    OFF_WIDTH,
    OFF_LINEAR,
    OFF_DEPTH,
    OFF_PF_FLAGS,
    OFF_FOURCC,
    OFF_BITCOUNT,
    OFF_RMASK,
    OFF_CAPS,
    OFF_DXGI,
    OFF_ALPHA_MODE,
    DXGI_R8G8B8A8_UNORM_SRGB,
    BATCH,
    shown,
    png_size,
    dds_size,
    DXGI_BY_NAME,
    LEGACY_BITS,
    dds_encoding,
    wanted_encoding,
    capped_size,
    texture_format,
    match_vanilla_header,
    plan,
    convert,
    find_texconv)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('root', help="folder tree to walk")
    ap.add_argument('--color-format', default=DEFAULT_COLOR_FORMAT, metavar='FORMAT',
                    help=f"texconv format for *_color (default {DEFAULT_COLOR_FORMAT}; "
                         f"e.g. BC3_UNORM or BC1_UNORM for Skyrim)")
    ap.add_argument('--size', type=str.lower, choices=list(SIZES), metavar='SIZE',
                    help=f"cap the longest side of the output at {', '.join(SIZES)} "
                         f"(shrinks only; aspect ratio preserved)")
    ap.add_argument('--force', action='store_true',
                    help="convert even when the .dds is newer than the .png")
    ap.add_argument('--dry-run', action='store_true', help="list what would be converted")
    ap.add_argument('--texconv', metavar='PATH', help="texconv.exe to use")
    args = ap.parse_args(argv)

    if not os.path.isdir(args.root):
        print(f"Not a folder: {args.root}", file=sys.stderr)
        return 2
    args.color_format = args.color_format.upper()
    # texconv finds the output name by splitting on backslashes only; a forward-slash path
    # like a/b/x.png with -o lands in <o>\a/b/x.dds. abspath normalises the separators.
    args.root = os.path.abspath(args.root)

    jobs, skipped = plan(args.root, args.color_format, args.force, SIZES.get(args.size))
    for png, reason in skipped:
        if reason != "up to date":
            print(f"  skip  {shown(png)}: {reason}", file=sys.stderr)
    n_current = sum(1 for _, reason in skipped if reason == "up to date")

    if args.dry_run:
        for png, dds, fmt, spec, job_args in jobs:
            extras = list(job_args) + (['vanilla header'] if spec.vanilla_header else [])
            print(f"  {fmt:<20} {shown(png)}{'  ' + ' '.join(extras) if extras else ''}")
        print(f"{len(jobs)} to convert, {n_current} up to date, "
              f"{len(skipped) - n_current} skipped")
        return 0

    if not jobs:
        print(f"Nothing to convert ({n_current} up to date, "
              f"{len(skipped) - n_current} skipped)")
        return 0

    texconv = find_texconv(args.texconv)
    if not texconv:
        print("texconv.exe not found -- pass --texconv or set TEXCONV", file=sys.stderr)
        return 2

    failed = convert(texconv, jobs)
    for png, _, fmt, _, _ in failed:
        print(f"  FAILED {fmt} {shown(png)}", file=sys.stderr)
    print(f"{len(jobs) - len(failed)} converted, {len(failed)} failed, {n_current} up to date, "
          f"{len(skipped) - n_current} skipped")
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
