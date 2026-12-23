#!/usr/bin/env python3
"""Use KWin MCP's CLI as Chust's Wayland screenshot and click commands."""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path


KWIN_CLI = str(Path.home() / ".local/bin/kwin-mcp-cli")


def run_cli(commands: list[str], screenshot: bool = False) -> bytes:
    script = "\n".join(("session_connect keep_screenshots=true", *commands, "session_stop", "quit", ""))
    result = subprocess.run(
        [KWIN_CLI, "--default-live-session"],
        input=script,
        capture_output=True,
        text=True,
        timeout=6,
        check=True,
    )
    if screenshot:
        # KWin may append the reported file size after the PNG path.
        match = re.search(r"^Screenshot saved: ([^\r\n]+?\.png)(?:[ \t]+\([^\r\n]*\))?[ \t]*\r?$", result.stdout, re.M)
        if match:
            path = Path(match.group(1))
            try:
                return path.read_bytes()
            finally:
                path.unlink(missing_ok=True)
                try:
                    path.parent.rmdir()
                except OSError:
                    pass
    elif any(line.startswith("Clicked ") for line in result.stdout.splitlines()):
        return b""
    raise RuntimeError("KWin MCP failed: " + (result.stderr or result.stdout).strip())


def main() -> None:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("screenshot")
    click = commands.add_parser("click")
    click.add_argument("x", type=int)
    click.add_argument("y", type=int)
    args = parser.parse_args()

    if args.action == "screenshot":
        # Re-activate Sober immediately before capture.  The ChatGPT window can
        # become foreground between polling frames, which otherwise hides the
        # board from the detector even though Sober remains open.
        sys.stdout.buffer.write(run_cli(["focus_window app_name=Sober", "screenshot max_edge=0"], screenshot=True))
    else:
        if os.environ.get("CHUST_MODE") == "guide":
            raise RuntimeError("Clicks disabled in Guide mode")
        run_cli([f"mouse_click x={args.x} y={args.y}"])


if __name__ == "__main__":
    main()
