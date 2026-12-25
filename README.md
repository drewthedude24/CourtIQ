# CourtIQ

Film yourself shooting a basketball and CourtIQ finds every shot, calls it a make or a miss,
and measures your form on each one.

There are three ways to use it:

- **Upload** a clip and get it back with the ball and rim drawn on it, plus a list of shots
  you can click to jump to.
- **Record live** in the browser. Prop your phone behind you, hit Record, and your makes,
  misses and form numbers show up while you're still shooting.
- **Pickup games.** Tick "Pickup game" and CourtIQ also works out who took each shot and gives
  you a box score. It tells people apart by their clothes, never their faces.

Try it at https://courtiq.andrewmeng.dev/. I turn the server off when I'm not using it to
save AWS credits, so if the page doesn't load, it's off for now.

I built it because I love basketball and practice a lot at home. I wanted to study fatigue:
does my form change when I get tired, and how much does that hurt my shooting?

## Demo

![CourtIQ recording live: makes and misses count up while the clip plays](docs/demo-preview.gif)

**[Watch the full demo (1:18)](docs/demo.mp4)**

This is the live site. I fed one of my practice clips into the Live tab as the camera, so
makes and misses show up while it records. Then I step through the shot replays with their
form pictures, and each tab. The recording plays at 4x and the server's short wait at the end
is sped up, and the video says so when it happens.

## How it works

```mermaid
flowchart LR
    Browser["Browser<br/>(React + TypeScript)"] -- "video, results" --> API
    subgraph EC2["AWS EC2 (Docker)"]
        API["FastAPI"] --> Detector["Shot detector<br/>(YOLO, OpenCV, MediaPipe)"]
    end
    API -- "sessions, shots" --> RDS[("PostgreSQL<br/>on Amazon RDS")]
    GitHub["GitHub Actions"] -- "push image" --> ECR["Amazon ECR"]
    GitHub -- "restart container" --> EC2
    ECR -- "pull image" --> EC2
```

1. **Find the ball and the hoop.** A YOLO model looks at every 6th frame, and at every frame
   once a ball is near the rim.
2. **Call the shot.** A shot is the ball getting to the rim, almost always on its way down from
   above it. If the ball then shows up under the rim, it's a make. If it bounces on the rim,
   CourtIQ keeps watching until it drops in or falls away. A pass that flies straight past the
   hoop doesn't count. ([vision/detection/rim_shot_detector.py](vision/detection/rim_shot_detector.py))
3. **Measure the form.** For the 2.5 seconds before each shot, MediaPipe finds the shooter's
   joints and CourtIQ measures five numbers: knee bend, elbow bend, arm angle at release,
   jump height and the ball's flight time. ([vision/form/shot_form.py](vision/form/shot_form.py))
4. **In a pickup game, find the shooter.** CourtIQ follows the ball backward from the rim to the
   last player with a hand on it. When it can't tell, it says "not sure" and you can pick the
   player yourself. ([vision/pickup/pipeline.py](vision/pickup/pipeline.py))
5. **Save it.** Shots and form numbers go into PostgreSQL, and the page shows them next to
   the video and as trends across sessions.

### Live recording

The detector only ever needs one frame at a time, so it doesn't have to wait for a finished
file. In live mode:

1. The browser records and posts a numbered piece of video every couple of seconds.
2. The server adds each piece to the end of one file. A piece sent twice is ignored and a
   skipped one is refused, so a bad connection can't double up or leave a hole.
3. ffmpeg reads that file while it grows and hands frames to the same detector uploads use.
4. Each shot is saved to PostgreSQL the moment it's decided, and the page picks it up.

I skipped WebRTC on purpose. It drops frames when the connection gets weak, and then a live
session would give different results than uploading the same video.

## A 5 minute tour of the code

Follow one uploaded video through these files, in this order:

1. [backend/routes/sessions.py](backend/routes/sessions.py): `upload_video()` saves the file and
   starts a job.
2. [backend/jobs.py](backend/jobs.py): `run_processing_job()` runs the detector and saves the shots.
3. [vision/process_video.py](vision/process_video.py): `process_video()` is the whole detector in
   one call. `find_shots()` under it is the loop over the frames.
4. [vision/detection/rim_shot_detector.py](vision/detection/rim_shot_detector.py): decides what
   counts as a shot, and whether it went in.
5. [vision/form/shot_form.py](vision/form/shot_form.py): turns joints into the five form numbers.
6. [backend/database.py](backend/database.py): all the SQL.
7. [frontend/src/studio/Studio.tsx](frontend/src/studio/Studio.tsx): the page that shows it.

### Where things are

| Folder | What's in it |
|---|---|
| `vision/` | The detector. `detection/` finds shots, `form/` measures form, `video/` reads, draws and writes video, `pickup/` works out who shot |
| `backend/` | The FastAPI app. `routes/` has the API, `jobs.py` runs the detector, `database.py` has the SQL |
| `frontend/` | The React pages. `studio/` is the main page, `classic/` is the original one, `shared/` is what both use |
| `db/` | The database schema, and the script that makes the 1M row test data |
| `eval/` | Shot labels and the scripts that score the detector |
| `models/` | The trained ball, hoop and pose models |
| `tests/` | pytest tests |
| `docs/` | Measured results, what I tried, and the deploy guide |
| `deploy/` | The scripts that set up and restart the server |

## Results

### Shooting alone

Measured on 6 clips I filmed by hand, 63 shots in total (32 makes, 31 misses):

| Found | Make or miss called right | False shots | Fully correct |
|---|---|---|---|
| 63 of 63 | 61 of 63 | 0 | 61 of 63 (97%) |

The rules were tuned on these same 6 clips, so new clips will probably score a bit lower.
Every version of the detector and its score is in
[docs/detector-results.md](docs/detector-results.md).

### Pickup games

Measured on 7 YouTube clips of 3v3 and 4v4 games:

| | Result |
|---|---|
| Shots found and called right, all clips | 162 of 193 (84%), with 7 false shots |
| Same, on the 3 clips I never tuned on | 37 of 37, with 0 false shots |
| Right shooter named, on one 94 shot clip | 81 of 94 (86%) |

Take these with some salt. The labels were made by AI looking at the frames and no person has
checked them. The 3 untouched clips are all from one park on one evening, and the who-shot number
comes from the clip I built that part on. More in
[docs/pickup-shot-detector.md](docs/pickup-shot-detector.md) and
[docs/pickup-who-shot.md](docs/pickup-who-shot.md).

### Live recording

Tested on my laptop, with Chrome recording a clip through a fake camera:

- The same recording gives byte for byte the same output whether it arrives in pieces or as
  a finished file.
- A shot shows up on the page about 4 seconds after it happens, and its form numbers about
  a second later.
- Going offline for 8 seconds in the middle of recording loses nothing. The pieces wait and
  catch up.

I haven't measured accuracy on live recordings yet, or tested it on a real phone.

### Speed

A 47 second clip takes about 50 seconds to process on the server (2 CPUs), down from 232
seconds in the first Docker version. Everything I tried, including what didn't work, is in
[docs/speed-plan.md](docs/speed-plan.md).

### Database

With 1 million shots in the database:

| Query | Fix | Before | After |
|---|---|---|---|
| One month's sessions with makes and shooting % | Composite index on `shots (session_id, result)` | 62.8 ms | 17.3 ms |
| Shooting % for every month | Materialized view `monthly_stats` | 234.8 ms | 0.54 ms |

The `EXPLAIN ANALYZE` plans, and the index that didn't help, are in
[docs/query-optimization.md](docs/query-optimization.md).

## Run it yourself

Old videos in the git history make a full clone about 767 MB, so grab only the latest version:

```bash
git clone --depth 1 https://github.com/drewthedude24/CourtIQ.git
cd CourtIQ
```

### The easy way: Docker

```bash
docker compose up -d --build
```

Then open http://localhost:8000. The first build takes a while because it downloads the models.

### For working on the code

You need Python 3.12, Node 22, ffmpeg, and Docker for the database.

```bash
docker compose up -d db
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-pickup.txt
python -m uvicorn backend.app:app --port 8000
```

`requirements-pickup.txt` is everything. If you don't need pickup games, `requirements.txt` is a
smaller install.

The page runs in a second terminal, and reloads when you change it:

```bash
cd frontend
npm ci
npm run dev
```

Then open http://localhost:5173. The original page is at http://localhost:5173/classic/, and the
API's own docs are at http://localhost:8000/docs.

Using a different database? Copy `.env.example` to `.env`, change `DATABASE_URL`, and add
`--env-file .env` to the uvicorn command.

### Tests and scores

```bash
python -m pytest -q tests
```

The tests use the same Postgres container, in their own database. `python -m eval.score` scores the
detector, but it needs my clips in `video/`, and those are too big for git.

### Just the detector

You don't need the website or a database to use it on your own video:

```python
from vision.process_video import process_video

shots = process_video("my_clip.mov", "output")
for shot in shots:
    print(shot["timestamp_s"], shot["result"], shot["form"]["knee_bend_deg"])
```

Run it from the project folder. The `output` folder gets the annotated video, the form pictures and
every detection. Film from behind the shooter, with the hoop in view.

## Deploying

Every push runs the tests and builds the frontend. When something lands on `main`, GitHub
Actions builds the Docker image, pushes it to Amazon ECR and restarts the container on EC2.
GitHub has no AWS keys. It signs in through OIDC and gets credentials that expire after an
hour. The full setup is in [docs/deploy.md](docs/deploy.md).

## Known limits

- My own clips are all filmed from behind the shooter. The hardest pickup clip, at dusk with the
  hoop seen from the side, only got 11 of 28 shots right.
- Pickup games are slow on the server. Finding out who shot takes longer than the video itself.
- One live session uses the whole server, so uploads wait until it ends.
- Live recording hasn't been tried on a real phone yet.
- Logging in takes only an email, with no password.

## Credits

- [Ultralytics YOLO](https://github.com/ultralytics/ultralytics) finds the ball, the hoop and people.
- [MediaPipe](https://github.com/google-ai-edge/mediapipe) finds the shooter's joints.
- [OSNet](https://github.com/KaiyangZhou/deep-person-reid) tells players apart by their clothes.
- The ball and hoop model was trained on
  [Basketball Detection](https://universe.roboflow.com/basketball-qus2n/basketball-detection) by a
  Roboflow user, shared under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

## License

[AGPL-3.0](LICENSE). You can use, change and share this code. If you share it or run it as a website
for other people, you have to share your code under the same license. I picked it because Ultralytics
asks for it from projects that use their free YOLO.
