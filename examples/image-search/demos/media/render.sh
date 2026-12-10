#!/bin/sh
# Render Demo C casts (made by record_demo.py) to the README GIF and to an
# MP4 clip for social posts. Needs agg (brew install agg) and ffmpeg.
#
#   sh demos/media/render.sh demo-c.cast demo-c-video.cast OUT-DIR
#
# OUT-DIR receives demo-c.gif and demo-c.mp4. This script never writes into
# the repository: see "Regenerating the demo GIF" in README.md.
set -eu
gif_cast=$1
video_cast=$2
out=$3
mkdir -p "$out"

# README: 16 px glyphs, about 800 px wide; the final frame is held for reading.
agg --theme github-dark --font-size 16 --line-height 1.4 --speed 1 \
    --idle-time-limit 7 --last-frame-duration 5 "$gif_cast" "$out/demo-c.gif"

# Video: 28 px glyphs, then scaled to exactly 1280x800.
# -ignore_loop 1: convert one pass of the GIF, not an endless loop.
# --idle-time-limit 7: agg caps idle time at 5 s by default, which would cut
# the 6 s hold on the blocked line short.
agg --theme github-dark --font-size 28 --line-height 1.4 --speed 1 \
    --idle-time-limit 7 --last-frame-duration 6 "$video_cast" "$out/demo-c-large.gif"
ffmpeg -y -loglevel error -ignore_loop 1 -i "$out/demo-c-large.gif" \
    -vf "scale=1280:800:force_original_aspect_ratio=decrease:flags=lanczos,pad=1280:800:(ow-iw)/2:(oh-ih)/2,format=yuv420p" \
    -fps_mode vfr -c:v libx264 -crf 20 -preset slow -movflags +faststart \
    -an "$out/demo-c.mp4"
rm -f "$out/demo-c-large.gif"
