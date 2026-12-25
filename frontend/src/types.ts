// The shapes the API sends back. They match backend/routes/ and backend/database.py.

export type SessionStatus = "QUEUED" | "PROCESSING" | "COMPLETED" | "FAILED";

// The shooter's form on a shot (vision/form/shot_form.py). null when it could not be measured.
export type FormNumbers = {
  knee_bend_deg: number | null;
  elbow_bend_deg: number | null;
  arm_angle_deg: number | null;
  jump: number | null;
  flight_time_s: number | null;
};

export type Shot = FormNumbers & {
  shot_number: number;
  result: "MAKE" | "MISS";
  timestamp_s: number;
  reason: string | null;
  // The picture of where each number was read, for the numbers that were measured.
  pictures: Partial<Record<keyof FormNumbers, string>>;
  // Who took it, in a pickup game. null means not sure.
  player_id: number | null;
};

// The average of each form number over a group of shots, and its spread: how much it
// changes from shot to shot (the standard deviation). Spread needs at least two shots.
// `shots` is how many shots are in the group, and `..._shots` how many of them that
// number was measured on.
export type FormSummary = FormNumbers & {
  shots: number;
  knee_bend_deg_shots: number;
  elbow_bend_deg_shots: number;
  arm_angle_deg_shots: number;
  jump_shots: number;
  flight_time_s_shots: number;
  knee_bend_deg_spread: number | null;
  elbow_bend_deg_spread: number | null;
  arm_angle_deg_spread: number | null;
  jump_spread: number | null;
  flight_time_s_spread: number | null;
};

// How far a running job is (backend/jobs.py: progress). "detect" counts video frames and
// "form" counts shots. The form pass runs next to the detector, so "form" fills quickly.
// "who_shot" counts the frames looked at to name the shooters of a pickup game.
export type Progress = {
  stage: "detect" | "form" | "who_shot";
  done: number;
  // null while a live session records, since its length isn't known yet.
  total: number | null;
};

// One person the server found in a pickup game, and their line of the box score.
export type Player = {
  id: number;
  number: number;
  // null until the user types one.
  name: string | null;
  // Up to three pictures of their body, from the video.
  pictures: string[];
  makes: number;
  misses: number;
  shooting_pct: number | null;
};

// GET /api/sessions/{id}
export type Session = {
  id: string;
  original_filename: string;
  status: SessionStatus;
  makes: number;
  misses: number;
  created_at: string;
  completed_at: string | null;
  error_message: string | null;
  video_url: string | null;
  shots: Shot[];
  // makes or misses is null when the session has none.
  form: { makes: FormSummary | null; misses: FormSummary | null; all: FormSummary };
  // null unless the job is running right now.
  progress: Progress | null;
  // A game with several shooters. The rest is only used for those.
  pickup: boolean;
  // The job that names the shooters, which starts by itself after the shots are found. null when
  // there are no shots, or it is not a pickup game.
  who_shot_status: SessionStatus | null;
  players: Player[];
};

// One row of GET /api/stats/form: a session's average form numbers and their spread.
export type FormTrendRow = FormSummary & {
  shooting_pct: number;
  id: string;
  original_filename: string;
  created_at: string;
};

// GET /api/stats/fatigue: how the jump changes through a session (backend/fatigue.py).
export type FatigueReport = {
  // null until three sessions have at least five measured jumps each.
  model: {
    // The change in jump on every shot, shared by all sessions. Negative means a drop.
    per_shot: number;
    sessions: number;
    // In how many sessions the last three jumps averaged lower than the first three.
    dropped: number;
    typical_shots: number;
    // The average starting jump, and the change by the last shot of a typical session, in %.
    start: number;
    drop_pct: number;
    // How far off the jumps of a left-out session were, with the trend and without it.
    check: { with_trend: number; without: number };
  } | null;
  sessions: {
    id: string;
    original_filename: string;
    created_at: string;
    // The model's line for this session, first shot to last. null when there is no model.
    start: number | null;
    end: number | null;
    // The measured average of the first three and of the last three jumps.
    first: number;
    last: number;
    // Only the shots where the jump was measured.
    shots: { shot_number: number; jump: number; result: "MAKE" | "MISS" }[];
  }[];
  // Makes in the first and second half of every session. clear: is the gap more than luck?
  makes: {
    early: { makes: number; shots: number };
    late: { makes: number; shots: number };
    clear: boolean;
  } | null;
};

// One row of GET /api/sessions. shooting_pct is null when a session has no shots.
export type SessionSummary = {
  id: string;
  original_filename: string;
  status: SessionStatus;
  created_at: string;
  makes: number;
  misses: number;
  shooting_pct: number | null;
  pickup: boolean;
};

export type ShotTotals = {
  makes: number;
  misses: number;
  shooting_pct: number | null;
};

// GET /api/stats. month looks like "2026-11-01".
export type Stats = {
  overall: ShotTotals;
  months: (ShotTotals & { month: string })[];
};
