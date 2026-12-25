import pytest

from vision.detection.rim_shot_detector import HOOP_HISTORY, RimShotDetector

FPS = 30
# A 60x60 hoop box: its top edge (the rim line) is y=400 and its centre is x=330.
HOOP_BOX = (300, 400, 360, 460)
# Ball positions for a shot dropping in from the upper left, ending at rim level.
ARC_TO_RIM = [(240, 300), (270, 330), (300, 360), (330, 390)]
THROUGH_NET = [(330, 425), (330, 445), (330, 520)]
# Two seconds with no ball in sight: longer than the detector watches the rim after a shot.
NO_BALL = [None] * (2 * FPS)


def hoop(shift=0):
    x1, y1, x2, y2 = HOOP_BOX
    return {"class_id": 1, "confidence": 0.9, "bbox": (x1 + shift, y1, x2 + shift, y2)}


def ball(x, y, radius=18, confidence=0.8):
    return {
        "class_id": 0,
        "confidence": confidence,
        "bbox": (x - radius, y - radius, x + radius, y + radius),
        "center": (x, y),
    }


def play(detector, ball_path, start_s=0.0):
    """Feed one frame per ball position (None = ball not seen). Returns the shot events."""
    events = []
    for i, position in enumerate(ball_path):
        detections = [hoop()] + ([ball(*position)] if position else [])
        result = detector.update(detections, start_s + i / FPS)
        if result["event"]:
            events.append(result)
    return events


def test_ball_dropping_through_the_net_is_a_make():
    events = play(RimShotDetector(), ARC_TO_RIM + THROUGH_NET)

    assert [event["result"] for event in events] == ["MAKE"]
    # The shot time is when the ball reached the rim, not when the result was decided.
    assert events[0]["shot_time_s"] == 3 / FPS
    assert events[0]["shot_id"] == 1


def test_ball_bouncing_off_the_rim_is_a_miss():
    bounce_away = [(300, 350), (260, 340), (220, 380), (180, 460), (150, 560)]

    events = play(RimShotDetector(), ARC_TO_RIM + bounce_away + NO_BALL)

    assert [event["result"] for event in events] == ["MISS"]


def test_airball_just_beside_the_rim_is_a_miss():
    # Passes rim level one hoop-width left of the hoop's centre and keeps falling.
    airball = [(180, 300), (210, 330), (240, 360), (270, 390), (280, 440), (290, 500)]

    events = play(RimShotDetector(), airball + NO_BALL)

    assert [event["result"] for event in events] == ["MISS"]


def test_ball_lost_after_hitting_the_rim_is_still_a_shot():
    events = play(RimShotDetector(), ARC_TO_RIM + NO_BALL)

    assert [event["result"] for event in events] == ["MISS"]


def test_one_stray_sighting_in_the_net_is_not_a_make():
    events = play(RimShotDetector(), ARC_TO_RIM + [(330, 430)] + NO_BALL)

    assert [event["result"] for event in events] == ["MISS"]


def test_rim_bounce_counts_as_one_shot():
    # A high bounce: 0.9 s up, 0.9 s back down onto the rim, after the first result is in.
    up_and_down_again = [(320, 390 - 6 * i) for i in range(1, 27)] + [(320, 234 + 6 * i) for i in range(1, 27)]

    events = play(RimShotDetector(), ARC_TO_RIM + up_and_down_again + NO_BALL)

    assert len(events) == 1


def test_ball_held_below_the_rim_is_not_a_shot():
    dribble = [(330, 520 + 40 * (i % 2)) for i in range(3 * FPS)]

    assert play(RimShotDetector(), dribble) == []


def test_two_shots_are_counted_separately():
    detector = RimShotDetector()

    first = play(detector, ARC_TO_RIM + THROUGH_NET)
    second = play(detector, ARC_TO_RIM + NO_BALL, start_s=5.0)

    assert [event["result"] for event in first + second] == ["MAKE", "MISS"]
    assert [event["shot_id"] for event in first + second] == [1, 2]


def test_follows_a_hoop_that_drifts_with_the_camera():
    detector = RimShotDetector()
    events = []
    # The whole picture slides right 15 px a second, as if the phone is slowly panning.
    for i, (x, y) in enumerate([(330, 390)] * 40 + ARC_TO_RIM + THROUGH_NET):
        shift = i // 2
        result = detector.update([hoop(shift), ball(x + shift, y)], i / FPS)
        if result["event"]:
            events.append(result["result"])

    # The still ball at the rim for the first 40 frames never came from above, so only
    # the real shot counts.
    assert events == ["MAKE"]


def test_no_hoop_means_no_shots():
    detector = RimShotDetector()

    results = [detector.update([ball(x, y)], i / FPS) for i, (x, y) in enumerate(ARC_TO_RIM)]

    assert not any(result["event"] for result in results)
    assert results[-1]["hoop_bbox"] is None


def test_every_frame_is_wanted_only_while_a_ball_is_near_the_rim():
    detector = RimShotDetector()

    detector.update([hoop(), ball(330, 560)], 0.0)
    assert not detector.every_frame_wanted

    # Level with the net, one hoop-width to the side: a layup on its way up.
    detector.update([hoop(), ball(270, 440)], 1 / FPS)
    assert detector.every_frame_wanted


def test_focus_region_covers_the_hoop_with_room_around_it():
    detector = RimShotDetector()
    frame_shape = (1280, 720, 3)
    assert detector.get_focus_region(frame_shape) is None  # no hoop seen yet

    detector.update([hoop()], 0.0)
    x1, y1, x2, y2 = detector.get_focus_region(frame_shape)
    assert x1 < 300 and x2 > 360 and y1 < 400 and y2 > 460


def test_ball_at_the_rim_long_after_being_high_is_not_a_shot():
    # High in the air, out of sight for 2 seconds, then at rim level (a rebound being carried).
    path = [(240, 300)] + NO_BALL + [(330, 405), (330, 430), (330, 445)]

    assert play(RimShotDetector(), path) == []


def test_ball_high_on_the_far_side_of_the_picture_does_not_start_a_shot():
    # 6 hoop-widths to the left: too far away to be this hoop's shot one frame later.
    path = [(-30, 300), (330, 405), (330, 430), (330, 445)]

    assert play(RimShotDetector(), path) == []


def test_stray_ball_far_below_the_hoop_does_not_start_a_shot():
    detector = RimShotDetector()
    # The real ball is high in the air while YOLO also reports a "ball" on the ground under the hoop.
    results = [detector.update([hoop(), ball(240, 300), ball(330, 700)], i / FPS) for i in range(3)]
    results += [detector.update([hoop()], (3 + i) / FPS) for i in range(2 * FPS)]

    assert not any(result["event"] for result in results)


def test_ball_hidden_by_the_net_then_dropping_out_below_is_a_make():
    out_under_the_net = [None, None, (330, 470), (330, 500)]

    events = play(RimShotDetector(), ARC_TO_RIM + out_under_the_net)

    assert [event["result"] for event in events] == ["MAKE"]


def test_ball_falling_behind_the_rim_after_a_small_bounce_is_a_miss():
    # Pops up 0.45 hoop-heights off the rim, then drops straight down behind the rim,
    # where the camera sees it through the net exactly like a make.
    pop_up = [(330, 385), (330, 375), (330, 373), (330, 380)]

    events = play(RimShotDetector(), ARC_TO_RIM + pop_up + THROUGH_NET + NO_BALL)

    assert [event["result"] for event in events] == ["MISS"]
    assert events[0]["reason"] == "ball bounced and fell behind the rim"


def test_ball_bouncing_high_then_dropping_behind_the_backboard_is_a_miss():
    # Bounces about 1.8 hoop-heights up, is hidden by the backboard on the way down, and is
    # first seen again just under the net, over a second after reaching the rim.
    up = [(330, 360), (330, 330), (330, 300), (330, 290)]
    hidden = [None] * 24
    under_the_net = [(330, 465), (330, 490), (330, 515)]

    events = play(RimShotDetector(), ARC_TO_RIM + up + hidden + under_the_net + NO_BALL)

    assert [event["result"] for event in events] == ["MISS"]


def test_ball_rolling_on_the_rim_then_dropping_in_is_still_a_make():
    # Rolling on the rim keeps the ball's centre about one ball radius (0.25 hoop-heights) above the rim line.
    roll = [(320 + 2 * i, 385) for i in range(10)]
    in_the_net = [None] * 5

    events = play(RimShotDetector(), ARC_TO_RIM + roll + in_the_net + THROUGH_NET)

    assert [event["result"] for event in events] == ["MAKE"]


def test_slices_of_a_ball_leaving_the_picture_are_not_seen_below_the_rim():
    # The hoop is at the right edge of the picture. The ball drops past the right side of the rim
    # and out of the picture, so YOLO only boxes thin slices of it.
    detector = RimShotDetector()
    slices = [
        {"class_id": 0, "confidence": 0.5, "bbox": (346, 420, 360, 456), "center": (353, 438)},
        {"class_id": 0, "confidence": 0.3, "bbox": (352, 440, 360, 476), "center": (356, 458)},
    ]

    events = play(detector, ARC_TO_RIM)
    for i, ball_slice in enumerate(slices):
        result = detector.update([hoop(), ball_slice], (4 + i) / FPS)
        events += [result] if result["event"] else []
    events += play(detector, NO_BALL, start_s=6 / FPS)

    assert [event["result"] for event in events] == ["MISS"]


@pytest.mark.xfail(strict=True, reason="Known gap: looks the same as a make that leaves the net sideways.")
def test_ball_seen_twice_at_the_edge_on_the_way_out_is_a_miss():
    # Goes long and right off the back of the rim and drops down the outside of the net, moving
    # outward fast. The whole ball is in view, so its sightings look like a make leaving the net sideways.
    out_the_side = [(345, 430), (354, 442), (363, 455), (372, 470), (381, 485)]

    events = play(RimShotDetector(), ARC_TO_RIM + out_the_side + NO_BALL)

    assert [event["result"] for event in events] == ["MISS"]


def test_shot_still_being_watched_when_the_video_ends_is_reported():
    detector = RimShotDetector()
    assert detector.finish() is None

    assert play(detector, ARC_TO_RIM) == []
    final = detector.finish()

    assert final["event"] and final["result"] == "MISS"
    assert final["shot_time_s"] == 3 / FPS


def test_a_flat_box_at_the_rim_is_not_a_ball_and_does_not_start_a_shot():
    # The real ball is still high in the air while the model calls a flat strip at the rim a ball.
    detector = RimShotDetector()
    strip = {"class_id": 0, "confidence": 0.2, "bbox": (310, 425, 350, 435), "center": (330, 430)}
    for i in range(10):
        result = detector.update([hoop(), ball(240, 200), strip], i / FPS)

    assert result["status"] == "WAITING"


# A layup goes up beside the rim and clears the rim line by only 0.4 hoop-heights (24 px).
LAYUP_UP = [(290, 500), (295, 460), (300, 425), (307, 395), (314, 380), (320, 376)]
# The net hides the ball for 0.2 seconds before it drops out.
INTO_THE_NET = [(325, 382), (330, 392)] + [None] * 5 + THROUGH_NET


def test_layup_that_barely_clears_the_rim_is_a_make():
    events = play(RimShotDetector(), LAYUP_UP + INTO_THE_NET)

    assert [event["result"] for event in events] == ["MAKE"]


def test_layup_that_rolls_off_the_side_is_a_miss():
    roll_off = [(335, 382), (350, 385), (362, 395), (372, 420), (380, 450), (386, 490)]

    events = play(RimShotDetector(), LAYUP_UP + roll_off + NO_BALL)

    assert [event["result"] for event in events] == ["MISS"]
    assert events[0]["reason"] == "ball fell beside the net"


def test_tip_in_after_a_miss_is_a_second_shot():
    # The miss falls off the left side, is caught next to the net and goes straight back up.
    off_the_rim = [(300, 385), (285, 400), (275, 425), (270, 455), (268, 480)]
    caught = [(268, 500)] * 20

    events = play(RimShotDetector(), ARC_TO_RIM + off_the_rim + caught + LAYUP_UP + INTO_THE_NET)

    assert [event["result"] for event in events] == ["MISS", "MAKE"]
    assert events[1]["shot_time_s"] - events[0]["shot_time_s"] < 1.5


def test_ball_bouncing_on_the_rim_then_dropping_in_is_a_make():
    # Pops up 0.7 hoop-heights, comes back down and goes in. The net slows it, so it is out of
    # sight for 0.2 seconds. The same bounce falling behind the rim is seen again at once (the test above).
    bounce = [(330, 380), (330, 365), (330, 358), (330, 362), (330, 375), (330, 392)]

    events = play(RimShotDetector(), ARC_TO_RIM + bounce + [None] * 6 + THROUGH_NET)

    assert [event["result"] for event in events] == ["MAKE"]


def test_airball_that_passes_under_the_rim_is_a_miss():
    # Short: it drops past rim level left of the hoop and is first seen again in front of the net.
    airball = [(210, 310), (250, 350), (285, 392), (318, 440), (350, 490)]

    events = play(RimShotDetector(), airball + NO_BALL)

    assert [event["result"] for event in events] == ["MISS"]


def test_weak_box_above_the_rim_does_not_start_a_shot():
    # The zoomed-in crop calls bits of the background a ball, with low confidence.
    detector = RimShotDetector()
    for i in range(10):
        detector.update([hoop(), ball(300, 300, confidence=0.3), ball(330, 560)], i / FPS)
    result = detector.update([hoop(), ball(330, 430)], 10 / FPS)

    assert result["status"] == "WAITING"


def test_a_ball_that_stays_on_the_rim_is_decided_in_the_end():
    # Seen above the rim line for five seconds: the watch can't go on for ever, because the
    # runner only keeps the last few seconds of frames for the form numbers.
    stuck = [(330, 385)] * (5 * FPS)

    events = play(RimShotDetector(), ARC_TO_RIM + stuck)

    assert events[0]["result"] == "MISS"


def test_stays_on_its_hoop_when_only_another_hoop_is_seen_for_a_while():
    # A gym with two hoops: a player blocks the one being followed for two seconds.
    detector = RimShotDetector()
    for i in range(FPS):
        detector.update([hoop(), hoop(shift=500)], i / FPS)
    for i in range(FPS, 3 * FPS):
        result = detector.update([hoop(shift=500)], i / FPS)

    assert result["hoop_bbox"] == list(HOOP_BOX)


def test_finds_the_hoop_again_after_the_phone_is_moved():
    detector = RimShotDetector()
    detector.update([hoop()], 0.0)
    detector.update([hoop(shift=500)], 11.0)

    assert detector.update([hoop(shift=500)], 11.1)["hoop_bbox"] == [800, 400, 860, 460]


def test_keeps_up_with_a_hoop_that_drifts_far_in_a_handheld_video():
    # 5 px a frame for three seconds: the average of the last boxes lags more than a hoop-width behind.
    detector = RimShotDetector()
    for i in range(3 * FPS):
        result = detector.update([hoop(shift=5 * i)], i / FPS)

    assert result["hoop_bbox"][0] > 300 + 5 * 60


def test_a_faint_hoop_is_not_followed():
    # On a far, small hoop the model once called part of a building a hoop, with low confidence.
    detector = RimShotDetector()
    detector.update([{**hoop(shift=-200), "confidence": 0.2}], 0.0)
    assert not detector.has_hoop()

    detector.update([hoop()], 0.1)
    assert detector.has_hoop()


def test_hoop_not_seen_for_a_long_time_has_to_be_found_again():
    detector = RimShotDetector()
    detector.update([hoop()], 0.0)

    detector.update([], 9.0)
    assert detector.has_hoop()
    detector.update([], 11.0)
    assert not detector.has_hoop()


def test_one_thin_box_of_a_half_hidden_hoop_does_not_lose_the_hoop():
    detector = RimShotDetector()
    for i in range(HOOP_HISTORY):
        detector.update([hoop()], i / FPS)
    detector.update([{"class_id": 1, "confidence": 0.5, "bbox": (345, 400, 360, 460)}], HOOP_HISTORY / FPS)
    for i in range(HOOP_HISTORY):
        result = detector.update([hoop(shift=-20)], (HOOP_HISTORY + 1 + i) / FPS)

    assert result["hoop_bbox"][0] == 280


def test_bounced_ball_seen_all_the_way_through_the_net_is_a_make():
    # The net slows the ball: 0.27 seconds from the rim line to the bottom of the net, in sight all along.
    bounce = [(330, 380), (330, 365), (330, 358), (330, 362), (330, 375), (330, 392)]
    slow_drop = [(330, 403 + 6 * i) for i in range(1, 11)] + THROUGH_NET[2:]

    events = play(RimShotDetector(), ARC_TO_RIM + bounce + slow_drop)

    assert [event["result"] for event in events] == ["MAKE"]


def test_fast_swish_never_seen_at_rim_height_is_a_make():
    # Above the rim in one look and already under the hoop box in the next.
    swish = [(300, 340), (315, 365), None, None, (332, 470), (333, 490)]

    events = play(RimShotDetector(), swish)

    assert [event["result"] for event in events] == ["MAKE"]


def flight(x, y, vx, vy, frames):
    """Ball positions in free flight, in pixels and pixels per frame. A rim is 0.457 m, so here gravity
    adds 1.43 px a frame to the speed down (vy)."""
    gravity = 9.81 / 0.457 * 60 / FPS ** 2
    return [(round(x + vx * i), round(y + vy * i + gravity / 2 * i * i)) for i in range(frames)]


def test_weak_boxes_on_a_flight_are_the_ball():
    # A dim gym: the model is never sure, but the boxes fall the way a ball does.
    path = flight(200, 290, 10, 0, 14) + [(331, 425), (331, 440), (331, 455)]

    events = play(RimShotDetector(), [(x, y, 18, 0.3) for x, y in path])

    assert [event["result"] for event in events] == ["MAKE"]


def test_pass_that_flies_in_front_of_the_hoop_is_not_a_shot():
    # Crosses the hoop in the picture fast and flat, on one curve from side to side.
    assert play(RimShotDetector(), flight(130, 385, 16, -3, 26) + NO_BALL) == []


def test_ball_seen_falling_into_the_rim_and_then_lost_is_a_shot():
    # The last sighting is 0.7 hoop-widths above the rim line.
    events = play(RimShotDetector(), flight(270, 280, 5, 3, 9) + NO_BALL)

    assert [event["result"] for event in events] == ["MISS"]


def test_layup_that_hits_the_front_of_the_rim_from_below_is_a_miss():
    # Comes up from under the hoop, touches the rim and drops back without ever being above it.
    up = [(290 + 4 * i, 520 - 12 * i) for i in range(10)]
    down = [(330 + 5 * i, 414 + 9 * i) for i in range(1, 9)]

    events = play(RimShotDetector(), up + down + NO_BALL)

    assert [event["result"] for event in events] == ["MISS"]
    assert events[0]["reason"] == "ball did not get over the rim"


def test_background_called_a_ball_is_not_seen_below_the_rim():
    # The model is sure that something behind the net is a ball, all through the video. The shot hits
    # the rim and a player grabs the rebound right there.
    detector = RimShotDetector()
    background = ball(330, 440)
    path = [None] * (4 * FPS) + ARC_TO_RIM + [(322, 384), (316, 382)] + NO_BALL
    results = [
        detector.update([hoop(), background] + ([ball(*position)] if position else []), i / FPS)
        for i, position in enumerate(path)
    ]

    assert [result["result"] for result in results if result["event"]] == ["MISS"]


def test_ball_much_bigger_than_the_rim_allows_is_not_at_the_hoop():
    # Someone close to the camera lowers a ball past the rim line: it is as wide as the hoop itself.
    path = [(330, 376 + 8 * i, 30) for i in range(12)]

    assert play(RimShotDetector(), path + NO_BALL) == []


def test_second_ball_already_under_the_rim_does_not_start_a_shot():
    # One player shoots while another carries a ball under the hoop.
    detector = RimShotDetector()
    shot = [None] * 3 + flight(150, 330, 3, -14, 12)
    results = [
        detector.update([hoop(), ball(300 + 4 * i, 440)] + ([ball(*high)] if high else []), i / FPS)
        for i, high in enumerate(shot)
    ]

    assert not any(result["status"] == "TRACKING" for result in results)


def test_hoop_seen_from_the_side_gets_a_square_box():
    # The model's box is 60 px wide and 100 px tall. The rim and net are the square in its middle.
    side_hoop = {"class_id": 1, "confidence": 0.9, "bbox": (300, 380, 360, 480)}

    assert RimShotDetector().update([side_hoop], 0.0)["hoop_bbox"] == list(HOOP_BOX)


def test_hoop_box_only_a_bit_taller_than_wide_is_left_alone():
    front_hoop = {"class_id": 1, "confidence": 0.9, "bbox": (300, 395, 360, 467)}

    assert RimShotDetector().update([front_hoop], 0.0)["hoop_bbox"] == [300, 395, 360, 467]
