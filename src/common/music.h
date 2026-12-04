#pragma once
// Music: songs of your own in the game's nine music slots (data/audio/music/menu1-9.asf), each slot a playlist.
// music\music.txt beside the exe lists them (the Launcher's Music tab writes it):
//     <slot 1-9> | <file in music\> | <artist> | <title> | <album>
// When the game opens a slot's file, the next song in its playlist is handed over instead, and the song's names are
// written into the game's text (feeng.loc's EA SPORTS TRAX entries) in memory, so the Jukebox and the "Now playing"
// pop-up name the song that's playing. The game's own files are never changed.
namespace music {
void Load();  // reads music.txt and sets the file hook: at start, before boot
}  // namespace music
