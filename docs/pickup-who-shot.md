# Who took the shot? (pickup games)

In a 3v3 game filmed by one phone on a tripod, this works out which player took each shot
(`vision/pickup/`). Nobody has to say who is playing. It finds the people by their clothes, and shows
"Player 1", "Player 2" and so on with a few pictures of their body. You type the names afterwards.

On the website it starts by itself once the shots of a pickup game are found. In a live session that is
after Stop.

## How it works

1. **Find everything** (`detect.py`). Models find the people, the ball, the rim and everyone's wrists.
   They only look from 2 s before each shot to 0.5 s after it. So the shot times have to be found first.
   Wrists come from a small picture cut around each person, not from the whole frame.
2. **Follow each person** (`tracks.py`). A tracker links a person's boxes from frame to frame. When two
   people cross, it can mix them up, so every track is cut wherever two boxes overlap.
3. **Find the people** (`people.py`). A model turns a picture of a person into 512 numbers (their
   "look"). The pieces that look most alike are joined, two groups at a time, until the best pair left is
   less than 0.70 alike (1 is the same). Two groups that were ever on the same frame are never joined,
   so two men in the same outfit stay two people. Groups on less than 20% of the frames with looks are
   dropped, since they are passers-by.
4. **Give every box to a person** (`players.py`). Each piece goes to the person it looks most like.
   Everyone on a frame is matched at once, so two boxes never go to the same person.
5. **Follow the ball backward** (`ball_chain.py`). Start when the ball is at the rim and step back one
   frame at a time. At the rim there is one ball and no crowd, so backward is the easy direction.
6. **Pick the shooter** (`shooter.py`). It is the last player with a wrist on the ball. If nobody's wrist
   was on it, or the shooter looks less than 0.6 like the person they were matched to, the answer is
   "not sure", so the app can ask.
7. **Cut out pictures** (`people.py`). Up to three per person, at least 3 s apart, where nobody else is in
   the way. Only people with shots are shown.

Giving two players the same name puts them together. Any shot can be moved to another player by hand.

A look is made from the whole body, so it is mostly clothes and build. There is no face recognition.

## Measured

One YouTube clip: 14.7 minutes, 1080p, two 3v3 games, the same six players, 94 shots in live play.
"Before" is the research script this code replaces, given the same looks and marked boxes.

"Marked" means three boxes of each player were pointed out by hand first. An earlier version asked the
user to tap them. "By itself" is what the app does now. It has no names, so each person it finds gets the
name of the real player who took most of their shots.

| 94 shots | Right | Wrong | Not sure |
|---|---|---|---|
| Before, marked | 84 | 8 | 2 |
| Marked | 86 (91%) | 3 | 5 |
| **By itself** | **85 (90%)** | **4** | **5** |

By itself it found 7 people for the 6 real players, so one player shows up twice. When it gives a
person, that is right 85 times out of 89 (96%). It asks about 5 shots.

| By itself | Shots | Right | Wrong | Not sure |
|---|---|---|---|---|
| Jumpers | 62 | 59 | 0 | 3 |
| Layups | 26 | 21 | 3 | 2 |
| Tip-ins | 5 | 4 | 1 | 0 |
| Other | 1 | 1 | 0 | 0 |
| Game 1 | 55 | 51 | 3 | 1 |
| Game 2 | 39 | 34 | 1 | 4 |

- **Two players wear black tops and black pants.** They were never put together.
- The rest of this list was measured with marked boxes.
- **Same total, two shots swapped.** Looking at the whole video (before the change in the Speed
  section) also gave 86 / 3 / 5. Looking only near shots fixes the layup at 71 s and loses the layup at
  313.95 s (now called P5).
- **Naming people:** 430 of the 470 labeled boxes on frames it looked at (91.5%). Today's whole-video boxes, cut to the same frames, score exactly the same. With the whole
  video they named 1,485 of 1,529 (97.1%), since each track had more frames to learn the look from.
  Who shot did not get worse.
- **Shot times can be a little off.** Measured when it still looked at every frame, moving every shot time by up to 0.3 s changed one shot at most.

To repeat the numbers, put the clip in `video/youtube/` and run `python -m eval.pickup_who_shot`.
`--replay` scores the saved boxes again in seconds.

## Read these numbers with care

- **One person can show up as two.** On the labeled clip one player was split in two, 7 people for 6. Mostly
  it is the front of an outfit against the back. Typing the same name twice fixes it.
- **Somebody who plays only a little can be counted as someone else, with no warning.** This was tested by
  removing each player after the first part of the footage. On court for 20% of it, 15 of their 16 shots
  went to somebody else. With the 0.6 check it was 9, and the other 7 were "not sure". On court for 30%,
  16 shots were their own, 5 went to somebody else and 4 were "not sure".
- **Look-alikes who are never on court together** can be put together. Clothes are all there is to go by.
- **Two unseen clips were judged by eye, from the clothes, with no labels.** In a 4v4 clip it found 8 people
  for 8, and none were mixed. In a 3v3 clip it found 7 for 6, and one of them mixed two men in near-identical
  outfits (3 shots). Typing names can't fix that. Those shots have to be moved by hand.
- The numbers 0.70 and 20% were picked on the labeled clip. The 0.6 check was added after the unseen clips
  were seen.
- It is **one clip**, and the labels were made by AI labelers looking at frames. Every labeled make was
  checked against the score on the screen.
- The rules were built on this same clip. Game 2 is not a clean test either: its mistakes were looked
  at, and the wrist distance was picked partly because of it. Expect lower numbers on a new video.
- One more right answer out of 94 is a small gain. The clearer one is fewer wrong names, 8 down to 4.
- The main table uses the labeled shot times, so it does not count shots the detector misses. The next
  section does.

## Both halves together

Here the shot detector finds the shots, with the website's settings, and passes its times on. Same clip,
one full run, and the people are found by themselves (7 for 6 players). Marking three boxes per player
gave the same names, shot for shot.

| Of all 94 shots | |
|---|---|
| **Right shooter** | **81 (86%)** |
| Wrong shooter | 3 |
| Not sure | 3 |
| Missed by the shot detector | 7 |
| Right shooter and right make or miss | 80 (85%) |

- **This was 77 right, 4 not sure and 10 missed** with the first shot rules for pickup games. The way it names
  people did not change. The newer shot rules find more shots, and they were tuned on this same game.
- **Make or miss** was right on 86 of the 87 shots it found.
- **False shots: 6, and all 6 went to a player.** So a box score would count shots nobody took in
  live play. `pickup-shot-detector.md` says 3 because it leaves out three that match labels marked
  `not scored`, such as shots between games or in a replay. The app can't tell those apart, so here
  they count as false.
- **Video edits don't matter here.** The app doesn't know where a video was edited. Leaving out the cuts
  marked by hand gave exactly the same names.
- **Time on the Mac:** 202 s to find the shots and 502 s for who shot, about 12 minutes for the
  14.7 minute clip, with a Docker test running next to it. An earlier run on a quieter Mac took 163 s
  and 422 s.
- **Live recordings can differ a little.** The same 54 s piece was uploaded and also recorded through the
  browser with a fake camera. Of its six found shots the upload got 5 right and 1 not sure, and the
  recording got 5 right and 1 wrong. That is too few shots to call one better.
- **There is no score on an unseen game.** The rules were built on this clip, and no other game has
  shooter labels. Expect lower numbers on a new video.

To repeat it, run `python -m eval.pickup_who_shot --end-to-end`. Add `--replay` to score that run again.

## What was tried

Why the old script got ten shots wrong: the ball or the shooter was hidden at the release (5), a wrist
or a name went to the wrong person in a crowd (3), or the ball's path never reached the rim (2).

These stayed. Each row is the final code, with marked boxes, with that one part turned off:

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

**Now (Mac).** The models only look from 2 s before each shot to 0.5 s after it. The eval also looks at the frames with marked boxes.
On the labeled clip that is 5,550 of about 21,100 frames (26%). The full eval run (`python -m eval.pickup_who_shot`,
models loaded, video read, both scores) took 6 minutes 55 seconds on the Apple M5 Pro GPU, with the
Mac fairly quiet. The clip is 14.7 minutes long, so this is about 2 times faster than the video plays.
Wrists come from YOLO26-s pose on a 192 pixel picture cut around each person (confidence 0.3 or more,
grown by 15% on each side) instead of YOLO26-M pose on the whole 1280 pixel frame.

**On the server (AWS c7i-flex.large, Intel, 2 CPUs, in Docker).** With no GPU the four models run in
OpenVINO, a faster CPU engine for the same weights. Time for one frame, 24 frames timed twice:

| Model | PyTorch | OpenVINO |
|---|---|---|
| People, YOLO26-L at 1280 | 1,712 ms | 385 ms |
| Ball and rim at 1280 | 155 ms | 63 ms |
| Wrists, YOLO26-s pose on about 8 crops | 133 ms | 44 ms |
| Looks, OSNet on about 8 people | 2,214 ms | 54 ms |

The first 2 minutes of the labeled clip (10 shots, 595 of 2,868 frames looked at) took 329 seconds on
the server, with making the OpenVINO copies included. It named all 10 shooters right, the same as the
Mac on the same 2 minutes. Finding the shots first (`process_video`) took 74 seconds. So the server needs
about 3.4 seconds for each second of video. The full clip was not run on the server. Scaled up from the
2 minutes, a 15 minute game would take about an hour.

Finding the people and cutting out their pictures adds little. For the whole 14.7 minute clip it took
2 seconds and 32 seconds in Docker on the Mac, with 2 CPUs. It was not timed on the server.

OpenVINO's boxes matched PyTorch's on the server (196 of 197 within 3 pixels). Its looks were close but
not the same (lowest match 0.991 out of 1), because that chip does the maths in 16-bit floats.

**Research on the Mac (2 CPU threads, the server's count).** Adding up the timings of each model gave
about 104 ms per video frame against 743 ms before, about 7.2x cheaper. That was added up stage by
stage, not timed as one run, and leaves out finding the shots and reading the video. It was not timed
on the server (Intel, 2 CPUs).

**Before.** The full run looked at every frame and took 48 minutes for the 14.7 minute clip on an Apple
M5 Pro GPU, with other work running. On 2 CPU threads of that laptop, people, wrists and looks take about 1.3 s a
frame, over 30 times slower than the video plays. The server has 2 CPUs and was not tested.

Only `lap` went into `requirements.txt`. The rest is in `requirements-pickup.txt`, which the Docker image
installs too. The image already holds the weights and their OpenVINO copies, so nothing is downloaded
when it runs. Anywhere else, the first run downloads the YOLO26 weights into the folder it is run from,
and on a machine with no GPU it also makes their OpenVINO copies there.

## Licenses

| Part | License |
|---|---|
| YOLO26-L, YOLO26-s pose, the ByteTrack tracker (all from Ultralytics) | AGPL-3.0, same as the detector today |
| `reid` (runs the looks model) | Apache-2.0 |
| OSNet weights (`osnet_x1_0_msmt17_combineall`) | MIT on their Hugging Face page. They were trained on MSMT17, a research dataset whose terms were not checked |
| `lap` (matches boxes to players) | BSD-2-Clause |

`boxmot` has slightly better looks with one marked box (97.3% of single boxes against 95.6%). It was left out
because it is AGPL, needs one exact OpenCV version, and brings in pandas, pyarrow and scikit-learn.
