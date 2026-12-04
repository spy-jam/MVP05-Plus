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

**Playlists (test build)**: `music\music.txt` beside the exe, a line a song: `<slot 1-9> | <file in music\> | <artist> |
<title> | <album>`. When the game opens a slot's `menuN.asf`, Plus hands over the slot's next song (`src/common/music.cpp`,
through the kernel's `SetDiscRedirect`); an open within 4 seconds of the last is the same song still starting. It then
finds the game's text in memory (the LOCL chunk whose string 3133 is "EA SPORTS TRAX") and writes the song's artist,
title and album over the slot's three strings. Those need room: `loc.write(..., room={index: 60})` leaves 60
characters after each, and the Music tab's copy of `feeng.loc` will too. The log says each open, each song handed over
and where the text was found.

## The Music tab (planned)

A tab to the right of Mods. One list of your songs, each row: on/off, **title | artist | album** (from the file's tags
when it has them, editable), length, a slot dropdown (Auto, Slot 1-9), play, remove. Below them the nine original
songs, each with its checkbox (on: in the mix). A "Use my music" switch turns it all off at once. Songs are added with
a button or by dragging files in, and converted in the background at the format's best: 48000 Hz, loudness matched to
the game's own songs.

- **Auto** songs share one pool: whenever a slot comes up it gets the pool song played least, so every song plays
  about equally however many there are. A song set to a slot plays only there, taking turns with that slot's others.
- **The names are always right**: as soon as a slot's song starts, its next song is chosen and its names written
  into the slot's Jukebox row, so the row names the song it will play and "Now playing" matches.
- Later: walk-up music and stadium music, in their own sections.

**Tested** (Dec 4): with two songs in slot 1 and slots 1-3 on in the Jukebox, the game played Bridge Burning, then
slot 3 ("You Owe Me An IOU"), slot 2 ("Funny Little Feeling"), then slot 1's second song, and the names followed each
song in the pop-up and the Jukebox, over several rounds. The catch: a slot's Jukebox row shows whichever of its songs
was loaded last, so its name changes.
