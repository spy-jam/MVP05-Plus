# What I wanted to clean up in MVP

Watch a pitch from behind the plate. The ball is a few white pixels, the chalk is right there and you have to read the meter at the same time. If I sharpen everything, I can put a dark outline around the ball. If I smooth everything, the lettering on the scorebug takes a hit.

Plus already has a place to run fullscreen shaders. I used that to keep this work on the graphics card. Once MVP has drawn enough of the field with the same camera, I save a copy just before it puts up the overlay. Comparing that copy with the finished picture tells me where the scorebug, meter and other artwork landed. Both pictures come from the same frame.

That lets me smooth the field and keep the lettering. AMD's FSR 1 enlarges the picture, then I back off its sharpening around the overlay and small, bright details. When the camera check fails, the filter uses the finished frame. During a camera dissolve, the anti-aliasing pass smooths both views together.

## Changing the picture

These go in `mvp05-settings.toml`. Restart the game after changing them.

| Setting | What it does |
| --- | --- |
| `fsr1 = "quality"` | Quality keeps 720 lines at 1080p and draws 960 at 1440p. At 720p there's nothing to enlarge. Balanced and Performance use a smaller source. Use `"off"` to set `render_percent` yourself. |
| `anti_aliasing = "medium"` | Medium uses SMAA. Low uses FXAA. High and Ultra draw at least 150% and 200% of output height with FSR off. With FSR on they use Medium and keep your saved choice. Use `"off"` to skip AA. |
| `ultrawide = true` | More of the field at the sides on a screen wider than 16:9. |

All three are off by default, and the picture is then drawn as it was without them. (By Ari Karate (kccitystar); fitted to Beta 4.2 and set off by default for MVP05-Plus.)

TV 480p and Low res pixels bypass both filters. You can switch Low res pixels back off from the in-game tools.

## Why the menus still have bars

MVP slides artwork in from outside the screen. Widening the menu shows you the pieces waiting on either side. I kept the menu centered and opened up the sides when the game draws the field. The renderer changes the horizontal projection on the main picture so you can see more of the stadium. It leaves the game's camera data alone. On very wide displays some views can still have black panels.

To check it, compare the same matchup at 16:9 and ultrawide. Look at the players' proportions, the corners of the scoreboard and the cut to the outfield. The first display line in the log shows the source and output sizes and whether FSR ran. A second line tells you when the renderer first caught the field before the HUD. Neither line measures gameplay timing.
