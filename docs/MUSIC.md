# Music (for the Music tab)

The game's music is nine files, `data/audio/music/menu1.asf` to `menu9.asf`, loose in the assets folder (no other
music anywhere), so a mod can replace any of them without touching the game files.

**Format** (all nine the same): EA "SCHl" stream, Xbox platform, EA-XA R1 ADPCM, 48000 Hz stereo, about 384 kbit/s
(a 2:30 song is about 7.5 MB).

- `SCHl` header: patch tags `PT 07 00`, `06=65`, `0B=02`, `FD`, `85` sample count (big-endian), `82` channels,
  `84` rate, `A0=0A` (EA-XA), `8C=24`, `FF`, padded to 4 bytes.
- `SCCl`: the number of data blocks.
- `SCDl` blocks: sample count (3192 or 3220; the last one short), each channel's offset, then each channel's two
  history samples (little-endian int16) and 15-byte frames of 28 samples (predictor and shift byte, 14 bytes of
  4-bit residuals). Channels are padded to an even length, blocks to 4 bytes.
- `SCEl`: end.

`tools/audio/eaxa.py` writes and reads it. Its decoder matches FFmpeg's `adpcm_ea_r1` bit for bit, and a re-encode of
`menu2.asf` comes back at about 50 dB SNR (30 seconds of audio encode in about a second).

The SportsTrax pop-up (`fes_sportstrax.fel`) and the Jukebox (`fes_jukebox.fel`) are in `frontend.big`. The song
names are in `data/feeng.loc`: string 3133 "EA SPORTS TRAX", then 13 songs of three strings each (artist, song,
album) at 3134-3172, then "Jukebox", "Track", "Song", "From the album:". There are 13 names but nine files; which
name goes with which file (and whether the other four are used) is still to find.

A .loc file: LOCH (the offset of LOCL), LOCI (string ids to index), LOCL (0, the count, each string's offset from the
start of LOCL, then the strings in UTF-16LE, each ending in two 0 characters). `tools/audio/loc.py` reads and rewrites
it; with no changes it writes the file back byte for byte.

**Converting a song**: `tools/audio/music05.py song.wav menu1.asf` (other types through FFmpeg for now). It resamples
to 48000 Hz (Kaiser-windowed sinc, about 58 dB clean) and encodes; a fresh song comes out about 33 dB SNR, the codec's
limit (trying more predictor and shift choices doesn't raise it). A 5-minute song takes about 15 seconds.

Only nine of the 13 names are MVP 2005's songs: the last four (Lucky Boys Confusion, Maxeen, To My Surprise, Jonny
Lives!) are MVP 2004's, left in the text file with no audio on the disc.

Xbox custom soundtracks (from the dashboard) are WMA v2, 44100 Hz stereo, 128 kbit/s, one file a song
(`TDATA/fffe0000/music/<soundtrack>/<song>.wma`), with only a track number inside; the names are in `ST.DB`.

**The list**: `music\music.txt` beside the exe, a line a song: `* | <file in music\, or a full path> | <artist> |
<title> | <album>` (the Music tab writes it, `tools/audio/music05.py`), up to 100. The player has nine places and keeps
them: when it opens one's `menuN.asf`, Plus hands over the next song of the list instead (`src/common/music.cpp`,
through the kernel's `SetDiscRedirect`), at random, every song that's on once around before any comes again. An open
within 4 seconds of the last is the same song still starting. The song's artist, title and album go over that place's
three strings in the game's text in memory (the LOCL chunk whose string 3133 is "EA SPORTS TRAX"), which the pop-up
reads. `music\feeng.loc` (the game's text with 60 characters of room after each song string, `loc.write(...,
room=...)`) is served in place of the game's while the list is in use.

**The Jukebox** (`src/game/jukebox.cpp`): 0x4BB650 fills it, 0x4BB830 is a row chosen (the album line), 0x4BB940 a row
turned on or off, 0x4EAC00 leaving without saving. Its list (vtable 0x5BB060) holds only the rows drawn in
`fes_jukebox.fel`: 16, ten showing (more than 16 stops the game). So the 16 are a window on the songs: within three rows
of either end the songs move along, and the highlight (+0x68) and first row showing (+0x70) go back as far. The scroll
bar shows the place in the 16, not in the whole list. The songs turned off are in `music\off.txt`; the options save's
nine bits stay as they were, and the player's nine places (0x173580) all stay on unless every song is off.

The game's font has no accented letters, so names are written without them. A row fits about 47 characters, and longer
ones are cut, the artist first.

**Tested** (Dec 29, in the game): 3, 17, 45 and 100 songs; up, down and held; on and off, the song playing included;
every song off, then a start with none on; leaving with and without saving.

## The Music tab

A tab to the right of Mods (`install.py` `music_tab`, `tools/audio/music05.py`). One list: **Custom songs** (a
checkbox, title, artist, album and length each), then **MVP 05 songs** (a checkbox each: in the mix or not).
Import (MP3, WMA, M4A/AAC, FLAC, OGG, WAV; or drag them in), Play (the converted song, as the game will play it),
Remove, Open music folder. A right click on a song plays it,
turns it on or off, changes its title, artist or album, or removes it; a double click on a title,
artist or album changes it. `music\music.json` keeps the list.

- **Reading songs** (`audiodec.py`): WAV itself; the rest through Windows' Media Foundation (ctypes), else FFmpeg if
  it's on the PATH. Tags from ID3, ASF (WMA), Vorbis comments (FLAC, OGG), MP4 atoms and RIFF INFO, else the file name.
- **Converting**: to 48000 Hz, the loudness set to the game's songs (gated RMS -12 dBFS, peaks under 0.97), encoded.
- **Order**: your songs in the order of the tab, then the MVP 05 ones that are ticked, a Jukebox row each.
- Nothing is written for the game (no music.txt) while it's MVP 05's nine as they are.

**Tested** (Dec 4): the Music tab imports FLACs through Windows' own decoding, with the progress bar, and the songs play with their names.
