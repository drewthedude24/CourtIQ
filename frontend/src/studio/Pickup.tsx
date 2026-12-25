import { useRef, useState, type FocusEvent, type KeyboardEvent } from "react";
import JobProgress from "../shared/JobProgress";
import { formatPct, formatTime } from "../shared/format";
import type { Player, Session, Shot } from "../shared/types";
import Replay from "./Replay";

type Props = {
  session: Session;
  onChange: (session: Session) => void;
};

const label = (player: Player) => player.name ?? `Player ${player.number}`;

// Sends JSON and returns the new session. Throws the server's own words when it says no.
async function send(url: string, method: "POST" | "PUT", body?: object): Promise<Session> {
  const response = await fetch(url, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }).catch(() => null);
  const answer = await response?.json().catch(() => null);
  if (response?.ok) return answer;
  throw new Error(typeof answer?.detail === "string" ? answer.detail : "Couldn't reach the server. Try again.");
}

// A finished pickup game. The server works out who took each shot by itself, and the replay is
// there meanwhile. Then the box score, where the people it found get their names.
export default function Pickup({ session, onChange }: Props) {
  const status = session.who_shot_status;
  const replay = useRef<HTMLDivElement>(null);
  const [request, setRequest] = useState<{ sessionId: string; shot: Shot; at: number } | null>(null);

  // A shot tapped in the box score plays in the replay, which can be below the screen.
  function watch(shot: Shot) {
    setRequest({ sessionId: session.id, shot, at: Date.now() });
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    replay.current?.scrollIntoView({ behavior: still ? "auto" : "smooth" });
  }

  return (
    <>
      {(status === "QUEUED" || status === "PROCESSING") && (
        <section className="working pickup-top">
          <JobProgress
            filename={session.original_filename}
            upload={null}
            progress={session.progress ?? { stage: "who_shot", done: 0, total: null }}
          />
        </section>
      )}
      {status === "FAILED" && <WhoShotFailed session={session} onChange={onChange} />}
      {status === "COMPLETED" && <BoxScore session={session} onChange={onChange} watch={watch} />}
      <div ref={replay}>
        <Replay
          session={session}
          request={request}
          whoShot={
            status === "COMPLETED"
              ? (shot, play) => <WhoShot session={session} shot={shot} play={play} onChange={onChange} />
              : undefined
          }
        />
      </div>
    </>
  );
}

function WhoShotFailed({ session, onChange }: Props) {
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function retry() {
    setSending(true);
    setError(null);
    try {
      onChange(await send(`/api/sessions/${session.id}/who-shot`, "POST"));
    } catch (failure) {
      setError((failure as Error).message);
      setSending(false);
    }
  }

  return (
    <section className="notice pickup-top" role="alert">
      <h2>Couldn't work out who shot</h2>
      {session.error_message && <p className="detail">{session.error_message}</p>}
      <p>Your video and shots are fine.</p>
      {error && <p className="login-error">{error}</p>}
      <button className={sending ? "button disabled" : "button"} type="button" disabled={sending} onClick={retry}>
        Try again
      </button>
    </section>
  );
}

type BoardProps = Props & { watch: (shot: Shot) => void };

const shotsOf = (session: Session, playerId: number | null) => session.shots.filter((shot) => shot.player_id === playerId);

function longestRun(shots: Shot[]) {
  let run = 0;
  let longest = 0;
  for (const shot of shots) {
    run = shot.result === "MAKE" ? run + 1 : 0;
    longest = Math.max(longest, run);
  }
  return longest;
}

// Who is best at something. null when that says little: the best is under `least`, everyone is
// level, or three or more people share it.
function best(words: string, players: Player[], value: (player: Player) => number, least: number, unit = "") {
  const top = Math.max(...players.map(value));
  const who = players.filter((player) => value(player) === top);
  if (top < least || who.length === players.length || who.length > 2) return null;
  return { words, number: top + unit, who: who.map(label).join(" and ") };
}

function BoxScore({ session, onChange, watch }: BoardProps) {
  const { players } = session;
  const unsure = shotsOf(session, null);
  const regulars = players.filter((player) => player.makes + player.misses >= 3);
  const highlights = [
    best("most makes", players, (player) => player.makes, 1),
    best("best FG% on 3+ shots", regulars, (player) => player.shooting_pct!, 1, "%"),
    best("makes in a row", players, (player) => longestRun(shotsOf(session, player.id)), 2),
  ].filter((fact) => fact !== null);
  // Most makes first, then the better FG%. No attempts at all goes under 0%.
  const board = [...players].sort((a, b) => b.makes - a.makes || (b.shooting_pct ?? -1) - (a.shooting_pct ?? -1));

  return (
    <section className="pickup-top">
      <h2>Box score</h2>
      {highlights.length > 0 && (
        <ul className="highlights">
          {highlights.map(({ words, number, who }) => (
            <li key={words}>
              <b>{number}</b> {words}, <strong>{who}</strong>
            </li>
          ))}
        </ul>
      )}
      <p className="detail caption">
        Tap a square to watch that shot, or a photo to see more of that player. Same person twice? Give both the same
        name to combine them.
      </p>
      <ol className="board">
        {board.map((player) => (
          <PlayerRow
            key={player.id}
            player={player}
            // Level players share a rank. It takes a make to get one.
            rank={
              player.makes > 0
                ? board.findIndex((other) => other.makes === player.makes && other.shooting_pct === player.shooting_pct) + 1
                : null
            }
            session={session}
            onChange={onChange}
            watch={watch}
          />
        ))}
        {unsure.length > 0 && (
          <li className="board-row not-sure">
            <span className="who odd">Not sure who shot</span>
            <Made shots={unsure} />
            <Squares shots={unsure} session={session} watch={watch} />
          </li>
        )}
      </ol>
    </section>
  );
}

function PlayerRow({ player, rank, session, onChange, watch }: BoardProps & { player: Player; rank: number | null }) {
  const [open, setOpen] = useState(false);
  const shots = shotsOf(session, player.id);
  return (
    <li className="board-row">
      <span className="rank">{rank ?? "-"}</span>
      {player.pictures.length > 0 ? (
        <button
          type="button"
          className="face"
          aria-label={`Pictures of ${label(player)}`}
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          <img src={player.pictures[0]} alt="" />
        </button>
      ) : (
        <span className="face" aria-hidden="true">?</span>
      )}
      <div className="who">
        {/* Keyed by name, so the field starts over from what the server saved. */}
        <NameField key={player.name} player={player} session={session} onChange={onChange} />
      </div>
      <Made shots={shots} />
      <span className="pct">{formatPct(player.shooting_pct)}</span>
      <span className="pct-bar">
        <span style={{ width: `${player.shooting_pct ?? 0}%` }} />
      </span>
      <Squares shots={shots} session={session} watch={watch} />
      {open && (
        <div className="bodies">
          {player.pictures.map((url) => (
            <img key={url} src={url} alt={label(player)} />
          ))}
        </div>
      )}
    </li>
  );
}

// Makes and attempts, like 5/8.
function Made({ shots }: { shots: Shot[] }) {
  return (
    <span className="made">
      {shots.filter((shot) => shot.result === "MAKE").length}
      <small>/{shots.length}</small>
    </span>
  );
}

// Shots in the order they were taken. When the page opens they appear in the order of the whole
// game, so it plays out across the board.
function Squares({ shots, session, watch }: { shots: Shot[]; session: Session; watch: (shot: Shot) => void }) {
  return (
    <ol className="squares">
      {shots.map((shot) => {
        const about = `Shot ${shot.shot_number}, ${shot.result === "MAKE" ? "make" : "miss"}, at ${formatTime(shot.timestamp_s)}`;
        return (
          <li key={shot.shot_number}>
            <button
              type="button"
              className={shot.result === "MAKE" ? "make" : "miss"}
              aria-label={about}
              title={about}
              style={{ animationDelay: `${(shot.shot_number / session.shots.length) * 600}ms` }}
              onClick={() => watch(shot)}
            />
          </li>
        );
      })}
    </ol>
  );
}

// Saves when the field is left. Enter leaves it, and Escape puts the old name back first.
// The browser holds the text, so another field's save doesn't touch what is being typed here.
function NameField({ player, session, onChange }: Props & { player: Player }) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const saved = player.name ?? "";

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape") event.currentTarget.value = saved;
    if (event.key === "Escape" || event.key === "Enter") event.currentTarget.blur();
  }

  async function save(event: FocusEvent<HTMLInputElement>) {
    const input = event.currentTarget;
    const name = input.value.trim();
    setError(null);
    const same = session.players.find((other) => other.id !== player.id && other.name?.toLowerCase() === name.toLowerCase());
    if (
      !name ||
      name === saved ||
      (same && !window.confirm(`Combine ${label(player)} and ${label(same)} into one player? This can't be undone.`))
    ) {
      input.value = saved;
      return;
    }
    setSaving(true);
    try {
      onChange(await send(`/api/sessions/${session.id}/players/${player.id}`, "PUT", { name }));
    } catch (failure) {
      setError((failure as Error).message);
    }
    setSaving(false);
  }

  return (
    <>
      <label className="name-field">
        <input
          aria-label={`Name of ${label(player)}`}
          placeholder={`Player ${player.number}`}
          defaultValue={saved}
          disabled={saving}
          onKeyDown={onKeyDown}
          onBlur={save}
        />
        {!saved && (
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <path d="M3 13l.8-3.2L10.6 3 13 5.4 6.2 12.2z" />
          </svg>
        )}
      </label>
      {error && <p className="login-error" role="alert">{error}</p>}
    </>
  );
}

// The shooter of the shot that is playing, one button per player. Tapping another one fixes it.
function WhoShot({ session, shot, play, onChange }: Props & { shot: Shot | null; play: (shot: Shot) => void }) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const unsure = session.shots.filter((item) => item.player_id === null);
  // The next one after this shot, or back to the first.
  const next = unsure.find((item) => item.shot_number > (shot?.shot_number ?? 0)) ?? unsure[0];

  async function pick(playerId: number | null) {
    setSaving(true);
    setError(null);
    try {
      onChange(await send(`/api/sessions/${session.id}/shots/${shot!.shot_number}/shooter`, "PUT", { player_id: playerId }));
    } catch (failure) {
      setError((failure as Error).message);
    }
    setSaving(false);
  }

  return (
    <section className="review" aria-label="Who shot">
      <h2>{shot ? `Who shot? Shot ${shot.shot_number}` : "Who shot?"}</h2>
      {shot && (
        <div className="review-controls who-shot">
          {session.players.map((player) => (
            <button
              key={player.id}
              type="button"
              aria-pressed={player.id === shot.player_id}
              disabled={saving}
              onClick={() => pick(player.id)}
            >
              {player.pictures[0] && <img src={player.pictures[0]} alt="" />}
              {label(player)}
            </button>
          ))}
          <button type="button" aria-pressed={shot.player_id === null} disabled={saving} onClick={() => pick(null)}>
            Not sure
          </button>
        </div>
      )}
      {error && <p className="login-error" role="alert">{error}</p>}
      {next ? (
        <div className="review-controls">
          <button type="button" onClick={() => play(next)}>Next unsure shot</button>
          <span className="detail">{unsure.length} not sure, marked yellow below.</span>
        </div>
      ) : (
        <p className="detail">Every shot has a shooter.</p>
      )}
    </section>
  );
}
