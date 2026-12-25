"""Follow the ball backward in time, from the rim to the hands it left.

Going backward is easier than forward: at the rim there is one ball and no crowd, and every step
only asks "where was this ball one frame earlier?". A spare ball or a head that the model took for
a ball is not where the path says the ball should be, so it is skipped.

Distances are in rim widths and times in seconds, so the numbers fit any video size or frame rate.
"""
import numpy as np

# The ball is looked for at the rim this long before and after the given shot time,
BEFORE_RIM_S, AFTER_RIM_S = 0.5, 0.34
# and this close to it.
NEAR_RIM = 4.0
# From the rim back to the release never takes longer than this.
LONGEST_S = 3.5
# Stop when the ball was out of sight for longer than this.
LONGEST_GAP_S = 0.4
# How far the ball may be from where its path says it should be: this much,
REACH = 0.6
# plus this much (and the distance it covers in a frame) for every frame since it was last seen.
REACH_PER_FRAME = 0.15
# Hands often hide the ball right at the release. The path is carried on this long before the ball
# came into sight.
CARRY_BACK_S = 0.125


def rim_spot(rim_boxes: np.ndarray) -> tuple[float, float, float]:
    """(x, y, width) of the rim: the middle of its top edge. The camera does not move, so this is
    the median of every box the detector found."""
    left, top, right, _ = np.median(rim_boxes, axis=0)
    return (left + right) / 2, top, right - left


def balls_by_frame(frames: np.ndarray, boxes: np.ndarray) -> dict[int, list[tuple]]:
    """{frame: [(x, y, width) of every ball seen on it]}"""
    balls = {}
    for frame, (left, top, right, bottom) in zip(frames, boxes):
        balls.setdefault(int(frame), []).append(((left + right) / 2, (top + bottom) / 2, right - left))
    return balls


def follow_back(balls: dict[int, list[tuple]], rim: tuple, rim_frame: int, first_frame: int, fps: float) -> list[tuple]:
    """The ball's path to the rim as [(frame, x, y, width)], oldest first. Empty if no ball was there.

    first_frame: do not go back further than this (an edit in the video).
    """
    rim_x, rim_y, rim_width = rim
    at_rim = [
        (np.hypot(ball[0] - rim_x, ball[1] - rim_y), frame, ball)
        for frame in range(rim_frame - round(BEFORE_RIM_S * fps), rim_frame + round(AFTER_RIM_S * fps) + 1)
        for ball in balls.get(frame, [])
    ]
    distance, seen, ball = min(at_rim, default=(np.inf, None, None))
    if distance > NEAR_RIM * rim_width:
        return []

    path = [(seen, *ball)]
    spot, speed = np.array(ball[:2]), np.zeros(2)  # speed is in pixels a frame, going back in time
    for frame in range(seen - 1, max(first_frame, rim_frame - round(LONGEST_S * fps)) - 1, -1):
        gap = seen - frame
        if gap > LONGEST_GAP_S * fps:
            break
        expected = spot + speed * gap
        reach = REACH * rim_width + (np.hypot(*speed) + REACH_PER_FRAME * rim_width) * gap
        off, ball = min(
            ((np.hypot(ball[0] - expected[0], ball[1] - expected[1]), ball) for ball in balls.get(frame, [])),
            default=(np.inf, None),
        )
        if off < reach:
            speed = (speed + (np.array(ball[:2]) - spot) / gap) / 2
            spot, seen = np.array(ball[:2]), frame
            path.append((frame, *ball))
    return path[::-1]


def carry_back(path: list[tuple], fps: float) -> list[tuple]:
    """Add the frames just before the ball came into sight, on a straight line."""
    longer = []
    for n, (frame, x, y, width) in enumerate(path):
        hidden_since = path[n - 1][0] + 1 if n else 0
        if n + 2 < len(path):
            later, later_x, later_y, _ = path[n + 2]
            step_x, step_y = (later_x - x) / (later - frame), (later_y - y) / (later - frame)
            for back in range(min(round(CARRY_BACK_S * fps), frame - hidden_since), 0, -1):
                longer.append((frame - back, x - step_x * back, y - step_y * back, width))
        longer.append((frame, x, y, width))
    return longer
