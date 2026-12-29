#pragma once
#include <stddef.h>
#include <cstdint>

// Save backups: at launch, before the game boots, the emulated hard disk's E: drive (hdd\E: UDATA, the saves,
// and TDATA, the game's data) is copied to "save backups\<date> <time>\E" beside the exe. A launch whose
// saves are the same as the newest backup's makes none; only the newest save_backups are kept (0: off), and as
// many of the Launcher's copies of one save (before it changes it).
namespace saves {

inline uint32_t g_keep = 30;  // settings file: save_backups

void Backup();  // GameInfo::init, after the settings load: never stops the game from starting

// The dynasty in play as it is now, copied beside the backups for League News (the regular season's last day,
// src/game/season_end.cpp): payload is a save's as the game would write it, signature the one of the payload it was last
// saved or loaded with, which finds its save among the drive's. Counted apart from the other backups. False if there's no
// such save, or it can't be written
bool KeepSeason(const uint8_t* payload, size_t size, const uint8_t signature[20]);
// a payload's signature, as a save's file has it at 0x14
void Sign(const uint8_t* data, size_t size, uint8_t signature[20]);

}  // namespace saves
