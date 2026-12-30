<div align="center">

<img src="docs/assets/logo.svg" width="112" alt="FG-Slim logo">

<h1>FG-Slim</h1>

<a href="https://github.com/navewave/FG-Slim/releases/latest/download/FG-Slim-Windows-Installer.exe"><img src="docs/assets/download-windows.svg" height="48" alt="Download for Windows"></a>
&nbsp;
<a href="https://github.com/navewave/FG-Slim/releases/latest/download/FG-Slim-Linux-SteamDeck-Installer.desktop"><img src="docs/assets/download-linux.svg" height="48" alt="Download for Steam Deck and Linux"></a>

**Make your Steam fighting games smaller by removing the parts you don't use.**

Removes story videos, gallery art, extra languages and oversized textures.<br>
Keeps fighters, stages, online play and training mode.

[Results](#results) · [Games](#supported-games) · [How to use](#how-to-use) · [Restore](#restoring-files) · [FAQ](#faq) · [Build it](#build-it-yourself)

<br>

<img src="docs/assets/screenshots/all-games.png" width="860" alt="FG-Slim's main window: a list of games with their size now and after, and choices for what to keep or remove">

</div>

## Results

With all 16 supported games installed, FG-Slim takes them from **711 GB to 248 GB**.

<p align="center"><img src="docs/assets/size-comparison.svg" width="860" alt="All 16 games together: 711 GB before, 248 GB after, 463 GB freed"></p>

<p align="center"><img src="docs/assets/size-by-game.svg" width="860" alt="Size of each game before and after FG-Slim"></p>

These sizes include optional cuts, such as softer textures and, in some games, no music. Savings depend on your choices. FG-Slim shows the size of each one before you start.

## What it does

- **Your choice** of what goes, for all games at once or one by one.
- **Reversible,** with a safety copy or a new download from Steam.
- **Update detection,** to trim again with your last choices.

<table>
<tr>
<td width="50%" align="center"><img src="docs/assets/screenshots/one-game.png" alt="Choices for one game, Street Fighter 6"><br>1. Choose what to keep</td>
<td width="50%" align="center"><img src="docs/assets/screenshots/review.png" alt="The summary before trimming: what goes from each game and how much space it frees"><br>2. Check the summary</td>
</tr>
<tr>
<td width="50%" align="center"><img src="docs/assets/screenshots/trimming.png" alt="Tekken 8 being trimmed, with the time left and each step"><br>3. Trim</td>
<td width="50%" align="center"><img src="docs/assets/screenshots/restore.png" alt="The Restore page, with games that were trimmed"><br>4. Restore if needed</td>
</tr>
</table>

<sub>Screenshots show an example library.</sub>

## Supported games

| Series or studio | Games |
|---|---|
| **Street Fighter** | Ultra Street Fighter IV, Street Fighter V, Street Fighter 6 |
| **Tekken** | Tekken 7, Tekken 8 |
| **Arc System Works** | Guilty Gear -Strive-, Granblue Fantasy Versus: Rising, BlazBlue Centralfiction, BlazBlue: Cross Tag Battle, Persona 4 Arena Ultimax |
| **SNK** | The King of Fighters XV, Fatal Fury: City of the Wolves, Samurai Shodown |
| **French-Bread** | Melty Blood: Type Lumina, Under Night In-Birth II Sys:Celes |
| **Bandai Namco** | SoulCalibur VI |

[STATUS.md](docs/STATUS.md) lists what is removed from each game, and any quirks.

## How to use

Requires Windows 10 or later, or a Steam Deck or 64-bit Linux PC.

1. **Download FG-Slim** and install it, or extract the portable version:

   | | Installer | Portable |
   |---|---|---|
   | **Windows** | [Download](https://github.com/navewave/FG-Slim/releases/latest/download/FG-Slim-Windows-Installer.exe) | [Download](https://github.com/navewave/FG-Slim/releases/latest/download/FG-Slim-Windows-Portable.zip) |
   | **Steam Deck and Linux** | [Download](https://github.com/navewave/FG-Slim/releases/latest/download/FG-Slim-Linux-SteamDeck-Installer.desktop) | [Download](https://github.com/navewave/FG-Slim/releases/latest/download/FG-Slim-Linux-SteamDeck-Portable.tar.gz) |

2. **Close your games** and open FG-Slim.
3. **Choose what to keep.** Pick a game on the left to change only that one.
4. **Press Review** and check the list.
5. **Choose what happens to the old files:** free the space right away, or keep a safety copy first.
6. **Press Trim** and leave FG-Slim open until it finishes.
7. **Test the game.** If you kept a safety copy, remove it under **Restore** to free the space.

> [!NOTE]
> If Windows SmartScreen appears, choose **More info**, then **Run anyway**. The app isn't code-signed.

On a Steam Deck, install FG-Slim in Desktop Mode. To use it in Gaming Mode, right-click it in the app menu and choose **Add to Steam**.

Granblue Fantasy Versus: Rising and The King of Fighters XV need the Steam launch option `-fileopenlog` once they're trimmed. FG-Slim adds it and restarts Steam the first time.

## Restoring files

| | How | Details |
|---|---|---|
| **With a safety copy** | Open **Restore** and pick the game | Takes a few minutes, no download |
| **Without one** | Open **Restore** and let Steam download the missing files | The same as **Verify integrity of game files** in Steam |

## FAQ

<details>
<summary><b>Can I still play online?</b></summary>

> Yes. Everything needed for matches stays by default. The few choices that can affect online play are never suggested, and say so in the app.

</details>

<details>
<summary><b>Can I get banned for this?</b></summary>

> All supported games were tested and work with online play. FG-Slim gives no advantage in a match, but it does change game files, so use it at your own risk.

</details>

<details>
<summary><b>Will my games look worse?</b></summary>

> That depends on **Picture detail**:
>
> | Setting | Result |
> |---|---|
> | **Sharpest** | Textures stay as they are |
> | **Balanced** | A little softer, mostly on a 4K screen or in close-ups |
> | **Smaller** | Softer. A good choice for the Steam Deck's 720p screen |

</details>

<details>
<summary><b>What happens if I open something I removed?</b></summary>

> Usually a black picture, a short black video or silence. Some modes, such as story mode, may not play properly.

</details>

<details>
<summary><b>Do I need extra free space?</b></summary>

> A safety copy takes space until you remove it, and can go on another drive (see **Settings**). Some games also need room for a new version of a large file while they are trimmed.

</details>

<details>
<summary><b>What happens when a game updates?</b></summary>

> Steam may put some files back. FG-Slim lists the game as updated, and **Trim again** repeats your last choices.

</details>

<details>
<summary><b>How does FG-Slim update itself?</b></summary>

> It looks for a new version when it opens and asks before installing one. Fixes for the game scripts install in the background. You can turn this off under **Settings**.

</details>

<details>
<summary><b>Does FG-Slim include game files?</b></summary>

> No. It only changes the games you have installed.

</details>

## Build it yourself

You need Windows 10 or later, [Python 3](https://www.python.org/downloads/) and [Rust](https://rustup.rs/). Run these in PowerShell, in the FG-Slim folder:

```powershell
# Install what the game scripts use
python -m pip install pycryptodome numpy pillow texture2ddecoder

# Build the app and put it next to main.py
cargo build --release --manifest-path rust/gui/Cargo.toml
Copy-Item rust/gui/target/release/fg-slim-gui.exe FG-Slim.exe
```

Then open `FG-Slim.exe`. Keep it in this folder, because it runs the scripts next to it.

<details>
<summary>Run the tests</summary>

```powershell
python -m unittest discover tools/tests
cargo test --release --manifest-path rust/gui/Cargo.toml
```
</details>

## License

FG-Slim is free software under the [GNU General Public License](LICENSE), version 3 or later.

## Credits

Bundled tools and fonts, with their licenses, are listed in [THIRD-PARTY.md](docs/THIRD-PARTY.md).

FG-Slim is a fan project. It isn't made or supported by any of the games' publishers. Game names and artwork belong to their owners.
