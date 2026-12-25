import subprocess
import threading
import time

import numpy as np

from vision.video.video_reader import VideoReader
from vision.video.video_writer import start_video_writer


def probe(path, entry):
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
         "-show_entries", f"stream={entry}", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    return result.stdout.strip()


def test_video_writer_makes_an_h264_video_with_every_frame(tmp_path):
    path = tmp_path / "annotated.mp4"
    writer = start_video_writer(path, fps=30, width=64, height=48)
    for _ in range(10):
        writer.stdin.write(np.zeros((48, 64, 3), dtype=np.uint8).data)
    writer.stdin.close()

    assert writer.wait() == 0
    assert probe(path, "codec_name") == "h264"
    assert probe(path, "nb_read_frames") == "10"


def test_video_reader_gives_every_frame_as_a_bgr_picture(tmp_path):
    path = tmp_path / "clip.mp4"
    writer = start_video_writer(path, fps=30, width=64, height=48)
    for brightness in range(0, 250, 25):
        writer.stdin.write(np.full((48, 64, 3), brightness, dtype=np.uint8).data)
    writer.stdin.close()
    writer.wait()

    reader = VideoReader(str(path), width=64, height=48)
    frames = []
    while (yuv := reader.read()) is not None:
        frames.append(reader.picture(yuv))
    reader.release()

    assert len(frames) == 10
    assert frames[0].shape == (48, 64, 3)
    # Each frame is a flat grey, brighter than the one before, so none was repeated or dropped.
    levels = [frame.mean() for frame in frames]
    assert levels == sorted(levels) and levels[-1] - levels[0] > 150


def read_all(reader):
    frames = []
    while (yuv := reader.read()) is not None:
        frames.append(yuv)
    reader.release()
    return frames


def test_video_reader_reads_a_file_while_it_grows(tmp_path):
    # A 3 s fragmented MP4, the kind a phone browser records: a header, then a fragment
    # every half second that can be decoded without the rest of the file.
    finished = tmp_path / "finished.mp4"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=64x48:rate=30",
         "-t", "3", "-c:v", "libx264", "-g", "15", "-pix_fmt", "yuv420p",
         "-movflags", "frag_keyframe+empty_moov", str(finished)],
        check=True,
    )
    data = finished.read_bytes()

    # Copy it into a second file in 4 pieces, half a second apart, as the phone's pieces would arrive.
    growing = tmp_path / "growing.mp4"
    growing.write_bytes(b"")
    all_written = threading.Event()

    def append_pieces():
        piece = len(data) // 4 + 1
        for start in range(0, len(data), piece):
            with growing.open("ab") as file:
                file.write(data[start:start + piece])
            time.sleep(0.5)
        all_written.set()

    threading.Thread(target=append_pieces).start()
    reader = VideoReader(str(growing), 64, 48, still_recording=lambda: not all_written.is_set())
    first = reader.read()
    first_came_early = not all_written.is_set()
    frames = [first] + read_all(reader)

    assert first_came_early  # frames arrive before the whole file is there
    assert all_written.is_set()  # and reading only ended once the recording had stopped
    # The same frames, byte for byte, as reading the finished file.
    assert frames == read_all(VideoReader(str(finished), 64, 48))
    assert len(frames) == 90
