# photo-walkthrough

Turn a folder of listing photos into a smooth walkthrough video. One command, no config, no uploads, no API keys.

![A walkthrough video built from five sample photos](docs/demo.gif)

## The problem

Listing photos are flat. A buyer scrolls past ten stills of the same flat and still has no idea how the rooms connect or what the place feels like to stand in. A video fixes that, but editing one by hand costs an afternoon and a subscription.

This makes the video from the photos you already have. Drop them in a folder, run one command, get an MP4 you can put on a listing, a website or a reel.

## Install

You need [ffmpeg](https://ffmpeg.org) and Python 3.8 or newer.

```bash
# macOS
brew install ffmpeg
pipx install git+https://github.com/Plotlumestudio/photo-walkthrough

# Debian or Ubuntu
sudo apt install ffmpeg
pipx install git+https://github.com/Plotlumestudio/photo-walkthrough
```

No pipx? Clone the repo and `pip install .` installs the same `photo-walkthrough` command.

Tested with ffmpeg 8.1 on Linux. Every filter it uses (`zoompan`, `xfade`, `scale`) has been in ffmpeg since 4.3.

## Use

```bash
photo-walkthrough ~/villa-photos
```

```
5 photos -> 1920x1080
  [1/5] 01-living-room.jpg  pan-right
  [2/5] 02-kitchen.jpg  pan-left
  [3/5] 03-dining-room.jpg  zoom-in
  [4/5] 04-bathroom.jpg  zoom-out
  [5/5] 05-pool.jpg  pan-right
wrote walkthrough.mp4  (17.6s, 10.7 MB)
```

Photos are used in filename order, so number them `01`, `02`, `03` in the order you want them shown. Everything else has a sane default.

## Before and after

Five stills in:

![Five sample photos](docs/before.jpg)

One video out:

![The same five photos as a walkthrough video](docs/demo.gif)

That demo is the `examples/photos` folder run with the default settings:

```bash
photo-walkthrough examples/photos -o demo.mp4
```

The five photos are a montage of different properties, used so the demo can be rebuilt from the repo. They are not one client's villa.

## Options

| Option | Default | What it does |
| --- | --- | --- |
| `-o, --out` | `walkthrough.mp4` | where to write the video |
| `--size` | `16:9` | `16:9`, `9:16`, `1:1`, `4:5`, `4:3`, or `WIDTHxHEIGHT` |
| `--seconds` | `4` | seconds each photo stays on screen |
| `--fade` | `0.6` | crossfade length in seconds |
| `--music` | none | audio file, looped to fit and faded out at the end |
| `--motion` | `auto` | `auto`, `pan-right`, `pan-left`, `zoom-in`, `zoom-out` |
| `--zoom` | `1.10` | how far the crop pushes in, 1.0 to 1.5 |
| `--fps` | `30` | frame rate |
| `--crf` | `20` | quality, lower is better and bigger |
| `--preset` | `medium` | x264 speed preset |
| `--keep-temp` | off | keep the per-photo clips for debugging |
| `--dry-run` | off | print the ffmpeg commands without running them |

More examples:

```bash
# vertical, for reels and stories
photo-walkthrough photos/ --size 9:16 -o reel.mp4

# slower, softer, with music
photo-walkthrough photos/ --music track.mp3 --seconds 5 --fade 1

# square, for a website gallery
photo-walkthrough photos/ --size 1:1
```

## How it works

Two ffmpeg passes, nothing proprietary:

1. Each photo is scaled to cover the output frame, cropped to the exact aspect, and then a `zoompan` window travels across it for the length of the shot. The photo is read at its own resolution, so a small phone export is not blown up to 4K and cut back down.
2. The clips are joined with `xfade` and encoded once to H.264 with `+faststart`, so the result plays in browsers, on phones and in social apps.

Motion cycles through pan right, pan left, push in, pull out, so a long folder never feels like a loop of the same move.

## What it does not do

- No titles, captions or text overlays. Crossfade is the only transition.
- Photos are cropped to fill the frame, so a very wide photo in a 9:16 video loses its edges.
- iPhone HEIC files are not read by stock ffmpeg. Convert them first, `sips -s format jpeg *.HEIC` on macOS.
- Nothing is uploaded anywhere. The only file that leaves the run is the video you asked for.

## Licence

The code is MIT, see [LICENSE](LICENSE).

The sample photos in `examples/photos` are a separate matter and are not covered by that licence. Each one is CC0 or CC BY, credited with its licence and the page where that licence is stated in [examples/photos/CREDITS.md](examples/photos/CREDITS.md).
