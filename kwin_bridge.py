#!/usr/bin/env python3
"""Use KWin MCP's CLI as Chust's Wayland screenshot and click commands."""

import argparse
import os
import re
from queue import Empty, Queue
import subprocess
import sys
from threading import Thread
from time import monotonic
from pathlib import Path


KWIN_CLI = str(Path.home() / ".local/bin/kwin-mcp-cli")


SCREENSHOT_PATH = re.compile(r"^Screenshot saved: ([^\r\n]+?\.png)(?:[ \t]+\([^)\r\n]+\))?[ \t]*\r?$", re.M)


def read_screenshot(path: Path) -> bytes:
    try:
        return path.read_bytes()
    finally:
        path.unlink(missing_ok=True)


class CaptureSession:
    def __init__(self):
        self.lines = Queue()
        self.process = subprocess.Popen(
            [KWIN_CLI, "--default-live-session"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, env={**os.environ, "PYTHONUNBUFFERED": "1"},
        )
        Thread(target=self.read_output, daemon=True).start()


    def read_output(self):
        try:
            for line in self.process.stdout:
                self.lines.put(line.rstrip("\r\n"))
        finally:
            self.lines.put(None)

    def send(self, commands: str):
        self.process.stdin.write(commands + "\n")
        self.process.stdin.flush()

    def capture(self, *, focus: bool = True) -> bytes:
        if focus:
            self.send("focus_window app_name=Sober")
        # The help header marks the end of this request even if capture fails.
        self.send("screenshot max_edge=0\nhelp screenshot")
        deadline = monotonic() + 6
        screenshot = None
        error = ""
        try:
            while True:
                line = self.lines.get(timeout=max(0, deadline - monotonic()))
                if line is None or line == "screenshot":
                    break
                if line.startswith("Error:"):
                    error = line
                if match := SCREENSHOT_PATH.fullmatch(line):
                    screenshot = read_screenshot(Path(match[1]))
        except Empty as exc:
            raise RuntimeError("KWin screenshot timed out") from exc
        if screenshot is None:
            raise RuntimeError(error or "KWin did not return a screenshot")
        return screenshot

    def close(self):
        try:
            self.send("session_stop\nquit")
            self.process.wait(timeout=1)
        except (OSError, subprocess.TimeoutExpired):
            self.process.kill()
            self.process.wait()
        finally:
            self.process.stdin.close()
            self.process.stdout.close()


def stream_screenshots():
    session = None
    try:
        for _ in sys.stdin.buffer:
            try:
                if session is None:
                    session = CaptureSession()
                    session.send("session_connect keep_screenshots=true")
                screenshot = session.capture()
            except (OSError, RuntimeError) as error:
                print(error, file=sys.stderr)
                if session is not None:
                    session.close()
                    session = None
                screenshot = b""
            sys.stdout.buffer.write(len(screenshot).to_bytes(4, "big"))
            sys.stdout.buffer.write(screenshot)
            sys.stdout.buffer.flush()
    finally:
        if session is not None:
            session.close()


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
        match = SCREENSHOT_PATH.search(result.stdout)
        if match:
            path = Path(match[1])
            try:
                return read_screenshot(path)
            finally:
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
    commands.add_parser("screenshot-stream")
    click = commands.add_parser("click")
    click.add_argument("x", type=int)
    click.add_argument("y", type=int)
    args = parser.parse_args()

    if args.action == "screenshot-stream":
        stream_screenshots()
    elif args.action == "screenshot":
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
