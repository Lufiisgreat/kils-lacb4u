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

## Install on KDE Plasma

The installer targets x86-64 Linux with KDE Plasma on Wayland and the Anime
Chess layout in Sober. Install Rust and Cargo, a C compiler and the XDo
development library, Python with PySide6 and PyGObject, the Qt 6 KDE LayerShell
plugin, ImageMagick, Tesseract, and
[kwin-mcp-cli](https://github.com/isac322/kwin-mcp) at
`~/.local/bin/kwin-mcp-cli`.

```sh
curl -fsSL https://raw.githubusercontent.com/Lufiisgreat/kils-lacb4u/refs/heads/main/install.sh | bash
```

The installer runs as your regular user. It builds the app, downloads the
board model, English OCR data, and Stockfish, and adds **Kil’s LACB4U** to
the app menu. You can also launch it with `~/.local/bin/kils-lacb4u`.
Run the install command again to update.

### Uninstall

Close the app, then run:

```sh
~/.local/bin/kils-lacb4u --uninstall
```

This removes the installed app, its downloaded files, and its launcher.
Settings and logs are kept.

## Start a session

Open a supported board in Sober. In the desktop app, select **Auto** or **Guide**, choose a Stockfish preset, and press **Start**. Approve KDE’s global shortcut prompt to use **Ctrl+Shift+K** to start or stop the selected mode while the app is open. The **Hide HUD** and **Hide history** controls let you control how much of the overlay you see.

If detection stalls, check **Activity** for the latest board or turn reading. Start from the opening when using custom piece colors so the app can track which side owns each piece. If Auto cannot recognize a promotion picker, select the piece in the game to let it resume.

## Credits and license

- [Zai (Zai-Kun)](https://github.com/Zai-Kun) created Chust and the [chess piece detection model](https://github.com/Zai-Kun/2d-chess-pieces-detection).
- [isac322 and the kwin-mcp contributors](https://github.com/isac322/kwin-mcp) built the KWin bridge that provides screen capture and desktop input on KDE Wayland.
- [Stockfish](https://stockfishchess.org/) powers move selection and review.
- Chess.com provides the [move classification icons](assets/move-ratings/SOURCE.md).

The upstream Chust project is documented as MIT licensed.
