#!/usr/bin/env bash
# Download Big Buck Bunny once, cut 4 motion-heavy clips, encode to 480p H.264/AAC.
# Idempotent: skips whatever already exists. Output: media/videos/<slug>.mp4
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC_DIR="$ROOT/media/source"
OUT_DIR="$ROOT/media/videos"
URL="https://download.blender.org/peach/bigbuckbunny_movies/big_buck_bunny_480p_h264.mov.zip"
ZIP="$SRC_DIR/big_buck_bunny_480p_h264.mov.zip"
SRC="$SRC_DIR/big_buck_bunny_480p_h264.mov"
mkdir -p "$SRC_DIR" "$OUT_DIR"

if [ ! -f "$SRC" ]; then
  if [ ! -f "$ZIP" ]; then
    echo "downloading $URL"
    curl -fL --retry 3 -o "$ZIP.part" "$URL" && mv "$ZIP.part" "$ZIP"
  fi
  unzip -o -j "$ZIP" -d "$SRC_DIR" >/dev/null
fi
[ -f "$SRC" ] || { echo "source mov not found after unzip" >&2; ls "$SRC_DIR" >&2; exit 1; }

# slug start_seconds duration_seconds  (fast-action parts of the film: chase, apples, fight)
CLIPS=(
  "match-01 195 90"
  "match-02 330 75"
  "match-03 420 100"
  "match-04 500 65"
)
for c in "${CLIPS[@]}"; do
  read -r slug ss dur <<<"$c"
  out="$OUT_DIR/$slug.mp4"
  if [ -s "$out" ]; then echo "skip $slug (exists)"; continue; fi
  echo "encoding $slug (${dur}s from ${ss}s)"
  ffmpeg -hide_banner -loglevel error -y -ss "$ss" -i "$SRC" -t "$dur" \
    -vf "scale=-2:480,fps=25,format=yuv420p" \
    -c:v libx264 -preset veryfast -crf 23 -g 50 -keyint_min 50 -sc_threshold 0 \
    -c:a aac -b:a 128k -ar 44100 -ac 2 -movflags +faststart "$out.tmp.mp4"
  mv "$out.tmp.mp4" "$out"
done
echo "done: $(ls "$OUT_DIR" | tr '\n' ' ')"
