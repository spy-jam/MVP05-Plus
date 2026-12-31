#pragma once
// MVP05-Plus Tools inside the game: F10, or Back + Start held for a second on a controller, opens and closes it.
// While it's open the game gets no controller input, and the controllers move around the menu instead.
#include <atomic>
#include <cstdint>

#include "core/input.h"

namespace tools {

extern uint32_t g_pitcher_recovery;  // percent of the game's between-games stamina recovery (100: as the game)
extern uint32_t g_playing_time_hitters, g_playing_time_pitchers;  // the playing time a role asks: hitters a choice (100 the game's), pitchers a percent (dynasty_data.cpp)
extern uint32_t g_pt_custom[8];  // custom playing time: hitters' four (hundredths), pitchers' four (by the 40th game)
extern uint32_t g_chemistry_effect;  // percent of team chemistry's effect in games (100 the game's; hooks.cpp)
extern bool g_award_full_season;  // short seasons: the season's awards count numbers as if over 162 games (hooks.cpp)
extern bool g_prog_fix_slips;  // progression: ratings don't lose a point to float rounding on rolls meant to hold them (hooks.cpp)
extern bool g_prog_equal;  // progression: in a dynasty, the user's organization develops by the CPU clubs' rules (hooks.cpp)
extern bool g_prog_playing_time;  // progression: last season's big-league playing time counts, for every club (hooks.cpp)
extern bool g_happiness_debug;  // EA's happiness debug lines on the Current Contract screen and the daily chemistry log (hooks.cpp)
extern uint32_t g_playing_time_closers;  // save chances a game a Closer needs, hundredths (20: as the game; hooks.cpp)
extern uint32_t g_injury_length;  // percent of the game's injury lengths in a dynasty (100: as the game)
extern bool g_injury_season;  // short seasons: a new injury's days scaled to the season's length (hooks.cpp)
extern uint32_t g_energy_recovery;  // a day off's energy gain (30: as the game; hooks.cpp)
extern uint32_t g_energy_tired;  // the energy below which players lose points (60: as the game; hooks.cpp)
extern uint32_t g_cpu_budget_growth;  // CPU clubs' budget rise each spring, $100K steps (60: as the game; hooks.cpp)
extern uint32_t g_sim_hitting;  // percent of contact and power in games nobody plays (100: as the game; hooks.cpp)
extern uint32_t g_dynasty_trainer;  // every club's trainer rating in a dynasty, 40-100 (35: the game's; hooks.cpp)
extern uint32_t g_energy_use;  // percent of the game's daily energy loss (100: as the game; hooks.cpp)
extern uint32_t g_cpu_rest_max;  // how many tired regulars a CPU club rests before a game (2: as the game)
extern uint32_t g_cpu_rest;  // CPU clubs resting tired regulars: 0 the game's, 1 as EA's table was laid out, 2 more, 3 never
extern std::atomic<int> g_fo_grade;  // the front office's grade 0-10 (F-A+), -1 none (hooks.cpp, for the Tools menu)
extern std::atomic<float> g_fo_budget_change;  // next spring's budget change at that grade, dollars
extern bool g_sim_cpu_bonus_off;  // games nobody plays: no CPU difficulty bonus to contact and power (hooks.cpp)
extern uint32_t g_memory_mb;  // the Xbox's RAM: 64 (as the console) or 128, with the game's heap grown to match
extern uint32_t g_rain;  // 0 the game's (rain at SBC Park, Safeco at night), 1 at every outdoor park, 2 in every game
extern uint32_t g_audio_output;  // 0 stereo (current), 1 stereo (improved), 2 surround 5.1 (audio/audio.h)
extern bool g_gamecube_loudness;  // the GameCube version's loudness (6 dB more)
extern bool g_gamecube_stereo;  // the GameCube version's slightly narrower stereo
extern bool g_sharp_pixels;  // the game drawn at 480 and each pixel shown as a crisp block, as a console's 480p on a TV
extern bool g_gamecube_bars;  // the GameCube's 448-line picture, black above and below
extern uint32_t g_console_lighting;  // the stadium lighting: 0 the Xbox's, 1 the GameCube's, 2 the PS2's
extern bool g_gamecube_camera;  // the game's 3D view as tight as the GameCube version's (about 10% closer)
extern bool g_daylight_parks;  // day games in daylight at the parks EA lit as dusk (Fenway, ...): lighting and sky
extern bool g_player_full_detail;  // a request for detail level 2 or 3 becomes one for level 1 (hooks.cpp)
// dynasty data tweaks (dynasty_data.cpp): percents of the game's (100: as the game), resign_chance 100 +/- points,
// rookie_quality 1 better / 2 much better
// league balance (off at 100): dev_balance, over 100 pitchers develop more and hitters less, under 100 the other way;
// top_ratings, the percent of a gain above 85 (a fastball above 95 mph) that counts (hooks.cpp)
extern uint32_t g_dev_balance, g_top_ratings;
extern uint32_t g_rookie_06;  // how many made-up rookies in 100 get one of MVP 06's deliveries and stances (0: none; hooks.cpp)
extern bool g_rookie_pitches;  // made-up rookies' pitches break the way real pitchers' do (hooks.cpp)
extern uint32_t g_dev_speed, g_aging, g_retirement, g_contract_prices, g_resign_chance, g_rookie_quality;
// asked for from the Tools menu, done by the game's thread at the end of a frame (src/game/hooks.cpp)
// the Gameplay Adjustments (gameplay_tuning.h: datafile.txt's numbers, tuning.cpp), each at the game's value
extern uint32_t g_contact_effect, g_power_effect, g_zone_effect, g_blown_calls, g_arguments, g_tired_injuries, g_pitch_pace, g_repeat_pitches;
extern bool g_unlock_all;  // the Launcher's Unlock everything: done for each profile that signs in
extern std::atomic<int> g_unlock_request;  // 1: asked, 2: done, 3: no profile signed in
// the payroll budget of the dynasty's own team, kept by the game thread while the menu is open (hooks.cpp): dollars now
// (below 0: none to show), and a new figure to set when the request is 1
extern std::atomic<float> g_budget_now, g_budget_want;
extern std::atomic<int> g_budget_request;
extern std::atomic<int> g_debug_menu_request;  // EA's debug menu: 1 asked, 2 done, 3 not made yet
extern std::atomic<int> g_points_request;  // MVP points: 1 asked, 2 done, 3 no profile signed in
extern std::atomic<uint32_t> g_points_amount;
extern uint32_t g_season_games;  // the schedule's length: counted from schedule.big at start, else season_games

// the display and sound options' effects (bars, sharp pixels, loudness, stereo) from the flags above: at start, and
// again whenever the Display & Sound tab changes one
void ApplyDisplaySound();

bool Open();
// window messages: F10, and Esc closing the menu instead of asking to quit
bool Message(void* hwnd, uint32_t msg, uintptr_t wp, intptr_t lp, intptr_t* result);
void Ui(double fps);
// every polled pad: the open combo, and while open the pad goes to the menu instead of the game
void Pad(int port, input::Pad& p);

}  // namespace tools
