# CourtIQ

Film yourself shooting a basketball and CourtIQ finds every shot, calls it a make or a miss,
and measures your form on each one.

There are two ways to use it:

- **Upload** a clip and get it back with the ball and rim drawn on it, plus a list of shots
  you can click to jump to.
- **Record live** in the browser. Prop your phone behind you, hit Record, and your makes,
  misses and form numbers show up while you're still shooting.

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
2. **Call the shot.** A shot is the ball coming down from above the rim to rim height within
   a second. If the ball then shows up under the rim twice, it's a make. If it bounces on the rim,
   CourtIQ keeps watching until it drops in or falls away. A pass that flies straight past the
   hoop doesn't count. ([vision/detection/rim_shot_detector.py](vision/detection/rim_shot_detector.py))
3. **Measure the form.** For the 2.5 seconds before each shot, MediaPipe finds the shooter's
   joints and CourtIQ measures five numbers: knee bend, elbow bend, arm angle at release,
   jump height and the ball's flight time. ([vision/form/shot_form.py](vision/form/shot_form.py))
4. **Save it.** Shots and form numbers go into PostgreSQL, and the page shows them next to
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

## Results

### Shot detection

Measured on 6 clips I filmed by hand, 63 shots in total (32 makes, 31 misses):

| Found | Make or miss called right | False shots | Fully correct |
|---|---|---|---|
| 63 of 63 | 61 of 63 | 0 | 61 of 63 (97%) |

The rules were tuned on these same 6 clips, so new clips will probably score a bit lower.
Every version of the detector and its score is in
[docs/detector-results.md](docs/detector-results.md).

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

You need Docker.

```bash
docker compose up -d --build
```

Then open http://localhost:8000.

To run the tests (they use the Postgres container from above):

```bash
pip install -r requirements.txt
python -m pytest -q tests
```

## Deploying

Every push runs the tests and builds the frontend. When something lands on `main`, GitHub
Actions builds the Docker image, pushes it to Amazon ECR and restarts the container on EC2.
GitHub has no AWS keys. It signs in through OIDC and gets credentials that expire after an
hour. The full setup is in [docs/deploy.md](docs/deploy.md).

## What's in the repo

- `vision/` the detector and the form measurements
- `backend/` the FastAPI app and the SQL
- `frontend/` the React page
- `db/` the schema and the script that makes the 1M row test data
- `eval/` scoring scripts and the shot labels
- `tests/` pytest tests
- `docs/` results and the deploy guide

## Known limits

- The clips are all filmed from behind the shooter. Other angles haven't been tested.
- One live session uses the whole server, so uploads wait until it ends.
- Live recording hasn't been tried on a real phone yet.
- Logging in takes only an email, with no password.
