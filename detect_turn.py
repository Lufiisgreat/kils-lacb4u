#!/usr/bin/env python3
"""Read the turn text in supported Anime Chess screen layouts."""
from io import BytesIO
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
def prepare_crops(capture: bytes):
    boxes = ((641, 83, 364, 48), (45, 95, 260, 45), (145, 663, 156, 32))
    try:
        from PIL import Image, ImageOps
    except ImportError:
        for left, top, width, height in boxes:
            yield subprocess.run(
                ["magick", "png:-", "-resize", "1646x1029!", "-crop",
                 f"{width}x{height}+{left}+{top}", "+repage", "-resize", "300%",
                 "-colorspace", "Gray", "-contrast-stretch", "1%x1%", "png:-"],
                input=capture, capture_output=True, check=True, timeout=3,
            ).stdout
        return

    with Image.open(BytesIO(capture)) as screenshot:
        frame = screenshot.convert("L")
        if frame.size != (1646, 1029):
            frame = frame.resize((1646, 1029), Image.Resampling.BICUBIC)
        for left, top, width, height in boxes:
            crop = frame.crop((left, top, left + width, top + height))
            crop = crop.resize((width * 3, height * 3), Image.Resampling.BICUBIC)
            encoded = BytesIO()
            ImageOps.autocontrast(crop, cutoff=1).save(encoded, format="PNG", compress_level=1)
            yield encoded.getvalue()


opponent_turn = False
for index, crop in enumerate(prepare_crops(capture)):
    ocr = subprocess.run(
        ["tesseract", "stdin", "stdout", "--psm", "6"], input=crop,
        capture_output=True, env={**os.environ, "TESSDATA_PREFIX": str(root)}, check=True, timeout=3,
    ).stdout.decode(errors="replace")
    if re.search(r"\b(?:game over|you (?:win|won|lose|lost)|match ended|(?:opponent|bot) resigned|draw by \w+)\b", ocr, re.I):
        print("match_ended")
        break
    if re.search(r"\byour\s+(?:move|turn)\b", ocr, re.I):
        print("your_move")
        break
    if re.search(r"\b(?:opponent|bot)[’']?s\s+(?:move|turn)\b", ocr, re.I):
        opponent_turn = True
    elif index == 0 and re.fullmatch(
        r"[\w .-]+[’']s\s+move", ocr.strip(), re.I
    ):
        # The centered turn banner uses the opponent's username in human matches.
        opponent_turn = True
else:
    print("opponent_move" if opponent_turn else "unknown")
