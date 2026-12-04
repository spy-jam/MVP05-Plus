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

**Playlists**: `music\music.txt` beside the exe, a line a song: `<slot 1-9, or * for the shared pool> | <file in music\,
or a full path> | <artist> | <title> | <album>` (the Music tab writes it, `tools/audio/music05.py`). When the game opens
a slot's `menuN.asf`, Plus hands over the slot's next song (`src/common/music.cpp`, through the kernel's
`SetDiscRedirect`): of its own songs and the shared pool's, the one played least; a slot with neither plays from all.
An open within 4 seconds of the last, while it's still that slot's turn, is the same song still starting. The song's
artist, title and album go over the slot's three strings in the game's text in memory (the LOCL chunk whose string
3133 is "EA SPORTS TRAX"): the row of the slot playing names its song, and when another slot starts, the row before
names its next. `music\feeng.loc` (the game's text with 60 characters of room after each song string,
`loc.write(..., room=...)`) is served in place of the game's while the list is in use.

**Tested** (Dec 4): with two songs in slot 1 and slots 1-3 on in the Jukebox, the game played Bridge Burning, then
slot 3 ("You Owe Me An IOU"), slot 2 ("Funny Little Feeling"), then slot 1's second song, and the names followed each
song in the pop-up and the Jukebox, over several rounds. The catch: a slot's Jukebox row shows whichever of its songs
was loaded last, so its name changes.

## The Music tab

A tab to the right of Mods (`install.py` `music_tab`, `tools/audio/music05.py`). One list: **Custom songs** (a
checkbox, title, artist, album, length and slot each), then **MVP 05 songs** (a checkbox each: in the mix or not).
Import (MP3, WMA, M4A/AAC, FLAC, OGG, WAV; or drag them in), Play (the converted song, as the game will play it),
Remove, Open music folder. A click on a custom song's slot picks Auto or a slot; a right click on a song plays it,
turns it on or off, changes its title, artist or album, sets its slot or removes it; a double click on a title,
artist or album changes it. `music\music.json` keeps the list.

- **Reading songs** (`audiodec.py`): WAV itself; the rest through Windows' Media Foundation (ctypes), else FFmpeg if
  it's on the PATH. Tags from ID3, ASF (WMA), Vorbis comments (FLAC, OGG), MP4 atoms and RIFF INFO, else the file name.
- **Converting**: to 48000 Hz, the loudness set to the game's songs (gated RMS -12 dBFS, peaks under 0.97), encoded.
- **Slots**: each slot plays a playlist of its own. A song set to a slot goes there, the MVP 05 songs that are ticked
  to their own, and each Auto song to the slot with the fewest songs (an empty one first). So up to nine songs each
  keep a Jukebox row, and past nine a row turns over between its few songs; the tab shows where each Auto song went.
  Within a slot, the song played least goes next.
- Nothing is written for the game (no music.txt) while it's MVP 05's nine as they are.

**Tested** (Dec 4): the Music tab imports FLACs through Windows' own decoding, with the progress bar, and the songs play in their slots with their names.
