# MVP05-Plus Beta 4.2

## Console Patcher (new tool, test)
- **Console Patcher** (*Tools*): puts a schedule from the *Schedule* tab into a GameCube, Xbox or PS2 copy of the game, with its season length (the season goes on to the playoffs by itself) and the dynasty goals sized for it. Saved as a new image beside yours; an Xbox game folder is patched where it is, its changed files kept to put back.
- **Mods on a console:** the mods that are on in the *Mods* tab replace the disc's files of the same name (files the disc doesn't have are left out). Made for the Xbox and PC, so on GameCube or PS2 art and models may not work.
- **Use my MVP05-Plus setup...** sets the page to your current schedule, mods, Dynasty Adjustments and Gameplay Adjustments, after listing what goes in and what can't.
- **Edit... for the console alone:** beside Mods, Dynasty Adjustments and Gameplay Adjustments, to make a console copy different from your MVP05-Plus. MVP05-Plus keeps its own; *Same as MVP05-Plus* goes back.
- **Your own schedules** are in its list with the rest, and you can create or import one there without changing MVP05-Plus's.
- **Patch files:** also save a patch file (.xdelta) others can apply to their own copy of the disc, in the Console Patcher (*Apply a patch file...*) or with xdelta3. It only applies to the same, unchanged dump.
- **What was patched** is kept on the disc and shown when you open it again.
- **Your Gameplay Adjustments on a console:** all of them, on GameCube, Xbox and PS2.
- **Your Dynasty Adjustments on a console:** the same on GameCube, Xbox and PS2: Pitchers' rest 50%, Energy use, Energy recovery, Tired below, Injury length, Short-season injuries, CPU rests a game, CPU resting, Trainers, CPU budgets, Team chemistry's effect, Hitters', Pitchers' and Closers' playing time, Player development, Aging, Retirement, Re-signing and Rookies. On a console, Trainers apply to owner mode too. The page lists which of yours go in and which are for MVP05-Plus only (Contract prices, Short-season awards, the progression fixes and Sim games).

## Save Editor
- **Breaks** (*Players*, *Pitching*): pick which way each pitch breaks, such as *Down, glove side*. The game has this for every pitch but never shows it. Picking another type of pitch sets the way that type usually breaks.
- **Contract is in the Players tab** now, with the same Find as his ratings and pitching.
- **A longer player list:** Find shows five players at a time instead of three, in the same size window.
- **Everything where you'd look for it:** plate discipline, bunting, star power and top prospect are in *Ratings*, and a pitcher's pickoff move and delivery are in *Pitching*. *Details* has the tendencies, spray chart and look.
- **Player card from the Trade Finder:** double-clicking a player in the Trade Finder now opens his card on top of it.
- **Clubs in alphabetical order** in the Trade, Trade Finder, Lineups and Transactions lists.

## League News
- **Award races match the game:** the races and the winners now come from the formula the game uses for its MVP Inbox race updates and its awards, so League News names the same winners.
- **All-Star vote:** from mid-season to the All-Star Game, the game's All-Star standings at each position with vote totals, your club's players marked (in, or next in line), and a weekly story.
- **More full stories:** milestones (the career line and the all-time list around him), new division leaders (the race and the head-to-head), winning and losing streaks (every game of it and what's next), big-league injuries of ten days or more (who fills in), and the players of the week (both leagues, with the runners-up).
- **Rookies** follow the game's rule: under 30, with at most 30 big-league games before the season (15 for a pitcher).

## In the game
- **Front office grade** (Tools menu, F10, *Dynasty*): your grade so far this season, F to A+, and what it would do to next spring's budget. C- or lower brings the front office's warning, and F gets you fired.
- **New Graphics settings, by Ari Karate** (*Settings*, *Graphics...*), all off by default (test):
  - **Anti-aliasing:** smooths jagged edges, from Low (FXAA) to Ultra (drawn at twice your screen's size).
  - **AMD FSR 1:** draws the game smaller and sharpens it up to your screen's size, for a faster picture on a slower PC or a Steam Deck. It sets the render scale while it's on.
  - **Faster rendering:** common graphics are made ready at startup, for fewer hitches.
- **Ultrawide, by Ari Karate** (*Settings*, *Aspect ratio*, test): more of the field at the sides on a screen wider than 16:9. Menus stay 16:9.
- **Audio output** (*Settings*, *Audio…*, and F10, *Display & Sound*): the game places its sounds among five speakers, and until now only the loudest on each side was heard. *Stereo (improved)* plays them all, so sounds a little off centre are heard there; *Surround 5.1 (test)* sends each to its own speaker, with Windows set to 5.1. *Stereo (current)* stays the default.
- **All-Star votes:** the Votes column on the game's League News screen, always blank before, now shows each player's votes, the same as League News.

## Gameplay Adjustments (new tool, test)
- **Gameplay Adjustments** (*Tools*): how games play, in every mode, on sliding bars like Dynasty Adjustments. Everything starts at MVP 05 Default.
- **Hitting:** Contact's effect, Power's effect and Hot and cold zones: how much each one counts.
- **Pitching:** CPU pitchers' pace (how long they wait before a pitch) and Tired pitchers' injuries (how tired a pitcher has to be before he's in danger).
- **Umpires:** Blown calls on close plays at a base (needs the game's Base Umpire Blown Calls option on) and Arguments.
- **Type your own number** in the box beside any bar, here and in Dynasty Adjustments. It can be between the bar's steps, and for some settings past its end (Injury length goes from 10% to 400%).

## Dynasty Adjustments
- **On tabs:** Season, Rest, Playing time, Development, Money and Sim games, every setting on one line.
- **Sliding bars** for the settings that are amounts (pitchers' rest, injury length, development, aging, retirement, contract prices and more). The line under each bar says what that spot does, and names it when it's one of the old choices (Five-man rotation, Much later, ...).
- **Awards in short seasons** (on by default): the award races and All-Star votes use 162-game paces, so a reliever's few great innings no longer outweigh a hitter's whole short season.
- **Player development**, three new settings, off by default:
  - **Rating slips:** rounding costs some ratings a point each spring even when they should hold, so 85 and 90 fielders slide to 80. Fixed, they hold.
  - **Your organization:** the game develops your players by stricter rules than the CPU clubs', counting coaches a dynasty doesn't have and this season's playing time before anyone has played. Set it to the same as the CPU clubs.
  - **Playing time's effect:** last season's big-league playing time counts, for every club. Players who barely played gain less and drop more, fading out at 200 plate appearances or 50 innings, scaled to the season.
- **League balance** (off by default), for long dynasties. By default, hitters gain on pitchers every year and the top ratings fill up, so after 20 seasons it's a league of 90+ hitters and 98 mph fastballs.
  - **League balance:** a bar from hitter friendly to pitcher friendly, for how often each side's ratings go up and down each spring. Also in the Console Patcher.
  - **Top ratings:** how much of a gain above 85, or above 95 mph for a fastball, counts. Ratings already that high aren't lowered.
- **Rookies' pitches** (off by default): the circle changes, forkballs, knuckle curves, palmballs and slurves of the pitchers the game makes up each year break straight up, and their two-seamers run the wrong way. This makes new ones break like real pitchers'. Also in the Console Patcher.
- **Short-season injuries** (off by default): in a season shorter than 162 games, a new injury lasts the same share of the season as in a full one, so a 40-day injury is 16 days in a 64-game season. Even the longest injuries heal within the season. Suspensions aren't changed.
- **Trainers** (dynasty): a club's trainer makes its new injuries up to 40% shorter (rated over 70) or longer (under 70), and clubs whose trainer the game can't find count as 36. Set every club's trainer from 40 to 100, or *Off* (70) so trainers don't change injury lengths. Owner mode keeps its trainers.
- **Energy recovery:** the energy players get back on a day off, from +5 to +60 (the game's is +30). Needs the game's Energy Level Effect option on.
- **Tired below:** the energy where players start to tire, from 20 to 90 (the game's is 60). Tired players lose up to 10 points of contact, power and speed and 3 steps of fielding.
- **Energy use:** how much energy players lose from playing, 50% to 300%. By default an everyday player loses only 1-3 a game and a catcher about 10, so few regulars ever tire enough to sit; more makes the CPU rest its regulars, and use its bench, as the season wears on.
- **CPU rests a game:** up to 1-6 tired regulars a CPU club may rest before a game (the game's limit is 2).
- **CPU resting:** before each game the CPU clubs rest up to two tired regulars. EA built in less resting late in the season and in the playoffs, but a slip keeps the early-season rate all year. Choose *Less late in the season*, *More rest* or *Never*. Tired below moves it too.
- **CPU budgets:** every CPU club's budget goes up $6M every spring with no end, so Budgets hold them back less each season. Set it anywhere from $6M down to no change.
- **Sim games** (test), for the high batting averages in simulated games:
  - **Sim hitting:** contact and power a little lower in simulated games, down to 80%.
  - **CPU difficulty bonus:** on All-Star and MVP, CPU hitters get a bonus. In a simulated game both clubs are the CPU's, so it only adds hits. Leave it out of simulated games.
  - Games you play aren't changed.

## Fixed
- **Season awards after the regular season:** once the playoffs began, the game worked its award winners out from the playoff games alone, so a reliever with a few scoreless innings could be named MVP over the season's best player. Awards now come from the season just played.
- **Windows that ran off the screen:** a pop-up taller than the screen, like the Trade Finder on a laptop, now opens to fit above the taskbar, with its lists shortened.
- **League News award races in the postseason** counted the clubs' playoff records instead of their regular-season records.
- **Injury length** also changed suspensions; now only injuries. A trainer's extra days are no longer scaled a second time.
- **Settings file:** one line the game couldn't read in mvp05-settings.toml used to lose every setting. The game now skips that line and keeps the rest.
- **Add to Steam:** adding or removing MVP05-Plus could take your other non-Steam games off Steam's list, if the list couldn't be read or another program had written it. Now only MVP05-Plus's own entry is ever touched, a list that can't be read is left alone, and a copy is kept beside it first.
- **Installing from a compressed disc image** (.rvz, .chd): when DolphinTool or chdman wasn't found, the install stopped without a word. It asks where it is again.
- **Standings Projector** (Launcher and in the game) could pick the wrong table, a club off or the minors'. It now reads the majors' standings where the game keeps them, and doesn't project a save from the playoffs.
- **Free agents missing from the Save Editor:** players EA also put on its hidden bonus teams never showed under *Sign Free Agents*, and disappeared from it once let go. In a roster save that includes Carlos Delgado and Magglio Ordonez.
- **Trades:** a pitcher who came for a hitter on the bench got no job on his new staff.
- **Importing a save:** picking another file while one was converting could change what was imported.
- **League News:** after going back to an earlier save, trades and moves from a backup made at the start of the playoffs could show up in it.
- **League News, trades in the All-Star break:** in a short season, trades and moves made during a long break were dated a year early, so they had no story and showed up among last season's trades. Editions already published are put right the next time you publish.
- **League News wording:** a look through every kind of story. Milestones only give a rank when the player is on the all-time list, opening-day stories no longer say every club is in first or call last season's numbers this season's, the deadline story knows when it's deadline day, and season previews only call a player new if he came over the winter.
- **League News after the season:** the last standings and power rankings no longer talk as if there were games left. Free agent picks are graded from the final board only, and a traded minor leaguer's numbers stay with the farm club he had them for.
- **League News wouldn't publish** when a good player with no at-bats was unhappy about it. Now one story that can't be written never stops the rest.
- **League News All-Star starters:** the shortstop and the third baseman were listed at each other's positions.
- **League News, month by month:** two clubs tied for first are called tied, unsigned players are no longer "signed" by EA's hidden clubs, and unhappy players don't all say the same thing.
- **League News names:** the injured list is now the Disabled List, as the game calls it, and an outfielder's page gives his own spot (Gary Sheffield: RF, secondary OF, where it said OF twice).
- **Rookies** (*Dynasty Adjustments*) did almost nothing: each winter's rookies took the star level of the players they replaced, whatever it was set to. Now it decides their star levels, with new choices that keep a long dynasty in line. Also in the Console Patcher.
- **Goals in a short season:** "X home runs by Y players", "X wins by Y pitchers" and 40/40 could need one more than the goals screen showed. They're now met at the number shown.
- **Re-signing and Retirement** (*Dynasty Adjustments*) are described as they work: Re-signing is for the CPU clubs, and for yours when you leave it to the game; good players retire less than their age says.
- **Save Editor, pitchers' pitches:** after Save pitching or Create player, all of a pitcher's pitches broke straight up, a slider or curveball included, as if they rose. The direction (no screen shows it) is now kept. Pitchers changed before are put right the next time you save any change to that save: as a backup or the game's database had them, or their pitch types' usual way.
- **Save Editor, roster saves:** Player Info (and names) wouldn't save for players born before 1971, and everyone's age showed as 27.
- **Save Editor, long contracts:** saving a player with 6 or 7 years left cut him to 5.
- **Save Editor, two saves with the same name and time:** after a change, the editor could move to the other one.
- **Save Editor, smaller fixes:** a 101 mph fastball is allowed (Nolan Ryan's), a left-hander made a right-hander has his pitches turned around too, ratings spreadsheets saved by Excel with accented names or semicolons import, and the copy you're restoring retired players from stays picked.
- **Saves, a fifth save:** the game shows four of each type, but Copy, Import as a new save and Restore could make a fifth it never showed. A copy or an import now waits unticked in your list, and the list says so when too many are active.
- **Saves, Rename and Copy** left a save's League News history and its earlier backups behind under the old name.
- **Saves, exporting an unticked save** looked for the game's folder in the wrong place, for the copy it keeps of your memory card too.
- **Backups:** the copies made before each Launcher change counted with the game's own, so a long evening in the Save Editor could push out all of the game's. Each kind now keeps its own number.
- **Restoring a backup** that can't be finished puts your save back as it was, and an interrupted one no longer leaves an extra save in the list.
- **Import a save** works when your only saves of that type are unticked, and closing its window early no longer shows an error.
- **Bring it over** (an older MVP05-Plus into a new folder) left your mods, songs, League News, screenshots, unticked saves and the GameCube and PS2 stadium lighting behind. They come along now, and the Launcher restarts so every tab shows them.
- **Settings, Defaults** also switched Unlock everything off. It's left as it is now.
- **Music** follows a mod you've just turned on or off when you launch the game, without closing the Launcher first.
- **Rain** fell in the four domes (the Astrodome, the Metrodome, Olympic Stadium and Tropicana Field) and never at six outdoor parks, Veterans Stadium among them. The domes stay dry now.
- **Stadium lighting:** *GameCube* and *PS2* turn off the haze the Xbox has at 10 day parks (Wrigley Field, Yankee Stadium, SBC Park and Shibe Park among them), as those versions have none.
- **GameCube view** leaves the Create a Player screen as it was, as the GameCube does.
- **Player development's line** showed too high a chance above 120%: the game keeps a player's chances from adding up past 100%.

# MVP05-Plus Beta 4.1

Trades, free agents, lineups and created players in the Save Editor, now for roster and owner saves too, and deeper League News.

## Highlights
- **Trades** (*Save Editor*): up to three players a side between any two organizations, MLB or farm, hitters for pitchers included. As you pick, each club's answer by the game's trade check, with both payrolls against their budgets. Trades go into the game's trade log.
- **Trade Finder:** pick players to give, to get, or both, and it finds trades the other club would take. Fill in with anyone, MLB players only or prospects only, and see the best for you first or the fewest players.
- **Lineups:** every club's four lineups and pitching staff, with the game's open bullpen spots, who starts next, and each player's overall, energy or stamina, and mood.
- **Create player:** a new free agent with your name, position and a starting level for his ratings, ready to fine-tune and sign.
- **Roster and owner saves:** the Save Editor, now the Dynasty/Roster/Owner Save Editor and first in *Tools*, opens both, with an *Owner* tab for the owner's books.

## Save Editor
Each change backs up the save first, as before. With a roster save picked, the tabs that need a season are hidden.
- **Players** (new tab): find a player once for his *Ratings*, *Pitching*, *Player Info* and *Details*. The tab only grows while *Details* is open.
- **Player Info:** name, number, bats, throws, height, weight and birth date. In a dynasty, his injury's days left and *Heal* (or *Lift suspension*); a healed player stays on the injured list until you activate him in the game.
- **Positions:** a position player's position and secondary on *Ratings*, with the game's choices (any other position, OF, IF or UTIL). A pitcher's SP or RP is on *Pitching*.
- **Details:** plate discipline, bunting, star power and the top prospect flag; how often a hitter chases, takes and misses fastballs and breaking balls against each hand; his spray chart; a pitcher's pickoff move and delivery; and his look.
- **Create player** (*Players* tab): name, position, bats and throws, age, number and a level for every rating (Prospect, Average, Good or Star). He takes the worst free agent's place, with its stats and history cleared. Dynasty and owner saves.
- **Lineups** (new tab): drag a player to move him in the batting order or swap him with the bench, drag a pitcher onto another to swap roles, or use the buttons. Move a pitcher into an open long relief, middle relief or setup spot to change his role; each role keeps at least one. *Set as next starter* puts the rotation back after a spot start.
- **Mood and team chemistry** (*Lineups*): each player's happiness, and your club's team chemistry, which moves its ratings in every game by up to 7% either way.
- **Trade** (new tab): up to three a side, the same number each way. Each player takes the roster spot of one going the other way, so a prospect traded for a big-leaguer swaps levels. Hitters can go for pitchers: staffs and lineups refill, and a big-league club keeps at least nine pitchers. Your club comes up first, here and in *Lineups* and *Transactions*.
- **Would the CPU take it?** (*Trade*): each club's answer as you pick, by the game's Fair Trades check. Ratings at a player's position count most, then a low salary, youth and star power. A club won't give up the best player in the deal for less, and injured players can't be traded.
- **Budgets and the deadline** (*Trade*): each club's payroll after the trade against its budget. If a club would go over, or it's past the July 31 deadline, it asks before making the trade anyway. Both follow your dynasty's Budgets, Fair Trades and Trade Deadline settings.
- **Transactions** (new tab): *Sign Free Agents* and *Call Ups/Send Downs*. The player signed or called up takes the spot of the one let go or sent down, and both moves go into the game's transactions.
- **Player card:** double-click or right-click a player in any list for his picture, info, contract, ratings and stats year by year, with OPS+ or ERA+ for the dynasty's seasons.
- **Player lists:** sorted by overall as in the game, or by any column with a click. The overall is MVP05-Plus's, from the value the game rates players by for contracts and trades (the game itself only shows bars).
- **Contract tab:** change a player's status (the role he expects) and see the role his playing time earns, his happiness out of 100, and what he'd ask for in contract talks. *Force contract happiness* makes him content with the deal he signed.
- **Personality** (*Contract*, *Personality...*): the hidden personality that decides what his happiness cares about most: his own play, the team, his role or his contract. The game never names them; *Contract first*, *Role first*, *Balanced* and *Team first* are MVP05-Plus's.
- **Owner tab:** the owner's books as the game keeps them: revenue so far and expected, item by item, expenses, net income, home games and average attendance.
- **Renamed:** *Take control* is now *Change Team* and *Bring him back* is *Restore Player*. Each tab's save button now sits on the left, under what it saves.
- **Contracts in roster saves:** roster saves keep pay and years too, so a custom roster can carry real salaries into a new dynasty.
- **Ratings by spreadsheet:** export every player's ratings to a CSV, change them in a spreadsheet, and import it back. Only what you changed is written. Export from a roster save and import into a dynasty to bring a roster update into a running dynasty.
- **Compare a backup** (*Saves → Backups*): pick a save and *Compare with now* to see what changed for each player since then: clubs, contracts, status, ratings, positions, player info and injuries.

## League News
- **Players of the Month:** now a full story, with each league's player and pitcher of the month, their month and season so far, the runners-up, and the month's best and worst clubs. Hitters are now ranked by runs created, so a big month beats a hot handful of at-bats (Players of the Week too).
- **Deadline grades:** every club that made a deal gets a grade, judged by its biggest deal. Winners and losers get a write-up, and the clubs that came out about even get a line each.
- **Call-ups and send-downs:** a top prospect or young star getting the call gets his own headline, with his age and whether it's his first time in the majors. So does a veteran sent down after five or more big-league seasons: how long he's been in the majors, how he was playing, whether the move is a surprise, and what's left on his contract.
- **Injuries behind roster moves:** a player called up when a teammate went on the injured list is said to take his spot, with the injury. One sent down when a teammate came back made room for him.
- **New closers:** when a club changes its closer, who took over, where the old closer went, and how both have pitched.
- **Trading block:** a notable player (or one of yours) newly put on his club's trading block gets a story. If he's traded, the trade story says how long he'd been shopped.
- **Injury history:** a player's second or third trip to the injured list this season, or the same injury that sent him there before.
- **Unhappy players:** the stories about a player unhappy with his playing time now follow the game's rule: his status against how much he's playing. They now pick the players the game itself says are the least happy.
- **Clubhouse:** the power rankings name the happiest and unhappiest clubhouses and give your club's team chemistry, with what it's worth in your games. A good player unhappy with his contract (signed for the least he'd take) gets a story, and an unhappy player put on the trading block is said to be unhappy.
- **More history kept:** League News now remembers each club's pitching roles, lineups and trading block, and each player's trips to the injured list, suspensions and prospect and star changes, plus the standings on each day it's run. It builds up from your first run.

## Launcher
- **Playing time** (*Dynasty Adjustments*): choose how many times a hitter has to bat a game to be happy with his role. By default: Indispensable 4.2, Everyday 3.5, Situational 2.65, Backup 1.35; *Rounded down* makes them 4, 3, 2 and 1, and there's a bench friendly and a strict set too, or *Custom...* for your own four. Pitchers get the same: the starts an Ace needs and the innings a reliever needs, from the game's 8 starts and more than 16 innings by the 40th game, or your own.
- **Closers' playing time** (*Dynasty Adjustments*, experimental): how often a closer needs a save chance to count as a Closer, from the game's one every 5 games to one every 10.
- **Team chemistry's effect** (*Dynasty Adjustments*): how much your club's team chemistry changes its ratings in a game. By default it's up to 7% either way; *Half* makes it 3.5%, *Strong* 10.5%, *Double* 14%, and *Off* turns it off. The game's Team Chemistry Effect option has to be on for any of it.
- **Happiness numbers** (*Dynasty Adjustments*): turns on EA's own debug lines on the Current Contract screen, each part of a player's happiness and the total, so you can check them in the game, and logs your club's team chemistry each day to happiness-log.csv beside the game.
- **Smoother tabs:** switching tabs no longer lays out every tab again, so the Save Editor's busier tabs don't slow it down.
- **Settings save automatically:** *Display*, *Graphics*, *Audio* and *Dynasty Adjustments* now save as soon as you change something, so there's no Save button to forget.
- **Low res pixels:** *Sharp pixels* is now called *Low res pixels*. It was being turned on for a sharper picture, when it does the opposite: it draws the game at 480p (720p in Xbox 720p mode). The Display settings now say when it's on and the render scale isn't being used.

## Fixed
- **GameCube button art, Pitch History:** the arrows for the last and next at-bat now show the C stick, as on the GameCube, not L and R (re-add the GameCube disc in Install).
- **Crash with long song names:** a custom soundtrack song with a long title could crash the game going back to the menus. Song names are now kept to what EA's own soundtrack used: up to 30 characters each (the album, then the title, cut first).
- **Players of the Month** counted full season totals when the schedule skipped a month (a short season).
- **League News ages:** players the dynasty created (draftees) were given the age and star power of the retired player whose slot they took in the game's database.
- **Trade grades:** clearer wording when the two players in a deal are about equally good.
- **League News wording:** the Red Sox' and White Sox' possessives (it said "Red Sox's"), names ending in s ("Jones'", including the power rankings' leaders), and a few sentences that started with a number.

## Updating
*Settings → Updates*.

# MVP05-Plus Beta 4.0

The Dynasty Save Editor, custom soundtracks, Add to Steam, and League News reworked from the ground up.

## Highlights
- **Dynasty Save Editor** (*Tools*): change a saved dynasty's players with the game closed. A pitcher's pitching (stamina, fastball, and any of the game's 14 pitch types with its movement, control and velocity), a player's ratings (contact and power against lefties and righties, speed, fielding and running) or contract (pay and years left, with the team's payroll against its budget). Bring a retired player back as a free agent from a backup of the save, with his ratings, pitches and career. The save is backed up before each change.
- **Tools, tidied up:** the Payroll Budget and the Team Changer are now the Save Editor's *Budget* and *Team Changer* tabs (they still work on owner mode saves), so *Tools* lists four: Dynasty Adjustments, Dynasty Save Editor, Playoffs Editor and Standings Projector.
- **Custom soundtracks** (new *Music* tab): import your own music files (MP3, WMA, M4A, FLAC or WAV), or the soundtrack from any MVP game (2003, 2004, 2005, MVP 06 and 07 NCAA, on any console) and any PS2 MLB The Show game, with experimental support for the PS3 Show games. Songs keep their titles and artists, show up in the Jukebox, and each game gets its own section. Turn any song on or off, including MVP 05's. The game's files are never changed.
- **Add to Steam** (*Settings*): one button puts the game in your Steam library, with artwork made from your own disc. On SteamOS and Linux it's set to run with Proton, with the GameCube adapter's launch option. Close Steam first.

## League News, reworked
League News has been rebuilt for 4.0. It now writes full stories with far more depth than before, and remembers your whole dynasty.
- **Full stories:** trades with grades for each side, game stories, weekly power rankings, the trade deadline, offseason grades, scouting reports, awards, the All-Star Game, report cards and the free agent big board, each on its own page.
- **Box scores:** every game gets one, and stories use them: stars of the game, big games, key hits, errors, blown leads and probable pitchers.
- **Players as they are now:** players are judged by their current ratings in your save and their recent seasons, and described like a scout would ("an elite glove", "a plus slider").
- **Dynasty history:** every season, champion, award, trade and contract is kept, so stories call back to them ("a rematch of the 2008 ALDS") and a year later a trade gets revisited.
- **Pennant races:** magic and elimination numbers, playoff chances, clinching stories and postseason previews.
- **Trade Machine:** try out a trade between any two clubs and see how each side grades it.

## Updating
From Beta 2 through 3.4: *Settings → Updates*. From Beta 1: unzip into a new folder and bring your old one over when the Launcher asks.

# MVP05-Plus Beta 3.4

## New in 3.4
- **Trade deadline in League News:** from mid-June to the July 31 deadline, the buyers and where they stand in the race, with what each needs (a position, SP, RP or CP, left-handed or right-handed...), the sellers and their top trade chips, every club's trading block (from the game) with the clubs interested in each player, a few veterans and expiring contracts on losing clubs who could be on the move, trade talk in the headlines, and the big-league deals as they happen. A week past the deadline it wraps up the deadline's deals. All of it follows the dynasty's Trade Deadline setting: with it off there's no deadline coverage, but trades still get their stories.

## Fixed in 3.4
- **League News at the All-Star break:** League News stopped with "Something went wrong" once the All-Star Game was in the schedule. The All-Star Game is now left out of the standings, scores and matchups.

## New in 3.3.1
- **Team Changer on a saved dynasty:** in the Launcher (*Tools → Team Changer*), take over another organization in a dynasty or owner mode save with the game closed, as the Playoffs Editor can. The save is backed up first.

## New in 3.3
- **League News from the game:** *Open League News* in the Tools menu's Dynasty tab (F10) opens your newest dynasty or owner mode's League News in your browser.
- **League News, past seasons:** a past season's club on a player page opens that club's season page, with the hitting and pitching of the players still in your save.
- **League News:** the logo goes back to the front page.
- **480p is real 480p:** with 720p off, the game now runs in progressive 480p, as on an Xbox with HD cables (it was running in 480i).
- **GameCube options** (*Settings → Graphics…* and the new *Audio…*, all off by default):
  - *GameCube view:* the field about 10% closer, as the GameCube version shows it.
  - *GameCube bars:* thin black bars above and below, as on a GameCube (made for 480, 4:3).
  - *Stadium lighting:* the Xbox's, the GameCube's or the PS2's (needs that disc added in Install).
  - *Sharp pixels:* drawn at 480 with each pixel shown crisp, as a GameCube in 480p on a TV.
  - *GameCube loudness* and *GameCube stereo* (*Audio…*): as loud as the GameCube version, and its slightly narrower stereo.
- **GameCube script font:** with GameCube button art, the screen titles are in the GameCube's font (re-add the GameCube disc in Install).
- **TV 480p** (*Settings*): fullscreen 480p with black bars at the sides, as a console on a widescreen TV.
- **Display & Sound in the game** (F10 → *Display & Sound*): the GameCube options change while you play, and are saved. Stadium lighting changes the next time the game starts.

## Fixed in 3.3
- **Crash when leaving a game:** a rare crash on the way out of a game, which lost the game's result.

## Fixed in 3.2.1
- **League News:** injured players are listed with their current club. A player who had left your organization could still show in your injury report.
- **League News:** players still on the 15- or 60-day injured list after healing are in the injury report, with the days left on the list (as the game's Disabled List shows them).

## New in 3.2
- **Keyboard as a controller:** when the game starts with no controller plugged in, the keyboard plays as controller 1 (arrows, W A S D, Enter, Backspace and more). Plugging in a controller takes over. Keys can be changed in `[keyboard]` in `mvp05-settings.toml`.

## New in 3.1
- **Your saved options load at startup:** your newest Options save is applied when the game starts and again after Press Start, so you no longer need Options → Load.
- **Jukebox options persist after loading a dynasty save:** a dynasty or owner mode save no longer turns back on the songs you turned off in your Options save.
- **League News, all-time leaders:** an All-time leaders page with the record books as they stood through 2004, where your league's players climb the lists. Milestone watch shows who's climbing, player pages show each player's all-time ranks, and there's a headline when someone passes a great.
- **Fixed:** player names on the full Milestone watch page, and positions and ages for players the dynasty made (farm report, injuries, rosters, player pages).

League News, mods, Game Tweaks, custom season schedules, short seasons that end on their own, and active and inactive saves.

## Highlights
- **Mods** (new *Mods* tab): add a mod from a folder, files or a zip. Each file replaces the game's matching file. Turn mods on or off, rename, export as a zip or remove them. If two mods change the same file, the one added first wins. Your game files are never changed.
- **Create a schedule** (*Schedule → Create a schedule…*): any even number of games from 12 to 162, half at home, in 2 to 4-game series. Choose interleague matchups, natural rivals and the All-Star host, with a different season for each dynasty year.
- **Share a schedule** (*Schedule → Export…*): as a small zip, which *Import a schedule…* takes as it is.
- **Short seasons end on their own:** a season under 162 games goes to the playoffs by itself, whichever schedule is installed.
- **Dynasty goals fit the season:** win, home run and win percentage goals scale to your season's length.
- **Drag and drop:** mods onto *Mods*, saves onto *Saves* or *Import a save*.
- **Payroll Budget** (*Tools*): change your team's payroll budget, and the owner's bank balance in owner mode.
- **Unlock everything** (*Settings*): all stadiums, teams, players, jerseys and Legends without spending MVP points.
- **EA's debug menu** (F10 → *Extras*): the developers' own menu. It can break a game in progress (being tested).
- **Game Tweaks** (all off by default):
  - *Dynasty adjustments* (*Tools*): pitcher rest (five-man rotation), injury length, player development, aging, retirement, contract demands, re-signing and star rookies.
  - *Graphics…* (*Settings*): more detailed players away from the play, day games in daylight at dusk-lit parks, rain at any outdoor park, and the GameCube options.
  - *Audio…* (*Settings*): GameCube loudness and stereo.
  - *Mods* tab: double the game's memory (64 MB to 128 MB) for larger mods.
- **In-game Tools (F10):** *Extras* adds Unlock everything and MVP points. *Dynasty* sets the Owner Mode bank balance and payroll budget, and can hold your manager rating.

## League News (first version)
Your league as a 2000s-style baseball website, opened from *Play* or by right-clicking a save. Nothing in the save is changed.
- **Front page:** scores, standings, wild card, matchups, top stories, transactions and injuries.
- **Scores & recaps:** line scores and write-ups for the last seven game days.
- **Team pages:** record, splits, roster stats, schedule, season series, division standings and wild card.
- **Player pages:** picture, contract, status and career stats.
- **Stats:** sortable hitting and pitching for every player, including OPS+ and ERA+.
- **Leaders, milestones, awards races, farm report, power rankings and transactions:** each with its own page.
- **Playoffs:** the bracket and every series game by game.
- **Back issues:** the newest 120 editions of each save are kept.

## Saves
- **Active and inactive saves:** keep more than four saves of a type. Check a save to make it active in the game, or uncheck it to make it inactive. With four already active, the Launcher asks which one to make inactive.
- **Imports and exports** for rosters, dynasties and owner modes, between Xbox, PS2, GameCube and PC. Each is built on a save of yours from that console. Owner mode is being tested.
- **Memory cards:** exports go straight onto a PCSX2 (`.ps2`) or Dolphin card, or into Dolphin's GCI folder. A backup of the card is made first. Dolphin's settings are read to find the card it uses.
- **Import as a new save** instead of replacing one.
- **Copy, rename and delete** saves (right-click). Deleted saves are backed up first.
- **Zips and folders:** import from a shared zip or folder, or export a save as a zip.
- File pickers remember the last folder you used.
- Problems are written to `MVP05-Plus-Launcher.log`.
- The Launcher's own backups are listed in *Saves → Backups* and restore only that save.

## Fixes
- Played dynasties now convert to and from the GameCube correctly ("rosters didn't come out as expected" and "no ring chain" errors).
- GameCube dynasty imports keep a traded player's older seasons.
- The Standings Projector works on saves past the All-Star break.

## Changed
- **Standings Projector** (was the Short Season Advancer): short seasons no longer need it. It's still in F10 → *Extras* if you want statistics and standings closer to a full 162-game season.

## Updating
From Beta 2, 2.1, 2.5, 3.0, 3.1 or 3.2: *Settings → Updates*. From Beta 1: unzip into a new folder and bring your old one over when the Launcher asks.

# MVP05-Plus Beta 3.2.1

## Fixed in 3.2.1
- **League News:** injured players are listed with their current club. A player who had left your organization could still show in your injury report.
- **League News:** players still on the 15- or 60-day injured list after healing are in the injury report, with the days left on the list (as the game's Disabled List shows them).

## New in 3.2
- **Keyboard as a controller:** when the game starts with no controller plugged in, the keyboard plays as controller 1 (arrows, W A S D, Enter, Backspace and more). Plugging in a controller takes over. Keys can be changed in `[keyboard]` in `mvp05-settings.toml`.

## New in 3.1
- **Your saved options load at startup:** your newest Options save is applied when the game starts and again after Press Start, so you no longer need Options → Load.
- **Jukebox options persist after loading a dynasty save:** a dynasty or owner mode save no longer turns back on the songs you turned off in your Options save.
- **League News, all-time leaders:** an All-time leaders page with the record books as they stood through 2004, where your league's players climb the lists. Milestone watch shows who's climbing, player pages show each player's all-time ranks, and there's a headline when someone passes a great.
- **Fixed:** player names on the full Milestone watch page, and positions and ages for players the dynasty made (farm report, injuries, rosters, player pages).

League News, mods, Game Tweaks, custom season schedules, short seasons that end on their own, and active and inactive saves.

## Highlights
- **Mods** (new *Mods* tab): add a mod from a folder, files or a zip. Each file replaces the game's matching file. Turn mods on or off, rename, export as a zip or remove them. If two mods change the same file, the one added first wins. Your game files are never changed.
- **Create a schedule** (*Schedule → Create a schedule…*): any even number of games from 12 to 162, half at home, in 2 to 4-game series. Choose interleague matchups, natural rivals and the All-Star host, with a different season for each dynasty year.
- **Share a schedule** (*Schedule → Export…*): as a small zip, which *Import a schedule…* takes as it is.
- **Short seasons end on their own:** a season under 162 games goes to the playoffs by itself, whichever schedule is installed.
- **Dynasty goals fit the season:** win, home run and win percentage goals scale to your season's length.
- **Drag and drop:** mods onto *Mods*, saves onto *Saves* or *Import a save*.
- **Payroll Budget** (*Tools*): change your team's payroll budget, and the owner's bank balance in owner mode.
- **Unlock everything** (*Settings*): all stadiums, teams, players, jerseys and Legends without spending MVP points.
- **EA's debug menu** (F10 → *Extras*): the developers' own menu. It can break a game in progress (being tested).
- **Game Tweaks** (all off by default):
  - *Dynasty adjustments* (*Tools*): pitcher rest (five-man rotation), injury length, player development, aging, retirement, contract demands, re-signing and star rookies.
  - *Graphics…* (*Settings*): more detailed players away from the play, day games in daylight at dusk-lit parks, and rain at any outdoor park.
  - *Mods* tab: double the game's memory (64 MB to 128 MB) for larger mods.
- **In-game Tools (F10):** *Extras* adds Unlock everything and MVP points. *Dynasty* sets the Owner Mode bank balance and payroll budget, and can hold your manager rating.

## League News (first version)
Your league as a 2000s-style baseball website, opened from *Play* or by right-clicking a save. Nothing in the save is changed.
- **Front page:** scores, standings, wild card, matchups, top stories, transactions and injuries.
- **Scores & recaps:** line scores and write-ups for the last seven game days.
- **Team pages:** record, splits, roster stats, schedule, season series, division standings and wild card.
- **Player pages:** picture, contract, status and career stats.
- **Stats:** sortable hitting and pitching for every player, including OPS+ and ERA+.
- **Leaders, milestones, awards races, farm report, power rankings and transactions:** each with its own page.
- **Playoffs:** the bracket and every series game by game.
- **Back issues:** the newest 120 editions of each save are kept.

## Saves
- **Active and inactive saves:** keep more than four saves of a type. Check a save to make it active in the game, or uncheck it to make it inactive. With four already active, the Launcher asks which one to make inactive.
- **Imports and exports** for rosters, dynasties and owner modes, between Xbox, PS2, GameCube and PC. Each is built on a save of yours from that console. Owner mode is being tested.
- **Memory cards:** exports go straight onto a PCSX2 (`.ps2`) or Dolphin card, or into Dolphin's GCI folder. A backup of the card is made first. Dolphin's settings are read to find the card it uses.
- **Import as a new save** instead of replacing one.
- **Copy, rename and delete** saves (right-click). Deleted saves are backed up first.
- **Zips and folders:** import from a shared zip or folder, or export a save as a zip.
- File pickers remember the last folder you used.
- Problems are written to `MVP05-Plus-Launcher.log`.
- The Launcher's own backups are listed in *Saves → Backups* and restore only that save.

## Fixes
- Played dynasties now convert to and from the GameCube correctly ("rosters didn't come out as expected" and "no ring chain" errors).
- GameCube dynasty imports keep a traded player's older seasons.
- The Standings Projector works on saves past the All-Star break.

## Changed
- **Standings Projector** (was the Short Season Advancer): short seasons no longer need it. It's still in F10 → *Extras* if you want statistics and standings closer to a full 162-game season.

## Updating
From Beta 2, 2.1, 2.5, 3.0, 3.1 or 3.2: *Settings → Updates*. From Beta 1: unzip into a new folder and bring your old one over when the Launcher asks.

# MVP05-Plus Beta 3.2

## New in 3.2
- **Keyboard as a controller:** when the game starts with no controller plugged in, the keyboard plays as controller 1 (arrows, W A S D, Enter, Backspace and more). Plugging in a controller takes over. Keys can be changed in `[keyboard]` in `mvp05-settings.toml`.

## New in 3.1
- **Your saved options load at startup:** your newest Options save is applied when the game starts and again after Press Start, so you no longer need Options → Load.
- **Jukebox options persist after loading a dynasty save:** a dynasty or owner mode save no longer turns back on the songs you turned off in your Options save.
- **League News, all-time leaders:** an All-time leaders page with the record books as they stood through 2004, where your league's players climb the lists. Milestone watch shows who's climbing, player pages show each player's all-time ranks, and there's a headline when someone passes a great.
- **Fixed:** player names on the full Milestone watch page, and positions and ages for players the dynasty made (farm report, injuries, rosters, player pages).

League News, mods, Game Tweaks, custom season schedules, short seasons that end on their own, and active and inactive saves.

## Highlights
- **Mods** (new *Mods* tab): add a mod from a folder, files or a zip. Each file replaces the game's matching file. Turn mods on or off, rename, export as a zip or remove them. If two mods change the same file, the one added first wins. Your game files are never changed.
- **Create a schedule** (*Schedule → Create a schedule…*): any even number of games from 12 to 162, half at home, in 2 to 4-game series. Choose interleague matchups, natural rivals and the All-Star host, with a different season for each dynasty year.
- **Share a schedule** (*Schedule → Export…*): as a small zip, which *Import a schedule…* takes as it is.
- **Short seasons end on their own:** a season under 162 games goes to the playoffs by itself, whichever schedule is installed.
- **Dynasty goals fit the season:** win, home run and win percentage goals scale to your season's length.
- **Drag and drop:** mods onto *Mods*, saves onto *Saves* or *Import a save*.
- **Payroll Budget** (*Tools*): change your team's payroll budget, and the owner's bank balance in owner mode.
- **Unlock everything** (*Settings*): all stadiums, teams, players, jerseys and Legends without spending MVP points.
- **EA's debug menu** (F10 → *Extras*): the developers' own menu. It can break a game in progress (being tested).
- **Game Tweaks** (all off by default):
  - *Dynasty adjustments* (*Tools*): pitcher rest (five-man rotation), injury length, player development, aging, retirement, contract demands, re-signing and star rookies.
  - *Graphics…* (*Settings*): more detailed players away from the play, day games in daylight at dusk-lit parks, and rain at any outdoor park.
  - *Mods* tab: double the game's memory (64 MB to 128 MB) for larger mods.
- **In-game Tools (F10):** *Extras* adds Unlock everything and MVP points. *Dynasty* sets the Owner Mode bank balance and payroll budget, and can hold your manager rating.

## League News (first version)
Your league as a 2000s-style baseball website, opened from *Play* or by right-clicking a save. Nothing in the save is changed.
- **Front page:** scores, standings, wild card, matchups, top stories, transactions and injuries.
- **Scores & recaps:** line scores and write-ups for the last seven game days.
- **Team pages:** record, splits, roster stats, schedule, season series, division standings and wild card.
- **Player pages:** picture, contract, status and career stats.
- **Stats:** sortable hitting and pitching for every player, including OPS+ and ERA+.
- **Leaders, milestones, awards races, farm report, power rankings and transactions:** each with its own page.
- **Playoffs:** the bracket and every series game by game.
- **Back issues:** the newest 120 editions of each save are kept.

## Saves
- **Active and inactive saves:** keep more than four saves of a type. Check a save to make it active in the game, or uncheck it to make it inactive. With four already active, the Launcher asks which one to make inactive.
- **Imports and exports** for rosters, dynasties and owner modes, between Xbox, PS2, GameCube and PC. Each is built on a save of yours from that console. Owner mode is being tested.
- **Memory cards:** exports go straight onto a PCSX2 (`.ps2`) or Dolphin card, or into Dolphin's GCI folder. A backup of the card is made first. Dolphin's settings are read to find the card it uses.
- **Import as a new save** instead of replacing one.
- **Copy, rename and delete** saves (right-click). Deleted saves are backed up first.
- **Zips and folders:** import from a shared zip or folder, or export a save as a zip.
- File pickers remember the last folder you used.
- Problems are written to `MVP05-Plus-Launcher.log`.
- The Launcher's own backups are listed in *Saves → Backups* and restore only that save.

## Fixes
- Played dynasties now convert to and from the GameCube correctly ("rosters didn't come out as expected" and "no ring chain" errors).
- GameCube dynasty imports keep a traded player's older seasons.
- The Standings Projector works on saves past the All-Star break.

## Changed
- **Standings Projector** (was the Short Season Advancer): short seasons no longer need it. It's still in F10 → *Extras* if you want statistics and standings closer to a full 162-game season.

## Updating
From Beta 2, 2.1, 2.5, 3.0 or 3.1: *Settings → Updates*. From Beta 1: unzip into a new folder and bring your old one over when the Launcher asks.

# MVP05-Plus Beta 3.1

## New in 3.1
- **Your saved options load at startup:** your newest Options save is applied when the game starts and again after Press Start, so you no longer need Options → Load.
- **Jukebox options persist after loading a dynasty save:** a dynasty or owner mode save no longer turns back on the songs you turned off in your Options save.
- **League News, all-time leaders:** an All-time leaders page with the record books as they stood through 2004, where your league's players climb the lists. Milestone watch shows who's climbing, player pages show each player's all-time ranks, and there's a headline when someone passes a great.
- **Fixed:** player names on the full Milestone watch page, and positions and ages for players the dynasty made (farm report, injuries, rosters, player pages).

League News, mods, Game Tweaks, custom season schedules, short seasons that end on their own, and active and inactive saves.

## Highlights
- **Mods** (new *Mods* tab): add a mod from a folder, files or a zip. Each file replaces the game's matching file. Turn mods on or off, rename, export as a zip or remove them. If two mods change the same file, the one added first wins. Your game files are never changed.
- **Create a schedule** (*Schedule → Create a schedule…*): any even number of games from 12 to 162, half at home, in 2 to 4-game series. Choose interleague matchups, natural rivals and the All-Star host, with a different season for each dynasty year.
- **Share a schedule** (*Schedule → Export…*): as a small zip, which *Import a schedule…* takes as it is.
- **Short seasons end on their own:** a season under 162 games goes to the playoffs by itself, whichever schedule is installed.
- **Dynasty goals fit the season:** win, home run and win percentage goals scale to your season's length.
- **Drag and drop:** mods onto *Mods*, saves onto *Saves* or *Import a save*.
- **Payroll Budget** (*Tools*): change your team's payroll budget, and the owner's bank balance in owner mode.
- **Unlock everything** (*Settings*): all stadiums, teams, players, jerseys and Legends without spending MVP points.
- **EA's debug menu** (F10 → *Extras*): the developers' own menu. It can break a game in progress (being tested).
- **Game Tweaks** (all off by default):
  - *Dynasty adjustments* (*Tools*): pitcher rest (five-man rotation), injury length, player development, aging, retirement, contract demands, re-signing and star rookies.
  - *Graphics…* (*Settings*): more detailed players away from the play, day games in daylight at dusk-lit parks, and rain at any outdoor park.
  - *Mods* tab: double the game's memory (64 MB to 128 MB) for larger mods.
- **In-game Tools (F10):** *Extras* adds Unlock everything and MVP points. *Dynasty* sets the Owner Mode bank balance and payroll budget, and can hold your manager rating.

## League News (first version)
Your league as a 2000s-style baseball website, opened from *Play* or by right-clicking a save. Nothing in the save is changed.
- **Front page:** scores, standings, wild card, matchups, top stories, transactions and injuries.
- **Scores & recaps:** line scores and write-ups for the last seven game days.
- **Team pages:** record, splits, roster stats, schedule, season series, division standings and wild card.
- **Player pages:** picture, contract, status and career stats.
- **Stats:** sortable hitting and pitching for every player, including OPS+ and ERA+.
- **Leaders, milestones, awards races, farm report, power rankings and transactions:** each with its own page.
- **Playoffs:** the bracket and every series game by game.
- **Back issues:** the newest 120 editions of each save are kept.

## Saves
- **Active and inactive saves:** keep more than four saves of a type. Check a save to make it active in the game, or uncheck it to make it inactive. With four already active, the Launcher asks which one to make inactive.
- **Imports and exports** for rosters, dynasties and owner modes, between Xbox, PS2, GameCube and PC. Each is built on a save of yours from that console. Owner mode is being tested.
- **Memory cards:** exports go straight onto a PCSX2 (`.ps2`) or Dolphin card, or into Dolphin's GCI folder. A backup of the card is made first. Dolphin's settings are read to find the card it uses.
- **Import as a new save** instead of replacing one.
- **Copy, rename and delete** saves (right-click). Deleted saves are backed up first.
- **Zips and folders:** import from a shared zip or folder, or export a save as a zip.
- File pickers remember the last folder you used.
- Problems are written to `MVP05-Plus-Launcher.log`.
- The Launcher's own backups are listed in *Saves → Backups* and restore only that save.

## Fixes
- Played dynasties now convert to and from the GameCube correctly ("rosters didn't come out as expected" and "no ring chain" errors).
- GameCube dynasty imports keep a traded player's older seasons.
- The Standings Projector works on saves past the All-Star break.

## Changed
- **Standings Projector** (was the Short Season Advancer): short seasons no longer need it. It's still in F10 → *Extras* if you want statistics and standings closer to a full 162-game season.

## Updating
From Beta 2, 2.1, 2.5 or 3.0: *Settings → Updates*. From Beta 1: unzip into a new folder and bring your old one over when the Launcher asks.

# MVP05-Plus Beta 3.0

League News, mods, Game Tweaks, custom season schedules, short seasons that end on their own, and active and inactive saves.

## Highlights
- **Mods** (new *Mods* tab): add a mod from a folder, files or a zip. Each file replaces the game's matching file. Turn mods on or off, rename, export as a zip or remove them. If two mods change the same file, the one added first wins. Your game files are never changed.
- **Create a schedule** (*Schedule → Create a schedule…*): any even number of games from 12 to 162, half at home, in 2 to 4-game series. Choose interleague matchups, natural rivals and the All-Star host, with a different season for each dynasty year.
- **Share a schedule** (*Schedule → Export…*): as a small zip, which *Import a schedule…* takes as it is.
- **Short seasons end on their own:** a season under 162 games goes to the playoffs by itself, whichever schedule is installed.
- **Dynasty goals fit the season:** win, home run and win percentage goals scale to your season's length.
- **Drag and drop:** mods onto *Mods*, saves onto *Saves* or *Import a save*.
- **Payroll Budget** (*Tools*): change your team's payroll budget, and the owner's bank balance in owner mode.
- **Unlock everything** (*Settings*): all stadiums, teams, players, jerseys and Legends without spending MVP points.
- **EA's debug menu** (F10 → *Extras*): the developers' own menu. It can break a game in progress (being tested).
- **Game Tweaks** (all off by default):
  - *Dynasty adjustments* (*Tools*): pitcher rest (five-man rotation), injury length, player development, aging, retirement, contract demands, re-signing and star rookies.
  - *Graphics…* (*Settings*): more detailed players away from the play, day games in daylight at dusk-lit parks, and rain at any outdoor park.
  - *Mods* tab: double the game's memory (64 MB to 128 MB) for larger mods.
- **In-game Tools (F10):** *Extras* adds Unlock everything and MVP points. *Dynasty* sets the Owner Mode bank balance and payroll budget, and can hold your manager rating.

## League News (first version)
Your league as a 2000s-style baseball website, opened from *Play* or by right-clicking a save. Nothing in the save is changed.
- **Front page:** scores, standings, wild card, matchups, top stories, transactions and injuries.
- **Scores & recaps:** line scores and write-ups for the last seven game days.
- **Team pages:** record, splits, roster stats, schedule, season series, division standings and wild card.
- **Player pages:** picture, contract, status and career stats.
- **Stats:** sortable hitting and pitching for every player, including OPS+ and ERA+.
- **Leaders, milestones, awards races, farm report, power rankings and transactions:** each with its own page.
- **Playoffs:** the bracket and every series game by game.
- **Back issues:** the newest 120 editions of each save are kept.

## Saves
- **Active and inactive saves:** keep more than four saves of a type. Check a save to make it active in the game, or uncheck it to make it inactive. With four already active, the Launcher asks which one to make inactive.
- **Imports and exports** for rosters, dynasties and owner modes, between Xbox, PS2, GameCube and PC. Each is built on a save of yours from that console. Owner mode is being tested.
- **Memory cards:** exports go straight onto a PCSX2 (`.ps2`) or Dolphin card, or into Dolphin's GCI folder. A backup of the card is made first. Dolphin's settings are read to find the card it uses.
- **Import as a new save** instead of replacing one.
- **Copy, rename and delete** saves (right-click). Deleted saves are backed up first.
- **Zips and folders:** import from a shared zip or folder, or export a save as a zip.
- File pickers remember the last folder you used.
- Problems are written to `MVP05-Plus-Launcher.log`.
- The Launcher's own backups are listed in *Saves → Backups* and restore only that save.

## Fixes
- Played dynasties now convert to and from the GameCube correctly ("rosters didn't come out as expected" and "no ring chain" errors).
- GameCube dynasty imports keep a traded player's older seasons.
- The Standings Projector works on saves past the All-Star break.

## Changed
- **Standings Projector** (was the Short Season Advancer): short seasons no longer need it. It's still in F10 → *Extras* if you want statistics and standings closer to a full 162-game season.

## Updating
From Beta 2, 2.1 or 2.5: *Settings → Updates*. From Beta 1: unzip into a new folder and bring your old one over when the Launcher asks.

# MVP05-Plus Beta 2.1

- **Player of the Day** on the *Play* tab: an MLB player from the game's 2005 rosters, with his picture and 2004 season, the same for everyone each day. It's read from your own installed game.
- Updating from Beta 2: *Settings → Updates*.

# MVP05-Plus Beta 2

Bring your saves over from the other versions of MVP 2005, pick the season you play, run tools inside the game, and update from the Launcher.

## Highlights
- **Mods** (the Launcher's new Mods tab): add a mod's zip, files or folder, and each of its files goes in place of the game's file of that path or name, found for you (when the game has a file in more than one place, you pick). One checkbox per mod, however many files it has; put them in order, and when two mods have the same file the higher one wins (the list says which). Your game files are never changed: mods sit in their own folder beside the game, and one that's off isn't used. The Game Tweaks work on top of them: a tweak that changes a file a mod replaces starts from the mod's version.
- **Import saves from the PS2, GameCube, PC and Xbox** (*Saves → Import a save…*): rosters and dynasties, converted into one of your MVP05-Plus saves so they play here. Your save is backed up first.
- **Custom season schedules** (*Schedule* tab): the real 2005 season, or its 162 games shuffled each time you play. A 64-game season made for MVP05-Plus balances division, league and interleague games. Basic 60, 30 and 15-game schedules are included, or you can import your own.
- **Tools** (the Launcher's *Tools* tab, and in the game: F10, or hold Back + Start / Z + Start): a Short Season Advancer, a Team Changer and a Playoffs Editor.
- **Updates from the Launcher** (*Settings → Updates*): check, install and undo, from this version on.

## Import saves
*Saves → Your saves → Import a save…*: choose the save, pick which of your saves it goes into (it's backed up first, in *Saves → Backups*), and import. Save your rosters, or start a dynasty and save it, in the game once so you have a save of that kind to import into.
- **PS2:** rosters and dynasties, from a `.psu`, a PCSX2 memory card (`.ps2`: you pick the save on it), or the `.sav` from a save.
- **GameCube:** rosters and dynasties, from the `.gci` Dolphin exports.
- **PC:** rosters and dynasties (`.sav`).
- **Xbox:** rosters and dynasties from another Xbox (its `data.dat`).
- Owner mode conversions are new: the GameCube's has only been checked against a new owner mode, not a played one.

Roster conversion is **Mad Dog**'s, from his MVP Roster Toolkit (the same file it makes). GameCube conversion, rosters and dynasties, is **spy_jam**'s. PS2 and PC dynasties use both.

## Custom season schedules
The *Schedule* tab sets the schedule new seasons play. Only the three MLB schedules in your game's `schedule.big` change (the minor leagues and spring training stay as they are), and your original is kept.
- **162 games:** the MVP 2005 disc's, the real 2005 season.
- **162 games, shuffled:** the 2005 schedule with the teams in each division dealt one another's seasons. Every team keeps 81 home games and the same division, league and interleague games, against opponents in a new order; dates and the All-Star break stay put. A new shuffle every time the Launcher starts the game; a season already under way keeps its own.
- **64 games,** made for MVP05-Plus: 6 games against each division rival, 2 or 3 against the rest of the league, every interleague team once (the natural rival twice), even home and away, the All-Star Game in July and a real trade deadline.
- **60, 30 and 15 games:** basic short seasons.
- **Import a schedule:** a `schedule.big`, or its `mlb162_1/2/3.dat` files, from any version of MVP 2005 (they're the same on every platform). It's checked (all 30 teams, the same number of games each), joins the list, can be removed again, and updates never touch it.

## Tools
In the game's Tools menu (F10, or hold Back + Start for a second, Z + Start on a GameCube controller; any controller or the mouse moves around it, and the game gets no input while it's open) and in the Launcher's *Tools* tab:
- **Short Season Advancer:** a season shorter than 162 games stops at the end of the regular season until the standings are 162 games long. At its end, it finds the standings and writes them projected to 162 games, every team keeping its winning percentage, so the season goes on to the playoffs. The season's length comes from the *Schedule* tab. In the Launcher it also works on a saved dynasty with the game closed.
- **Team Changer:** take over another organization in your dynasty or owner mode; save to keep it. A port of **tywiggins'** MVP 2005 Team Changer (2006, for the PC game).
- **Playoffs Editor:** choose who plays in the playoffs. When a playoff round has started, before its first game, swap any team in it for another organization; each series keeps its dates and home field. In the running game or on a saved dynasty. Based on **tywiggins'** MVP 2005 Playoffs Creator (2006, for the PC game).

tywiggins' tools were made for the PC game; the Xbox game keeps its database in memory the same way, so they carry over.

## Launcher
- **Updates** (*Settings → Updates*): shows your version, checks GitHub for a newer release (also when the Launcher opens, unless you turn that off), shows what's new and installs it: the program files only, checked against the release's manifest. Your game files, saves, backups, button art, shader cache and imported schedules are never touched, and your settings are kept, with new options added. *Back to …* undoes the last update.
- **A tidier layout:** *Play*, *Saves* (your saves and backups), *Schedule*, *Tools* (a list: open the one you want) and *Settings* (desktop shortcuts and updates side by side).
- **Your game's title art** on the *Play* tab, from your own Xbox disc.
- **Controllers:** an Xbox-style controller, or a GameCube controller on the adapter (with its WinUSB driver), moves around the Launcher: d-pad or stick, A presses, B goes back, LB / RB (L / R) switch tabs, Start launches the game from *Play*.
- **Bring over an older install:** the first time the Launcher opens in a new folder (or on Ctrl+Shift+B), it offers to bring MVP05-Plus Beta 1 or Mad Dog's MVP05 over: its game, saves and settings, copied or moved in.
- **Install progress:** one bar across the whole install ("Step 2 of 3: making the PS2 button art") with the time so far.
- *Launch MVP 05* minimizes the Launcher instead of closing it, so it's an alt-tab away while you play; it closes when the game does, unless you've brought it back up.

## Game
- **Low latency** (*Settings*, off by default): one finished frame waits for the screen instead of up to three, for up to about two frames (~33 ms at 60 Hz) less delay between a button and the screen. It can stutter on a slower PC, so it starts off.
- **Esc** asks "Quit MVP05-Plus?".

## Fixed
- The Launcher's *Settings* no longer drops the note after a text setting (such as `display_mode`) in `mvp05-settings.toml`.

## Coming from Beta 1 or Mad Dog's MVP05
Unzip MVP05-Plus into a new folder and open the Launcher. It asks to bring over your game, saves and settings, so you don't need your discs again. Said no? Press **Ctrl+Shift+B** in the Launcher to be asked again. From Beta 2 on, *Settings → Updates* updates MVP05-Plus for you.

## Thanks
**Mad Dog** for MVP05 and his MVP Roster Toolkit, **tywiggins** for his MVP 2005 tools, and **TGP482** for XboxXBERecomp.

# MVP05-Plus Beta 1

First release of MVP05-Plus by spy_jam, built on Mad Dog's MVP05 Public Beta 3 (made with TGP482's XboxXBERecomp).

## New
- **GameCube controllers** through a Wii U / Switch GameCube adapter (official or compatible, in Wii U mode), all 4 ports, with rumble. Stick, C-stick and triggers handled as the GameCube release does. Hold X + Y + Start for 3 seconds to recentre.
- **PlayStation controllers** with the PS2 release's stick handling, analog button pressure and rumble.
- **Native control layouts:** GameCube controllers use the GameCube release's layout, PlayStation controllers the PS2 release's.
- **Button art:** GameCube or PS2 button pictures in menus, help bars and in-game, picked from the controller connected at start. Built by the Launcher from your own discs (optional).
- **MVP05-Plus Launcher** (`MVP05-Plus-Launcher.exe`): installs from your discs (the Xbox game into `assets/`, and the button art from only the files it needs on your GameCube and PS2 discs), then opens on *Play*, with Launch and which controllers Windows sees, including whether the GameCube adapter has its WinUSB driver. Also *Saves* and *Settings* (display mode, aspect ratio, resolution and more, and desktop shortcuts if you want them). Portable: everything stays in the game folder.
- **Shader cache** in `shader_cache/`, so shaders compile once instead of every run.
- **The game's icon**, made from your own Xbox disc by the Launcher.
- **Save backups** at startup, in `save backups/` (30 kept by default), listed in the Launcher's *Saves* tab, where you can restore single saves or a whole date.
- **Esc quits** after asking (Alt+F4 still works). Don't quit while the game is saving.
- **Fullscreen by default**, at your desktop's own resolution (Mad Dog's release starts windowed at 1920 x 1080); change it in the Launcher's *Settings* tab.

## Fixed
- A crash during stolen bases, found in testing.
- SteamOS (through Proton): the black screen; the GameCube adapter through `gcbridge` (see the README for the one-time set-up).

## Known issues
- Under Proton, the GameCube adapter needs a one-time set-up (`./gcbridge --install`, see the README) or the Steam launch option; the game can't start `gcbridge` by itself.
- Display issues from the base recompilation (for example 720p fonts) are unchanged.

## Requirements
Windows 10/11 x64 (or SteamOS with Proton), a DirectX 12 graphics card, about 4 GB free, and your own MVP Baseball 2005 Xbox disc image. GameCube and PS2 discs are optional, for button art. Nothing else to install.
