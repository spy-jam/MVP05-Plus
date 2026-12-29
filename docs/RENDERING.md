# What MVP is waiting on

The shader cache in Plus already saves compiled shaders. I kept it. What I wanted to get out of the way was the work the driver still has to do when MVP shows you the stadium for the first time.

*By Ari Karate (kccitystar). In MVP05-Plus this is all off unless `faster_rendering = true` (Settings, Graphics..., Faster rendering).*

## Getting a draw ready

Take the same pair of shaders and change how the game blends the image or tests depth. D3D12 can need another pipeline for that draw. Both shaders can be sitting in the cache and you can still get a hitch.

I pulled together 76 draw combinations from the menus, stadium entry and gameplay. The table in `sdk/runtime/gpu/pipeline_recipes.h` lists where MVP keeps the programs and which settings go together. On startup, Plus reads the programs from your copy of `default.xbe` and `data/mat.o`, including when you use a disc image. It checks both files before using any offsets. A different revision or a modified material file still gets the usual on-demand path.

The first start can take longer. Plus asks the existing renderer to prepare those draws before you play. It doesn't have to advance a frame to do that. Anything outside that list still gets built when the game asks for it.

The existing shader files end in `.bin`. Driver pipeline files end in `.pso` and live in the same `shader_cache` folder. Changing the GPU or driver changes which files we look for. If the driver rejects a cached pipeline, Plus asks it to build a fresh one. Keep the cache local and leave it out of releases.

## Letting the game keep going

There was a separate wait after every draw. I get why it was there. If MVP writes over a vertex buffer before the render thread copies it, you can end up with the wrong geometry on screen.

Plus already tracks which batch last used a buffer. I hooked up the two missing Xbox buffer waits so we can use that information when MVP needs the memory back. The worker normally gets up to 64 commands at a time. Locks, fences and readbacks can send a smaller batch sooner. The frame limiter stays where it was.

## Checking the change

Run the same matchup twice with the same settings, once with an empty cache folder and once keeping the files. Look for `prepared` in the log. That line counts draw combinations and how many driver pipelines loaded from disk. It doesn't measure frame time. Check the first stadium view, the pitching camera, contact and the cut to the fielders separately. Watch for geometry moving out of place as well as hitches.

For a comparison, set one variable at a time before starting Plus and unset it afterward.

| Variable | What it changes |
| --- | --- |
| `MVP05_DRAW_WAIT=1` | Wait for the worker to copy each draw, as before. |
| `MVP05_NO_PRECOMPILE=1` | Prepare shaders and pipelines on demand. |
| `XBE_NO_PSO_CACHE=1` | Skip driver cache files and keep the shader cache. |
