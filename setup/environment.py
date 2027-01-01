"""Windows private runtime installer and read-only diagnostics."""
import base64
import csv
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / '.runtime'
TOOLS = RUNTIME / 'tools'
PY = TOOLS / 'python.exe'
FF = RUNTIME / 'ffmpeg-8.0.1-essentials_build/bin'
LOCK = json.loads(Path(__file__).with_name('wheels.json').read_text('utf8'))
MODE, LOG = sys.argv[1:]
errors = []


def report(message):
    line = time.strftime('%Y-%m-%d %H:%M:%S ') + message
    print(line, flush=True)
    with open(LOG, 'a', encoding='utf8') as stream:
        print(line, file=stream)


def check(label, action):
    try:
        result = action()
        report(f'[OK] {label} {result or ""}')
    except Exception as exc:
        errors.append(label)
        detail = str(exc) if isinstance(exc, (ValueError, OSError)) else type(exc).__name__
        report(f'[ERROR] {label} {re.sub(r"https?://\S+", "URL", detail)[:350]} → Setup.bat で修復してください。')


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256')


def intact(name, version):
    try:
        dist = metadata.distribution(name)
        # Distribution.files filters out missing files on Python 3.12.
        record = dist.read_text('RECORD')
        if dist.version != version or not record:
            return False
        for part, expected, size in csv.reader(record.splitlines()):
            if not expected or part.endswith('.pyc'):
                continue
            path = Path(dist.locate_file(part))
            if not path.is_file() or path.stat().st_size != int(size):
                return False
            actual = base64.urlsafe_b64encode(digest(path).digest()).rstrip(b'=').decode()
            if expected != 'sha256=' + actual:
                return False
        return True
    except (OSError, metadata.PackageNotFoundError, ValueError, csv.Error):
        return False


def wheel(url, expected):
    cache = RUNTIME / 'cache' / url.split('/')[-1]
    if cache.is_file() and digest(cache).hexdigest() == expected:
        return cache
    temp = cache.with_suffix('.part')
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=45) as response, temp.open('wb') as out:
                while block := response.read(1024*1024):
                    out.write(block)
            if digest(temp).hexdigest() != expected:
                raise ValueError('取得ファイルの SHA256 不一致')
            temp.replace(cache)
            return cache
        except (OSError, ValueError) as exc:
            if attempt == 2:
                raise ValueError(f'{cache.name} 取得失敗 ({type(exc).__name__})。通信とディスク容量を確認してください。') from None
            report('[WARNING] 通信またはファイルのエラー。再試行します。')
            time.sleep(2)


def install():
    pending = []
    missing_records = []
    for i, (name, (version, url, sha)) in enumerate(LOCK.items(), 1):
        report(f'{i}/{len(LOCK)} 確認中 {name} {version}')
        if not intact(name, version):
            report(f'導入準備 {name} (キャッシュまたは PyPI)')
            path = str(wheel(url, sha))
            try:
                record = metadata.distribution(name).read_text('RECORD')
            except metadata.PackageNotFoundError:
                record = None
            (pending if record else missing_records).append(path)
    if missing_records:
        # No usable uninstall manifest (including interrupted first install).
        report('専用環境へ不足ファイルを追加中')
        execute([PY, '-I', '-m', 'pip', '--isolated', '--disable-pip-version-check',
                 'install', '--no-index', '--no-deps', '--ignore-installed',
                 '--no-compile', '--no-warn-script-location', *missing_records], timeout=900)
    if pending:
        report('専用環境へインストール中')
        execute([PY, '-I', '-m', 'pip', '--isolated', '--disable-pip-version-check',
                 'install', '--no-index', '--no-deps', '--force-reinstall',
                 '--no-compile', '--no-warn-script-location', *pending], timeout=900)


def execute(args, timeout=60, **opts):
    p = subprocess.run(args, capture_output=True, text=True, encoding='utf8',
                       errors='replace', timeout=timeout, **opts)
    if p.returncode:
        reason = (p.stderr or p.stdout or f'終了コード {p.returncode}')
        if 'No space left' in reason or 'WinError 112' in reason:
            raise ValueError('空き容量が不足しています。3GB以上空けてください。')
        if 'Permission denied' in reason or 'WinError 5]' in reason:
            raise ValueError('アプリを閉じてフォルダーの書き込み権限を確認してください。')
        raise ValueError(reason[-340:])
    return p.stdout.strip()


def python_info():
    if sys.version_info[:3] != (3, 12, 10) or sys.maxsize <= 2**32 or not PY.samefile(sys.executable):
        raise ValueError('Pythonの種類・場所が異なります')
    return f'{platform.python_version()} x64 {PY} （専用環境を共用、venv不要）'


def package(name, version):
    if not intact(name, version):
        raise ValueError(f'未導入・破損または版違い。必要な版 {version}')
    return version


def tool(name):
    exe = FF / (name + '.exe')
    output = execute([exe, '-version'])
    if 'version 8.0.1' not in output:
        raise ValueError('8.0.1 が必要です')
    return output.splitlines()[0]


def encoder(name):
    if not re.search(r'\s' + name + r'\s', execute([FF/'ffmpeg.exe','-hide_banner','-encoders'])):
        raise ValueError('エンコーダーなし')


def writable(folder):
    while not folder.exists():
        folder = folder.parent
    with tempfile.TemporaryFile(dir=folder) as f:
        f.write(b'check')
        f.flush()


def downloader_version():
    sys.path.insert(0, str(ROOT/'downloader'))
    import jobs
    env = jobs.environment()
    try:
        return execute([PY, '-m', 'yt_dlp', '--ignore-config', '--version'], env=env)
    except ValueError:
        if MODE != 'Install' or not env['PYTHONPATH']:
            raise
        jobs.ACTIVE.replace(RUNTIME / f'previous-{time.time_ns()}.txt')
        report('[WARNING] 更新版を起動できないため同梱設定の版に戻します。')
        return execute([PY, '-m', 'yt_dlp', '--ignore-config', '--version'], env=jobs.environment())


def main():
    check('Python', python_info)
    if MODE == 'Check' and not (RUNTIME/'ready').is_file():
        errors.append('初期設定')
        report('[ERROR] 初期設定が未完了です。Setup.bat を実行してください。')
    if MODE == 'Install' and not errors:
        check('依存パッケージ', install)
    for name, (version, _, _) in LOCK.items():
        check(name, lambda: package(name, version))
    for folder in (ROOT, RUNTIME, ROOT/'logs', ROOT/'recordings', ROOT/'exports', ROOT/'saves'):
        check(f'書き込み {folder.name}', lambda: writable(folder))
    check('依存関係', lambda: execute([PY,'-I','-m','pip','--isolated','check']))
    for name in ('ffmpeg','ffprobe'):
        check(name, lambda: tool(name))
    for codec in ('libx264','aac'):
        check(codec, lambda: encoder(codec))
    check('Deno', lambda: execute([TOOLS/'Scripts/deno.exe','--version']).splitlines()[0])
    check('yt-dlp 使用版', downloader_version)
    check('PyAV', lambda: execute([PY,'-I','-c',
          "import av;print(av.VideoFrame(16,16,'yuv420p').format.name)"]))
    check('プレイヤー依存関係・動画出力', lambda: execute([PY,'-I','player/runtime7.py']))
    for label, folder, statement in [
        ('PySide6 GUI', 'player', 'from PySide6.QtWidgets import QWidget; w=QWidget()'),
        ('プレイヤー', 'player', 'import main; from desktop import DesktopWindow; import tempfile; tmp=tempfile.TemporaryDirectory(); w=DesktopWindow(tmp.name)'),
        ('Downloader', 'downloader', 'from app import Window; w=Window(); w.worker.wait(30000)')]:
        code = ("from PySide6.QtWidgets import QApplication; app=QApplication([]); "
                + statement + "; app.processEvents(); w.close()")
        check(label, lambda: execute([PY,'-s','-c',code], cwd=ROOT/folder))
    if errors:
        report('[ERROR] 未完了 ' + ', '.join(errors))
        sys.exit(1)


if __name__ == '__main__':
    main()
