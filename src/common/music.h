#pragma once
// Music: songs of your own in EA SPORTS TRAX. music\music.txt beside the exe lists them (the Launcher's Music tab writes
// it), a line a song:
//     <anything> | <file in music\, or a full path> | <artist> | <title> | <album>
// Every song in it has a row on the Jukebox and is turned on and off there (src/game/jukebox.cpp); music\off.txt keeps
// the ones turned off. The game's player has nine places (data/audio/music/menu1-9.asf), and keeps them: when it opens
// one, the next song of the list is handed over instead, every song that's on once around before any comes again, and
// its names are written into the game's text (feeng.loc's EA SPORTS TRAX entries) in memory, so the "Now playing" pop-up
// names it. music\feeng.loc, the game's text with room after each song's names, is served in place of the game's.
// The game's files are never changed.
#include <string>
#include <vector>

namespace music {
constexpr int kMost = 100;  // rows

void Load();  // reads music.txt and sets the file hook: at start, before boot
bool InUse();
int Count();
std::u16string Row(int row);    // artist - "title"
std::u16string Album(int row);
bool On(int row);
bool AnyOn();
bool Playing(int row);  // the song handed over last
void Set(int row, bool on);  // and off.txt
std::vector<bool> All();
void SetAll(const std::vector<bool>& on);
}  // namespace music
