import { useEffect, useRef, useState, type MouseEvent } from "react";
import { Credit, Mark } from "./Brand";
import { LoginForm } from "./Login";
import shooter from "./shooter.jpg";

// The page a visitor sees before logging in. The top is one pinned screen: the photo, with
// what the tracker would draw on it. Scrolling plays the shot (lock on the rim, follow the
// ball, zoom into the ball until it becomes the CourtIQ mark), then the page carries on.
// Studio passes its logo picture, and the shot ends on that instead of the drawn mark.

// Where things are in the photo, in its own pixels (1100 by 1100).
const BALL = { x: 399, y: 128, r: 56 };
const RIM = { x: 680, y: 272, width: 225, height: 78 };
// The flight from the ball to the rim is a curve bent towards this point.
const BEND = { x: 570, y: -120 };
const RIM_CENTRE = { x: 792, y: 305 };

// A dot for each frame of the flight. `t` runs from 0 at the ball to 1 at the rim.
const DOTS = Array.from({ length: 13 }, (_, i) => {
  const t = 0.14 + (i * 0.83) / 12;
  const at = (a: number, b: number, c: number) => (1 - t) ** 2 * a + 2 * (1 - t) * t * b + t ** 2 * c;
  return { x: at(BALL.x, BEND.x, RIM_CENTRE.x), y: at(BALL.y, BEND.y, RIM_CENTRE.y) };
});

// What the tracker is doing: first it finds the two things it needs, then it follows the ball.
const STATES = ["Finding the ball and the rim", "Following the shot"];

// Four corner brackets around a box, the way the tracker frames what it follows.
function brackets(x: number, y: number, width: number, height: number, arm: number) {
  const right = x + width;
  const bottom = y + height;
  return (
    `M${x} ${y + arm} V${y} H${x + arm} M${right - arm} ${y} H${right} V${y + arm} ` +
    `M${right} ${bottom - arm} V${bottom} H${right - arm} M${x + arm} ${bottom} H${x} V${bottom - arm}`
  );
}

type Props = {
  onLoggedIn: (email: string) => void;
  logo?: string;
};

export default function Landing({ onLoggedIn, logo }: Props) {
  const story = useRef<HTMLDivElement>(null);
  const pitch = useRef<HTMLDivElement>(null);
  const [state, setState] = useState(0);

  // One number drives the whole story: how far the page has scrolled through it, 0 to 1.
  // Each part of the story gets its own 0 to 1 from that, handed to the CSS as a variable.
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return undefined;
    const element = story.current!;
    function onScroll() {
      const room = element.offsetHeight - window.innerHeight;
      const progress = Math.min(1, Math.max(0, -element.getBoundingClientRect().top / room));
      // How far through the stretch from `from` to `to`, starting and ending gently.
      const part = (from: number, to: number) => {
        const t = Math.min(1, Math.max(0, (progress - from) / (to - from)));
        return String(t * t * (3 - 2 * t));
      };
      element.style.setProperty("--lock", part(0, 0.16));
      element.style.setProperty("--fly", part(0.16, 0.5));
      element.style.setProperty("--zoom", part(0.52, 0.86));
      element.style.setProperty("--cut", part(0.86, 0.96));
      setState(progress < 0.16 ? 0 : 1);
      // The login has faded out by now, so the keyboard and the mouse skip it too.
      pitch.current!.inert = progress > 0.7;
    }
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    return () => {
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
    };
  }, []);

  // "Back to the top to log in" goes to the top and puts the cursor in the email field.
  function backToLogin(event: MouseEvent) {
    event.preventDefault();
    window.scrollTo(0, 0);
    pitch.current!.inert = false;
    pitch.current!.querySelector("input")!.focus({ preventScroll: true });
  }

  return (
    <>
      <div className="story" ref={story}>
        <div className="screen">
          {/* The photo and everything drawn on it move together, like one camera. */}
          <div className="camera">
            <img src={shooter} alt="A player in mid-air on a jump shot, seen from behind, with the hoop ahead" />
            <svg className="tracker" viewBox="0 0 1100 1100" aria-hidden="true">
              {/* The same shape as the brackets in the mark, so the two line up at the end. */}
              <path className="tracker-ball" d={brackets(BALL.x - 1.4 * BALL.r, BALL.y - 1.3 * BALL.r, 2.8 * BALL.r, 2.6 * BALL.r, 28)} />
              <path className="tracker-rim" d={brackets(RIM.x, RIM.y, RIM.width, RIM.height, 30)} />
              <g className="tracker-flight">
                {DOTS.map((dot, i) => (
                  // Dot number i shows once the flight has got that far.
                  <circle key={i} cx={dot.x} cy={dot.y} r="6" style={{ opacity: `clamp(0, calc(var(--fly) * 13 - ${i}), 1)` }} />
                ))}
              </g>
            </svg>
            <span className="tag tag-ball" aria-hidden="true">Ball</span>
            <span className="tag tag-rim" aria-hidden="true">Rim</span>
          </div>

          <header className="landing-bar">
            {logo ? (
              <a className="brand" href="/" aria-label="CourtIQ, home">
                <img className="logo" src={logo} alt="CourtIQ" width={320} height={100} />
              </a>
            ) : (
              <a className="brand" href="/classic/" aria-label="CourtIQ, home">
                <Mark />
                <span>Court<b>IQ</b></span>
              </a>
            )}
            <nav aria-label="Sections">
              <a href="#how">How it works</a>
              <a href="#numbers">Numbers</a>
              <a href="https://github.com/drewthedude24/CourtIQ">GitHub</a>
            </nav>
          </header>

          <div className="pitch" ref={pitch}>
            <h1>Every make.<br />Every miss.</h1>
            <p>
              Film yourself shooting. CourtIQ finds each shot, calls it a make or a miss, and
              measures your form on every one.
            </p>
            <LoginForm onLoggedIn={onLoggedIn} />
            <p className="detail">Just your email. A new email starts a new account.</p>
          </div>

          <p className="readout" aria-hidden="true">{STATES[state]}</p>

          {/* The end of the zoom: the ball in the photo becomes the ball in the mark. */}
          {logo ? <img className="logo cut" src={logo} alt="" width={640} height={199} /> : <Mark className="logo cut" />}
        </div>
      </div>

      <main className="landing">
        <section id="how">
          <h2>How it works</h2>
          <ol className="steps">
            <li>Upload a clip of you shooting, filmed from behind.</li>
            <li>CourtIQ finds each shot and calls it a make or a miss. This takes a few minutes.</li>
            <li>Watch it back, jump to any shot, and see your form numbers.</li>
          </ol>
        </section>

        <section id="numbers">
          <h2>Numbers</h2>
          <dl className="specs">
            <div>
              <dt>60 of 63</dt>
              <dd>shots found and called right, on 6 clips I filmed and counted by hand</dd>
            </div>
            <div>
              <dt>5</dt>
              <dd>form numbers on every shot: knee bend, elbow bend, arm angle, jump and flight time</dd>
            </div>
            <div>
              <dt>1,000,000</dt>
              <dd>shots in the database used to test how fast it answers</dd>
            </div>
            <div>
              <dt>0.54 ms</dt>
              <dd>to get shooting % for every month from those shots, down from 234.8 ms</dd>
            </div>
          </dl>
          <p className="detail">
            How each one was measured is in the{" "}
            <a href="https://github.com/drewthedude24/CourtIQ#results">README on GitHub</a>.{" "}
            <a href="#top" onClick={backToLogin}>Back to the top to log in.</a>
          </p>
        </section>
      </main>

      <Credit />
    </>
  );
}
