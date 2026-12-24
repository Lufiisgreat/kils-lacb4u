#!/usr/bin/env python3
"""Infer player color from the corner file labels on the detected board."""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parent

def detect_color(capture: bytes) -> str:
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
        raise ValueError("board not detected")
    x, y, width, height = map(float, match.groups())
    # At the opening the king and queen establish orientation even with custom colors.
    opening = re.search(r"^FEN: (\S+)", detected, re.M)
    if opening:
        ranks = opening[1].lower().split("/")
        for row, side in (("rnbqkbnr", "w"), ("rnbkqbnr", "b")):
            if ranks == [row, "pppppppp", "8", "8", "8", "8", "pppppppp", row]:
                return side
    tile = width / 8
    for last_file in (False, True):
        file_offset = 7 if last_file else 0
        geometry = (
            f"{round(tile * .25)}x{round(tile * .23)}"
            f"+{round(x + tile * (file_offset + .875))}+{round(y + height - tile * .24)}"
        )
        crop = subprocess.run(
            ["magick", "png:-", "-crop", geometry, "+repage", "-resize", "1000%",
             "-colorspace", "Gray", "-contrast-stretch", "1%x1%", "png:-"],
            input=capture, capture_output=True, check=True, timeout=3,
        ).stdout
        ocr = subprocess.run(
            ["tesseract", "stdin", "stdout", "--psm", "10", "-c", "tessedit_char_whitelist=ah"],
            input=crop, capture_output=True, env={**os.environ, "TESSDATA_PREFIX": str(root)},
            check=True, timeout=3,
        ).stdout.decode(errors="replace").strip().lower()
        if ocr in ("a", "h"):
            return "w" if (ocr == "a") != last_file else "b"
    raise ValueError("could not read either bottom file label")


if __name__ == "__main__":
    try:
        capture = (
            sys.stdin.buffer.read() if sys.argv[1:] == ["--stdin"]
            else subprocess.run(
                [str(root / "kwin_bridge.py"), "screenshot"],
                capture_output=True, check=True, timeout=8,
            ).stdout
        )
        print(detect_color(capture))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Could not detect board orientation: {error}") from None
