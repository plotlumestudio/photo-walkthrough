#!/usr/bin/env python3
"""Turn a folder of listing photos into a smooth walkthrough video.

Ken Burns pans and zooms on every photo, crossfades between them, optional
music, one command. Needs Python 3.8+ and ffmpeg. No API keys, no cloud.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import framing

__version__ = "0.2.0"

IMAGE_EXTS = {".jpg", ".jpeg", ".jfif", ".png", ".webp", ".bmp", ".tif", ".tiff"}

SIZE_PRESETS = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
    "4:3": (1440, 1080),
}

# Suffix used for the extra sizes made with --also, so the files land next to
# the main video with names you can tell apart at a glance.
SIZE_LABELS = {
    (1920, 1080): "16x9",
    (1080, 1920): "vertical",
    (1080, 1080): "square",
    (1080, 1350): "portrait",
    (1440, 1080): "4x3",
}

MOTIONS = ("pan-right", "pan-left", "zoom-in", "zoom-out")

# Photos are scaled up before zoompan so the crop window moves by less than a
# pixel of source material per frame; without this the motion visibly judders.
OVERSAMPLE = 2


class WalkthroughError(Exception):
    """Something the user can fix."""


def natural_key(path: Path):
    """Sort 1.jpg, 2.jpg, 10.jpg in human order instead of string order."""
    return [int(part) if part.isdigit() else part.lower()
            for part in re.split(r"(\d+)", path.name)]


def find_photos(folder: Path):
    photos = [p for p in folder.iterdir()
              if p.is_file() and p.suffix.lower() in IMAGE_EXTS and not p.name.startswith(".")]
    photos.sort(key=natural_key)
    return photos


def check_ffmpeg():
    for binary in ("ffmpeg", "ffprobe"):
        if shutil.which(binary) is None:
            raise WalkthroughError(
                "ffmpeg was not found on PATH.\n"
                "  macOS:   brew install ffmpeg\n"
                "  Debian:  sudo apt install ffmpeg\n"
                "  Windows: winget install Gyan.FFmpeg"
            )


def probe_size(path: Path):
    """Width/height of the first video stream, or None if ffmpeg cannot read it."""
    cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0",
           "-show_entries", "stream=width,height", "-of", "json", str(path)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        return None
    try:
        streams = json.loads(result.stdout or "{}").get("streams") or [{}]
        width = int(streams[0].get("width") or 0)
        height = int(streams[0].get("height") or 0)
    except (ValueError, TypeError, IndexError):
        return None
    if width <= 0 or height <= 0:
        return None
    return width, height


def parse_size(value: str):
    value = value.strip()
    if value in SIZE_PRESETS:
        return SIZE_PRESETS[value]
    match = re.fullmatch(r"(\d{2,5})[xX](\d{2,5})", value)
    if not match:
        raise WalkthroughError(
            "Unknown --size %r. Use one of %s or WIDTHxHEIGHT, e.g. 1920x1080."
            % (value, ", ".join(SIZE_PRESETS))
        )
    width, height = int(match.group(1)), int(match.group(2))
    if width % 2 or height % 2:
        raise WalkthroughError("--size must have even numbers, %dx%d does not." % (width, height))
    return width, height


def size_label(width: int, height: int):
    return SIZE_LABELS.get((width, height), "%dx%d" % (width, height))


def extra_output_path(out_path: Path, width: int, height: int):
    """walkthrough.mp4 + 9:16 -> walkthrough-vertical.mp4, next to it."""
    return out_path.with_name("%s-%s%s" % (out_path.stem, size_label(width, height),
                                           out_path.suffix or ".mp4"))


def motion_for(index: int, choice: str):
    if choice == "auto":
        return MOTIONS[index % len(MOTIONS)]
    return choice


def zoompan_expression(motion: str, frames: int, zoom: float):
    """The z/x/y expressions for one photo. `on` counts output frames from 0."""
    progress = "(on/%d)" % max(frames - 1, 1)
    zmax = "%.4f" % zoom
    if motion == "pan-right":
        return zmax, "(iw-iw/zoom)*%s" % progress, "(ih-ih/zoom)/2"
    if motion == "pan-left":
        return zmax, "(iw-iw/zoom)*(1-%s)" % progress, "(ih-ih/zoom)/2"
    if motion == "zoom-in":
        return "1+(%s-1)*%s" % (zmax, progress), "(iw-iw/zoom)/2", "(ih-ih/zoom)/2"
    if motion == "zoom-out":
        return "%s-(%s-1)*%s" % (zmax, zmax, progress), "(iw-iw/zoom)/2", "(ih-ih/zoom)/2"
    raise WalkthroughError("Unknown motion %r" % motion)


def intermediate_size(photo: Path, width: int, height: int):
    """How big to scale the photo before zoompan crops into it.

    Twice the output keeps the pan sub-pixel smooth, but there is no point
    scaling a 1024px phone export up to 4K first, so the oversample is capped
    at the photo's own resolution.
    """
    full = (width * OVERSAMPLE, height * OVERSAMPLE)
    dims = probe_size(photo)
    if dims is None:
        return full
    source_w, source_h = dims
    aspect = width / height
    # Width of the photo after it is cropped to the output aspect ratio, tried
    # both ways round because ffmpeg rotates EXIF-oriented photos for us.
    covers = []
    for w0, h0 in ((source_w, source_h), (source_h, source_w)):
        covers.append(w0 if w0 / h0 <= aspect else h0 * aspect)
    cover_w = max(covers)
    ow = int(min(full[0], max(width, round(cover_w))))
    ow -= ow % 2
    oh = int(round(ow * height / width))
    oh -= oh % 2
    return ow, oh


def crop_expression(ow: int, oh: int, offsets):
    """The crop filter that brings the scaled photo to the output shape.

    Without offsets this is the plain centre crop it has always been. With
    offsets the window slides along the slack in the photo, measured as a
    fraction of it, and ffmpeg clamps it so the window can never leave the frame.
    """
    if offsets is None:
        return "crop=%d:%d," % (ow, oh)
    return ("crop=%d:%d:'min(max(0,iw*%.4f),iw-ow)':'min(max(0,ih*%.4f),ih-oh)',"
            % (ow, oh, offsets["x"], offsets["y"]))


def build_clip(photo: Path, out: Path, width: int, height: int, seconds: float,
               fps: int, motion: str, zoom: float, dry_run: bool, verbose: bool,
               offsets=None):
    frames = max(int(round(seconds * fps)), 2)
    ow, oh = intermediate_size(photo, width, height)
    z, x, y = zoompan_expression(motion, frames, zoom)
    vf = (
        "scale=%d:%d:force_original_aspect_ratio=increase:flags=lanczos,"
        "%s"
        "zoompan=z='%s':x='%s':y='%s':d=%d:s=%dx%d:fps=%d,"
        # Photos are full-range JPEG; convert to TV range so the video does
        # not look washed out in players and social apps.
        "scale=%d:%d:out_range=tv:flags=bicubic,format=yuv420p"
    ) % (ow, oh, crop_expression(ow, oh, offsets), z, x, y, frames,
         width, height, fps, width, height)
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(photo),
        "-vf", vf,
        "-frames:v", str(frames),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
        "-pix_fmt", "yuv420p", "-color_range", "tv",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        str(out),
    ]
    run_ffmpeg(cmd, dry_run, verbose)
    return frames


def run_ffmpeg(cmd, dry_run: bool, verbose: bool):
    if dry_run or verbose:
        print("  " + " ".join(shlex.quote(part) for part in cmd), file=sys.stderr)
    if dry_run:
        return
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        tail = (result.stderr or "").strip().splitlines()[-6:]
        raise WalkthroughError("ffmpeg failed:\n  " + "\n  ".join(tail))


def assemble(clips, out_path: Path, width: int, height: int, seconds: float,
             fade: float, fps: int, crf: int, preset: str, music, dry_run: bool,
             verbose: bool):
    count = len(clips)
    total = count * seconds - (count - 1) * fade

    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    for clip in clips:
        cmd += ["-i", str(clip)]
    music_index = None
    if music is not None:
        music_index = len(clips)
        cmd += ["-stream_loop", "-1", "-i", str(music)]

    filters = []
    if count == 1:
        filters.append("[0:v]null[vout]")
    else:
        last = "[0:v]"
        for index in range(1, count):
            offset = index * (seconds - fade)
            label = "[vx%d]" % index if index < count - 1 else "[vout]"
            filters.append(
                "%s[%d:v]xfade=transition=fade:duration=%.3f:offset=%.3f%s"
                % (last, index, fade, offset, label)
            )
            last = label

    if music_index is not None:
        fade_out = min(2.0, max(total / 2.0, 0.2))
        filters.append(
            "[%d:a]afade=t=in:st=0:d=%.2f,atrim=0:%.3f,asetpts=N/SR/TB,"
            "afade=t=out:st=%.3f:d=%.2f[aout]"
            % (music_index, min(0.6, total / 2.0), total, max(total - fade_out, 0.0), fade_out)
        )

    cmd += ["-filter_complex", ";".join(filters), "-map", "[vout]"]
    if music_index is not None:
        cmd += ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
    cmd += [
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
        "-pix_fmt", "yuv420p", "-color_range", "tv",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-r", str(fps),
        "-movflags", "+faststart", "-t", "%.3f" % total,
        str(out_path),
    ]
    run_ffmpeg(cmd, dry_run, verbose)
    return total


def render(photos, width: int, height: int, out_path: Path, args, say, label=None):
    """Build one video at one size. Called once per size, so --also costs no
    extra code path: same motion, same crossfades, different frame."""
    tag = "" if label is None else "%s: " % label
    if args.framing == "auto":
        # The main video keeps the crop it has always used; the extra sizes are
        # narrow by definition, so they look for the best slice instead.
        mode = "center" if label is None else "smart"
    else:
        mode = args.framing
    temp_dir = Path(tempfile.mkdtemp(prefix="photo-walkthrough-"))
    try:
        clips = []
        for index, photo in enumerate(photos):
            motion = motion_for(index, args.motion)
            offsets = framing.offsets_for(photo, width, height, mode)
            note = ""
            if offsets is not None:
                note = "  crop x=%.2f" % offsets["x"]
                if offsets["y"]:
                    note += " y=%.2f" % offsets["y"]
            clip = temp_dir / ("clip-%03d.mp4" % index)
            say("  %s[%d/%d] %s  %s%s"
                % (tag, index + 1, len(photos), photo.name, motion, note))
            build_clip(photo, clip, width, height, args.seconds, args.fps,
                       motion, args.zoom, args.dry_run, args.verbose, offsets)
            clips.append(clip)

        total = assemble(clips, out_path, width, height, args.seconds, args.fade,
                         args.fps, args.crf, args.preset, args.music_path, args.dry_run,
                         args.verbose)
    finally:
        if args.keep_temp:
            say("temp clips kept in %s" % temp_dir)
        else:
            shutil.rmtree(temp_dir, ignore_errors=True)

    if args.dry_run:
        say("dry run, nothing written")
    else:
        size_mb = out_path.stat().st_size / (1024 * 1024)
        say("wrote %s  (%.1fs, %.1f MB)" % (out_path, total, size_mb))
    return total


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="photo-walkthrough",
        description="Turn a folder of listing photos into a smooth walkthrough video.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""examples:
  photo-walkthrough photos/
  photo-walkthrough photos/ --also 9:16
  photo-walkthrough photos/ -o villa.mp4 --also 9:16 --music track.mp3
  photo-walkthrough photos/ --seconds 5 --fade 1.0 --size 1:1
""",
    )
    parser.add_argument("photos", help="folder of photos, or a single image file")
    parser.add_argument("-o", "--out", default="walkthrough.mp4",
                        help="output file (default: walkthrough.mp4)")
    parser.add_argument("--size", default="16:9",
                        help="16:9 (default), 9:16, 1:1, 4:5, 4:3, or WIDTHxHEIGHT")
    parser.add_argument("--also", action="append", default=[], metavar="SIZE",
                        help="also write this size in the same run, e.g. --also 9:16 "
                             "for a reel next to the wide video; repeatable")
    parser.add_argument("--framing", default="auto", choices=("auto", "smart", "center"),
                        help="auto (default): the --size video keeps its centre crop, "
                             "the --also sizes pick the crop from where the detail is. "
                             "smart or center forces one for every output")
    parser.add_argument("--seconds", type=float, default=4.0,
                        help="seconds each photo stays on screen (default: 4)")
    parser.add_argument("--fade", type=float, default=0.6,
                        help="crossfade length in seconds (default: 0.6)")
    parser.add_argument("--music", help="audio file to lay under the video")
    parser.add_argument("--motion", default="auto", choices=("auto",) + MOTIONS,
                        help="movement per photo; auto cycles all four (default: auto)")
    parser.add_argument("--zoom", type=float, default=1.10,
                        help="how far the crop pushes in, 1.0 to 1.5 (default: 1.10)")
    parser.add_argument("--fps", type=int, default=30, help="frame rate (default: 30)")
    parser.add_argument("--crf", type=int, default=20,
                        help="quality, lower is better and bigger (default: 20)")
    parser.add_argument("--preset", default="medium",
                        help="x264 speed preset (default: medium)")
    parser.add_argument("--keep-temp", action="store_true",
                        help="keep the intermediate clips for debugging")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the ffmpeg commands without running them")
    parser.add_argument("--verbose", action="store_true",
                        help="print every ffmpeg command")
    parser.add_argument("-q", "--quiet", action="store_true", help="no progress output")
    parser.add_argument("--version", action="version", version="%(prog)s " + __version__)
    args = parser.parse_args(argv)

    def say(message):
        if not args.quiet:
            print(message, flush=True)

    try:
        check_ffmpeg()

        source = Path(args.photos).expanduser()
        if source.is_dir():
            photos = find_photos(source)
            if not photos:
                raise WalkthroughError(
                    "No photos found in %s. Supported: %s"
                    % (source, ", ".join(sorted(IMAGE_EXTS)))
                )
        elif source.is_file():
            photos = [source]
        else:
            raise WalkthroughError("%s does not exist." % source)

        width, height = parse_size(args.size)
        if width % 2 or height % 2:
            raise WalkthroughError("Output size must be even, got %dx%d." % (width, height))
        if args.seconds < 0.5:
            raise WalkthroughError("--seconds must be at least 0.5.")
        if args.fade < 0 or args.fade >= args.seconds:
            raise WalkthroughError("--fade must be shorter than --seconds.")
        if not 1.0 <= args.zoom <= 1.5:
            raise WalkthroughError("--zoom must be between 1.0 and 1.5.")

        extra_sizes = []
        for value in args.also:
            extra = parse_size(value)
            if extra == (width, height) or extra in extra_sizes:
                raise WalkthroughError("--also %s is the same size twice." % value)
            extra_sizes.append(extra)

        args.music_path = None
        if args.music:
            args.music_path = Path(args.music).expanduser()
            if not args.music_path.is_file():
                raise WalkthroughError("Music file not found: %s" % args.music_path)

        readable, skipped = [], []
        for photo in photos:
            if probe_size(photo) is None:
                skipped.append(photo)
            else:
                readable.append(photo)
        if not readable:
            raise WalkthroughError("None of the %d files could be read as an image." % len(photos))
        for photo in skipped:
            print("skipping unreadable file: %s" % photo.name, file=sys.stderr)

        out_path = Path(args.out).expanduser()
        if out_path.parent and not out_path.parent.exists():
            out_path.parent.mkdir(parents=True, exist_ok=True)

        say("%d photo%s -> %dx%d%s"
            % (len(readable), "" if len(readable) == 1 else "s", width, height,
               "" if not extra_sizes else " and " + ", ".join(
                   "%dx%d" % size for size in extra_sizes)))

        render(readable, width, height, out_path, args, say)
        for extra_w, extra_h in extra_sizes:
            render(readable, extra_w, extra_h,
                   extra_output_path(out_path, extra_w, extra_h), args, say,
                   label="%dx%d" % (extra_w, extra_h))
        return 0

    except WalkthroughError as error:
        print("error: %s" % error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("cancelled", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
