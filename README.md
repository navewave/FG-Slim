# FG-Slim

Shrinks Steam fighting games by trimming what you don't use: story videos, gallery art, unused languages and oversized textures. Fighters, stages, online play and training mode stay.

FG-Slim contains no game files. It changes your own install.

![Game sizes before and after](assets/size-comparison.svg)

![Size of each game before and after](assets/size-by-game.svg)

## Supported games

Street Fighter V and 6, Ultra Street Fighter IV, Guilty Gear -Strive-, Granblue Fantasy Versus: Rising, Persona 4 Arena Ultimax, Melty Blood: Type Lumina, Under Night In-Birth II, BlazBlue Centralfiction, BlazBlue: Cross Tag Battle, The King of Fighters XV, Fatal Fury: City of the Wolves, SoulCalibur VI, Samurai Shodown, Tekken 7 and Tekken 8.

[STATUS.md](STATUS.md) lists what was tested for each game, and what wasn't.

## How to use it

There's no ready-made download yet. For now, see [Build it yourself](#build-it-yourself).

1. Close the game you want to shrink, then open `FG-Slim.exe`. It finds your Steam games by itself.
2. Answer a few questions about what you use, or pick a game to choose exactly what goes.
3. Check the list and press **Trim**. Nothing changes before that.
4. Play a match. If you're happy, remove the safety copy to get the rest of the space back.

**If some texture options are missing:** Tekken 8 and Granblue need a file called `oo2core_9_win64.dll` for those. It can't be included here, but FG-Slim uses the copy from any Steam game that has one. Everything else works without it.

## After a game update

Steam may put trimmed files back. FG-Slim notices the update and offers **Trim again**, which repeats your last choices.

## Restore

If you kept a safety copy, use **Restore**. Otherwise, in Steam: Properties → Installed Files → **Verify integrity of game files**.

## Build it yourself

You need Windows 10 or later, [Python 3](https://www.python.org/downloads/) and [Rust](https://rustup.rs/). Run these in PowerShell, in the FG-Slim folder:

```powershell
# Install what the game scripts use
python -m pip install pycryptodome numpy pillow

# Build the app and put it next to main.py
cargo build --release --manifest-path gui-rs/Cargo.toml
Copy-Item gui-rs/target/release/fg-slim-gui.exe FG-Slim.exe
```

Then open `FG-Slim.exe`. Keep it in this folder, because it runs the scripts next to it.

To run the tests:

```powershell
python -m unittest discover tests
cargo test --release --manifest-path gui-rs/Cargo.toml
```

Bundled tools are covered by [THIRD-PARTY.md](THIRD-PARTY.md).
