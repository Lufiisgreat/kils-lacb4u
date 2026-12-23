i vibe coded ts in like 3 days


# Kil’s LACB4U

**Local Automated Chess Bot for You**

*Sees your board. Plays chess for you.*

LACB4U reads the chessboard on your screen and uses Stockfish to choose a move. You can let it play the move or follow its suggestions yourself.

> Built on [Chust](https://github.com/Zai-Kun/chust), the original Rust chessboard detection and gameplay project by [Zai (Zai-Kun)](https://github.com/Zai-Kun).

## What it does

- **Auto** plays Stockfish’s chosen move on the game board and shows tactical comments in the overlay.
- **Guide** draws an arrow from the piece to its destination. It calls out tactics such as forks, pins, and forced mates while you make the moves.
- **Move review** rates moves from both sides. Select a move in the dashboard to inspect its board position.
- **Engine settings** offer four strength presets and an optional preference for sound sacrifices close to Stockfish’s best move.

## Set up on KDE Plasma

The desktop app is configured for KDE Plasma on Wayland and the Anime Chess layout in Sober.

1. Install Rust and Cargo, the XDo development library, Python with PySide6 and PyGObject, the Qt 6 KDE LayerShell plugin, ImageMagick, and Tesseract.
2. Install [kwin-mcp](https://github.com/isac322/kwin-mcp) and ensure its CLI is at `~/.local/bin/kwin-mcp-cli`.
3. Clone this repository and build the Rust backend.

   ```sh
   git clone https://github.com/Lufiisgreat/kils-lacb4u.git
   cd kils-lacb4u
   cargo build --release
   ```

4. Place these runtime files relative to the repository root.

   | File | Source |
   | --- | --- |
   | `chess_detection.onnx` | [Zai’s chess piece detection releases](https://github.com/Zai-Kun/2d-chess-pieces-detection/releases) |
   | `eng.traineddata` | [Tesseract English OCR data](https://github.com/tesseract-ocr/tessdata/blob/main/eng.traineddata) |
   | `stockfish/stockfish-linux-x86-64-universal` | [Stockfish downloads](https://stockfishchess.org/download/) |

5. Open the desktop app.

   ```sh
   python3 chust_control.py
   ```

## Start a session

Open a supported board in Sober. In the desktop app, select **Auto** or **Guide**, choose a Stockfish preset, and press **Start**. Approve KDE’s global shortcut prompt to use **Ctrl+Shift+K** to start or stop the selected mode while the app is open. The **Hide HUD** and **Hide history** controls let you control how much of the overlay you see.

If detection stalls, check **Activity** for the latest board or turn reading. Start from the opening when using custom piece colors so the app can track which side owns each piece. If Auto cannot recognize a promotion picker, select the piece in the game to let it resume.

## Credits and license

- [Zai (Zai-Kun)](https://github.com/Zai-Kun) created Chust and the [chess piece detection model](https://github.com/Zai-Kun/2d-chess-pieces-detection).
- [Stockfish](https://stockfishchess.org/) powers move selection and review.
- Chess.com provides the [move classification icons](assets/move-ratings/SOURCE.md).

The upstream Chust project is documented as MIT licensed.
