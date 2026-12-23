#!/usr/bin/env python3
"""Infer player color from the first file label on the detected board."""
import os
import re
import subprocess
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parent
capture = subprocess.run(
    [str(root / "kwin_bridge.py"), "screenshot"], capture_output=True, check=True, timeout=8
).stdout
with tempfile.NamedTemporaryFile(suffix=".png") as image:
    image.write(capture)
    image.flush()
    env = {**os.environ, "LD_LIBRARY_PATH": str(root / "libs/usr/lib")}
    detected = subprocess.run(
        [str(root / "target/release/chust"), "--pov", "w", "--model-path", str(root / "chess_detection.onnx"), "process", image.name, "--best-chessboard-detection-only", "--print-detections"],
        capture_output=True, text=True, env=env, check=True, timeout=8,
    ).stdout
match = re.search(r"^12:\s*([\d.]+),\s*([\d.]+),\s*([\d.]+),\s*([\d.]+)", detected, re.M)
if not match:
    raise SystemExit("board not detected")
x, y, w, h = map(float, match.groups())
# At the opening the king and queen establish orientation even with custom colors.
opening = re.search(r"^FEN: (\S+)", detected, re.M)
if opening:
    ranks = opening[1].lower().split("/")
    for row, side in (("rnbqkbnr", "w"), ("rnbkqbnr", "b")):
        if ranks == [row, "pppppppp", "8", "8", "8", "8", "pppppppp", row]:
            print(side)
            raise SystemExit
tile = w / 8
geometry = f"{round(tile*.25)}x{round(tile*.23)}+{round(x+tile*.875)}+{round(y+h-tile*.24)}"
crop = subprocess.run(
    ["magick", "png:-", "-crop", geometry, "+repage", "-resize", "1000%", "-colorspace", "Gray", "-contrast-stretch", "1%x1%", "png:-"],
    input=capture, capture_output=True, check=True, timeout=3,
).stdout
ocr = subprocess.run(
    ["tesseract", "stdin", "stdout", "--psm", "10", "-c", "tessedit_char_whitelist=ah"], input=crop,
    capture_output=True, env={**os.environ, "TESSDATA_PREFIX": str(root)}, check=True, timeout=3,
).stdout.decode(errors="replace")
letters = "".join(c.lower() for c in ocr if c.isalpha())
if not letters or letters[0] not in "ah":
    raise SystemExit("could not read bottom-left file label")
print("w" if letters[0] == "a" else "b")
