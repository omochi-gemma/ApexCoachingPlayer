import argparse
import subprocess
from pathlib import Path
from imageio_ffmpeg import get_ffmpeg_exe

p = argparse.ArgumentParser()
p.add_argument('--seconds', type=int, default=45)
p.add_argument('--size', default='1920x1080')
p.add_argument('--mixed', action='store_true')
p.add_argument('--output', type=Path, default=Path('samples'))
args = p.parse_args()
args.output.mkdir(parents=True, exist_ok=True)
for i, offset in enumerate([0, 7, 13]):
    name = 'ABC'[i]
    fps = 30 if args.mixed and i == 1 else 60
    label = rf"{name}   frame %{{n}}    %{{pts\:flt\:-{offset}}} s"
    vf = (r"drawtext=fontfile='C\:/Windows/Fonts/arial.ttf':"
          f"text='{label}':fontsize=h/16:fontcolor=white:x=(w-tw)/2:y=(h-th)/2")
    audio = [] if args.mixed and i == 2 else [
        '-f','lavfi','-i',f'sine=frequency={330+i*220}:sample_rate=48000','-c:a','aac']
    subprocess.run([get_ffmpeg_exe(),'-loglevel','error','-n','-f','lavfi','-i',
                    f'color=c=0x17304{i}:s={args.size}:r={fps}',*audio,
                    '-vf',vf,'-t',str(args.seconds+offset+i),'-c:v','libx264',
                    '-preset','ultrafast','-g',str(fps),str(args.output / f'検証 {name}.mp4')],check=True)
