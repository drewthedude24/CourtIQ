"""Find shots by watching the ball at the rim.

A shot is the ball coming down to rim level close to the hoop after being above the rim line, or a ball that
came up from below and was turned by the hoop. A make is the ball then going between the two sides of the rim
and being seen straight below it: in the net or dropping out of it. A ball that bounces back up is watched
until it comes down again.

Which boxes are the ball is decided by physics as well as by the model's confidence. A real ball at the
hoop is half as wide as the hoop, does not stay in one place for seconds, and between touches moves on a
free-flight curve. So a weak box on such a curve counts, and a strong box that breaks these rules does not.

Distances are in hoop-widths and times in seconds, so the same numbers work for any video size, camera
distance or frame rate. x is to the side of the hoop's centre. y is down from the rim line, so above it y is
negative. The hoop box is YOLO's box around the rim and net: its top edge is the rim line.
"""
from collections import deque
from math import exp, hypot
from statistics import median

# ----- What counts as the ball -----
# A ball's box is about as wide as it is tall. One twice as long one way as the other is something else, such
# as a strip of the rim or the edge of a backboard.
MAX_STRETCH = 2.0
# A ball is 0.24 m wide and a rim 0.46 m, so at the rim a ball is about half a hoop-width across. A bigger box
# is a ball much closer to the camera or not a ball. A smaller one is a slice of a ball or something far away.
BALL_AT_RIM = (0.3, 0.85)
# This sure of the ball and one box is enough. Weaker boxes count when they lie on a flight.
SURE_BALL = 0.5
# Background called a ball stays put. A spot with a box in it for this share of the last few seconds is
# background. A ball has to rest there for 2 seconds to be taken for it.
SPOT_SIZE = 0.25
SPOT_MEMORY_S = 4.0
SPOT_SHARE = 0.4

# ----- Flights -----
GRAVITY = 21.5  # hoop-widths per second squared: 9.81 m/s2 with a 0.457 m rim
# A flight not seen for this long is over. One that was only seen once is dropped sooner.
FLIGHT_GAP_S = 0.4
SEEN_ONCE_GAP_S = 0.15
# A weak box is the ball when it and the 3 to 5 boxes before it are this close to one free-flight curve and
# the flight went somewhere.
ON_PATH = 0.35
MOVED = 0.5

# ----- When a shot starts -----
# A ball above the rim line can belong to a shot if it is at most this far to the side.
ABOVE_SIDE_LIMIT = 4.0
# A ball takes under a second to fall from the top of its arc to the rim.
FALL_TIME_S = 1.0
# The ball counts as reaching the rim within this distance of the hoop's centre. Wider than the rim itself so
# airballs that just miss are still shots.
RIM_SIDE_LIMIT = 1.5
# The camera only catches the ball between frames, so its lowest point may be missed by this much.
RIM_MARGIN = 0.15
# Going up faster than this, the ball is not arriving yet.
RISING = 2.0
# A ball from below, never over the rim line, is a shot when it gets this close to the front of the rim and
# the hoop changes its speed by this share.
FROM_BELOW_REACH = 0.6
TURNED = 0.3
# A ball last seen falling into the rim, this close to its centre and with a down speed of at least
# LOST_STEEP times its side speed, got there even if nobody saw it.
LOST_REACH = 0.8
LOST_WAIT_S = 0.15
LOST_STEEP = 0.8

# ----- Make or miss -----
# After the ball was last seen above the rim line, look for it below the rim for this long.
WATCH_S = 1.5
# A ball can bounce on the rim again and again. The shot is decided this long after it first got there.
MAX_WATCH_S = 2.5
# A ball from below that has not gone over the rim by now is a miss.
FROM_BELOW_WATCH_S = 0.5
# The net often hides the ball, so it also counts while dropping out, down to this far below the rim line.
UNDER_NET = 2.0
# One sighting below the rim can be a stray detection. Two is a make.
MAKE_SIGHTINGS = 2
# A ball first seen below the rim line outside the hoop box, up to this far from its centre, fell beside the
# net. The call waits a moment, to see if the ball flew straight past.
BESIDE_NET_LIMIT = 2.5
BESIDE_WAIT_S = 0.15
# Going up again by more than this after reaching the rim is a bounce.
BOUNCE_RISE = 0.05
# A bounced ball can drop through the net or behind the rim, and the camera sees both the same way. The net
# slows the ball. So time it from the rim line to this far below: under 0.21 seconds when it fell freely
# behind the rim in the eval clips, 0.25 or more through the net.
DROP_DEPTH = 0.8
BEHIND_RIM_S = 0.22
# A ball last seen this far above the rim line bounced high and was then lost, so nobody saw it go in.
LOST_HIGH = 1.0
# A pass that crosses the hoop in the picture never touches it: it stays on one free-flight curve from one
# side to the other, at least this fast, and flatter than 45 degrees. A shot comes down steeper or hits
# something.
PASS_SPEED = 5.0
PASS_STRAIGHT = 0.15
PASS_LENGTH = 1.4

# Wait before counting a new shot. A putback comes right after a miss. After a make the ball has to be picked
# up first.
COOLDOWN_S = {"MAKE": 2.0, "MISS": 0.8}
# How long MAKE or MISS stays on the video.
RESULT_DISPLAY_S = 4.0

# ----- The hoop -----
# The rim line is steadied with the median of this many hoop boxes: a second of video while a shot
# is arriving, and up to six seconds while the detector is skipping frames.
HOOP_HISTORY = 30
# The rim and net are about as tall as wide, but a hoop filmed from the side gets a taller box, with its top
# edge above the real rim. A box more than this many times taller than wide is cut to a square.
TALL_HOOP = 1.3
# Start following a hoop only when the model is this sure of it.
SURE_HOOP = 0.5
# A gym has several hoops. A box this many hoop-widths or more from where the followed hoop was last
# seen is another one, and is ignored while a player blocks the view.
OTHER_HOOP = 3.0
# The followed hoop not seen for this long: the phone was moved, so look for a hoop from scratch.
HOOP_LOST_S = 10.0

MAKE = "ball seen below the rim"
NOT_SEEN = "ball not seen below the rim"
BESIDE = "ball fell beside the net"
UNDER = "ball passed under the rim from the side"
BEHIND = "ball bounced and fell behind the rim"
SHORT = "ball did not get over the rim"


def fit_flight(sightings, t0):
    """The free-flight curve closest to these sightings: (x, x speed, y, y speed) at time t0, and how far
    off it the sightings are (root mean square)."""
    n = len(sightings)
    ts = [s[0] - t0 for s in sightings]
    xs = [s[1] for s in sightings]
    # Without gravity the path is a straight line, and those are easy to fit.
    ys = [s[2] - GRAVITY / 2 * t * t for s, t in zip(sightings, ts)]
    mean_t, mean_x, mean_y = sum(ts) / n, sum(xs) / n, sum(ys) / n
    spread = sum((t - mean_t) ** 2 for t in ts)
    if spread < 1e-6:
        return mean_x, 0.0, mean_y, 0.0, 0.0
    vx = sum((t - mean_t) * (x - mean_x) for t, x in zip(ts, xs)) / spread
    vy = sum((t - mean_t) * (y - mean_y) for t, y in zip(ts, ys)) / spread
    x0, y0 = mean_x - vx * mean_t, mean_y - vy * mean_t
    off = sum((x0 + vx * t - x) ** 2 + (y0 + vy * t - y) ** 2 for t, x, y in zip(ts, xs, ys))
    return x0, vx, y0, vy, (off / n) ** 0.5


class RimShotDetector:
    """Decides when a shot was taken and whether it went in. Give it each frame's detections, in order.
    Make a new one for each video."""

    def __init__(self):
        self.hoop_boxes = deque(maxlen=HOOP_HISTORY)
        self.hoop_seen_s = None   # when the followed hoop was last seen
        self.spots = []           # places a box was seen: [x, y, share of the time there is one, last time]
        self.flights = []         # balls being followed, each a list of sightings: (time, x, y)
        self.last_above = None    # where the ball was last seen above the rim line: (time, x, y)
        self.above_flight = []    # the flight that sighting belongs to
        self.shot_flight = []     # the flight that started the latest shot
        self.shot_time_s = None   # when the ball reached the rim on the latest shot
        self.decided_s = None     # when the latest shot was called
        self.watching = False     # True from reaching the rim until the result is decided
        self.from_below = False   # True while the ball has not been above the rim line on this shot
        self.lowest_y = 0.0       # the ball's lowest point on the rim, to notice it going up again
        self.bounced = False
        self.first_below = None   # where the ball was first seen below the rim: (time, x, y)
        self.dropped_s = None     # when it was first seen DROP_DEPTH below the rim
        self.beside_s = None      # when it was first seen beside the net
        self.sightings_below_rim = 0
        self.shot_id = 0
        self.result = None
        self.every_frame_wanted = False

    def update(self, detections: list[dict], timestamp_s: float) -> dict:
        """Take one frame's YOLO detections. Returns the shot status for that frame."""
        self._update_hoop(detections, timestamp_s)
        hoop = self._hoop_box()
        event = reason = None
        if hoop is not None:
            ball_near_rim = self._read_balls(detections, hoop, timestamp_s)
            self._check_lost_ball(timestamp_s)
            if self.watching:
                event, reason = self._decide(timestamp_s)
                if event == "MISS" and self._flew_past():
                    # A pass, not a shot.
                    self.watching, self.last_above, self.decided_s = False, None, None
                    self.shot_id -= 1
                    event = reason = None
                if event:
                    self.watching = False
                    self.result = event
                    self.decided_s = timestamp_s
                    self.last_above = None
            self.every_frame_wanted = self.watching or ball_near_rim or self._was_above(timestamp_s)

        if self.watching:
            status = "TRACKING"
        elif self.result and timestamp_s - self.shot_time_s <= RESULT_DISPLAY_S:
            status = self.result
        else:
            status = "WAITING"
        return {
            "status": status,
            "event": event is not None,
            "result": event,
            "shot_id": self.shot_id or None,
            "shot_time_s": self.shot_time_s,
            "reason": reason,
            "hoop_bbox": hoop and [round(value, 2) for value in hoop],
            # The overlay draws the rim line from these two.
            "rim_center": hoop and [round((hoop[0] + hoop[2]) / 2, 2), round(hoop[1], 2)],
            "scoring_window": hoop and [round(hoop[0], 2), round(hoop[2], 2)],
        }

    def finish(self) -> dict | None:
        """Call when the video ends. A shot still being watched is decided on what was seen."""
        if not self.watching:
            return None
        return self.update([], self.shot_time_s + MAX_WATCH_S)

    # ----- Which boxes are the ball -----

    def _read_balls(self, detections, hoop, timestamp_s):
        """Follow the balls, start a shot when one gets to the rim, and then look for it below.
        Returns whether a ball is near the rim."""
        left, top, right, _ = hoop
        width = right - left
        balls = []
        for detection in detections:
            if detection["class_id"] != 0:
                continue
            ball_left, ball_top, ball_right, ball_bottom = detection["bbox"]
            ball_width, ball_height = (ball_right - ball_left) / width, (ball_bottom - ball_top) / width
            if max(ball_width, ball_height) > MAX_STRETCH * min(ball_width, ball_height):
                continue
            x = ((ball_left + ball_right) / 2 - (left + right) / 2) / width
            y = ((ball_top + ball_bottom) / 2 - top) / width
            if abs(x) > ABOVE_SIDE_LIMIT + 1:  # elsewhere in the picture
                continue
            balls.append((x, y, ball_width, ball_height, detection["confidence"]))
        if detections:  # an empty frame is most likely one the model was not run on
            balls = self._without_background(balls, timestamp_s)

        near_rim = seen_below = False
        for (x, y, ball_width, ball_height, confidence), flight in self._follow(balls, timestamp_s):
            side = abs(x)
            if y > -0.5 and not BALL_AT_RIM[0] <= min(ball_width, ball_height) <= BALL_AT_RIM[1]:
                continue
            in_hoop_width = side <= 0.5
            # The whole ball is under the rim line.
            below_rim = y - ball_height / 2 >= 0 and y <= UNDER_NET
            sure = confidence >= SURE_BALL or self._on_path(flight)
            # A ball in the net is half hidden, so there a weak box counts too.
            if not sure and not (self.watching and below_rim and in_hoop_width):
                continue
            near_rim = near_rim or (y <= 1 and side <= RIM_SIDE_LIMIT)
            other_flight = self.last_above and flight is not self.above_flight
            if y >= 0 and other_flight and flight[0][0] < self.last_above[0]:
                continue  # already down here while the shot ball was above the rim: another ball

            # Level with the hoop box: its bottom edge is past the rim line and it is not under the net.
            level = y + ball_height / 2 >= -RIM_MARGIN and y <= 1 and side <= RIM_SIDE_LIMIT
            # Or straight under the rim already: a fast ball can be missed on its way past.
            at_rim = level or (below_rim and in_hoop_width)
            if not self.watching and self._cooled_down(timestamp_s):
                from_above = at_rim and self._came_down(y, flight, timestamp_s)
                if from_above or self._turned_from_below(flight, timestamp_s):
                    self._start_shot(timestamp_s, x, y, flight)

            if y < 0:
                if side <= (RIM_SIDE_LIMIT if self.watching else ABOVE_SIDE_LIMIT):
                    # Above the rim line, so whatever was seen below it before was not the ball going in.
                    self.last_above = (timestamp_s, x, y)
                    self.above_flight = flight
                    self.from_below = False
                    self.first_below = None
                    self.dropped_s = None
                    self.sightings_below_rim = 0
                    seen_below = False
                    self.bounced = self.bounced or y < self.lowest_y - BOUNCE_RISE
                    self.lowest_y = max(self.lowest_y, y)
            elif self.watching and below_rim:
                if self.first_below is None:
                    if in_hoop_width:
                        self.first_below = (timestamp_s, x, y)
                    elif y <= 1 and side <= BESIDE_NET_LIMIT and self.beside_s is None:
                        self.beside_s = timestamp_s
                # A make can leave the net sideways, so after the first sighting it may be beside it.
                if self.first_below and side <= RIM_SIDE_LIMIT:
                    seen_below = True
                    if y >= DROP_DEPTH and self.dropped_s is None:
                        self.dropped_s = timestamp_s
        self.sightings_below_rim += seen_below
        return near_rim

    def _without_background(self, balls, timestamp_s):
        """Leave out boxes at a place where there has been a box for much of the last seconds."""

        def at(spot, ball):
            return abs(ball[0] - spot[0]) <= SPOT_SIZE and abs(ball[1] - spot[1]) <= SPOT_SIZE

        for spot in self.spots:
            fade = exp(-min(timestamp_s - spot[3], 0.1) / SPOT_MEMORY_S)
            spot[2] = spot[2] * fade + any(at(spot, ball) for ball in balls) * (1 - fade)
            spot[3] = timestamp_s
        self.spots = [spot for spot in self.spots if spot[2] > 0.01]
        background = [spot for spot in self.spots if spot[2] >= SPOT_SHARE]
        kept = [ball for ball in balls if not any(at(spot, ball) for spot in background)]
        for ball in balls:
            if not any(at(spot, ball) for spot in self.spots):
                self.spots.append([ball[0], ball[1], 0.011, timestamp_s])
        return kept

    def _follow(self, balls, timestamp_s):
        """Join each ball to the flight it continues, or start a new one. Returns [(ball, its flight)]."""
        self.flights = [
            flight for flight in self.flights
            if timestamp_s - flight[-1][0] <= (FLIGHT_GAP_S if len(flight) > 1 else SEEN_ONCE_GAP_S)
        ]
        close = []
        for i, flight in enumerate(self.flights):
            last_s, last_x, last_y = flight[-1]
            passed = timestamp_s - last_s
            recent = [s for s in flight[-6:] if last_s - s[0] <= 0.2]
            if len(recent) > 1:
                _, vx, _, vy, _ = fit_flight(recent, last_s)
                at_x, at_y = last_x + vx * passed, last_y + vy * passed + GRAVITY / 2 * passed ** 2
                reach = 0.3 + max(0.6 * hypot(vx, vy), 6) * passed  # room for a bounce
            else:
                at_x, at_y, reach = last_x, last_y, 0.3 + 12 * passed
            for j, ball in enumerate(balls):
                distance = hypot(ball[0] - at_x, ball[1] - at_y)
                if distance <= reach:
                    close.append((distance, i, j))
        flight_of, taken = {}, set()
        for _, i, j in sorted(close):
            if j not in flight_of and i not in taken:
                flight_of[j] = self.flights[i]
                taken.add(i)
        for j, ball in enumerate(balls):
            if j not in flight_of:
                flight_of[j] = []
                self.flights.append(flight_of[j])
            flight_of[j].append((timestamp_s, ball[0], ball[1]))
        return [(ball, flight_of[j]) for j, ball in enumerate(balls)]

    def _on_path(self, flight):
        """The newest box lies on one free-flight curve with the ones before it, and the ball moved."""
        recent = flight[-6:]
        if len(recent) < 4:
            return False
        t, x, y = recent[-1]
        moved = max(abs(x - s[1]) + abs(y - s[2]) for s in recent) >= MOVED
        return moved and fit_flight(recent, t)[4] <= ON_PATH

    # ----- Starting a shot -----

    def _was_above(self, timestamp_s):
        return self.last_above is not None and timestamp_s - self.last_above[0] <= FALL_TIME_S

    def _cooled_down(self, timestamp_s):
        """Whether the latest shot was called long enough ago for a new one to start."""
        return self.decided_s is None or timestamp_s - self.decided_s >= COOLDOWN_S[self.result]

    def _came_down(self, y, flight, timestamp_s):
        """The ball was above the rim line a moment ago, is lower now and is not on its way up."""
        if not self._was_above(timestamp_s) or y <= self.last_above[2]:
            return False
        seen_lately = len(flight) >= 3 and timestamp_s - flight[-3][0] <= 0.25
        return not (seen_lately and fit_flight(flight[-4:], timestamp_s)[3] < -RISING)

    def _turned_from_below(self, flight, timestamp_s):
        """The ball came up to the rim from below, never got over the rim line, and the hoop turned it."""
        recent = [s for s in flight if timestamp_s - s[0] <= 0.5]
        if self._was_above(timestamp_s) or len(recent) < 5:
            return False
        closest = min(range(len(recent)), key=lambda i: abs(recent[i][1]) + abs(recent[i][2] - 0.2))
        t, x, y = recent[closest]
        before, after = recent[:closest + 1], recent[closest:]
        if abs(x) > FROM_BELOW_REACH or not 0 <= y <= FROM_BELOW_REACH:
            return False
        if len(before) < 3 or len(after) < 3:
            return False
        if max(abs(s[1] - x) + abs(s[2] - y) for s in before) < 1:
            return False
        _, vx, _, vy, _ = fit_flight(before[-5:], t)
        _, new_vx, _, new_vy, _ = fit_flight(after, t)
        return hypot(new_vx - vx, new_vy - vy) >= TURNED * hypot(vx, vy)

    def _check_lost_ball(self, timestamp_s):
        """Start a shot when the ball was falling steeply into the rim and was not seen again."""
        if self.watching or not self._was_above(timestamp_s) or not self._cooled_down(timestamp_s):
            return
        last_s = self.above_flight[-1][0]
        recent = [s for s in self.above_flight[-6:] if last_s - s[0] <= 0.35]
        if len(recent) < 4 or timestamp_s - last_s < LOST_WAIT_S:
            return
        x, vx, y, vy, off = fit_flight(recent, last_s)
        if y > -0.25 or off > ON_PATH:
            return
        # How long until the ball touches the rim line. Its centre is a quarter hoop-width above it then.
        fall_s = (-vy + (vy * vy + 2 * GRAVITY * (-0.25 - y)) ** 0.5) / GRAVITY
        x += vx * fall_s
        if fall_s > 0.4 or timestamp_s < last_s + fall_s + LOST_WAIT_S:
            return
        if abs(x) <= LOST_REACH and vy >= LOST_STEEP * abs(vx):
            self._start_shot(last_s + fall_s, x, 0.0, self.above_flight)
            self.last_above = (last_s + fall_s, x, -0.01)

    def _start_shot(self, time_s, x, y, flight):
        self.shot_id += 1
        self.shot_time_s = time_s
        self.watching = True
        self.result = None
        self.shot_flight = flight
        self.lowest_y = y
        self.bounced = False
        self.first_below = None
        self.dropped_s = None
        self.beside_s = None
        self.sightings_below_rim = 0
        self.from_below = not self._was_above(time_s)
        if self.from_below:
            self.last_above = (time_s, x, min(y, 0))

    # ----- Calling it -----

    def _decide(self, timestamp_s):
        """Call the shot being watched. Returns (result, reason), both None while it is still open."""
        if self.beside_s is not None:
            return ("MISS", BESIDE) if timestamp_s - self.beside_s >= BESIDE_WAIT_S else (None, None)
        if self.from_below:
            waited = timestamp_s - self.shot_time_s >= FROM_BELOW_WATCH_S
            return ("MISS", SHORT) if waited else (None, None)
        above_s, above_x, above_y = self.last_above
        time_is_up = (
            timestamp_s - max(above_s, self.shot_time_s) >= WATCH_S
            or timestamp_s - self.shot_time_s >= MAX_WATCH_S
        )
        # A bounced ball has to be seen dropping far enough to time it.
        timed = not self.bounced or self.dropped_s or time_is_up
        if self.sightings_below_rim >= MAKE_SIGHTINGS and timed:
            _, below_x, below_y = self.first_below
            # Where a straight line between the two sightings crosses the rim line (y = 0).
            crossing_x = above_x + (below_x - above_x) * -above_y / (below_y - above_y)
            if abs(crossing_x) > 0.5:  # half a hoop-width: the sides of the hoop box
                return "MISS", UNDER
            fell_freely = self.bounced and self.dropped_s and self.dropped_s - above_s < BEHIND_RIM_S
            if above_y <= -LOST_HIGH or fell_freely:
                return "MISS", BEHIND
            return "MAKE", MAKE
        if time_is_up:
            return "MISS", NOT_SEEN
        return None, None

    def _flew_past(self):
        """The ball crossed the hoop in the picture fast and flat on one free-flight curve: a pass."""
        start_s = self.shot_time_s - 0.6
        path = [s for s in self.shot_flight if s[0] >= start_s and abs(s[1]) <= BESIDE_NET_LIMIT]
        crossed = next((i for i in range(1, len(path)) if path[i - 1][1] * path[i][1] <= 0), None)
        if crossed is None:
            return False
        t = path[crossed][0]
        near = [s for s in path if abs(s[0] - t) <= 0.35]
        xs = [s[1] for s in near]
        after = [s for s in near if s[0] >= t]
        both_sides = min(xs) <= -0.25 and max(xs) >= 0.25
        if len(near) < 4 or len(after) < 2 or not both_sides or max(xs) - min(xs) < PASS_LENGTH:
            return False
        _, vx, _, vy, off = fit_flight(near, t)
        return abs(vx) >= PASS_SPEED and abs(vy) <= abs(vx) and off <= PASS_STRAIGHT

    # ----- The hoop -----

    def get_focus_region(self, frame_shape: tuple[int, ...]) -> tuple[int, int, int, int] | None:
        """A box around the rim for YOLO to look at in more detail. None until a hoop is seen."""
        hoop = self._hoop_box()
        if hoop is None:
            return None
        left, top, right, bottom = hoop
        width, height = right - left, bottom - top
        frame_height, frame_width = frame_shape[:2]
        # Room for the ball to arrive from above or the side, and to drop out under the net.
        return (
            max(0, int(left - 2 * width)),
            max(0, int(top - 3 * height)),
            min(frame_width, int(right + 2 * width)),
            min(frame_height, int(bottom + 2 * height)),
        )

    def _update_hoop(self, detections, timestamp_s):
        """Follow the hoop. With two in view, stay on the one already being followed."""
        if self.hoop_boxes and not self.watching and timestamp_s - self.hoop_seen_s > HOOP_LOST_S:
            self.hoop_boxes.clear()
        hoops = [detection for detection in detections if detection["class_id"] == 1]
        if not hoops:
            return
        if not self.hoop_boxes:
            best = max(hoops, key=lambda hoop: hoop["confidence"])
            if best["confidence"] < SURE_HOOP:
                return
            chosen = best["bbox"]
        else:
            # With two hoops in view, stay on the one already being followed.
            last = self.hoop_boxes[-1]

            def distance(box):
                return abs(box[0] - last[0]) + abs(box[1] - last[1])

            chosen = min((hoop["bbox"] for hoop in hoops), key=distance)
            # The steadied box gives the width: the last one can be a thin slice of a half-hidden hoop.
            left, _, right, _ = self._hoop_box()
            if distance(chosen) >= OTHER_HOOP * (right - left):
                return
        self.hoop_boxes.append(chosen)
        self.hoop_seen_s = timestamp_s

    def has_hoop(self) -> bool:
        return bool(self.hoop_boxes)

    def _hoop_box(self):
        """Where the hoop is: the middle value of its last boxes, so one bad box can't move it.
        None before one is seen."""
        if not self.hoop_boxes:
            return None
        left, top, right, bottom = (median(values) for values in zip(*self.hoop_boxes))
        if bottom - top > TALL_HOOP * (right - left):
            # Keep the square in the middle.
            middle, half = (top + bottom) / 2, (right - left) / 2
            top, bottom = middle - half, middle + half
        return left, top, right, bottom
