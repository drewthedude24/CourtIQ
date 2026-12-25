import { useEffect, useRef, useState } from "react";
import { roundTicks } from "../shared/FormTrend";
import type { FatigueReport } from "../shared/types";

// Space around the plot, in pixels: room for the numbers on the left, the labels at the ends
// of the line, and the shot numbers underneath.
const LEFT = 44;
const RIGHT = 20;
const TOP = 28;
const BOTTOM = 28;
const HEIGHT = 280;

type Props = {
  sessions: FatigueReport["sessions"];
  model: NonNullable<FatigueReport["model"]>;
};

// How high you jump on each shot of a session. A small dot is one shot from one session. A big
// dot is the average of all sessions on that shot number. The orange line is the model's trend.
// Drawn in real pixels for the width it gets, so the text stays the same size on a phone.
export default function JumpChart({ sessions, model }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(box.current!);
    return () => observer.disconnect();
  }, []);

  const shots = sessions.flatMap((session) => session.shots);
  const lastShot = Math.max(...shots.map((shot) => shot.shot_number));
  // The average jump on shot 1, shot 2 and so on, over every session that got that far.
  const averages = Array.from({ length: lastShot }, (_, index) => {
    const jumps = shots.filter((shot) => shot.shot_number === index + 1).map((shot) => shot.jump);
    return { shotNumber: index + 1, jump: jumps.reduce((sum, jump) => sum + jump, 0) / jumps.length, count: jumps.length };
  }).filter((average) => average.count > 0);

  const ticks = roundTicks(Math.min(...shots.map((shot) => shot.jump)), Math.max(...shots.map((shot) => shot.jump)), 4);
  const bottom = ticks[0].value;
  const top = ticks[ticks.length - 1].value;
  const x = (shotNumber: number) => LEFT + ((shotNumber - 1) * (width - LEFT - RIGHT)) / Math.max(lastShot - 1, 1);
  const y = (jump: number) => TOP + ((top - jump) * (HEIGHT - TOP - BOTTOM)) / (top - bottom);
  const every = Math.ceil(lastShot / 12);

  // The trend: from the average first jump, changing by the same amount on every shot.
  const trendEnd = model.start + model.per_shot * (lastShot - 1);

  return (
    <div className="progress-chart jump-chart" ref={box}>
      {width > 0 && (
        <svg width={width} height={HEIGHT} role="img"
          aria-label={`Jump by shot number. The trend goes from ${model.start.toFixed(2)} on shot 1 to ${trendEnd.toFixed(2)} on shot ${lastShot}.`}>
          {ticks.map((tick) => (
            <g key={tick.text}>
              <line className="grid" x1={LEFT} x2={width - RIGHT} y1={y(tick.value)} y2={y(tick.value)} />
              <text className="axis" x={LEFT - 8} y={y(tick.value) + 4} textAnchor="end">{tick.text}</text>
            </g>
          ))}
          {shots.map((shot, index) => (
            <circle key={index} className="each" cx={x(shot.shot_number)} cy={y(shot.jump)} r={2.5} />
          ))}
          <line className="trend" x1={x(1)} y1={y(model.start)} x2={x(lastShot)} y2={y(trendEnd)} />
          {averages.map((average) => (
            <circle key={average.shotNumber} className="dot" cx={x(average.shotNumber)} cy={y(average.jump)} r={5}>
              <title>{`Shot ${average.shotNumber}: average jump ${average.jump.toFixed(2)} over ${average.count} sessions`}</title>
            </circle>
          ))}
          {/* What the trend line says at each end, printed where it starts and stops. */}
          <text className="value trend-value" x={x(1)} y={TOP - 10}>Shot 1: {model.start.toFixed(2)}</text>
          <text className="value trend-value" x={x(lastShot)} y={TOP - 10} textAnchor="end">Shot {lastShot}: {trendEnd.toFixed(2)}</text>
          {averages.map((average) =>
            (average.shotNumber - 1) % every === 0 && (
              <text key={average.shotNumber} className="axis" x={x(average.shotNumber)} y={HEIGHT - 8} textAnchor="middle">{average.shotNumber}</text>
            ),
          )}
        </svg>
      )}
      <p className="detail jump-axis">Shot number in the session</p>
      <ul className="jump-key detail">
        <li className="key-dot">Your average jump on that shot</li>
        <li className="key-each">One shot from one session</li>
        <li className="key-trend">The model's trend</li>
      </ul>
    </div>
  );
}
