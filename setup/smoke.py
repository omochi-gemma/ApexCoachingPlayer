"""Optional offline release test. Run with .runtime/tools/python.exe -I setup/smoke.py."""
import os
import sys
import tempfile
import time
from pathlib import Path

root = Path(__file__).resolve().parents[1]
os.chdir(root)
sys.path.insert(0, str(root/'player'))
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from desktop import DesktopWindow, QApplication
from project import read
from dataclasses import replace
from clip_render import render
import av

app = QApplication([])
with tempfile.TemporaryDirectory() as folder:
    w = DesktopWindow(folder)
    w.show()
    assert w.open_project(root/'example/phase7/振り返り.apexcoach')
    assert w.c.state == 'PAUSED'
    w.c.seek(0, False)
    start = time.monotonic()
    while w.c.state != 'PAUSED' and time.monotonic()-start < 10:
        app.processEvents()
        time.sleep(.005)
    w.toggle()
    while w.c.t < 300 and time.monotonic()-start < 15:
        app.processEvents()
        time.sleep(.005)
    w.pause()
    print('playback ms', w.c.t, flush=True)
    assert w.c.t >= 300 and len(w.c.frames) == 3
    w.confirm = lambda: True
    w.close()
    base = root/'example/team'
    p = read(base/'連携.apexcoach')
    p = replace(p, sources=tuple(replace(s, path=str(base/s.relative)) for s in p.sources))
    c = p.clips[0]
    path = Path(folder)/'出力 (試験).mp4'
    frames, pcm = render(p, c, path)
    with av.open(str(path)) as movie:
        assert sum(1 for _ in movie.decode(video=0)) == frames > 0
    with av.open(str(path)) as movie:
        assert abs(sum(f.samples for f in movie.decode(audio=0))-pcm) <= 1024
    print('PASS', frames, pcm)
