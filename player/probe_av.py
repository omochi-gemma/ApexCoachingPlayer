import av
from time import perf_counter
from concurrent.futures import ThreadPoolExecutor
from PySide6.QtGui import QImage

def decode(i):
    with av.open(f'samples/検証 {"ABC"[i]}.mp4') as c:
        offset = (0,7,13)[i]
        c.seek(offset*1000000+2345000)
        times = []
        for f in c.decode(video=0):
            t = round((f.time-offset)*1000)
            if t >= 2333:
                if len(times)//60 == i:
                    b = f.reformat(format='bgra').planes[0]
                    im = QImage(b,f.width,f.height,b.line_size,QImage.Format_RGB32)
                    if len(times)%60==0:
                        im.scaledToWidth(480).save(f'samples/av{i}.png')
                times.append(t)
                if len(times)==180:
                    return times

start = perf_counter()
with ThreadPoolExecutor(3) as pool:
    rows = list(pool.map(decode,range(3)))
print([r[0] for r in rows],max(max(x)-min(x) for x in zip(*rows)),perf_counter()-start)
