"""Find shots by watching the ball at the rim.

A shot is the ball coming down to rim level, close to the hoop, after being above the rim line.
That covers jumpers, layups and tip-ins: a layup may clear the rim by only a hand's width.
A make is the ball then going between the two sides of the rim and being seen straight below it:
in the net or dropping out of it. A ball that bounces back up is watched until it comes down again.

Distances are measured in hoop boxes and times in seconds, so the same numbers work for any
video size, camera distance or frame rate. The hoop box is YOLO's box around the rim and
net: its top edge is the rim line.
"""
from collections import deque
from statistics import median

# A ball above the rim line can belong to a shot if it is at most this many hoop-widths to the side,
# so a ball elsewhere in the picture is ignored.
ABOVE_SIDE_LIMIT = 4.0
# A ball takes under a second to fall from the top of its arc to the rim.
FALL_TIME_S = 1.0
# The ball counts as reaching the rim within this many hoop-widths of the hoop's centre.
# Wider than the rim itself so airballs that just miss are still shots.
RIM_SIDE_LIMIT = 1.5
# After the ball was last seen above the rim line, look for it below the rim for this long.
WATCH_S = 1.5
# A ball can bounce on the rim again and again. The shot is decided this long after it first got there.
MAX_WATCH_S = 2.5
# The net often hides the ball, so it also counts while dropping out, up to this many
# hoop-heights under the hoop box.
UNDER_NET = 1.0
# One sighting below the rim can be a stray detection. Two is a make.
MAKE_SIGHTINGS = 2
# A ball first seen below the rim line outside the hoop box, up to this many hoop-widths from its
# centre, fell beside the net.
BESIDE_NET_LIMIT = 2.5
# A whole ball is about half a hoop-width wide. A narrower box is only a slice of a ball, such as
# one leaving the edge of the picture, so it doesn't count as the ball below the rim.
MIN_BALL_WIDTH = 0.3
# A ball's box is about as tall as it is wide. One under half as tall is something else. At the edge
# of the zoomed-in crop the model called flat strips of the rim and of a roof a ball, and at rim
# height that started shots early.
MIN_BALL_HEIGHT = 0.5
# The zoomed-in crop calls bits of the background a ball, nearly always with less confidence than
# this. A weaker box only counts in the net, where a real ball is half hidden.
SURE_BALL = 0.5
# Going up again by more than this many hoop-heights after reaching the rim is a bounce.
BOUNCE_RISE = 0.05
# A bounced ball can drop through the net or behind the rim, and the camera sees both the same way.
# The net slows the ball. So time it from the rim line until it is this many hoop-heights below:
# under 0.21 seconds when it fell freely behind the rim in the eval clips, 0.25 or more through the net.
DROP_DEPTH = 0.8
BEHIND_RIM_S = 0.22
# A ball last seen this many hoop-heights or more above the rim line bounced high and was then lost, so
# nobody saw it go in. In the eval clips such a ball came down behind the backboard.
LOST_HIGH = 1.0
# Wait before counting a new shot. A putback comes right after a miss. After a make the
# ball has to be picked up first.
COOLDOWN_S = {"MAKE": 2.0, "MISS": 0.8}
# How long MAKE or MISS stays on the video.
RESULT_DISPLAY_S = 4.0
# The rim line is steadied with the median of this many hoop boxes: a second of video while a shot
# is arriving, and up to six seconds while the detector is skipping frames.
HOOP_HISTORY = 30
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


class RimShotDetector:
    def __init__(self):
        self.hoop_boxes = deque(maxlen=HOOP_HISTORY)
        self.hoop_seen_s = None   # when the followed hoop was last seen
        # Where the ball was last seen above the rim line: (time, x, y). x is in hoop-widths from the
        # hoop's centre, y in hoop-heights below the rim line, so above it y is negative.
        self.last_above = None
        self.shot_time_s = None   # when the ball reached the rim on the latest shot
        self.decided_s = None     # when the latest shot was called
        self.watching = False     # True from reaching the rim until the result is decided
        self.lowest_y = 0.0       # the ball's lowest point on the rim, to notice it going up again
        self.bounced = False
        self.first_below = None   # where the ball was first seen below the rim: (time, x, y)
        self.dropped_s = None     # when it was first seen DROP_DEPTH below the rim
        self.sightings_below_rim = 0
        self.shot_id = 0
        self.result = None
        self.every_frame_wanted = False

    def update(self, detections, timestamp_s):
        """Take one frame's YOLO detections. Returns the shot status for that frame."""
        self._update_hoop(detections, timestamp_s)
        hoop = self._hoop_box()
        event = reason = None
        if hoop is not None:
            ball_near_rim, fell_beside = self._read_balls(detections, hoop, timestamp_s)
            if self.watching:
                event, reason = self._decide(fell_beside, timestamp_s)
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

    def finish(self):
        """Call when the video ends. A shot still being watched is decided on what was seen."""
        if not self.watching:
            return None
        return self.update([], self.shot_time_s + MAX_WATCH_S)

    def _read_balls(self, detections, hoop, timestamp_s):
        """Follow the ball above the rim line, start a shot when it comes down to the rim, and then
        look for it below. Returns (a ball is near the rim, the ball fell beside the net)."""
        left, top, right, bottom = hoop
        width, height = right - left, bottom - top
        near_rim = fell_beside = seen_below = False
        for detection in detections:
            if detection["class_id"] != 0:
                continue
            ball_left, ball_top, ball_right, ball_bottom = detection["bbox"]
            if ball_bottom - ball_top < MIN_BALL_HEIGHT * (ball_right - ball_left):
                continue
            ball_x, ball_y = (ball_left + ball_right) / 2, (ball_top + ball_bottom) / 2
            x, y = (ball_x - (left + right) / 2) / width, (ball_y - top) / height
            side = abs(x)
            in_hoop_width = left <= ball_x <= right
            # The whole ball is under the rim line.
            below_rim = (
                ball_top >= top and y <= 1 + UNDER_NET and ball_right - ball_left >= MIN_BALL_WIDTH * width
            )
            if detection["confidence"] < SURE_BALL and not (self.watching and below_rim and in_hoop_width):
                continue
            near_rim = near_rim or (y <= 1 and side <= RIM_SIDE_LIMIT)

            if (
                # Level with the hoop box: its bottom edge is past the rim line and it is not under the net.
                # Or straight under the rim already: a fast ball can be missed on its way past.
                (ball_bottom >= top and y <= 1 and side <= RIM_SIDE_LIMIT or below_rim and in_hoop_width)
                and self._shot_can_start(y, timestamp_s)
            ):
                self.shot_id += 1
                self.shot_time_s = timestamp_s
                self.watching = True
                self.result = None
                self.lowest_y = y
                self.bounced = False
                self.first_below = None
                self.dropped_s = None
                self.sightings_below_rim = 0

            if y < 0:
                if side <= (RIM_SIDE_LIMIT if self.watching else ABOVE_SIDE_LIMIT):
                    # Above the rim line, so whatever was seen below it before was not the ball going in.
                    self.last_above = (timestamp_s, x, y)
                    self.first_below = None
                    self.dropped_s = None
                    self.sightings_below_rim = 0
                    self.bounced = self.bounced or y < self.lowest_y - BOUNCE_RISE
                    self.lowest_y = max(self.lowest_y, y)
            elif self.watching and below_rim:
                if self.first_below is None:
                    if in_hoop_width:
                        self.first_below = (timestamp_s, x, y)
                    elif y <= 1 and side <= BESIDE_NET_LIMIT:
                        fell_beside = True
                # A make can leave the net sideways, so after the first sighting it may be beside it.
                if self.first_below and side <= RIM_SIDE_LIMIT:
                    seen_below = True
                    if y >= DROP_DEPTH and self.dropped_s is None:
                        self.dropped_s = timestamp_s
        self.sightings_below_rim += seen_below
        return near_rim, fell_beside

    def _was_above(self, timestamp_s):
        return self.last_above is not None and timestamp_s - self.last_above[0] <= FALL_TIME_S

    def _shot_can_start(self, y, timestamp_s):
        if self.watching:
            return False
        coming_down = self._was_above(timestamp_s) and y > self.last_above[2]
        cooled_down = self.decided_s is None or timestamp_s - self.decided_s >= COOLDOWN_S[self.result]
        return coming_down and cooled_down

    def _decide(self, fell_beside, timestamp_s):
        """Call the shot being watched. Returns (result, reason), both None while it is still open."""
        if fell_beside:
            return "MISS", BESIDE
        above_s, above_x, above_y = self.last_above
        time_is_up = (
            timestamp_s - max(above_s, self.shot_time_s) >= WATCH_S or timestamp_s - self.shot_time_s >= MAX_WATCH_S
        )
        # A bounced ball has to be seen dropping far enough to time it.
        seen_enough = self.sightings_below_rim >= MAKE_SIGHTINGS and (not self.bounced or self.dropped_s or time_is_up)
        if seen_enough:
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

    def get_focus_region(self, frame_shape):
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

    def has_hoop(self):
        return bool(self.hoop_boxes)

    def _hoop_box(self):
        if not self.hoop_boxes:
            return None
        return tuple(median(values) for values in zip(*self.hoop_boxes))
