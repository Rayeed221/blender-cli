#!/bin/sh
# draw.sh <name> '<job json>' [samples] : build the scene, then render it, both through blender-cli
set -e
cd "$(dirname "$0")"
DHAKA_JOB=$(python3 -c 'import json,sys,os; print(json.dumps({"root": os.getcwd(), **json.loads(sys.argv[1])}))' "$2")
export DHAKA_JOB
blender-cli run scene.py --save "out/$1.blend" --no-backup
blender-cli render --blend "out/$1.blend" --out "out/$1.png" --engine cycles --samples "${3:-48}" --timeout 3000
