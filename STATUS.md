# FG-Slim Status & Verification Log

| Game | AppID | Engine | Orig Size | Slimmed Size | Saved | Status | Notes |
|---|---:|---|---:|---:|---:|---|---|
| Street Fighter V | 310950 | UE4.8 Pak v3 (AES) | 48.87 GB | 13.18 GB | 35.69 GB (-73.0%) | Pending | `SFV-Slim` is built in since Dec 23 (`games/sfv.py`, `core/ue48_assets.py`, `core/bcscale.py`). The size was measured on an install trimmed by `SFV-Slim` itself with the same cuts: story, gallery, shop, movies and music removed, DirectX 10 shaders stripped, fighter and stage textures at 512 px, every costume and stage kept. Output is identical to `SFV-Slim` on 11,451 texture cuts and 5,202 materials; undo byte-identical on copied archives. Optional, by hand only: alternate costumes (about 3.3 GB after the other cuts) and all stages but Training (about 4.6 GB). Unlike `SFV-Slim`, alternate costumes go for everyone or no one |
| Guilty Gear -Strive- | 1384160 | UE4.25 Pak v9 | 32.09 GB | ~9.89 GB | ~22.2 GB | **PASS** | `GGST-Slim` is built in since Dec 23 (`core/pak_v9.py`, `core/ue425_textures.py`): output byte-identical to it on a sample archive |
| Granblue Fantasy Versus: Rising | 2157560 | UE4.27 Pak v11 | 23.53 GB | 9.60 GB | 13.93 GB | **PASS** | Requires `-fileopenlog` |
| Ultra Street Fighter IV | 45760 | MT Framework | 16.40 GB | 7.95 GB | 8.45 GB | **PASS** | Stubbed `.wmv` movies and their `.wma` soundtracks (3.58 GB) + lossless Windows LZX packing of `.emb/.ema/.emo/.bac/.emm`; optional ENG/JPN `.csb` voices (0.08 GB) |
| Persona 4 Arena Ultimax | 1602010 | ArcSys / WMV | 23.05 GB | 9.93 GB | 13.12 GB | **PASS** | Stubbed 73 WMV movies (3.88 GB), silent story voices (3.49 GB), black story/gallery art (1.66 GB) + lossless Windows LZX packing; optional ENG/JPN battle voices (1.81 GB). Files must never be deleted: the game stops with "NotFindFile" |
| Melty Blood: Type Lumina | 1372280 | French-Bread | 22.17 GB | 5.06 GB | 17.11 GB | **PASS** | Story art/data 5.38 GB (`data019.bin` + sparse media in `data005/008`), non-ENG langs 3.17 GB, story/gallery voices 2.38 GB (`data012.bin` sparse), gallery art 1.90 GB (`data020.bin` + `data010.bin` sparse), movies 0.29 GB; lossless Windows LZX packing 3.99 GB |
| Under Night In-Birth II Sys:Celes | 2076010 | French-Bread | 16.47 GB | 2.50 GB | 13.97 GB | **PASS** | Gallery art 3.17 GB, story portraits 2.87 GB, story voices 2.52 GB, non-ENG langs 0.72 GB, movie 0.20 GB; lossless Windows LZX packing 4.49 GB |
| Street Fighter 6 | 1364780 | RE Engine | 98.30 GB | 54.1 GB | 44.2 GB | **PASS** | All in place inside `re_chunk_000.pak` (index unchanged): 1,975 videos blanked 11.40 GB; jukebox and World Tour music and old end cards 2.7 GB (only music is silenced: other World Tour and commentary banks appear to hold sounds fights need); World Tour character and avatar textures 12.10 GB; stage and fighter textures halved 17.92 GB. Undo copies 55.5 GB in `_fg_slim_backup` |
| BlazBlue: Cross Tag Battle | 702890 | ArcSys XOR FPAC | 25.98 GB | 10.40 GB | 15.58 GB (-60.0%) | **PASS** | Battle voices shipped as raw PCM, now MS-ADPCM like the game's own music (`compress_voices`, `core/adpcm.py`, needs numpy; median SNR 32 dB over 31,944 clips), lossless Windows LZX on art and data (3.9 GB), story voices silent, story/gallery art empty, opening movie stubbed. Files are no longer deleted (the game has a NotFindFile error). Chapter titles and gallery buttons kept. Installed files verified, 0 bad; undo byte-identical. Optional: silence JP or EN voices, about 0.8 GB each. |
| BlazBlue Centralfiction | 586140 | ArcSys FPAC / WMV | 17.61 GB | 3.64 GB | 13.97 GB (-79.3%) | **PASS** | Story 5.71, arcade story 3.69 (now includes arcade dialogue voices 0.90 and arcade ending pictures 0.43), movies 2.12, gallery 1.94, interviews and ending music 0.28, Digital Extras 0.23. Files are no longer deleted (the game has a NotFindFile error): pictures are see-through, sounds are silent, scripts and text stay. All 12,952 changed files verified, 0 bad; undo byte-identical. LZX gains almost nothing here (packs are already zlib). |
| The King of Fighters XV | 1498570 | UE4.26 Pak v11 (AES) | 49.57 GB | 10.07 GB | 39.50 GB | **PASS** | Repacked `pakchunk0` stubbing 112 `.mp4` movies (25.33 GB) + removed `pakchunk0/1optional` `.uptnl` (12.73 GB). DJ Station music (`djs_music` 1.35 GB) and gallery audio (`gallery_audio` 0.09 GB) blanked in place in `pakchunk1`, off by default. Textures already top out at 1024 px, so they are left alone. Requires `-fileopenlog` |
| Tekken 7 | 389730 | UE4 Pak v3 + USM | 86.94 GB | 17.61 GB | 69.33 GB (-79.7%) | **PASS** | Stubbed Story/Gallery/UI `.usm` (26.0 GB), gallery art (7.8 GB) and base files replaced by `_P` paks (7.7 GB) punched, lossless LZX on the paks, which ship uncompressed (~21.7 GB), 2,731 character/stage textures limited to 1024 px (4.3 GB). All 147,402 installed files verified; undo byte-identical on a copy. Known issues: a UE4 crash report is written on exit (cause and original behaviour unknown); two hangs in DXGI present/fullscreen calls, one right after losing focus, so borderless window is suggested. `music_smaller` (on by default) rounds the 185 PCM songs with noise shaped under the music so LZX halves them (1.9 GB). `music_off` (off by default) silences 320 songs. The bank listing the songs (`akbankbgm.bnk`) is encrypted, so formats cannot change. `_test_shots/tekken7_v2/`, `tekken7_v3/` |
| Fatal Fury: City of the Wolves | 2492040 | UE5 IoStore v8 + Pak v11 (AES, signed) | 43.74 GB | 20.49 GB | 23.25 GB (-53.2%) | **PASS** | 2,343 `.mp4` movies punched (16.1 GB), `pakchunk*optional` containers (largest texture size, `.uptnl`) moved out (5.7 GB), all-zero container padding freed (1.5 GB). Removed command-list previews show the game's logo. Backups are dropped after a game update. Undo tested byte-identical on a copy. Left alone: second voice language, gallery art (blocks are signed, so reading a blanked one may crash). `_test_shots/cotw_v2/` |
| Tekken 8 | 1778820 | UE5 IoStore + USM | 141.04 GB | 60.53 GB | 80.51 GB (-57.1%) | Partial | Story/episode/gallery `.usm` 43.60 GB (kept `Mov_UI_SU_OPmovie.usm`); all-zero gaps in `.ucas` 11.73 GB; base data overridden by `_P` containers 4.83 GB; 16,001 textures capped at 1024 px ~20.3 GB (`textures_1024`, off by default, needs `oo2core_9_win64.dll`). `textures_512` would free ~8.8 GB more. Backups can be on another drive by making `_fg_slim_backup` a junction. No kernel anti-cheat. |
| SoulCalibur VI | 544750 | UE4 Pak v4 (AES) | 19.98 GB | 9.26 GB | 10.72 GB (-53.7%) | **PASS** | Removed `pakchunk1` story cut-ins, loose movies, story/demo voices (game's own empty `.acb`), classic music and museum gallery pictures (pages show blank); textures capped at 1024 px color / 512 px detail, inline mips included. All ~111k entries verified on a copy, undo byte-identical. `_test_shots/sc6_v2/compare.png`. |
| Samurai Shodown | 1342260 | UE4 Pak v7 (AES) | 42.69 GB | 11.02 GB | 31.67 GB (-74.2%) | **PASS** | 68 story movies replaced by a short black clip (narration and subtitles still play; opening and SNK logo kept), `.pdb` files removed, archives (shipped uncompressed) rewritten with lossless zlib and identical files stored once, fighters capped at 2048 px color / 1024 px detail, everything else 1024 / 512. Installed archives verified against the backup, 0 bad; undo byte-identical on a copy. `_test_shots/samsho_v2/compare.png`. |

## Test coverage

"Without music" is the latest build with "Remove music" applied. Online has not been tested on that build for any game.

| Game | Offline | Online | Without music | Open checks |
|---|---|---|---|---|
| Street Fighter V | - | - | - | First launch, full stock install |
| Guilty Gear -Strive- | Played | - | Played offline | Online, full stock install |
| Granblue Fantasy Versus: Rising | - | Match | Title screen | Fight without music |
| Ultra Street Fighter IV | Played | - | Played offline | Online |
| Persona 4 Arena Ultimax | Played | - | Menus | Online, fight without music |
| Melty Blood: Type Lumina | Demo fight | - | Not available | Online |
| Under Night In-Birth II | Played | - | Menus, arcade intro | Online, fight without music |
| Street Fighter 6 | Training | Match | Training, battle sounds present | Online since the battle sounds were restored |
| BlazBlue: Cross Tag Battle | Training, voices, story prologue | - | Lobby | Online, story fights, unlocked gallery pictures, fight without music |
| BlazBlue Centralfiction | Training, arcade fight, story, gallery | - | Training | Online, arcade endings, stubbed movies |
| The King of Fighters XV | Match (2 rounds), Training | - | Training | Online, sound |
| Tekken 7 | Practice, match, 60 FPS | - | Practice, 60 FPS | Online, title screen left idle, `music_smaller` by ear |
| Fatal Fury: City of the Wolves | Training (2 stages), command list | - | Not available | Online |
| Tekken 8 | Practice; texture sample on one character and stage | - | - | Match with the full 1024 px trim, online |
| SoulCalibur VI | Versus match, story prologue, Museum | - | Arcade fight | Online, rest of story, Libra of Soul, creation, DLC |
| Samurai Shodown | Training (2 stages, 4 fighters), story start | - | Practice fight | Online, rest of story, DLC fighters |

## Game updates

`core/history.py` records Steam's build number, the chosen options and the state of every backed-up file in `%LOCALAPPDATA%\FG-Slim\trim_<game>.json`. After a Steam update the app shows "Updated since last trim" with **Slim again**. Backups of files the update replaced are deleted when slimming again and skipped by Undo; the rest stay usable. Games trimmed earlier are watched from the first scan, if they still have a backup. Tests: `python -m unittest discover tests`. Not yet tested with a real Steam update on a trimmed game.

## Music sizes

Measured Dec 23, 2026 on the installed copies (read only, nothing changed). "By name" = the files are named or listed as music. "By length" = the clips only have numbers, so stereo or surround clips of 45 s or more were counted; some may be long ambience or story audio, so check before silencing.

Every game but two has an optional "Remove music" (`music_off`, `tier_5` in Guilty Gear), off by default. Songs become silent instead of missing (`core/silence.py`): same length, format and loop points, in a form that packs to almost nothing. Tested on copies: only the songs change and undo gives back identical files.

| Game | Music before | How | Where / notes | "Remove music" (Dec 23) |
|---|---:|---|---|---|
| Tekken 7 | ~2.4 GB (was ~4.34) | bank | 320 loose `.wem` in `pakchunk0` and `_P` that no readable bank mentions; options: `music_smaller`, `music_off` | 2.28 GB freed (17.61 -> 15.33 GB) |
| City of the Wolves | ~4.1-4.6 GB | length | 525 clips inside `WwiseAsset_Chunk*.ubulk` in the encrypted, signed IoStore containers (3.0 GB file in `pakchunk1`, rest mostly `pakchunk4`) | **Not possible safely**: the containers are signed, so a changed block would fail the check |
| The King of Fighters XV | ~2.45 GB | length | `orange_launch.pck` 1.54 GB in `pakchunk0`, the rest in the DLC packs; DJ Station (1.46 GB, separate option) not counted | 1.76 GB freed (10.07 -> 8.30 GB); the rest of the packs is voices and effects |
| Granblue Fantasy Versus: Rising | 1.44 GB | name | `Content/Audio/BGM` 1.40 GB, minigames 0.03 GB | 1.39 GB freed (10.30 -> 8.92 GB). One story song (ADPCM) stays |
| BlazBlue: Cross Tag Battle | 1.36 GB | name | 230 numbered banks (`405_nichijo_f`...), lobby music included | 1.35 GB freed (10.40 -> 9.05 GB) |
| Samurai Shodown | 1.26 GB | name | Clips used by the `bgm*.bnk` banks; 0.41 GB more long clips belong to no bank found | 1.39 GB freed (11.02 -> 9.63 GB) |
| Persona 4 Arena Ultimax | 1.01 GB | name | 223 numbered `.xwb` banks | 1.00 GB freed (9.93 -> 8.93 GB) |
| Guilty Gear -Strive- | 0.99 GB | name | `Content/Audio/BGM`; option exists (`tier_5`) | 0.97 GB freed (10.17 -> 9.20 GB). `tier_5` now silences the songs instead of leaving the files out |
| Ultra Street Fighter IV | 0.95 GB | name | 133 `BGM_*.csb` | 0.95 GB freed (7.95 -> 7.00 GB) |
| SoulCalibur VI | 0.72 GB | name | `Sound/_resource/BGM` 0.68 GB, cutscene music 0.04 GB | 0.68 GB freed (9.26 -> 8.58 GB) |
| Street Fighter 6 | up to ~0.8 GB | length | Main archive and DLC; jukebox and World Tour music (2.27 GB) is a separate option and not counted | 0.97 GB freed (54.03 -> 53.06 GB). DLC archives not touched |
| BlazBlue Centralfiction | 0.45 GB | name | `data/Sound/BGM` | 0.45 GB freed (3.64 -> 3.19 GB) |
| Melty Blood: Type Lumina | 0.18 GB | name | `Bgm/*.ogg` in `data007.bin` | **Not possible yet**: the songs are encrypted, and with blank ones the game freezes when a song starts. |
| Under Night In-Birth II | 0.17 GB | name | 51 loose Ogg files in `d/` | 0.17 GB freed (2.50 -> 2.33 GB) |
| Street Fighter V | ~0 | name | Already removed here by `SFV-Slim` tier 7; about 4.5 GB on a stock install (`SFV-Slim` README). Option exists (`music_off`) | Removed earlier |
| Tekken 8 | not measured | - | Not installed | - |
