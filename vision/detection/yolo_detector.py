from pathlib import Path

import numpy as np
import torch
from ultralytics import YOLO

MODELS = Path(__file__).resolve().parents[2] / "models"


def model_for_this_machine(model):
    """Docker and EC2 have no GPU, so use the OpenVINO copy the Docker build made.

    Same trained weights, run by a faster CPU engine (about 2x). On the EC2 server's chip
    OpenVINO also does the maths in 16-bit floats (bfloat16), which that chip runs faster
    again: 29.5 frames a second against 23.6 on the six eval clips, with the same score.
    A Mac keeps the .pt model on its GPU, so its detections drift slightly from the server's.
    """
    if torch.backends.mps.is_available():
        return model
    openvino_model = model.removesuffix(".pt") + "_openvino_model"
    return openvino_model if Path(openvino_model).is_dir() else model


class YoloDetector():
    """Finds the ball and the hoop in a picture.

    A detection is a dict: class_id (0 is a ball, 1 a hoop), confidence (0 to 1), bbox (x1, y1, x2, y2),
    center (x, y), and source: "full" for the whole frame, "focus" for a zoomed-in part.
    """

    # confidence_threshold is the least sure a detection may be
    # device is what core to run yolo with, mps is gpu, cpu, cuda, amd, tpu ...
    def __init__(
        self,
        model=str(MODELS / "basketball_yolo.pt"),
        # The same model, trained further on dim and blurry balls. Only for the zoomed-in look at the rim.
        rim_model=str(MODELS / "rim_yolo.pt"),
        confidence_threshold=0.6,
        # Mac GPU when there is one, CPU otherwise (Linux and Docker).
        device="mps" if torch.backends.mps.is_available() else "cpu",
        image_size=512,
        focus_image_size=640,
        focus_skip_confidence=0.45,
    ):
        self.model = YOLO(model_for_this_machine(rim_model), task="detect")
        # Two models, so process_video can run the next frame's full-frame pass while this frame's
        # crops run. The one for the full frame is better at finding a far hoop.
        self.full_frame_model = YOLO(model_for_this_machine(model), task="detect")
        self.conf = confidence_threshold
        self.device = device
        self.image_size = image_size
        self.focus_image_size = focus_image_size
        self.focus_skip_confidence = focus_skip_confidence

    def detect_full_frame(self, frame: np.ndarray, image_size: int | None = None) -> list[dict]:
        """Only the full-frame pass. It needs nothing from earlier frames, so it can run ahead."""
        results = self.full_frame_model.predict(
            frame,
            imgsz=image_size or self.image_size,
            verbose=False,
            conf=self.conf,
            device=self.device,
            classes=[0, 1],
        )
        return self._extract_detections(results[0], source="full")

    def detect_focus_regions(
        self, frame: np.ndarray, focus_regions: list[tuple | None], full_detections: list[dict]
    ) -> list[dict]:
        """Zoom in on parts of the frame, and add what is found there to full_detections (what
        detect_full_frame() found on this frame). A region where it already found a clear ball is skipped."""
        detections = full_detections
        for region in self._normalize_focus_regions(focus_regions, frame.shape):
            if self._region_has_strong_ball(
                detections,
                region,
                self.focus_skip_confidence,
            ):
                continue

            x1, y1, x2, y2 = region
            crop = frame[y1:y2, x1:x2]
            if crop.size == 0:
                continue

            crop_results = self.model.predict(
                crop,
                imgsz=self.focus_image_size,
                verbose=False,
                conf=self.conf,
                device=self.device,
                classes=[0, 1],
            )
            detections.extend(
                self._extract_detections(
                    crop_results[0],
                    offset=(x1, y1),
                    source="focus",
                )
            )

        return self._deduplicate_detections(detections)

    @staticmethod
    def _extract_detections(result, offset=(0, 0), source="full"):
        """YOLO's result as a list of detections. offset: where the crop's corner is in the frame."""
        detections = []
        if result.boxes is None:
            return detections
        offset_x, offset_y = offset
        for box in result.boxes:
            class_id = int(box.cls[0])
            confidence = float(box.conf[0])
            x1, y1, x2, y2 = map(int, box.xyxy[0].cpu().numpy())
            x1 += offset_x
            x2 += offset_x
            y1 += offset_y
            y2 += offset_y
            detections.append(
                {
                    "class_id": class_id,
                    "confidence": confidence,
                    "bbox": (x1, y1, x2, y2),
                    "center": ((x1 + x2) // 2, (y1 + y2) // 2),
                    "source": source,
                }
            )
        return detections

    @classmethod
    def _normalize_focus_regions(cls, regions, frame_shape):
        """The first two regions, kept inside the frame. Tiny ones are dropped and overlapping ones joined."""
        frame_height, frame_width = frame_shape[:2]
        normalized = []
        for region in regions:
            if region is None:
                continue
            x1, y1, x2, y2 = map(int, region)
            x1 = max(0, min(frame_width, x1))
            x2 = max(0, min(frame_width, x2))
            y1 = max(0, min(frame_height, y1))
            y2 = max(0, min(frame_height, y2))
            if x2 - x1 < 64 or y2 - y1 < 64:
                continue

            candidate = (x1, y1, x2, y2)
            merged = False
            for index, existing in enumerate(normalized):
                if cls._intersection_over_union(candidate, existing) >= 0.65:
                    normalized[index] = (
                        min(candidate[0], existing[0]),
                        min(candidate[1], existing[1]),
                        max(candidate[2], existing[2]),
                        max(candidate[3], existing[3]),
                    )
                    merged = True
                    break
            if not merged:
                normalized.append(candidate)
        return normalized[:2]

    @classmethod
    def _deduplicate_detections(cls, detections):
        """Keep only the surest detection of each ball or hoop."""
        selected = []
        for detection in sorted(
            detections,
            key=lambda item: item["confidence"],
            reverse=True,
        ):
            if any(
                detection["class_id"] == existing["class_id"]
                and cls._same_object(detection, existing)
                for existing in selected
            ):
                continue
            selected.append(detection)
        return selected

    @staticmethod
    def _region_has_strong_ball(detections, region, confidence_threshold):
        x1, y1, x2, y2 = region
        return any(
            detection["class_id"] == 0
            and detection["confidence"] >= confidence_threshold
            and x1 <= detection["center"][0] <= x2
            and y1 <= detection["center"][1] <= y2
            for detection in detections
        )

    @classmethod
    def _same_object(cls, first, second):
        """Whether two boxes show one thing: they overlap, or they are balls right next to each other."""
        if cls._intersection_over_union(first["bbox"], second["bbox"]) >= 0.35:
            return True
        if first["class_id"] != 0:
            return False

        first_width = first["bbox"][2] - first["bbox"][0]
        first_height = first["bbox"][3] - first["bbox"][1]
        second_width = second["bbox"][2] - second["bbox"][0]
        second_height = second["bbox"][3] - second["bbox"][1]
        duplicate_distance = max(
            18.0,
            0.75 * max(first_width, first_height, second_width, second_height),
        )
        center_distance = (
            (first["center"][0] - second["center"][0]) ** 2
            + (first["center"][1] - second["center"][1]) ** 2
        ) ** 0.5
        return center_distance <= duplicate_distance

    @staticmethod
    def _intersection_over_union(first_bbox, second_bbox):
        """How much two boxes overlap: shared area / total area."""
        first_x1, first_y1, first_x2, first_y2 = first_bbox
        second_x1, second_y1, second_x2, second_y2 = second_bbox
        intersection_width = max(0, min(first_x2, second_x2) - max(first_x1, second_x1))
        intersection_height = max(0, min(first_y2, second_y2) - max(first_y1, second_y1))
        intersection_area = intersection_width * intersection_height
        first_area = max(1, (first_x2 - first_x1) * (first_y2 - first_y1))
        second_area = max(1, (second_x2 - second_x1) * (second_y2 - second_y1))
        union_area = first_area + second_area - intersection_area
        return intersection_area / max(1, union_area)
