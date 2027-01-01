"""Dependency and local codec checks for the Windows launcher."""
import sys
from pathlib import Path
import subprocess
from importlib.metadata import version,PackageNotFoundError


def check():
    if sys.version_info[:2]!=(3,12):
        print('Python 3.12 is required for this release.')
        return 2
    for line in Path(__file__).with_name('requirements.txt').read_text('utf-8-sig').splitlines():
        if '==' not in line:
            continue
        name,expected = line.split('==')
        try:
            actual = version(name)
        except PackageNotFoundError:
            print('Missing dependency:',name)
            return 1
        if actual!=expected:
            print('Expected',line,'found',actual)
            return 1
    try:
        import imageio_ffmpeg,av,PySide6.QtMultimedia
        from PySide6.QtGui import QPainterPath
        enc = subprocess.check_output([imageio_ffmpeg.get_ffmpeg_exe(),'-hide_banner','-encoders'],
                                      timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
        if not hasattr(QPainterPath,'trimmed') or not all(v in enc for v in [b'libx264 ',b' aac ']):
            raise RuntimeError('Qt or FFmpeg encoder unavailable')
    except Exception as exc:
        print('Check local installation and FFmpeg:',exc)
        return 2
    return 0


if __name__=='__main__':
    sys.exit(check())

