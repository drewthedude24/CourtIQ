// Live mode: the camera records and the video goes to the server in pieces while it records
// (backend/app.py: the /api/live routes). The page for it is studio/Live.tsx.

// The first of these the browser can record is used. iPhones only record MP4.
const TYPES = ["video/mp4;codecs=avc1", "video/mp4", "video/webm;codecs=vp8", "video/webm"];
// The recorder hands over a piece about this often, in ms. Never under 1000: on iPhone that
// gives empty pieces.
const PIECE_MS = 2000;
// After a piece fails to send, wait this long before sending it again.
const RETRY_MS = 2000;

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

// The video type to record, or null when this browser can't record video at all.
export function recordingType() {
  if (typeof MediaRecorder === "undefined") return null;
  return TYPES.find((type) => MediaRecorder.isTypeSupported(type)) ?? null;
}

// The back camera if there is one, at about 720p and 30 frames a second if it can. No sound.
// resizeMode "none": only the camera's own frame sizes, never a cropped or scaled one. Without
// it, a portrait camera asked for 1280x720 gives a 720x720 square that cuts off the legs.
// A browser that doesn't know resizeMode ignores it, since it is only a preference.
export function openCamera() {
  // Its own variable, because TypeScript's list of camera settings doesn't have resizeMode yet.
  const video = {
    facingMode: { ideal: "environment" },
    width: { ideal: 1280 },
    height: { ideal: 720 },
    frameRate: { ideal: 30 },
    resizeMode: "none",
  };
  return navigator.mediaDevices.getUserMedia({ audio: false, video });
}

// The phone stops recording when its screen locks, so this asks it to keep the screen on.
// Not every browser can, and the browser lets go whenever the page is hidden, so it asks
// again each time the page shows. Returns a function that lets the screen sleep again.
export function keepScreenOn() {
  let lock: WakeLockSentinel | null = null;
  let wanted = true;
  function ask() {
    if (document.visibilityState !== "visible" || !navigator.wakeLock) return;
    navigator.wakeLock
      .request("screen")
      .then((next) => {
        // Recording may have ended while the browser was answering.
        if (wanted) lock = next;
        else next.release();
      })
      .catch(() => {}); // Refused, for example on low battery. Recording goes on anyway.
  }
  ask();
  document.addEventListener("visibilitychange", ask);
  return () => {
    wanted = false;
    document.removeEventListener("visibilitychange", ask);
    lock?.release();
  };
}

// How the sending is going: pieces the server has, pieces still in memory waiting to go,
// and whether the last try failed (no connection), so the page can say so.
export type SendStatus = { sent: number; waiting: number; retrying: boolean };

// Records `stream` and sends each piece to the live session, in order and one at a time.
// When the server stops taking pieces (the session ended, or it is too big), recording stops
// and onRefused hears the server's reason. The camera turns off when the recorder stops.
export function startRecording(
  stream: MediaStream,
  mimeType: string,
  sessionId: string,
  onStatus: (status: SendStatus) => void,
  onRefused: (reason: string) => void,
) {
  const recorder = new MediaRecorder(stream, { mimeType, videoBitsPerSecond: 5_000_000 });
  // pieces[n] is piece n of the video. It is kept until the server has it, then let go.
  const pieces: (Blob | null)[] = [];
  let sent = 0; // The server has every piece before this one.
  let sending = false;
  let retrying = false;
  let over = false; // Refused, or the page is leaving: nothing more is sent.

  const report = () => onStatus({ sent, waiting: pieces.length - sent, retrying });

  // Sends piece n. Returns the status code and the server's JSON answer, or null when the
  // server couldn't be reached or didn't answer properly (worth trying again).
  async function post(n: number) {
    try {
      const response = await fetch(`/api/live/${sessionId}/pieces/${n}`, { method: "POST", body: pieces[n] });
      return { ok: response.ok, answer: await response.json() };
    } catch {
      return null;
    }
  }

  // Sends every waiting piece, oldest first. A piece that fails is tried again after a
  // pause, so pieces are never skipped or sent out of order.
  async function sendAll() {
    sending = true;
    while (!over && sent < pieces.length) {
      const result = await post(sent);
      if (result === null) {
        retrying = true;
        report();
        await pause(RETRY_MS);
      } else if (result.ok) {
        // The server says which piece it wants next. Every piece before that is safe there.
        while (sent < result.answer.next) pieces[sent++] = null;
        retrying = false;
        report();
      } else {
        over = true;
        if (recorder.state !== "inactive") recorder.stop();
        onRefused(result.answer.detail ?? "The server stopped taking video.");
      }
    }
    sending = false;
  }

  recorder.addEventListener("dataavailable", (event) => {
    // Every piece is sent, even an empty one, since the server counts them in order.
    pieces.push(event.data);
    report();
    if (!sending) sendAll();
  });
  recorder.addEventListener("stop", () => stream.getTracks().forEach((track) => track.stop()));
  recorder.start(PIECE_MS);

  return {
    // Stops recording, then waits until the last piece is sent (or the server refused one).
    async stop() {
      if (recorder.state !== "inactive") {
        const stopped = new Promise((resolve) => recorder.addEventListener("stop", resolve, { once: true }));
        recorder.stop();
        // The last piece comes just before "stop", so by then sendAll is already sending it.
        await stopped;
      }
      while (sending) await pause(200);
    },
    // Leaving the page: stop at once, and drop whatever has not been sent.
    cancel() {
      over = true;
      if (recorder.state !== "inactive") recorder.stop();
    },
  };
}

export type LiveRecording = ReturnType<typeof startRecording>;
