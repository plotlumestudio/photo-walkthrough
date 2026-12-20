"""Decide where to cut a photo down to a narrower frame.

A 16:9 listing photo cut to 9:16 keeps about a third of its width. Cutting the
middle out is fine when the room is centred and wrong when it is not: the
fireplace, the window or the bed ends up half off screen.

So before cropping we look at the photo and pick the slice with the most in it.
The look is cheap: ffmpeg decodes a thumbnail to greyscale, and we score each
column and row by how much detail (edge energy) it holds, with a mild pull
towards the centre so a flat wall does not win by accident. No new dependency,
no model, nothing uploaded.
"""

from __future__ import annotations

import json
import math
import subprocess

# Width the photo is decoded to for scoring. Big enough to tell a fireplace from
# a wall, small enough that the whole analysis is a few milliseconds.
ANALYSIS_WIDTH = 96

# How much the score cares about detail versus staying near the middle. A photo
# with a clear subject should win on detail; a plain photo should not drift off
# to one edge chasing a doorframe.
DETAIL_WEIGHT = 1.0
CENTER_WEIGHT = 0.22
CENTER_SIGMA = 0.36


def _probe(photo):
    """Stored width, height and whether ffmpeg will rotate it while decoding."""
    cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0",
           "-show_entries",
           "stream=width,height:stream_tags=rotate:stream_side_data=rotation",
           "-of", "json", str(photo)]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        return None
    try:
        stream = (json.loads(result.stdout or "{}").get("streams") or [{}])[0]
        width = int(stream.get("width") or 0)
        height = int(stream.get("height") or 0)
    except (ValueError, TypeError, IndexError):
        return None
    if width <= 0 or height <= 0:
        return None
    rotation = 0
    tags = stream.get("tags") or {}
    for key in ("rotate",):
        try:
            rotation = int(float(tags.get(key) or 0))
        except (TypeError, ValueError):
            rotation = 0
    for entry in stream.get("side_data_list") or []:
        if "rotation" in entry:
            try:
                rotation = int(float(entry["rotation"]))
            except (TypeError, ValueError):
                pass
    if abs(rotation) % 180 == 90:
        width, height = height, width
    return width, height


def _gray_plane(photo, width, height):
    """Decode the photo to a small greyscale thumbnail as raw bytes."""
    cmd = ["ffmpeg", "-v", "error", "-i", str(photo),
           "-vf", "scale=%d:%d:flags=area,format=gray" % (width, height),
           "-frames:v", "1", "-f", "rawvideo", "-"]
    result = subprocess.run(cmd, capture_output=True)
    if result.returncode != 0:
        return None
    plane = result.stdout
    if len(plane) < width * height:
        return None
    return plane[:width * height]


def _scores(plane, width, height):
    """Detail energy per column and per row, plus a centre-weighted version."""
    columns = [0.0] * width
    rows = [0.0] * height
    for y in range(height):
        base = y * width
        for x in range(width):
            value = plane[base + x]
            energy = 0
            if 0 < x < width - 1:
                energy += abs(plane[base + x + 1] - plane[base + x - 1])
            if 0 < y < height - 1:
                energy += abs(plane[base + x + width] - plane[base + x - width])
            columns[x] += energy
            rows[y] += energy

    def blend(values):
        total = sum(values) or 1.0
        detail = [value / total for value in values]
        count = len(values)
        prior = []
        for index in range(count):
            position = (index + 0.5) / count
            prior.append(math.exp(-((position - 0.5) / CENTER_SIGMA) ** 2))
        prior_total = sum(prior) or 1.0
        prior = [value / prior_total for value in prior]
        return [DETAIL_WEIGHT * detail[i] + CENTER_WEIGHT * prior[i]
                for i in range(count)]

    return blend(columns), blend(rows)


def _best_start(scores, keep):
    """Where a window of `keep` scores highest, as a fraction of the slack."""
    count = len(scores)
    keep = max(1, min(count, keep))
    if keep >= count:
        return 0.0
    windows = count - keep + 1
    window = sum(scores[:keep])
    best_score, best_start = window, 0
    for start in range(1, windows):
        window += scores[start + keep - 1] - scores[start - 1]
        if window > best_score + 1e-12:
            best_score, best_start = window, start
    # Tie-break towards the centre so a featureless photo is cropped normally.
    if abs(best_score - sum(scores[:keep])) <= 1e-12:
        best_start = (count - keep) // 2
    return best_start / (count - keep)


def kept_fraction(source_w, source_h, target_w, target_h):
    """How much of the width and height survives a fill-the-frame crop."""
    source_aspect = source_w / source_h
    target_aspect = target_w / target_h
    if source_aspect > target_aspect:
        return target_aspect / source_aspect, 1.0
    if source_aspect < target_aspect:
        return 1.0, source_aspect / target_aspect
    return 1.0, 1.0


def crop_offsets(photo, target_w, target_h):
    """Where to put the crop window, as fractions of the slack on each axis.

    Returns {"x": 0..1, "y": 0..1}, or None when the photo cannot be read.
    """
    dims = _probe(photo)
    if dims is None:
        return None
    source_w, source_h = dims
    keep_x, keep_y = kept_fraction(source_w, source_h, target_w, target_h)

    analysis_h = max(2, int(round(source_h * ANALYSIS_WIDTH / source_w)))
    plane = _gray_plane(photo, ANALYSIS_WIDTH, analysis_h)
    if plane is None:
        return None
    column_scores, row_scores = _scores(plane, ANALYSIS_WIDTH, analysis_h)

    x_offset = _best_start(column_scores, int(round(ANALYSIS_WIDTH * keep_x))) if keep_x < 1 else 0.0
    y_offset = _best_start(row_scores, int(round(analysis_h * keep_y))) if keep_y < 1 else 0.0
    return {"x": round(x_offset, 4), "y": round(y_offset, 4)}


def offsets_for(photo, target_w, target_h, mode="smart"):
    """Crop offsets for this photo, or None to crop from the centre."""
    if mode == "center":
        return None
    return crop_offsets(photo, target_w, target_h)
