import { useState, type FocusEvent, type KeyboardEvent } from "react";
import JobProgress from "../JobProgress";
import { formatPct } from "../format";
import type { Player, Session, Shot } from "../types";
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
      {status === "COMPLETED" && <BoxScore session={session} onChange={onChange} />}
      <Replay
        session={session}
        request={null}
        whoShot={
          status === "COMPLETED"
            ? (shot, play) => <WhoShot session={session} shot={shot} play={play} onChange={onChange} />
            : undefined
        }
      />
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

function BoxScore({ session, onChange }: Props) {
  const unsure = session.shots.filter((shot) => shot.player_id === null);
  return (
    <section className="pickup-top">
      <h2>Box score</h2>
      <p className="detail caption">
        Type a name under each picture. If the same person shows up twice, give both the same name to combine them.
      </p>
      <table>
        <thead>
          <tr>
            <th>Player</th>
            <th className="num">Makes</th>
            <th className="num">Attempts</th>
            <th className="num">FG%</th>
          </tr>
        </thead>
        <tbody>
          {session.players.map((player) => (
            <tr key={player.id}>
              <td>
                {player.pictures.length > 0 && (
                  <div className="bodies">
                    {player.pictures.map((url) => (
                      <img key={url} src={url} alt={label(player)} />
                    ))}
                  </div>
                )}
                {/* Keyed by name, so the field starts over from what the server saved. */}
                <NameField key={player.name} player={player} session={session} onChange={onChange} />
              </td>
              <td className="num">{player.makes}</td>
              <td className="num">{player.makes + player.misses}</td>
              <td className="num">{formatPct(player.shooting_pct)}</td>
            </tr>
          ))}
          {unsure.length > 0 && (
            <tr>
              <td className="odd">Not sure</td>
              <td className="num">{unsure.filter((shot) => shot.result === "MAKE").length}</td>
              <td className="num">{unsure.length}</td>
              <td className="num">-</td>
            </tr>
          )}
        </tbody>
      </table>
    </section>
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
      <input
        className="name-field"
        aria-label={`Name of ${label(player)}`}
        placeholder={`Player ${player.number}`}
        defaultValue={saved}
        disabled={saving}
        onKeyDown={onKeyDown}
        onBlur={save}
      />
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
