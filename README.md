# photo-walkthrough

Turn a folder of listing photos into a smooth walkthrough video. One command, no config, no uploads, no API keys.

**No terminal? Use it in your browser: https://plotlume-walkthrough.pages.dev** - drop in a folder of photos, reorder them, pick wide or vertical, and download the MP4. Nothing is uploaded, there is no signup and no account. Everything below is the command line tool, which does the same job with more options.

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
wrote walkthrough.mp4  (17.6s, 8.0 MB)
```

Photos are used in filename order, so number them `01`, `02`, `03` in the order you want them shown. Everything else has a sane default.

## One run, two shapes

A listing video is wide. A reel is tall. You should not have to run the tool twice and remember which flags you used, so `--also` writes the second one in the same run:

```bash
photo-walkthrough ~/villa-photos --also 9:16
```

```
5 photos -> 1920x1080 and 1080x1920
  [1/5] 01-living-room.jpg  pan-right
  ...
wrote walkthrough.mp4  (17.6s, 8.0 MB)
  1080x1920: [1/5] 01-living-room.jpg  pan-right  crop x=0.23
  ...
wrote walkthrough-vertical.mp4  (17.6s, 7.3 MB)
```

The extra file is named after the size: `-vertical` for 9:16, `-square` for 1:1, `-portrait` for 4:5, otherwise the pixel size. `--also` takes any size `--size` does, and repeats: `--also 9:16 --also 1:1` writes three videos from one read of the photos.

![The same five photos as a vertical reel](docs/demo-vertical.gif)

### How the vertical crop is chosen

A 16:9 photo cut to 9:16 keeps about a third of its width, and the middle third is often the wrong third. Crop the centre of a bathroom shot and the sink and the mirror are gone while the shower door fills the frame.

So for a narrow frame the tool looks at the photo before cropping it. ffmpeg decodes a 96 pixel thumbnail, each column and row is scored by how much edge detail it holds, and a mild pull towards the centre stops a flat photo drifting off to one side. The slice with the most in it wins, then ffmpeg clamps it so the window can never leave the photo. No extra dependency, no model, no upload: it is a few milliseconds per photo.

```
--framing auto     the default: the --size video keeps its centre crop, the
                   --also sizes pick the slice with the most detail in it
--framing smart    pick the slice for every output, including the wide one
--framing center   always crop the middle, as 0.1.0 did
```

It is a detail detector, not a face detector. On a photo whose subject is a plain object against a plain wall it will behave like a centre crop, which is what you want.

## Before and after

Five stills in:

![Five sample photos](docs/before.jpg)

One video out:

![The same five photos as a walkthrough video](docs/demo.gif)

That demo is the `examples/photos` folder run with the default settings:

```bash
photo-walkthrough examples/photos -o demo.mp4 --also 9:16
```

The five photos are a montage of different properties, used so the demo can be rebuilt from the repo. They are not one client's villa.

## Options

| Option | Default | What it does |
| --- | --- | --- |
| `-o, --out` | `walkthrough.mp4` | where to write the video |
| `--size` | `16:9` | `16:9`, `9:16`, `1:1`, `4:5`, `4:3`, or `WIDTHxHEIGHT` |
| `--also` | none | also write this size in the same run, e.g. `--also 9:16`; repeatable |
| `--framing` | `auto` | `auto`, `smart` or `center`: where to cut the photo when the frame is narrower than it |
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
# a wide video plus a reel plus a square cut, from one pass over the photos
photo-walkthrough photos/ --also 9:16 --also 1:1

# slower, softer, with music
photo-walkthrough photos/ --music track.mp3 --seconds 5 --fade 1

# force the middle crop everywhere, or force the smart one on the wide video too
photo-walkthrough photos/ --framing center
photo-walkthrough photos/ --framing smart
```

## How it works

Two ffmpeg passes, nothing proprietary:

1. Each photo is scaled to cover the output frame, cropped to the exact aspect, and then a `zoompan` window travels across it for the length of the shot. The photo is read at its own resolution, so a small phone export is not blown up to 4K and cut back down.
2. The clips are joined with `xfade` and encoded once to H.264 with `+faststart`, so the result plays in browsers, on phones and in social apps.

Motion cycles through pan right, pan left, push in, pull out, so a long folder never feels like a loop of the same move.

## What it does not do

- No titles, captions or text overlays. Crossfade is the only transition.
- Photos are cropped to fill the frame, so a narrow video cannot show a wide photo in full. The tool picks the slice with the most detail in it, but it does not know what matters to you: a photo whose subject is a plain object at the edge of the frame can still be cropped away. `--framing center` and `--size` are there when you want to decide yourself.
- iPhone HEIC files are not read by stock ffmpeg. Convert them first, `sips -s format jpeg *.HEIC` on macOS.
- Nothing is uploaded anywhere. The only file that leaves the run is the video you asked for.

## Browser or command line

Both turn listing photos into the same kind of video. Pick whichever fits.

| | [Browser version](https://plotlume-walkthrough.pages.dev) | This tool |
| --- | --- | --- |
| Install | nothing | ffmpeg and Python |
| Photos stay on | your machine | your machine |
| Runs on | any browser with WebCodecs (tested in Chrome; Safari not tested yet) | macOS, Linux, Windows with ffmpeg |
| Music | no | yes, `--music` |
| Scripting, batches, own pipeline | no | yes |
| Output size | up to 1080p | no cap |
| Photos per run | 60 | no cap |
| HEIC | no | no, convert first |

The browser version is a separate implementation: it draws each frame on a canvas and encodes with the browser's own H.264 encoder, so it needs no ffmpeg and no download. The tool here is the one to use for music, larger runs, or anything scripted.

## Licence

The code is MIT, see [LICENSE](LICENSE).

The sample photos in `examples/photos` are a separate matter and are not covered by that licence. Each one is CC0 or CC BY, credited with its licence and the page where that licence is stated in [examples/photos/CREDITS.md](examples/photos/CREDITS.md).
