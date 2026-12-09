#!/bin/sh
# Usage: compose-wechat-cover.sh wide.png square.png output.png
# Supply finished compositions. The output is the single uploadable master.
set -eu
[ "$#" -eq 3 ] || { echo "Expected wide.png square.png output.png" >&2; exit 2; }
wide=$1; square=$2; out=$3
dimensions() { magick identify -ping -format '%w %h' "$1"; }
set -- $(dimensions "$wide")
[ "$#" -eq 2 ] && [ $((20 * $1)) -eq $((47 * $2)) ] || { echo "Prepare a 2.35:1 wide cover first." >&2; exit 1; }
set -- $(dimensions "$square")
[ "$#" -eq 2 ] && [ "$1" -eq "$2" ] || { echo "Prepare a separate 1:1 composition first." >&2; exit 1; }
magick -size 1880x1600 xc:white \
  \( "$wide" -resize 1880x800 \) -geometry +0+0 -composite \
  \( "$square" -resize 800x800 \) -geometry +1080+800 -composite \
  -strip "PNG24:$out"
