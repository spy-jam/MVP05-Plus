#include <filesystem>

#include "app/app.h"
#include "kernel/memory.h"
#include "../game/gc_controls.h"
#include "save_backup.h"
#include "day_parks.h"
#include "draft_class.h"
#include "dynasty_data.h"
#include "mods.h"
#include "music.h"

#include "season_length.h"
#include "tuning.h"
#include "tools_overlay.h"

// what the runtime asks of the game; strings must be set, hooks may stay null
const app::GameInfo app::kGame = {
    .title = L"MVP Baseball 2005",               // window and splash
    .short_title = L"MVP05",               // message boxes
    .name = L"MVP05",                      // window classes, crash dumps, handover event
    .log = "mvp05",                        // log file prefix
    .settings = "mvp05-settings.toml",          // settings file beside the exe
    .splash = L"splash",                  // optional splash.png or splash.bmp beside the exe
    .missing = L"The game isn't installed yet.\n\nOpen MVP05-Plus-Launcher.exe in this folder and choose your Xbox disc. "
                L"Then start the game with Launch MVP 05 there.\n\n(Or put your extracted Xbox files in the assets folder by "
                L"hand, with default.xbe directly inside it.)",
    .images = {{"default.xbe", "MVP05"}},  // each recompiled xbe and its exe, for title launches
    .options = {{"gamecube_layout", &gc::g_enabled, nullptr}, {"gamecube_icons", &gc::g_icons, nullptr},  // GameCube controllers play as on GameCube
                {"playstation_layout", &gc::g_ps_enabled, nullptr}, {"playstation_icons", &gc::g_ps_icons, nullptr},  // and PlayStation pads as on PS2
                {"save_backups", nullptr, &saves::g_keep},  // the newest saves backups kept in "save backups" (0: off)
                {"unlock_all", &tools::g_unlock_all, nullptr},  // Unlock everything for whoever signs in
                {"season_games", nullptr, &tools::g_season_games},  // the schedule's length, used if schedule.big can't be counted
                {"pitcher_recovery", nullptr, &tools::g_pitcher_recovery},  // % of the game's daily stamina recovery
                {"injury_length", nullptr, &tools::g_injury_length},  // % of the game's injury lengths
                {"injury_season", &tools::g_injury_season, nullptr},  // short seasons: new injuries scaled to the season
                {"energy_recovery", nullptr, &tools::g_energy_recovery},  // a day off's energy gain (30 the game's)
                {"energy_tired", nullptr, &tools::g_energy_tired},  // the energy below which players lose points (60)
                {"cpu_budget_growth", nullptr, &tools::g_cpu_budget_growth},  // CPU budgets' rise each spring, $100K steps
                {"sim_hitting", nullptr, &tools::g_sim_hitting},  // % of contact and power in games nobody plays
                {"sim_cpu_bonus_off", &tools::g_sim_cpu_bonus_off, nullptr},
                {"cpu_rest", nullptr, &tools::g_cpu_rest},
                {"cpu_rest_max", nullptr, &tools::g_cpu_rest_max},  // tired regulars a CPU club may rest a game (2)
                {"dynasty_trainer", nullptr, &tools::g_dynasty_trainer},  // every club's trainer rating in a dynasty (35: the game's)
                {"energy_use", nullptr, &tools::g_energy_use},  // % of the game's daily energy loss  // CPU clubs resting tired regulars: 0 the game's ... 3 never  // games nobody plays: no CPU difficulty bonus
                {"playing_time_hitters", nullptr, &tools::g_playing_time_hitters},  // the plate appearances a role asks: 100 the game's, 1-3 the Launcher's sets, 0 custom
                {"playing_time_pitchers", nullptr, &tools::g_playing_time_pitchers},  // % of the starts and innings a role asks (0 custom)
                {"playing_time_custom_1", nullptr, &tools::g_pt_custom[0]},  // custom playing time (Dynasty Adjustments)
                {"playing_time_custom_2", nullptr, &tools::g_pt_custom[1]},
                {"playing_time_custom_3", nullptr, &tools::g_pt_custom[2]},
                {"playing_time_custom_4", nullptr, &tools::g_pt_custom[3]},
                {"playing_time_custom_ace", nullptr, &tools::g_pt_custom[4]},
                {"playing_time_custom_starter", nullptr, &tools::g_pt_custom[5]},
                {"playing_time_custom_spot", nullptr, &tools::g_pt_custom[6]},
                {"playing_time_custom_relief", nullptr, &tools::g_pt_custom[7]},
                {"chemistry_effect", nullptr, &tools::g_chemistry_effect},  // % of team chemistry's effect in games
                {"award_full_season", &tools::g_award_full_season, nullptr},  // short seasons: awards as if over 162 games
                {"prog_fix_slips", &tools::g_prog_fix_slips, nullptr},  // progression: no lost points to rounding
                {"prog_equal", &tools::g_prog_equal, nullptr},  // progression: your organization by the CPU clubs' rules (dynasty)
                {"rookie_06", nullptr, &tools::g_rookie_06},  // % of made-up rookies with MVP 06's deliveries and stances (its mod on)
                {"rookie_pitches", &tools::g_rookie_pitches, nullptr},  // made-up rookies' pitches break as real pitchers' do
                {"prog_playing_time", &tools::g_prog_playing_time, nullptr},  // progression: last season's playing time, every club
                {"happiness_debug", &tools::g_happiness_debug, nullptr},  // the game's happiness numbers and chemistry log
                {"playing_time_closers", nullptr, &tools::g_playing_time_closers},  // save chances a game, hundredths (experimental)
                {"memory_mb", nullptr, &tools::g_memory_mb},  // the Xbox's RAM: 64 or 128 MB
                {"player_full_detail", &tools::g_player_full_detail, nullptr},  // every player's most detailed model
                {"daylight_parks", &tools::g_daylight_parks, nullptr},  // day lighting and sky at the dusk-lit parks
                {"gamecube_camera", &tools::g_gamecube_camera, nullptr},  // the GameCube version's closer view
                {"console_lighting", nullptr, &tools::g_console_lighting},  // 0 Xbox, 1 GameCube, 2 PS2 lighting
                {"gamecube_bars", &tools::g_gamecube_bars, nullptr},  // the GameCube's black bars above and below
                {"sharp_pixels", &tools::g_sharp_pixels, nullptr},  // drawn at 480, its pixels shown crisp
                {"audio_output", nullptr, &tools::g_audio_output},  // 0 stereo (current), 1 stereo (improved), 2 surround 5.1
                {"gamecube_loudness", &tools::g_gamecube_loudness, nullptr},  // the GameCube version's loudness
                {"gamecube_stereo", &tools::g_gamecube_stereo, nullptr},  // and its narrower stereo
                {"rain", nullptr, &tools::g_rain},  // 1: the game's rain at every outdoor park, 2: in every game  // EA's depth of field, off on the Xbox
                {"dev_speed", nullptr, &tools::g_dev_speed},  // dynasty data tweaks (dynasty_data.cpp)
                {"aging", nullptr, &tools::g_aging},
                {"dev_balance", nullptr, &tools::g_dev_balance},  // over 100: pitchers develop more, hitters less
                {"top_ratings", nullptr, &tools::g_top_ratings},  // % of gains above 85 that count (hooks.cpp)
                {"retirement", nullptr, &tools::g_retirement},
                {"contract_prices", nullptr, &tools::g_contract_prices},
                {"resign_chance", nullptr, &tools::g_resign_chance},
                {"rookie_quality", nullptr, &tools::g_rookie_quality},
                {"contact_effect", nullptr, &tools::g_contact_effect},  // Gameplay Adjustments (gameplay_tuning.h)
                {"power_effect", nullptr, &tools::g_power_effect},
                {"zone_effect", nullptr, &tools::g_zone_effect},
                {"repeat_pitches", nullptr, &tools::g_repeat_pitches},  // alike among the last 11 (8; 12 never)
                {"blown_calls", nullptr, &tools::g_blown_calls},
                {"arguments", nullptr, &tools::g_arguments},
                {"tired_injuries", nullptr, &tools::g_tired_injuries},
                {"pitch_pace", nullptr, &tools::g_pitch_pace}},
    .load = nullptr,                      // reads more from the settings file's toml::table
    .save = nullptr,                      // writes more into it
    .init = [] {                           // after the settings load, before the window and boot
        mem::SetPhysicalSize(tools::g_memory_mb);  // the Xbox's RAM, before boot maps it
        tools::ApplyDisplaySound();       // GameCube bars, sharp pixels, GameCube loudness and stereo (tools_overlay.cpp)
        saves::Backup();                   // the saves as they were, before this session touches them
        season::FromSchedule();            // the season's length: the games in the installed schedule
        mods::Load();                      // the mods that are on (mods/mods.txt), for the tweaks to start from
        dayparks::Apply();                 // day games in daylight at the dusk-lit parks, if asked (clears its last copies)
        tuning::Apply();                   // the game's tuning (datafile.big) as the Game Tweaks ask
        draftclass::Watch();               // which dynasty is played, for its draft class from MVP 06
        dynastydata::Apply();              // the dynasty's data tables (development, contracts, ...) as they ask
        mods::Mount();                     // then the mods' folders, after the tweaks' (which win)
        music::Load();                     // songs of your own in the music slots (music/music.txt), ahead of all
        gc::Init();
    },
    .loaded = dynastydata::PlayingTime,   // image in memory, before its entry point runs: the playing time players expect
    .window = gc::Window,                  // the game window is up: the button art for the controllers connected
    .message = tools::Message,             // F10: the Tools menu
    .ui = tools::Ui,                       // the Tools menu, when open
    .pad = [](int port, input::Pad& p) {   // GameCube controllers: buttons by name; then the Tools menu's combo
        gc::Pad(port, p);
        tools::Pad(port, p);
    },
    .rumble = gc::Rumble,                  // PlayStation pads: the PS2's motor
};
