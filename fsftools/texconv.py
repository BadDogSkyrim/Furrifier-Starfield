"""Finding Microsoft's texconv.exe."""
import os
import shutil

FALLBACK_TEXCONV = [
    r'C:\Modding\Tools\[Xmh] Tools\Utils\texconv.exe',
    r'C:\Modding\GitTools\xEdit\Edit Scripts\Texconvx64.exe',
]


def find_texconv(given=None):
    """`given` if it's a file; else $TEXCONV, texconv on the PATH, or a known install. None if none."""
    if given:
        return given if os.path.isfile(given) else None
    for candidate in (os.environ.get('TEXCONV'), shutil.which('texconv'), *FALLBACK_TEXCONV):
        if candidate and os.path.isfile(candidate):
            return candidate
    return None
