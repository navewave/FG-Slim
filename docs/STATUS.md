# FG-Slim status

What FG-Slim removes from each game, and the quirks to know about. Sizes are measured on real installs. Songs, voices and pictures that go are replaced by silent or blank ones, unless noted.

| Game | AppID | Engine | Orig Size | Slimmed Size | Saved | Status | Notes |
|---|---:|---|---:|---:|---:|---|---|
| Street Fighter V | 310950 | UE4.8 Pak v3 (AES) | 48.98 GB | 13.08 GB | 35.90 GB (-73.3%) | **PASS** | Removes story, gallery, shop previews, movies, music and the unused DirectX 10 shaders. Fighter and stage textures go down to 512 px. Every costume and stage stays by default. Removing alternate costumes or the other stages is by hand only, and only suits online play through Polarity or Ember |
| Guilty Gear -Strive- | 1384160 | UE4.25 Pak v9 | 32.81 GB | ~10.14 GB | ~22.7 GB | **PASS** | Removes story, arcade voices, movies, Digital Figure mode and music. Fighter and stage textures drop their largest size |
| Granblue Fantasy Versus: Rising | 2157560 | UE4.27 Pak v11 | 25.26 GB | 9.19 GB | 16.07 GB (-63.6%) | **PASS** | Characters that supers call in and scenery that stages borrow from the story stay. Needs the `-fileopenlog` launch option. Size is without music and Japanese voices. The online lobby shares the `AvatarBattle` folder, so removing Grand Bruise only takes its party game stages (0.25 GB). `lobbies` removes the rest (0.91 GB), by hand only: opening a lobby then crashes the game. Announcers always stay. Menu pictures drawn as stretchable frames keep full size, because shrinking them distorts menu bars |
| Ultra Street Fighter IV | 45760 | MT Framework | 16.40 GB | 3.71 GB | 12.69 GB | **PASS** | Movies and their soundtracks (3.58 GB), 11 unused menu languages (1.35 GB), music, half-size fighter and costume textures (1.9 GB) and lossless Windows LZX packing. Optional: English or Japanese voices (0.08 GB) |
| Persona 4 Arena Ultimax | 1602010 | ArcSys / WMV | 23.05 GB | 9.93 GB | 13.12 GB | **PASS** | Movies (3.88 GB), story voices (3.49 GB), story and gallery art (1.66 GB) and lossless Windows LZX packing. Optional: English or Japanese battle voices (1.81 GB for both). Files must never be deleted, only replaced: the game stops with "NotFindFile" |
| Melty Blood: Type Lumina | 1372280 | French-Bread | 22.17 GB | 5.06 GB | 17.11 GB | **PASS** | Story art and data (5.38 GB), languages other than English (3.17 GB), story and gallery voices (2.38 GB), gallery art (1.90 GB), movies (0.29 GB) and lossless Windows LZX packing (3.99 GB). No music option: the songs are encrypted, and the game freezes on blank ones |
| Under Night In-Birth II Sys:Celes | 2076010 | French-Bread | 16.47 GB | 2.50 GB | 13.97 GB | **PASS** | Gallery art (3.17 GB), story portraits (2.87 GB), story voices (2.52 GB), languages other than English (0.72 GB), opening movie (0.20 GB) and lossless Windows LZX packing (4.49 GB) |
| Street Fighter 6 | 1364780 | RE Engine | 98.30 GB | 54.1 GB | 44.2 GB | **PASS** | Changed in place inside `re_chunk_000.pak`: videos (11.40 GB), jukebox music, World Tour music and old end cards (2.7 GB), World Tour character and avatar textures (12.10 GB), half-size stage and fighter textures (17.92 GB). Other World Tour and commentary sound banks are left alone, because they appear to hold sounds that fights need. A safety copy takes about 55 GB |
| BlazBlue: Cross Tag Battle | 702890 | ArcSys XOR FPAC | 25.98 GB | 10.40 GB | 15.58 GB (-60.0%) | **PASS** | Battle voices stored as MS-ADPCM like the game's own music (needs numpy), story voices, story and gallery art, opening movie and lossless Windows LZX packing (3.9 GB). Optional: Japanese or English voices, about 0.8 GB each. Files must never be deleted, only replaced: the game stops with "NotFindFile". Chapter titles and gallery buttons are kept |
| BlazBlue Centralfiction | 586140 | ArcSys FPAC / WMV | 17.61 GB | 3.64 GB | 13.97 GB (-79.3%) | **PASS** | Story (5.71 GB), arcade story (3.69 GB), movies (2.12 GB), gallery (1.94 GB), interviews and ending music (0.28 GB), Digital Extras (0.23 GB). Files must never be deleted, only replaced: the game stops with "NotFindFile". Scripts and text stay. LZX packing isn't offered, because the files are already compressed |
| The King of Fighters XV | 1498570 | UE4.26 Pak v11 (AES) | 49.57 GB | 10.07 GB | 39.50 GB | **PASS** | Needs the `-fileopenlog` launch option. Movies (25.33 GB) and the optional largest texture size (12.73 GB). DJ Station music (1.35 GB) and gallery recordings (0.09 GB) are off by default. The other textures are at most 1024 px already, so they are left alone |
| Tekken 7 | 389730 | UE4 Pak v3 + USM | 86.94 GB | 17.61 GB | 69.33 GB (-79.7%) | **PASS** | Story, gallery and opening movies (26.0 GB), gallery art (7.8 GB), old files replaced by patches (7.7 GB), lossless Windows LZX packing (~21.7 GB) and textures limited to 1024 px (4.3 GB). `music_smaller` (on by default) stores the songs so they pack to about half (1.9 GB); `music_off` silences them. The song list (`akbankbgm.bnk`) is encrypted, so songs can't change format. Known issues: the game can write a crash report on exit, and can hang in fullscreen, for example after losing focus. Borderless window is suggested |
| Fatal Fury: City of the Wolves | 2492040 | UE5 IoStore v8 + Pak v11 (AES, signed) | 43.74 GB | 20.49 GB | 23.25 GB (-53.2%) | **PASS** | Movies (16.1 GB), the optional largest texture size (5.7 GB) and empty space in the archives (1.5 GB). Removed move list clips show the game's logo. The archives are signed, so music, gallery art and the second voice language can't be changed safely |
| Tekken 8 | 1778820 | UE5 IoStore + USM | 141.04 GB | 57.54 GB | 83.50 GB (-59.2%) | **PASS** | Story, episode and gallery movies (43.60 GB), empty space in the archives (11.73 GB), old data replaced by patches (4.83 GB) and textures limited to 1024 px (~20.3 GB). Optional: music (3.0 GB; `music_off`) and textures limited to 512 px (~8.8 GB more). `Mov_UI_SU_OPmovie.usm` must stay. No kernel anti-cheat |
| SoulCalibur VI | 544750 | UE4 Pak v4 (AES) | 19.98 GB | 9.26 GB | 10.72 GB (-53.7%) | **PASS** | Story cut-ins, movies, story and demo voices, classic music and museum pictures (their pages show blank). Textures are limited to 1024 px for color and 512 px for detail |
| Samurai Shodown | 1342260 | UE4 Pak v7 (AES) | 42.69 GB | 11.02 GB | 31.67 GB (-74.2%) | **PASS** | Story movies become a short black clip, with narration and subtitles still playing; the opening and the SNK logo stay. Leftover `.pdb` files go, and the archives, which ship uncompressed, are packed without loss. Textures are limited to 2048 px for fighters and 1024 px for everything else |

## Textures packed with Oodle

Tekken 8 and Granblue Fantasy Versus: Rising pack their files with Oodle, which can't be included. FG-Slim reads them with its own `tools/unkraken.dll` and packs changed files with Zlib, which Unreal Engine has built in. Nothing has to be added by hand. Zlib files are about 5 to 8% larger than Oodle's.

The source is in `rust/unkraken/`, and `tools/build_release.py` builds the DLL from it. Tested in both games: **PASS**.

## Safety copies

Safety copies go in `_fg_slim_backup` inside the game's folder, or in the folder chosen in Settings, which can be on another drive. Without one, restoring means letting Steam download the missing files again.

## Game updates

FG-Slim records Steam's build number, the chosen options and the state of every backed-up file in `%LOCALAPPDATA%\FG-Slim\trim_<game>.json` (`core/history.py`). After a Steam update, the game is listed as updated, with **Trim again**. Parts of a safety copy that the update replaced are deleted when trimming again and skipped when restoring; the rest stays usable.

## Processor use

Trimming runs below normal priority on at most half of the processor's threads. Windows file packing spreads one large file over every core, so files are packed one at a time, with a short rest after each one of 4 MB and up (`core/gentle.py`, `core/compact.py`).

## App and script updates

FG-Slim looks for updates when it opens, unless that is turned off in Settings (`core/updates.py`, `rust/gui/src/update.rs`). Copies built from source are not updated this way.

- **Game scripts** install in the background into `%LOCALAPPDATA%\FG-Slim\scripts` and are used the next time the app opens. The scripts that came with the app stay as a fallback: a set that fails to start is marked and not used again.
- **The app** asks first. After **Update now** it downloads, replaces its own files and restarts. If a step fails, the old version is put back. Files added to `tools` are kept.
- Every release has an `update.json` signed with an Ed25519 key. Unsigned lists and downloads that don't match the list are refused.

To set up once: `python tools/make_update_key.py`. For each release: raise the version, run `python tools/build_release.py` (or `--scripts-only`), and upload the files it lists. The Windows installer is made with Inno Setup 6 (`installer/windows.iss`). The Linux installer (`installer/linux.desktop`) downloads `installer/linux.sh` from the main branch, which gets the newest version from `update.json` and checks it. The app can only see releases of a public repository.
