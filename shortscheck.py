"""Local batch checker for short-form video exports."""
import argparse
import csv
from dataclasses import dataclass, field, asdict
from fractions import Fraction
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

VIDEO = {'.mp4', '.mov', '.m4v', '.webm', '.mkv'}

@dataclass
class Result:
    file: str
    width: int | None = None
    height: int | None = None
    seconds: float | None = None
    fps: float | None = None
    video_codec: str = ''
    audio_codec: str = ''
    problems: list[str] = field(default_factory=list)
    error: str = ''

    @property
    def status(self):
        return 'ERROR' if self.error else 'REVIEW' if self.problems else 'PASS'

def number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) and n > 0 else None
    except (ValueError, TypeError, OverflowError):
        return None

def frame_rate(*values):
    for value in values:
        try:
            n = number(Fraction(value))
            if n:
                return round(n, 3)
        except (ValueError, TypeError, ZeroDivisionError, OverflowError):
            pass
    return None

def visible_dimensions(stream):
    w, h = stream.get('width'), stream.get('height')
    if not all(isinstance(x, int) and x > 0 for x in (w, h)):
        return None, None
    values = [item.get('rotation') for item in stream.get('side_data_list', [])]
    values.append(stream.get('tags', {}).get('rotate'))
    for value in values:
        try:
            rotation = float(value)
            if not math.isfinite(rotation):
                continue
            if round(rotation) % 180 == 90:
                w, h = h, w
            break
        except (ValueError, TypeError):
            pass
    return w, h

def inspect_metadata(path, meta, max_seconds=60, allow_silent=False):
    out = Result(path.name)
    streams = meta.get('streams', [])
    video = next((s for s in streams if s.get('codec_type') == 'video'
                  and not s.get('disposition', {}).get('attached_pic')), None)
    audio = next((s for s in streams if s.get('codec_type') == 'audio'), {})
    if video is None:
        out.error = 'No playable video stream found.'
        return out
    out.width, out.height = visible_dimensions(video)
    out.seconds = number(meta.get('format', {}).get('duration')) or number(video.get('duration'))
    out.fps = frame_rate(video.get('avg_frame_rate'), video.get('r_frame_rate'))
    out.video_codec = video.get('codec_name', '')
    out.audio_codec = audio.get('codec_name', '')
    if not out.width:
        out.problems.append('Could not read video dimensions.')
    elif abs((out.width / out.height) / (9 / 16) - 1) > .01:
        out.problems.append('Aspect ratio differs from your 9:16 target.')
    elif out.width < 1080 or out.height < 1920:
        out.problems.append('Resolution is below your 1080 x 1920 target.')
    if not out.seconds:
        out.problems.append('Could not read duration.')
    elif out.seconds > max_seconds + .05:
        out.problems.append(f'Duration exceeds your {max_seconds:g}s target.')
    if path.suffix.lower() != '.mp4' or out.video_codec != 'h264':
        out.problems.append('Differs from your MP4 / H.264 export target.')
    if not audio and not allow_silent:
        out.problems.append('No audio track. If intentional, use --allow-silent.')
    elif audio and out.audio_codec != 'aac':
        out.problems.append('Audio codec differs from your AAC export target.')
    return out

def inspect_file(path, args, ffprobe):
    try:
        run = subprocess.run([ffprobe, '-v', 'error', '-show_format', '-show_streams',
                              '-of', 'json', '-i', str(path)],
                             capture_output=True, timeout=25, check=False)
        if run.returncode:
            return Result(path.name, error='FFprobe could not read this file; it may be incomplete or unsupported.')
        return inspect_metadata(path, json.loads(run.stdout), args.max_seconds, args.allow_silent)
    except subprocess.TimeoutExpired:
        return Result(path.name, error='FFprobe timed out.')
    except (OSError, ValueError):
        return Result(path.name, error='Could not read the video metadata.')

def csv_safe(value):
    if isinstance(value, str) and (value.startswith(('\t', '\r', '\n')) or value.lstrip().startswith(('=', '+', '@', '-'))):
        return "'" + value
    return value

def write_report(path, results):
    fields = ['file', 'status', 'width', 'height', 'seconds', 'fps', 'video_codec', 'audio_codec', 'notes']
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8-sig', newline='',
                                         dir=path.parent, prefix='.shortscheck-', delete=False) as fd:
            temp = Path(fd.name)
            writer = csv.DictWriter(fd, fieldnames=fields)
            writer.writeheader()
            for result in results:
                item = asdict(result)
                item['status'] = result.status
                item['notes'] = ' | '.join([x for x in [item.pop('error'), *item.pop('problems')] if x])
                writer.writerow({k: csv_safe(v) for k, v in item.items()})
        temp.replace(path)
    finally:
        if temp and temp.exists():
            temp.unlink()

def files_in(folder):
    return sorted((p for p in folder.iterdir() if p.suffix.lower() in VIDEO and p.is_file() and not p.is_symlink()),
                  key=lambda p:p.name.casefold())

def announce(r):
    print(f'{r.status:6} {r.file}' + (': ' + ' | '.join([r.error] if r.error else r.problems) if (r.error or r.problems) else ''), flush=True)

def watch(folder, args, ffprobe, report):
    previous, checked, results = {}, {}, {}
    print(f'Watching {folder}. Stop with Ctrl+C.', flush=True)
    while True:
        present = {}
        for p in files_in(folder):
            try:
                s = p.stat()
            except FileNotFoundError:
                continue
            present[p] = (s.st_size, s.st_mtime_ns)
        changed = False
        for p in list(results):
            if p not in present:
                results.pop(p)
                checked.pop(p, None)
                changed = True
        for p, signature in present.items():
            if previous.get(p) != signature or checked.get(p) == signature:
                continue
            result = inspect_file(p, args, ffprobe)
            try:
                end = p.stat()
            except FileNotFoundError:
                continue
            if (end.st_size, end.st_mtime_ns) != signature:
                continue
            results[p] = result
            checked[p] = signature
            announce(result)
            changed = True
        if changed:
            try:
                write_report(report, [results[p] for p in sorted(results)])
            except PermissionError as exc:
                print(f'Cannot update {report}: {exc}. Close the CSV and restart watch mode.', file=sys.stderr)
                return 2
        previous = present
        time.sleep(args.interval)

def main(argv=None):
    parser = argparse.ArgumentParser(description='Check Shorts video exports against configurable editing targets. No uploads.')
    parser.add_argument('path', type=Path, help='a video or a folder')
    parser.add_argument('--watch', action='store_true', help='monitor folder while this command stays open')
    parser.add_argument('--interval', type=float, default=5, help='watch polling interval in seconds (default: 5)')
    parser.add_argument('--max-seconds', type=float, default=60, help='your duration target, not a YouTube limit')
    parser.add_argument('--allow-silent', action='store_true', help='do not flag missing audio tracks')
    parser.add_argument('--csv', type=Path, help='report path ending in .csv')
    args = parser.parse_args(argv)
    if not number(args.interval) or not number(args.max_seconds):
        parser.error('interval and duration target must be finite and positive')
    root = args.path.expanduser().resolve()
    if not root.is_dir() and not root.is_file():
        parser.error('video or folder does not exist')
    if args.watch and not root.is_dir():
        parser.error('--watch needs a folder')
    if root.is_file() and root.suffix.lower() not in VIDEO:
        parser.error('supported extensions: ' + ', '.join(sorted(VIDEO)))
    report = (args.csv.expanduser() if args.csv else
              (root if root.is_dir() else root.parent) / 'shortscheck-report.csv').resolve()
    if report.suffix.lower() != '.csv' or not report.parent.is_dir():
        parser.error('report path must end in .csv and its parent folder must exist')
    ffprobe = shutil.which('ffprobe')
    if not ffprobe:
        parser.error('FFprobe is required. Install FFmpeg and put ffprobe on your PATH.')
    try:
        if args.watch:
            return watch(root, args, ffprobe, report)
        paths = files_in(root) if root.is_dir() else [root]
        results = [inspect_file(path, args, ffprobe) for path in paths]
        for result in results:
            announce(result)
        write_report(report, results)
        print(f'{len(results)} video(s) checked. Report: {report}')
        return int(any(r.status != 'PASS' for r in results))
    except KeyboardInterrupt:
        print('\nStopped.')
        return 0
    except OSError as exc:
        print(f'ShortsCheck: {exc}', file=sys.stderr)
        return 2

if __name__ == '__main__':
    sys.exit(main())
