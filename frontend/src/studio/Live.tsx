import { useEffect, useRef, useState, type ReactNode } from "react";
import { FORM_COLUMNS, formatNumber, formatTime } from "../shared/format";
import { keepScreenOn, openCamera, recordingType, startRecording, type LiveRecording, type SendStatus } from "./recording";
import type { Session } from "../shared/types";

// intro: what Live does, and a button that starts the camera. camera: the preview and Record.
// recording: shots show up as they happen. finishing: recording is over and the server reads
// the rest. When the session is done, Studio opens it on the dashboard (onDone). onEnded hears
// the session when recording stops or the tab is left, so Studio can follow it to the end.
type Phase = "intro" | "camera" | "recording" | "finishing";

const NOTHING_SENT: SendStatus = { sent: 0, waiting: 0, retrying: false };

// 1 -> "1 piece", 3 -> "3 pieces"
const pieces = (count: number) => `${count} ${count === 1 ? "piece" : "pieces"}`;

// The Live tab: record in the browser while the server finds the shots.
// `pickupBox` is Studio's "Pickup game" checkbox, and `pickup` is whether it is ticked.
export default function Live({ pickup, pickupBox, onDone, onEnded }: {
  pickup: boolean;
  pickupBox: ReactNode;
  onDone: (sessionId: string) => void;
  onEnded: (sessionId: string) => void;
}) {
  const [phase, setPhase] = useState<Phase>("intro");
  const [error, setError] = useState<string | null>(null);
  const [session, setSession] = useState<Session | null>(null);
  const [status, setStatus] = useState<SendStatus>(NOTHING_SENT);
  const [starting, setStarting] = useState(false);
  // When recording started, and the time now, for the clock. Both in ms.
  const [startedAt, setStartedAt] = useState(0);
  const [now, setNow] = useState(0);
  const preview = useRef<HTMLVideoElement>(null);
  const camera = useRef<MediaStream | null>(null);
  // The recording that is still going, and its live session. null when nothing is recording.
  const live = useRef<{ id: string; recording: LiveRecording; screenOff: () => void } | null>(null);
  // Set once the user leaves, so a camera or a session that was still starting gets stopped.
  const left = useRef(false);

  // Leaving the tab or the page turns the camera off and stops the recording and the session,
  // so the camera light never stays on.
  useEffect(() => {
    left.current = false;
    function leave() {
      left.current = true;
      camera.current?.getTracks().forEach((track) => track.stop());
      if (live.current) {
        live.current.recording.cancel();
        live.current.screenOff();
        // keepalive: the request still goes out while the page closes.
        fetch(`/api/live/${live.current.id}/stop`, { method: "POST", keepalive: true }).catch(() => null);
        onEnded(live.current.id);
        live.current = null;
      }
    }
    window.addEventListener("pagehide", leave);
    return () => {
      window.removeEventListener("pagehide", leave);
      leave();
    };
  }, []);

  // The preview shows the camera once the video element is on the page.
  useEffect(() => {
    if (preview.current) preview.current.srcObject = camera.current;
  }, [phase]);

  useEffect(() => {
    if (phase !== "recording") return undefined;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [phase]);

  // While the server works on the session, ask it every second for the shots so far.
  useEffect(() => {
    if (!session || (session.status !== "QUEUED" && session.status !== "PROCESSING")) return undefined;
    const timer = window.setTimeout(async () => {
      const response = await fetch(`/api/sessions/${session.id}`).catch(() => null);
      // No answer: keep the old one, as a copy, so this asks again in a second.
      setSession(response?.ok ? await response.json() : { ...session });
    }, 1000);
    return () => window.clearTimeout(timer);
  }, [session]);

  useEffect(() => {
    if (session?.status === "COMPLETED") onDone(session.id);
  }, [session?.status]);

  // Must run from a tap: iPhones only let a page start the camera then.
  async function startCamera() {
    setError(null);
    if (!recordingType()) return setError("This browser can't record video. Try Safari or Chrome.");
    if (!navigator.mediaDevices) return setError("The camera only works on a secure page. Open CourtIQ with https://.");
    try {
      const stream = await openCamera();
      if (left.current) return stream.getTracks().forEach((track) => track.stop());
      camera.current = stream;
      setPhase("camera");
    } catch (failure) {
      setError(
        failure instanceof DOMException && failure.name === "NotAllowedError"
          ? "Camera access was refused. Allow the camera for this site in your browser settings, then try again."
          : "Couldn't start the camera. Check that this device has one and no other app is using it.",
      );
    }
  }

  async function record() {
    const stream = camera.current!;
    const mimeType = recordingType()!;
    setError(null);
    setStarting(true);
    const response = await fetch("/api/live", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      // The video's own frame rate can't be read while it is still being recorded, so the camera says it.
      body: JSON.stringify({ fps: stream.getVideoTracks()[0].getSettings().frameRate ?? 30, mime_type: mimeType, pickup }),
    }).catch(() => null);
    setStarting(false);
    if (!response?.ok) return setError("Couldn't start a live session on the server. Check your connection and try again.");
    const next: Session = await response.json();
    if (left.current) {
      fetch(`/api/live/${next.id}/stop`, { method: "POST", keepalive: true }).catch(() => null);
      return;
    }
    live.current = {
      id: next.id,
      recording: startRecording(stream, mimeType, next.id, setStatus, refused),
      screenOff: keepScreenOn(),
    };
    setSession(next);
    setStartedAt(Date.now());
    setNow(Date.now());
    setPhase("recording");
  }

  // The server stopped taking video, for example after a minute without any from this phone.
  function refused(reason: string) {
    setError(`Recording stopped. The server said: ${reason}`);
    finish();
  }

  // Recording is over: the last pieces go up, then the server hears that no more are coming.
  async function finish() {
    const current = live.current;
    if (!current) return;
    live.current = null;
    setPhase("finishing");
    await current.recording.stop();
    current.screenOff(); // Only now, since a phone also stops sending when its screen locks.
    // If this doesn't arrive, the server stops the session itself after a minute of silence.
    await fetch(`/api/live/${current.id}/stop`, { method: "POST" }).catch(() => null);
    onEnded(current.id);
  }

  function again() {
    setSession(null);
    setError(null);
    setStatus(NOTHING_SENT);
    setPhase("intro");
  }

  const shots = session?.shots ?? [];
  const makes = shots.filter((shot) => shot.result === "MAKE").length;

  return (
    <>
      <header className="page-head">
        <h1>Live</h1>
        <div className="page-actions">
          {(phase === "intro" || phase === "camera") && pickupBox}
          {phase === "camera" && (
            <button className={starting ? "button disabled" : "button"} type="button" disabled={starting} onClick={record}>
              Record
            </button>
          )}
          {phase === "recording" && (
            <button className="button" type="button" onClick={finish}>
              <StopIcon /> Stop
            </button>
          )}
        </div>
      </header>

      {error && (
        <section className="notice live-error" role="alert">
          <p>{error}</p>
        </section>
      )}

      {phase === "intro" && (
        <section className="notice">
          <h2>Record a session</h2>
          <p>Prop your phone up behind the shooter, so the ball and the hoop are both in the picture. Makes and misses show up here while you shoot.</p>
          <p className="detail">Keep the screen on and this page open: a phone stops recording when its screen locks.</p>
          <button className="button" type="button" onClick={startCamera}>Start the camera</button>
        </section>
      )}

      {(phase === "camera" || phase === "recording") && (
        <section className="stage">
          <div className="frame">
            <video ref={preview} autoPlay muted playsInline />
          </div>
          {phase === "recording" && (
            <p className="detail live-status">
              {/* The job takes a moment to start even when the detector is free, so this only
                  shows when the session is still waiting 8 s in: the detector is busy. */}
              {session?.status === "QUEUED" && now - startedAt > 8000 && "Waiting for the detector to finish another clip. "}
              {pieces(status.sent)} sent, {status.waiting} waiting.
              {status.retrying && " No connection, trying again."}
            </p>
          )}
        </section>
      )}

      {phase === "finishing" && session?.status !== "FAILED" && (
        <section className="working">
          <div className="job">
            <h2>Finishing</h2>
            <p className="live-status">
              {status.waiting > 0
                ? `Sending the last ${pieces(status.waiting)} of video. `
                : "The server is reading the end of the video. "}
              Keep this page open and the session opens here when it is done.
              {status.retrying && " No connection, trying again."}
            </p>
          </div>
        </section>
      )}

      {session?.status === "FAILED" && (
        <section className="notice">
          <h2>Couldn't finish this live session</h2>
          {session.error_message && <p className="detail">{session.error_message}</p>}
          <button className="button" type="button" onClick={again}>Record again</button>
        </section>
      )}

      {session && phase !== "camera" && (
        <section className="block">
          <dl className="scoreboard">
            <div>
              <dt>Recording</dt>
              <dd>{formatTime(Math.max(0, now - startedAt) / 1000)}</dd>
            </div>
            <div>
              <dt><i className="key make" />Makes</dt>
              <dd>{makes}</dd>
            </div>
            <div>
              <dt><i className="key miss" />Misses</dt>
              <dd>{shots.length - makes}</dd>
            </div>
            <div>
              <dt>Field goal %</dt>
              <dd>{shots.length ? `${((100 * makes) / shots.length).toFixed(1)}%` : "-"}</dd>
            </div>
          </dl>
          <h2>Shots, newest first</h2>
          {shots.length === 0 ? (
            <p className="detail">No shots yet. Each one shows up here soon after it lands.</p>
          ) : (
            <>
              <p className="detail caption">Form numbers fill in a moment after each shot. A dash means not measured (yet).</p>
              <table>
                <thead>
                  <tr>
                    <th>Shot</th>
                    <th>Result</th>
                    <th className="num">Time</th>
                    {FORM_COLUMNS.map((column) => (
                      <th key={column.key} className="num">{column.label}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {[...shots].reverse().map((shot, index) => (
                    <tr key={shot.shot_number} className={index === 0 ? "selected" : undefined}>
                      <td>{shot.shot_number}</td>
                      <td><span className={shot.result === "MAKE" ? "make" : "miss"}>{shot.result === "MAKE" ? "Make" : "Miss"}</span></td>
                      <td className="num">{formatTime(shot.timestamp_s)}</td>
                      {FORM_COLUMNS.map((column) => (
                        <td key={column.key} className="num">{formatNumber(shot[column.key], column.digits, column.unit)}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </section>
      )}
    </>
  );
}

function StopIcon() {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true">
      <rect x="4" y="4" width="8" height="8" fill="currentColor" stroke="none" />
    </svg>
  );
}
