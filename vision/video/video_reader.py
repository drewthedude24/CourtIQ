"""Read a video's frames through ffmpeg, as pictures OpenCV can use."""
import subprocess
import threading
import time
from collections.abc import Callable

import cv2 as cv
import numpy as np


class VideoReader:
    """Gives the frames of a video in order.

    iPhones record 10-bit HDR video, and OpenCV's own reader spent about 9 ms a frame turning
    that into a normal picture. Here ffmpeg decodes in its own process and hands over 8-bit YUV
    (the brightness-plus-colour layout video is stored in), which OpenCV turns into its usual
    BGR picture in under a millisecond. The picture comes out a little darker than OpenCV's.

    ffmpeg also shrinks the frames to `width` x `height` when the video is bigger (a phone
    records 1080p, the detector looks at 720p), so Python never handles the full-size frames.

    During a live session the file is still growing: pieces from the phone are added to its end
    while it is read. Then pass `still_recording`, a function that says whether more pieces can
    still come. ffmpeg reads from its stdin instead of the file, and a second thread copies the
    file into it as it grows. The file on disk works as the queue, so a slow detector never holds
    up whoever adds the pieces.
    """

    def __init__(self, path: str, width: int, height: int, still_recording: Callable[[], bool] | None = None):
        # One YUV frame is a full-size brightness plane with two quarter-size colour planes under it.
        self.shape = (height * 3 // 2, width)
        live = still_recording is not None
        self.ffmpeg = subprocess.Popen(
            ["ffmpeg", "-loglevel", "error", "-i", "pipe:0" if live else path,
             # passthrough: every frame of the video exactly once, none repeated or dropped.
             "-fps_mode", "passthrough", "-vf", f"scale={width}:{height}",
             "-pix_fmt", "yuv420p", "-f", "rawvideo", "-"],
            stdin=subprocess.PIPE if live else None,
            stdout=subprocess.PIPE,
        )
        if live:
            threading.Thread(target=self.feed, args=(path, still_recording), daemon=True).start()

    def feed(self, path, still_recording):
        """Copy the growing file into ffmpeg until the recording has stopped and all of it is copied.
        Closing ffmpeg's stdin then tells it the video is over, so it hands over its last frames."""
        try:
            with open(path, "rb") as file:
                while self.ffmpeg.poll() is None:  # also stops when release() has ended ffmpeg
                    # Asked before reading: if the recording had already stopped, an empty read
                    # means the whole file has been copied.
                    recording = still_recording()
                    data = file.read(1024 * 1024)
                    if data:
                        self.ffmpeg.stdin.write(data)
                        self.ffmpeg.stdin.flush()  # so a small last bit of a piece is not held back
                    elif not recording:
                        break
                    else:
                        time.sleep(0.1)  # at the end of the file for now: wait for the next piece
            self.ffmpeg.stdin.close()
        except BrokenPipeError:
            pass  # ffmpeg was ended (release()) before the whole file was copied.

    def read(self) -> bytes | None:
        """The next frame as ffmpeg hands it over (raw YUV, half the size of a BGR picture).
        None at the end of the video."""
        size = self.shape[0] * self.shape[1]
        yuv = self.ffmpeg.stdout.read(size)
        return yuv if len(yuv) == size else None

    def picture(self, yuv: bytes) -> np.ndarray:
        """A frame from read(), as a BGR picture."""
        return cv.cvtColor(np.frombuffer(yuv, np.uint8).reshape(self.shape), cv.COLOR_YUV2BGR_I420)

    def release(self) -> None:
        self.ffmpeg.kill()  # It may still be decoding frames nobody will read.
        self.ffmpeg.wait()
        self.ffmpeg.stdout.close()
