import numpy as np

from vision.pickup.tracks import cut_at_overlaps, link


def walk(frames, x, speed=5):
    """One person walking right: a 50 x 150 box on each frame."""
    return np.array([[x + speed * f, 100, x + speed * f + 50, 250] for f in frames], dtype=float)


def test_link_keeps_one_track_per_person():
    frames = np.repeat(np.arange(10), 2)
    boxes = np.stack([walk(range(10), 100), walk(range(10), 600)], axis=1).reshape(-1, 4)

    tracks = link(frames, boxes, np.full(20, 0.9), cuts=[])

    left, right = tracks[0::2], tracks[1::2]
    assert len(set(left)) == len(set(right)) == 1
    assert left[0] != right[0]


def test_link_starts_new_tracks_after_an_edit_in_the_video():
    tracks = link(np.arange(10), walk(range(10), 100), np.full(10, 0.9), cuts=[5])

    assert len(set(tracks[:5])) == 1
    assert len(set(tracks[5:])) == 1
    assert tracks[4] != tracks[5]


def test_link_leaves_a_weak_stray_box_without_a_track():
    boxes = np.vstack([walk(range(5), 100), [[900, 100, 950, 250]]])

    tracks = link(np.array([0, 1, 2, 3, 4, 4]), boxes, np.array([0.9] * 5 + [0.2]), cuts=[])

    assert tracks[-1] == -1


def test_a_track_is_cut_where_two_people_overlap():
    # The second person walks onto the first at frame 2 and is gone at frame 3.
    frames = np.array([0, 1, 2, 2, 3, 4])
    still = [100, 100, 150, 250]
    boxes = np.array([still, still, still, [110, 100, 160, 250], still, still], dtype=float)
    tracks = np.array([1, 1, 1, 2, 1, 1])

    pieces = cut_at_overlaps(frames, boxes, tracks)

    assert pieces[0] == pieces[1] != -1
    assert pieces[2] == pieces[3] == -1
    assert pieces[4] == pieces[5] != -1
    assert pieces[0] != pieces[4]


def test_a_track_is_cut_where_the_person_was_out_of_sight():
    frames = np.array([0, 1, 5, 6])

    pieces = cut_at_overlaps(frames, walk(frames, 100), np.array([1, 1, 1, 1]))

    assert pieces[0] == pieces[1] != pieces[2] == pieces[3]
