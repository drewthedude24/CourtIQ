# Who took the shot? (pickup games)

In a 3v3 game filmed by one phone on a tripod, this names the player who took each shot
(`vision/pickup/`). It runs on a saved video only. It is not on the website yet.

## How it works

1. **Find everything** (`detect.py`). Models find the people, the ball, the rim and everyone's wrists.
2. **Follow each person** (`tracks.py`). A tracker links a person's boxes from frame to frame. When two
   people cross, it can mix them up, so every track is cut wherever two boxes overlap.
3. **Name each piece** (`players.py`). The user taps each player a few times at the start. A model turns
   a picture of a person into 512 numbers (their "look"), and each piece gets the player whose taps it
   looks most like. Everyone on a frame is matched at once, so two people never get the same name.
4. **Follow the ball backward** (`ball_chain.py`). Start when the ball is at the rim and step back one
   frame at a time. At the rim there is one ball and no crowd, so backward is the easy direction.
5. **Pick the shooter** (`shooter.py`). It is the last player with a wrist on the ball. If nobody's wrist
   was on it, the answer is "not sure", so the app can ask.

A look is made from the whole body, so it is mostly clothes and build. There is no face recognition.

## Measured

One YouTube clip: 14.7 minutes, 1080p, two 3v3 games, the same six players, 94 shots in live play.
"Before" is the research script this code replaces, given the same looks and taps.

| 94 shots | Right | Wrong | Not sure |
|---|---|---|---|
| Before, 1 or 3 taps per player | 84 | 8 | 2 |
| Now, 1 tap per player | 84 | 5 | 5 |
| **Now, 3 taps per player** | **86 (91%)** | **3** | **5** |

When it gives a name, it is right 86 times out of 89 (97%). It asks about 5 shots.

| 3 taps | Shots | Right | Wrong | Not sure |
|---|---|---|---|---|
| Jumpers | 62 | 59 | 0 | 3 |
| Layups | 26 | 22 | 2 | 2 |
| Tip-ins | 5 | 4 | 1 | 0 |
| Other | 1 | 1 | 0 | 0 |
| Game 1 | 55 | 52 | 2 | 1 |
| Game 2 | 39 | 34 | 1 | 4 |

- **One tap is a gamble.** Two players wear black tops and black pants. Depending on which box was
  tapped, one tap gave 83 to 86 right. Three taps gave 86 for all four starting points tried.
- **Naming people:** 1,485 of 1,529 labeled boxes right (97.1%) with 3 taps.
- **Shot times can be a little off.** Moving every shot time by up to 0.3 s changed one shot at most.
- **With the detector's own shot times** (it found 55 of the 94 in December 2026): 52 right, 1 wrong,
  2 not sure.

To repeat the numbers, put the clip in `video/youtube/` and run `python -m eval.pickup_who_shot`.
`--replay` scores the saved boxes again in seconds.

## Read these numbers with care

- It is **one clip**, and the labels were made by AI labelers looking at frames. Every labeled make was
  checked against the score on the screen.
- The rules were built on this same clip. Game 2 is not a clean test either: its mistakes were looked
  at, and the wrist distance was picked partly because of it. Expect lower numbers on a new video.
- Two more right answers out of 94 is a small gain. The clearer one is fewer wrong names, 8 down to 3.
- The main table uses the labeled shot times, so it does not count shots the detector misses.

## What was tried

Why the old script got ten shots wrong: the ball or the shooter was hidden at the release (5), a wrist
or a name went to the wrong person in a crowd (3), or the ball's path never reached the rim (2).

These stayed. Each row is the final code with that one part turned off:

| Turned off | Right | Wrong | Not sure |
|---|---|---|---|
| Nothing | 86 | 3 | 5 |
| Cutting tracks where people overlap | 80 | 9 | 5 |
| Carrying the ball's path 3 frames back, to before it came into sight | 83 | 3 | 8 |
| Needing two touches (one is enough) | 82 | 8 | 4 |

These did not stay. They were tried on an earlier version that also had 86 right:

| Idea | Right | Why not |
|---|---|---|
| A curved path at the release instead of a straight line | 85 | No better |
| Looking for wrists again in a zoomed-in picture, for "not sure" shots | 86 | Found none of them |
| Preferring the team that had the ball before | 87 | One shot, and it needs the teams of every game |

Using the pose model's boxes for people, to save a model, gave 83 in an earlier round where the normal
boxes gave 86.

## Speed

Too slow for the server. The full run took 48 minutes for the 14.7 minute clip on an Apple M5 Pro GPU,
with other work running. On 2 CPU threads of that laptop, people, wrists and looks take about 1.3 s a
frame, over 30 times slower than the video plays. The server has 2 CPUs and was not tested.

Only `lap` went into `requirements.txt`. The rest is in `requirements-pickup.txt`, so the Docker image
does not get it. The first run downloads the YOLO26 weights into the folder it is run from.

## Licenses

| Part | License |
|---|---|
| YOLO26-L, YOLO26-M pose, the ByteTrack tracker (all from Ultralytics) | AGPL-3.0, same as the detector today |
| `reid` (runs the looks model) | Apache-2.0 |
| OSNet weights (`osnet_x1_0_msmt17_combineall`) | MIT on their Hugging Face page. They were trained on MSMT17, a research dataset whose terms were not checked |
| `lap` (matches boxes to players) | BSD-2-Clause |

`boxmot` has slightly better looks with one tap (97.3% of single boxes against 95.6%). It was left out
because it is AGPL, needs one exact OpenCV version, and brings in pandas, pyarrow and scikit-learn.
