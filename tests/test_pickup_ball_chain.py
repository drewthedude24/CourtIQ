import numpy as np

from vision.pickup.ball_chain import balls_by_frame, carry_back, follow_back, rim_spot

FPS = 24
RIM = (500, 100, 60)  # x, y, width


def shot(first=0, last=20):
    """A straight shot that reaches the rim on frame 20: 15 px right and 10 px up every frame."""
    return {f: [(500 - 15 * (20 - f), 100 + 10 * (20 - f), 30)] for f in range(first, last + 1)}


def frames_of(path):
    return [point[0] for point in path]


def test_rim_spot_is_the_middle_of_the_rims_top_edge():
    boxes = np.array([[470, 100, 530, 160], [470, 100, 530, 160], [900, 700, 960, 760]], dtype=float)

    assert rim_spot(boxes) == (500, 100, 60)  # one wrong box does not move it


def test_balls_are_grouped_by_frame_as_centre_and_width():
    balls = balls_by_frame(np.array([3, 3, 5]), np.array([[0, 0, 10, 10], [20, 20, 40, 40], [5, 5, 15, 15]]))

    assert balls == {3: [(5, 5, 10), (30, 30, 20)], 5: [(10, 10, 10)]}


def test_follows_the_ball_from_the_rim_back_to_where_it_was_first_seen():
    path = follow_back(shot(), RIM, rim_frame=20, first_frame=0, fps=FPS)

    assert frames_of(path) == list(range(21))
    assert path[0] == (0, 200, 300, 30)


def test_the_time_at_the_rim_may_be_a_little_off():
    path = follow_back(shot(), RIM, rim_frame=26, first_frame=0, fps=FPS)

    assert path[-1][0] == 20


def test_ignores_a_second_ball_away_from_the_path():
    balls = shot()
    for f in range(21):
        balls[f] = [(480, 600, 30)] + balls[f]
    del balls[8][1]  # on this frame only the wrong ball is seen

    path = follow_back(balls, RIM, rim_frame=20, first_frame=0, fps=FPS)

    assert frames_of(path) == [f for f in range(21) if f != 8]
    assert all(point[2] != 600 for point in path)


def test_stops_when_the_ball_was_out_of_sight_too_long():
    balls = shot()
    for f in range(2, 14):
        del balls[f]

    assert follow_back(balls, RIM, rim_frame=20, first_frame=0, fps=FPS)[0][0] == 14


def test_does_not_cross_an_edit_in_the_video():
    assert follow_back(shot(), RIM, rim_frame=20, first_frame=12, fps=FPS)[0][0] == 12


def test_no_ball_at_the_rim_gives_an_empty_path():
    assert follow_back({20: [(50, 900, 30)]}, RIM, rim_frame=20, first_frame=0, fps=FPS) == []


def test_carry_back_continues_the_line_before_the_ball_was_first_seen():
    path = [(10, 100, 200, 30), (11, 110, 190, 30), (12, 120, 180, 30)]

    assert carry_back(path, FPS) == [(7, 70, 230, 30), (8, 80, 220, 30), (9, 90, 210, 30)] + path


def test_carry_back_also_fills_the_end_of_a_gap():
    path = [(8, 0, 0, 30), (10, 100, 200, 30), (11, 110, 190, 30), (12, 120, 180, 30)]

    carried = carry_back(path, FPS)

    assert frames_of(carried) == list(range(5, 13))
    assert carried[4] == (9, 90, 210, 30)
