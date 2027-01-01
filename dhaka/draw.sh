#!/bin/sh
# draw.sh scene                      build out/dhaka.blend, which holds every view
# draw.sh refined                    the same with the corrections of refine.py and refine_city.py -> out/dhaka_refined.blend
# draw.sh <view> [WxH] [samples]     render one view of it to out/<view>.png (BLEND=out/dhaka_refined.blend for the refined one)
set -e
cd "$(dirname "$0")"
if [ "$1" = scene ]; then
    DHAKA_JOB="{\"root\": \"$PWD\", \"crop\": \"east\"}" blender-cli run scene.py --save out/dhaka.blend --no-backup
    exit
fi
if [ "$1" = refined ]; then
    DHAKA_JOB="{\"root\": \"$PWD\", \"crop\": \"east\", \"refined\": true}" blender-cli run scene.py --save out/dhaka_refined.blend --no-backup
    exit
fi
frame=$(python3 -c 'import json,sys; print([k for k, v in json.load(open("config.json"))["views"].items() if v["crop"] == "east"].index(sys.argv[1]) + 1)' "$1")
blender-cli render --blend "${BLEND:-out/dhaka.blend}" --out "out/$1${4}.png" --frame "$frame" --res "${2:-1600x1000}" --engine cycles --samples "${3:-32}" --timeout 7000
