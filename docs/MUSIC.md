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

The SportsTrax pop-up (`fes_sportstrax.fel`) and the Jukebox (`fes_jukebox.fel`) are in `frontend.big`; where they
get each song's artist and title is still to find (likely `data/feeng.loc`).
