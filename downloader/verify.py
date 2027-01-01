"""recordings/verify.py の検査を任意のアーカイブに適用する。"""
import json
from array import array
from fractions import Fraction
import subprocess as s
import sys
from pathlib import Path


BIN = Path(__file__).resolve().parents[1] / '.runtime/ffmpeg-8.0.1-essentials_build/bin'


def check(ok, message):
    if not ok:
        raise ValueError(message)


def packets(path, index):
    args = [str(BIN/'ffprobe.exe'), '-v', 'error', '-select_streams', str(index),
            '-show_entries', 'packet=pts_time,dts_time', '-of', 'csv=p=0', str(path)]
    pts = []
    dts = array('d')
    with s.Popen(args, stdout=s.PIPE) as proc:
        try:
            for line in proc.stdout:
                if line.strip():
                    x, y, *_ = line.split(b',')
                    pts.append(float(x))
                    dts.append(float(y))
        finally:
            proc.stdout.close()
        check(proc.wait() == 0, 'パケット取得失敗')
    pts.sort()
    for name, seq in [('PTS', pts), ('DTS', dts)]:
        check(len(seq) > 1, 'パケット不足')
        low, high = float('inf'), 0
        for i in range(1, len(seq)):
            step = seq[i] - seq[i-1]
            check(0 < step < .1, f'{name} 異常 {seq[i]}秒 間隔 {step}')
            low, high = min(low, step), max(high, step)
        print(index, name, len(seq), seq[0], seq[-1], low, high, flush=True)
    return pts[0], pts[-1]


def verify(path, expected, height, fps, full):
    data = json.loads(s.check_output([str(BIN/'ffprobe.exe'), '-v', 'error', '-show_streams',
                      '-show_format', '-of', 'json', str(path)]))
    path.with_suffix('.json').write_text(json.dumps(data, indent=2), encoding='utf8')
    v, = [t for t in data['streams'] if t['codec_type'] == 'video']
    a, = [t for t in data['streams'] if t['codec_type'] == 'audio']
    duration = float(data['format']['duration'])
    print(path.stat().st_size, duration, expected, v['width'], v['height'], v['avg_frame_rate'])
    check(v['codec_name']=='h264' and a['codec_name']=='aac', 'コーデック不一致')
    check(0 < v['height'] <= height and 0 < v['width'] <= 1920 and
          0 < Fraction(v['avg_frame_rate']) <= fps + .01, '解像度またはfps超過')
    check(expected > 0 and abs(duration-expected) < 2, 'YouTubeとの時間差が異常')
    for field in ['start_time', 'duration']:
        check(abs(float(v[field])-float(a[field])) < .5, '映像・音声の時間差が異常')
    for t in v,a:
        start, end = packets(path, t['index'])
        check(abs(start-float(t['start_time'])) < .1 and
              abs(end-start-float(t['duration'])) < .15, '冒頭・終端の時刻異常')
    if full:
        print('全編デコード中', flush=True)
        s.run([str(BIN/'ffmpeg.exe'),'-nostdin','-v','warning','-xerror','-err_detect','explode',
               '-i',str(path),'-map','0:v','-map','0:a','-f','null','-'], check=True)
    print('PASS' if full else 'PASS (全編未検査)')


if __name__ == '__main__':
    _, file, seconds, h, fps, full = sys.argv
    verify(Path(file), float(seconds), int(h), int(fps), full=='1')
