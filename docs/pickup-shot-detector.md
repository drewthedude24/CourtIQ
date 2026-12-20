# Finding shots in pickup games

The shot detector was built on one person shooting alone. In pickup games it missed most layups and
every tip-in. This is why, what changed, and how well it works now.

## Results

Full runs of the detector before and after, on a Mac. **Fully right** means the shot was found and
called make or miss correctly.

| Clip | Players | Light and camera | Shots | Before | After | False shots before / after |
|---|---|---|---|---|---|---|
| **Never used to build the rules or the model** | | | | | | |
| `UyN5bq6wqWg_A` | 3v3 | Sunny evening, behind half court | 22 | 5 | 22 | 0 / 1 |
| `UyN5bq6wqWg_B` | 3v3 | Sunny evening, another angle | 9 | 4 | 9 | 0 / 2 |
| `UyN5bq6wqWg_C` | 4v4 | Long shadows, people in front | 6 | 4 | 6 | 0 / 0 |
| **Used to build the rules or pick the model** | | | | | | |
| `xQlSrT6644E` | 3v3 | Daylight, behind half court | 94 | 46 | 82 | 3 / 7 |
| `jayf3lbs3TI` | 4v4 | Overcast, from the side | 20 | 11 | 18 | 0 / 2 |
| `qptoUUXzjpI` | 3v3 | Gym, phone on the floor, two hoops | 14 | 0 | 9 | 1 / 3 |
| `HsvTKb8h4hw` | 4v4 | Dusk, hoop seen from the side | 28 | 0 | 5 | 0 / 3 |
| **All pickup clips** | | | **193** | **70** | **151** | **4 / 18** |
| **Solo clips** (`eval/labels.csv`) | 1 | | 63 | 60 | 60 | 0 / 0 |

By kind of shot, all pickup clips together:

| Kind | Shots | Before | After |
|---|---|---|---|
| Jumper | 122 | 68 | 96 |
| Layup | 55 | 1 | 48 |
| Tip-in | 15 | 0 | 7 |
| Other | 1 | 1 | 0 |

The number to trust is the first group: 13 of 37 before, 37 of 37 after. It is one park on one
evening, so it is good news and not proof. The solo score is the same in Docker, which runs the model the
way the server does.

## Why shots were missed

Counted on the 39 shots the old detector missed in `xQlSrT6644E`:

- **28:** the ball cleared the rim by less than one hoop-height, which the old rule demanded. Two of
  these also came inside the 2 second wait after the shot before.
- **4:** the ball went high enough, but the detector did not see it. It looked at every 4th frame, in a
  small picture.
- **6:** the ball never got above the rim (blocked, or very short).
- **1:** an airball more than 2 hoop-widths to the side.

The last 7 are still out of reach of these rules.

## The rules now

All in `vision/rim_shot_detector.py`. Distances are in hoop boxes and times in seconds, so nothing
depends on the video's size or frame rate.

1. **A shot starts** when a ball that was above the rim line in the last second has come down to the rim,
   or is already in the net.
2. **A bounce** above the rim line starts the watch again, for at most 2.5 seconds in all.
3. **A make** is the ball seen twice under the rim, first inside the width of the hoop box, after a path
   that crossed the rim line between the two sides of the box.
4. **A miss** is a ball first seen beside the net, or not seen below the rim at all.
5. **Behind the rim:** a net slows the ball. A bounced ball that gets from the rim line to the bottom of the
   net in under 0.22 seconds fell freely behind the rim. In the clips a fall behind the rim took under 0.21
   seconds and a make that bounced first took 0.25 or more.
6. **Putbacks:** a new shot can start 0.8 seconds after a miss, and 2 seconds after a make.
7. **Unsure balls** (under 0.5 confidence) only count in the net. Bits of background get called a ball.

Seeing better, in `vision/offline_runner.py`:

- The zoomed-in crop of the rim runs on every 2nd frame, and on every frame while a ball is near the rim. It
  used to run only while a shot was on its way. The full picture is looked at on every 6th frame when idle.
- Until it finds a hoop it looks at 960 pixels instead of 640. At 640 the hoop in the dusk clip was
  seen in 0 of 59 frames, at 960 in 50.
- It stays on one hoop. In the gym it used to drift to the second hoop when a player blocked the first.

With the old model, moving each threshold up and down changed the 3v3 clip by at most 2 shots and the solo
clips by at most 1 (replayed on saved detections).

## A model for dim gyms

In the gym clip the ball is a small dark blur. You can see it by eye, but the model was sure of it in only 27%
of the frames around a shot. Making the picture brighter or sharper got that to 33% at best, and a bigger
picture or a much bigger ready-made model did not help. It had to learn what a blurry ball looks like.

- **Pictures:** about 10,000, from 11 YouTube videos. Five are workouts in gyms, and two are the 3v3 and
  overcast 4v4 clips above. The gym, dusk, sunny and solo clips were left out.
- **Labels:** the current model labeled the frames where it was sure. When it lost the ball for up to 5 frames,
  the ball's path before and after showed where it was. Nobody checked these labels by hand.
- **Dim copies:** the same pictures with the ball smeared and the picture darker and noisier.
- **Mixed with the old model:** the new weights alone were better in the gym but lost the hoop in most frames
  of `r1.mov`. Half old and half new kept it in 9 of 10 frames.
- **Only for the rim crop:** `models/rim_yolo.pt` does the zoomed-in look. `models/basketball_yolo.pt` still
  does the full picture, so finding the hoop and the form numbers work as before.

It is now sure of the ball in 49% of those gym frames. The gym clip went from 4 to 9 shots fully right. It was
used to choose between versions, so that number is a little optimistic.

## What does not work yet

- **Dusk from the side.** 5 of 28. The ball is almost the same colour as the trees behind it.
- **False shots.** They went from 4 to 18. Most are passes that cross right at the rim. Solo clips have none.
- **Tip-ins.** 7 of 15.
- **The main 3v3 clip** went from 84 to 82 with the new model.
- **Not tested:** 2v2, 5v5, full court and night games. I had no clip from a still camera.

## Speed

Old and new code side by side in Docker, 2 CPUs each:

| Clip | Length | Shots found, before / after | Before | After |
|---|---|---|---|---|
| `s1.mov` (solo) | 77 s | 10 / 10 | 80 s | 90 s |
| `jayf3lbs3TI` | 302 s | 19 / 31 | 180 s | 298 s |

Pickup clips take longer because the pose model measures form on every shot found, and because of the extra
looks at the rim. Not timed on the AWS server.

## Tried and dropped

- Counting unsure balls as long as they move. It found 2 more shots in the gym and doubled the false
  shots in the 3v3 clip.

## How it was measured

- The clips are from YouTube and are not in git. `eval/pickup_shots.csv` has the labels. About five
  minutes of each clip was used, and all of `xQlSrT6644E`. `UyN5bq6wqWg` cuts between cameras, so it was
  split into one file per camera.
- **The labels were made by AI labelers looking at frames**, not by a person. For the new clips two of
  them labeled each clip separately, and every disagreement was checked against the frames. Where the
  video shows the score, makes were checked against it too.
- Replays, shots cut off by an edit and shots nobody could call are marked `not scored`. They count
  neither for nor against.
- The dusk clip started as an unseen clip too. It scored 0 of 28, and the bigger hoop search came out of
  looking at why, so it moved to the second group.
- The sunny clips were first scored with the rules frozen, at 35 of 37. The final code scores 37 of 37.
  Their shot scores were not used to choose anything after that. How well each new model saw the ball in them was
  one of several checks.

```
python -m eval.score            # solo clips
python -m eval.score --pickup   # pickup clips
```
