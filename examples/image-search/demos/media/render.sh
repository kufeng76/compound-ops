#!/bin/sh
# Render Demo C casts (made by record_demo.py) to the README GIF and to an
# MP4 clip for social posts. Needs agg (brew install agg), ffmpeg and the
# Menlo font (preinstalled on macOS).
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

# --text-font-family Menlo: the same glyphs on every machine, so the picture
# keeps its size. --idle-time-limit 60: agg caps idle time at 5 s by default,
# which would cut a long hold short (the blocked line holds 6 s in the video).

# README: 16 px glyphs, about 800 px wide; the final frame is held for reading.
agg --theme github-dark --font-size 16 --line-height 1.4 --speed 1 \
    --text-font-family Menlo --idle-time-limit 60 \
    --last-frame-duration 5 "$gif_cast" "$out/demo-c.gif"

# Video: 28 px glyphs, then scaled to exactly 1280x800.
# -ignore_loop 1: convert one pass of the GIF, not an endless loop.
agg --theme github-dark --font-size 28 --line-height 1.4 --speed 1 \
    --text-font-family Menlo --idle-time-limit 60 \
    --last-frame-duration 6 "$video_cast" "$out/demo-c-large.gif"
# -enc_time_base 1:1000: keep the cast's own frame times instead of the
# grid ffmpeg would derive from the GIF's average frame rate.
ffmpeg -y -loglevel error -ignore_loop 1 -i "$out/demo-c-large.gif" \
    -vf "scale=1280:800:force_original_aspect_ratio=decrease:flags=lanczos,pad=1280:800:(ow-iw)/2:(oh-ih)/2,format=yuv420p" \
    -fps_mode vfr -enc_time_base 1:1000 -c:v libx264 -crf 20 -preset slow \
    -movflags +faststart -an "$out/demo-c.mp4"
rm -f "$out/demo-c-large.gif"
