#pragma once
// Music: songs of your own in the game's nine music slots (data/audio/music/menu1-9.asf), each slot a playlist.
// music\music.txt beside the exe lists them (the Launcher's Music tab writes it), a line a song:
//     <slot 1-9, or * for the shared pool> | <file in music\, or a full path> | <artist> | <title> | <album>
// When the game opens a slot's file, the slot's next song is handed over instead: of its own songs and the pool's,
// the one played least (a slot with neither plays from all). The song's names are written into the game's text
// (feeng.loc's EA SPORTS TRAX entries) in memory, so the "Now playing" pop-up names it; each Jukebox row names the
// song playing in it, or the one it plays next. music\feeng.loc, the game's text with room after each song's names,
// is served in place of the game's. The game's own files are never changed.
namespace music {
void Load();  // reads music.txt and sets the file hook: at start, before boot
}  // namespace music
