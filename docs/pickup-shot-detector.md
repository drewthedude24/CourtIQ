# Finding shots in pickup games

The shot detector was built on one person shooting alone. In pickup games it missed most layups and
every tip-in. This is why, what changed, and how well it works now.

## Results

Full runs of the detector before and after, on a Mac. **Fully right** means the shot was found and
called make or miss correctly.

| Clip | Players | Light and camera | Shots | Before | After | False shots before / after |
|---|---|---|---|---|---|---|
| **Never used to build the rules** | | | | | | |
| `UyN5bq6wqWg_A` | 3v3 | Sunny evening, behind half court | 22 | 5 | 22 | 0 / 0 |
| `UyN5bq6wqWg_B` | 3v3 | Sunny evening, another angle | 9 | 4 | 9 | 0 / 1 |
| `UyN5bq6wqWg_C` | 4v4 | Long shadows, people in front | 6 | 4 | 6 | 0 / 0 |
| **Used to build the rules** | | | | | | |
| `xQlSrT6644E` | 3v3 | Daylight, behind half court | 94 | 46 | 84 | 3 / 6 |
| `jayf3lbs3TI` | 4v4 | Overcast, from the side | 20 | 11 | 18 | 0 / 2 |
| `qptoUUXzjpI` | 3v3 | Gym, phone on the floor, two hoops | 14 | 0 | 4 | 1 / 2 |
| `HsvTKb8h4hw` | 4v4 | Dusk, hoop seen from the side | 28 | 0 | 4 | 0 / 0 |
| **All pickup clips** | | | **193** | **70** | **147** | **4 / 11** |
| **Solo clips** (`eval/labels.csv`) | 1 | | 63 | 60 | 60 | 0 / 0 |

By kind of shot, all pickup clips together:

| Kind | Shots | Before | After |
|---|---|---|---|
| Jumper | 122 | 68 | 91 |
| Layup | 55 | 1 | 47 |
| Tip-in | 15 | 0 | 8 |
| Other | 1 | 1 | 1 |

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

1. **A shot starts** when a ball that was above the rim line in the last second has come down to the rim.
2. **A bounce** above the rim line starts the watch again, for at most 2.5 seconds in all.
3. **A make** is the ball seen twice under the rim, first inside the width of the hoop box, after a path
   that crossed the rim line between the two sides of the box.
4. **A miss** is a ball first seen beside the net, or not seen below the rim at all.
5. **Behind the rim:** a net slows the ball and hides it. A bounced ball seen under the rim again within
   0.15 seconds fell behind it. In the clips a fall behind the rim took about 0.1 seconds and a make
   that bounced first took 0.21 or more.
6. **Putbacks:** a new shot can start 0.8 seconds after a miss, and 2 seconds after a make.
7. **Unsure balls** (under 0.5 confidence) only count in the net. Bits of background get called a ball.

Seeing better, in `vision/offline_runner.py`:

- The zoomed-in crop of the rim runs on every frame the detector looks at, not only when a shot is on
  its way. Simulated on `xQlSrT6644E`, this is worth 9 shots on top of the rules.
- Until it finds a hoop it looks at 960 pixels instead of 640. At 640 the hoop in the dusk clip was
  seen in 0 of 59 frames, at 960 in 50.
- It stays on one hoop. In the gym it used to drift to the second hoop when a player blocked the first.

Moving each threshold up and down changed the 3v3 clip by at most 2 shots and the solo clips by at most 1
(replayed on saved detections).

## What does not work yet

- **Dim gyms and dusk.** The ball model is the limit here. Near a shot it sees the ball in 49% of the
  frames in the gym clip and 21% in the dusk clip, against 67 to 87% in the clips that work. A bigger
  crop did not help in the gym. The next step is training the model on footage like this.
- **False shots.** They went from 4 to 11. Most are passes that cross right at the rim.
- **Tip-ins.** 8 of 15.
- **Not tested:** 2v2, 5v5, full court and night games. I had no clip from a still camera.

## Speed

Old and new code side by side in Docker, 2 CPUs each:

| Clip | Length | Shots found, before / after | Before | After |
|---|---|---|---|---|
| `s1.mov` (solo) | 77 s | 10 / 10 | 57 s | 66 s |
| `jayf3lbs3TI` | 302 s | 19 / 31 | 142 s | 175 s |
| `UyN5bq6wqWg_B` (60 fps) | 61 s | 4 / 11 | 55 s | 144 s |

Pickup clips take longer mostly because the pose model measures form on every shot found, and more shots
are found now. To pay for the extra crop, the detector looks at every 6th frame instead of every 4th while
no ball is near the rim. Not timed on the AWS server.

## Tried and dropped

- Counting unsure balls as long as they move. It found 2 more shots in the gym and doubled the false
  shots in the 3v3 clip.
- Looking at every 2nd frame near the rim. It cost more and found nothing new.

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
- The sunny clips were first scored with the rules frozen, at 35 of 37. The hoop fixes after that came from
  the dusk and solo clips, and looking at every 6th frame was chosen on the second group to save time. The final
  code scores 37 of 37.

```
python -m eval.score            # solo clips
python -m eval.score --pickup   # pickup clips
```
