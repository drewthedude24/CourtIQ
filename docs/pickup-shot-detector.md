# Finding shots in pickup games

The shot detector was built on one person shooting alone. In pickup games it missed most layups and
every tip-in. This is why, what changed, and how well it works now.

## Results

Full runs of the detector on a Mac, with three versions of the rules: the ones for solo shooting, the first
ones for pickup games, and the ones used now. **Fully right** means the shot was found and called make or
miss correctly.

| Clip | Players | Light and camera | Shots | Solo rules | First pickup rules | Now | False shots |
|---|---|---|---|---|---|---|---|
| **Never used to build the rules or the model** | | | | | | | |
| `UyN5bq6wqWg_A` | 3v3 | Sunny evening, behind half court | 22 | 5 | 22 | 22 | 0 / 1 / 0 |
| `UyN5bq6wqWg_B` | 3v3 | Sunny evening, another angle | 9 | 4 | 9 | 9 | 0 / 2 / 0 |
| `UyN5bq6wqWg_C` | 4v4 | Long shadows, people in front | 6 | 4 | 6 | 6 | 0 / 0 / 0 |
| **Used to build the rules or pick the model** | | | | | | | |
| `xQlSrT6644E` | 3v3 | Daylight, behind half court | 94 | 46 | 82 | 86 | 3 / 7 / 3 |
| `jayf3lbs3TI` | 4v4 | Overcast, from the side | 20 | 11 | 18 | 18 | 0 / 2 / 1 |
| `qptoUUXzjpI` | 3v3 | Gym, phone on the floor, two hoops | 14 | 0 | 9 | 10 | 1 / 3 / 2 |
| `HsvTKb8h4hw` | 4v4 | Dusk, hoop seen from the side | 28 | 0 | 5 | 11 | 0 / 3 / 1 |
| **All pickup clips** | | | **193** | **70** | **151** | **162** | **4 / 18 / 7** |
| **Solo clips** (`eval/labels.csv`) | 1 | | 63 | 60 | 60 | 61 | 0 / 0 / 0 |

By kind of shot, all pickup clips together:

| Kind | Shots | Solo rules | First pickup rules | Now |
|---|---|---|---|---|
| Jumper | 122 | 68 | 96 | 101 |
| Layup | 55 | 1 | 48 | 52 |
| Tip-in | 15 | 0 | 7 | 9 |
| Other | 1 | 1 | 0 | 0 |

The number to trust is the first group: 37 of 37, and its 3 false shots are gone. It is one park on one evening,
so it is good news and not proof. The dusk clip got 6 with the ball rules alone, and 11 with the hoop box fix below. That
fix was built on this clip, so 11 is optimistic.

Full runs on three more solo clips that had never been used, 156 shots, came out even: 129 fully right with the first
pickup rules and 130 now, with 3 false shots both times. One at dusk got a little better (47 to 49 of 56), an overcast
one with the hoop seen from the side got a little worse (39 to 38 of 49), and the third stayed at 43 of 51. The first
two have tall hoop boxes, and the fix made no difference on them together: 87 of 105 with it and without it.

## Why shots were missed

Counted on the 39 shots the old detector missed in `xQlSrT6644E`:

- **28:** the ball cleared the rim by less than one hoop-height, which the old rule demanded. Two of
  these also came inside the 2 second wait after the shot before.
- **4:** the ball went high enough, but the detector did not see it. It looked at every 4th frame, in a
  small picture.
- **6:** the ball never got above the rim (blocked, or very short).
- **1:** an airball more than 2 hoop-widths to the side.

The last 7 were out of reach of the first rules. The rules below find 3 of the 6 that never got above the rim.

## The rules now

All in `vision/detection/rim_shot_detector.py`. Distances are in hoop-widths and times in seconds, so nothing
depends on the video's size or frame rate.

**What counts as the ball.** The model calls other things a ball too, and in dim light it is not sure of the
real one. So each box is also checked against what a real ball does:

1. **Size.** A ball is about half as wide as a rim. At the hoop, a box under 0.3 or over 0.85 hoop-widths is
   not the ball. Neither is one twice as long one way as the other.
2. **It moves.** A spot with a box in it for much of the last 4 seconds is background.
3. **It flies on a curve.** Boxes are joined into flights, with gravity known (9.81 m/s², and a rim is 0.457 m
   wide). A box the model is unsure of counts when it and the ones before it lie on one such curve.
4. **There can be two.** A ball already under the rim while the shot is still above it is another ball.

**When it is a shot.**

5. A ball that was above the rim line in the last second has come down to the rim, or is already in the net.
6. Or it came up from below, never got over the rim, and the hoop turned it. That is always a miss.
7. Or it was last seen falling steeply into the rim, and then nobody saw it again.
8. A ball that crosses the hoop on one fast, flat curve touched nothing. That is a pass, not a shot.
9. A new shot can start 0.8 seconds after a miss, and 2 seconds after a make.

**Make or miss.**

10. A make is the ball seen twice under the rim, first inside the width of the hoop box, after a path that
    crossed the rim line between the two sides of the box.
11. A miss is a ball first seen beside the net, or not seen below the rim at all.
12. A bounce above the rim line starts the watch again, for at most 2.5 seconds in all.
13. **Behind the rim:** a net slows the ball. A bounced ball that gets from the rim line to the bottom of the
    net in under 0.22 seconds fell freely behind the rim. In the clips a fall behind the rim took under 0.21
    seconds and a make that bounced first took 0.25 or more.

Seeing better, in `vision/process_video.py`:

- The zoomed-in crop of the rim runs on every 2nd frame, and on every frame while a ball is near the rim. It
  used to run only while a shot was on its way. The full picture is looked at on every 6th frame when idle.
- Until it finds a hoop it looks at 960 pixels instead of 640. At 640 the hoop in the dusk clip was
  seen in 0 of 59 frames, at 960 in 50.
- It stays on one hoop. In the gym it used to drift to the second hoop when a player blocked the first.
- A hoop filmed from the side gets a box that is too tall, 1.6 times its width in the dusk clip, and that puts the rim
  line and the crop in the wrong place. A box over 1.3 times taller than wide is cut to the square in its middle. This is
  in `vision/detection/rim_shot_detector.py`. No other scored clip has a box that tall, except 0.2% of the frames of `s1.mov`.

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

- **Dusk from the side.** 11 of 28. The ball is almost the same colour as the trees behind it, and rules can't
  fix a ball the model never sees.
- **Tip-ins.** 9 of 15.
- **A miss that goes past the edge of the rim** can look like a make that leaves the net sideways. It is behind both
  wrong calls in the solo clips, and one in a seventh solo clip that is not part of the score.
- **Not tested:** 2v2, 5v5, full court and night games. I had no clip from a still camera. The rules used now have
  not been scored in Docker or on the AWS server, only on the Mac.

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
  shots in the 3v3 clip. They have to move the way a ball flies.
- A learned shot finder in place of the rules. The best one got more false shots (16 against 6) and fewer shots
  right on the clips it was compared on.
- A ball model that sees motion. It changed nothing at dusk and lost 1 to 2 shots in the sunny park.
- Two more rules: asking for a minimum amount of confidence before a shot starts, and calling a make from one
  sighting under the rim. Neither changed a score on these clips, so they are not in the code.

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
  one of several checks. The rules used now were frozen before they were scored on these clips and on the dusk clip.

```
python -m eval.score            # solo clips
python -m eval.score --pickup   # pickup clips
```
