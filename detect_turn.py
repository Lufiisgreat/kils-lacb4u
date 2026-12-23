#!/usr/bin/env python3
"""Read the turn text in supported Anime Chess screen layouts."""
import os
import re
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
capture = (
    sys.stdin.buffer.read()
    if sys.argv[1:] == ["--stdin"]
    else subprocess.run(
        [str(root / "kwin_bridge.py"), "screenshot"], capture_output=True, check=True, timeout=8
    ).stdout
)
opponent_turn = False
for geometry in ("364x48+641+83", "260x45+45+95", "156x32+145+663"):
    crop = subprocess.run(
        ["magick", "png:-", "-resize", "1646x1029!", "-crop", geometry, "+repage", "-resize", "300%", "-colorspace", "Gray", "-contrast-stretch", "1%x1%", "png:-"],
        input=capture, capture_output=True, check=True, timeout=3,
    ).stdout
    ocr = subprocess.run(
        ["tesseract", "stdin", "stdout", "--psm", "6"], input=crop,
        capture_output=True, env={**os.environ, "TESSDATA_PREFIX": str(root)}, check=True, timeout=3,
    ).stdout.decode(errors="replace")
    if re.search(r"\byour\s+(?:move|turn)\b", ocr, re.I):
        print("your_move")
        break
    if re.search(r"\b(?:opponent|bot)[’']?s\s+(?:move|turn)\b", ocr, re.I):
        opponent_turn = True
    elif geometry == "364x48+641+83" and re.fullmatch(
        r"[\w .-]+[’']s\s+move", ocr.strip(), re.I
    ):
        # The centered turn banner uses the opponent's username in human matches.
        opponent_turn = True
else:
    print("opponent_move" if opponent_turn else "unknown")
