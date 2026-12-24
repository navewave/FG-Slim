# FG-Slim

Shrinks Steam fighting games by trimming what you don't use: story videos, gallery art, unused languages and oversized textures. Fighters, stages, online play and training mode stay.

FG-Slim contains no game files. It changes your own install.

![Game sizes before and after](assets/size-comparison.svg)

## Supported games

Street Fighter V and 6, Ultra Street Fighter IV, Guilty Gear -Strive-, Granblue Fantasy Versus: Rising, Persona 4 Arena Ultimax, Melty Blood: Type Lumina, Under Night In-Birth II, BlazBlue Centralfiction, BlazBlue: Cross Tag Battle, The King of Fighters XV, Fatal Fury: City of the Wolves, SoulCalibur VI, Samurai Shodown, Tekken 7 and Tekken 8.

[STATUS.md](STATUS.md) lists what was tested for each game, and what wasn't.

## Run from source

Needs Windows 10 or later, Python 3 and Rust.

```powershell
python -m pip install pycryptodome numpy pillow
cargo build --release --manifest-path gui-rs/Cargo.toml
Copy-Item gui-rs/target/release/fg-slim-gui.exe FG-Slim.exe
.\FG-Slim.exe
```

- Guilty Gear -Strive- currently also needs [GGST-Slim](https://github.com/navewave/GGST-Slim)'s scripts in a `GGST-Slim` folder inside the game folder.
- Texture options for Tekken 8 and Granblue need `oo2core_9_win64.dll`. It can't be included here, but FG-Slim uses the copy from any Steam game that has one.

## After a game update

Steam may put trimmed files back. FG-Slim notices the update and offers **Slim again**, which repeats your last choices.

## Undo

If you kept a safety copy, use **Undo slimming**. Otherwise, in Steam: Properties → Installed Files → **Verify integrity of game files**.

## Tests

```powershell
python -m unittest discover tests
cargo test --release --manifest-path gui-rs/Cargo.toml
```

Bundled tools are covered by [THIRD-PARTY.md](THIRD-PARTY.md).
