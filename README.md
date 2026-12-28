<div align="center">

<img src="assets/logo.svg" width="112" alt="FG-Slim logo">

<h1>FG-Slim</h1>

**Make your Steam fighting games smaller by removing the parts you don't use.**

Story videos, gallery art, extra languages and oversized textures can go.<br>
Fighters, stages, online play and training mode stay.

[Download](https://github.com/navewave/FG-Slim/releases/latest) · [Results](#results) · [Games](#supported-games) · [How to use](#how-to-use) · [Restore](#getting-files-back) · [FAQ](#faq) · [Build it](#build-it-yourself)

<br>

<img src="assets/screenshots/all-games.png" width="860" alt="FG-Slim's main window: a list of games with their size now and after, and choices for what to keep or remove">

</div>

## Results

With all 16 supported games installed, FG-Slim takes them from **711 GB to 248 GB**.

<p align="center"><img src="assets/size-comparison.svg" width="860" alt="All 16 games together: 711 GB before, 248 GB after, 463 GB freed"></p>

<p align="center"><img src="assets/size-by-game.svg" width="860" alt="Size of each game before and after FG-Slim"></p>

These sizes include optional cuts, such as softer textures and, in some games, no music. What you save depends on what you choose, and FG-Slim shows the size of every choice before you start.

## What it does

- **Finds your games.** It looks through your Steam folders by itself.
- **Lets you choose.** Set what to keep for all games at once, or pick a game to change only that one.
- **Shows the result first.** Nothing changes until you've seen the full list and confirmed it.
- **Packs what stays.** Some games also get smaller without losing anything.
- **Can be undone.** Keep a safety copy, or let Steam download the original files again.
- **Notices game updates.** If Steam puts files back, **Trim again** repeats your last choices.
- **Stays in the background.** It uses at most half of your processor.

<table>
<tr>
<td width="50%" align="center"><img src="assets/screenshots/one-game.png" alt="Choices for one game, Street Fighter 6"><br>1. Choose what to keep</td>
<td width="50%" align="center"><img src="assets/screenshots/review.png" alt="The summary before trimming: what goes from each game and how much space it frees"><br>2. Check the summary</td>
</tr>
<tr>
<td width="50%" align="center"><img src="assets/screenshots/trimming.png" alt="Tekken 8 being trimmed, with the time left and each step"><br>3. Let it trim</td>
<td width="50%" align="center"><img src="assets/screenshots/restore.png" alt="The Restore page, with games that were trimmed"><br>4. See trimmed games, or restore them</td>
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

[STATUS.md](STATUS.md) lists what is removed from each game, and any quirks.

## How to use

You need Windows 10 or later. Nothing else has to be installed.

1. **[Download the latest release](https://github.com/navewave/FG-Slim/releases/latest)** (the file named `FG-Slim-` and a version number) and extract the whole zip.
2. **Close your games** and open `FG-Slim.exe`.
3. **Choose what to keep.** The suggestions are a good start. Pick a game on the left to change only that one.
4. **Press Review** and check the list.
5. **Choose what happens to the old files:** free the space right away, or keep a safety copy first.
6. **Press Trim** and leave FG-Slim open until it's done.
7. **Play a match or two.** If you kept a safety copy and all is well, remove it under **Restore** to get the space back.

> [!NOTE]
> Windows may say it doesn't recognize FG-Slim, because the app isn't signed. Choose **More info**, then **Run anyway**.

Granblue Fantasy Versus: Rising and The King of Fighters XV need the Steam launch option `-fileopenlog` once they're trimmed. FG-Slim adds it at the end of a trim and restarts Steam once for that.

## Getting files back

| | How | Good to know |
|---|---|---|
| **With a safety copy** | Open **Restore** and pick the game | Takes a few minutes, no download |
| **Without one** | Open **Restore** and let Steam download the missing files | The same as **Verify integrity of game files** in Steam |

## FAQ

<details>
<summary><b>Can I still play online?</b></summary>

Yes. Everything needed for matches stays by default. A few choices that can affect online play, such as Granblue's lobbies or Street Fighter V's alternate costumes, are never suggested and say so in the app.
</details>

<details>
<summary><b>Can I get banned for this?</b></summary>

FG-Slim gives no advantage in a match, but it does change game files, and no one can promise how a publisher sees that. Use it at your own risk.
</details>

<details>
<summary><b>Will my games look worse?</b></summary>

Only if you let them. Under **Picture detail**, choose **Sharpest** to leave textures alone. **Balanced** is a little softer, mostly on a 4K screen or in close-ups.
</details>

<details>
<summary><b>What happens if I open something I removed?</b></summary>

Usually you get a black picture, a short black video or silence. Some modes, such as story mode, may not play properly. Remove only what you don't plan to use.
</details>

<details>
<summary><b>Do I need extra free space?</b></summary>

A safety copy takes space until you remove it, and can go on another drive (see <b>Settings</b>). Some games also need room for a new version of a large file while they are trimmed.
</details>

<details>
<summary><b>What happens when a game updates?</b></summary>

Steam may put some files back. FG-Slim lists the game as updated, and <b>Trim again</b> repeats your last choices.
</details>

<details>
<summary><b>How does FG-Slim update itself?</b></summary>

It looks for a new version when it opens and asks before installing one. Fixes for the game scripts install in the background. You can turn this off under <b>Settings</b>. Copies you build yourself don't update.
</details>

<details>
<summary><b>Does FG-Slim include game files?</b></summary>

No. It only changes the games you have installed.
</details>

<details>
<summary><b>Does it work on Steam Deck or Linux?</b></summary>

Not yet. FG-Slim is for Windows 10 and later. A Steam Deck and Linux version is planned.
</details>

## Build it yourself

You need Windows 10 or later, [Python 3](https://www.python.org/downloads/) and [Rust](https://rustup.rs/). Run these in PowerShell, in the FG-Slim folder:

```powershell
# Install what the game scripts use
python -m pip install pycryptodome numpy pillow texture2ddecoder

# Build the app and put it next to main.py
cargo build --release --manifest-path gui-rs/Cargo.toml
Copy-Item gui-rs/target/release/fg-slim-gui.exe FG-Slim.exe
```

Then open `FG-Slim.exe`. Keep it in this folder, because it runs the scripts next to it.

<details>
<summary>Run the tests</summary>

```powershell
python -m unittest discover tests
cargo test --release --manifest-path gui-rs/Cargo.toml
```
</details>

## License

FG-Slim is free software under the [GNU General Public License](LICENSE), version 3 or later.

## Credits

Bundled tools and fonts, with their licenses, are listed in [THIRD-PARTY.md](THIRD-PARTY.md).

FG-Slim is a fan project. It isn't made or supported by any of the games' publishers. Game names and artwork belong to their owners.
