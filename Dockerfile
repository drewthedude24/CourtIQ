# Stage 1 builds the React page into static files. Node stays out of the final image.
# The files are the same on any chip, so this stage runs on the building machine's own chip.
# Emulated as Intel on the Mac, `npm run build` crashed (exit 139).
FROM --platform=$BUILDPLATFORM node:22-slim AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend ./
RUN npm run build

FROM python:3.12-slim

# ffmpeg writes the annotated video as H.264 so browsers can play it.
# libegl1 and libgles2 are graphics libraries MediaPipe loads at start, even when it runs on the CPU.
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libegl1 libgles2 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# CPU-only PyTorch. The default build bundles GPU libraries (gigabytes) a server without a GPU never uses.
RUN pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu

# Ultralytics pulls in opencv-python and MediaPipe pulls in opencv-contrib-python. Both need
# desktop graphics libraries. The headless build is the same OpenCV without the window code.
# `reid` (who shot, in pickup games) pulls in opencv-python too.
COPY requirements.txt requirements-pickup.txt ./
RUN pip install --no-cache-dir -r requirements-pickup.txt \
    && pip uninstall -y opencv-python opencv-contrib-python \
    && pip install --no-cache-dir opencv-contrib-python-headless

# OpenVINO runs the same trained models about 2x faster on a CPU, with identical detections.
# Convert the models to OpenVINO (next to the .pt files). vision/detection/yolo_detector.py uses them
# whenever there is no Mac GPU. dynamic=True because the code runs two image sizes.
# Done before the code is copied, so a code change does not redo the conversion.
COPY models models
RUN python -c "from ultralytics import YOLO; \
[YOLO(f'models/{name}.pt').export(format='openvino', dynamic=True) for name in ('basketball_yolo', 'rim_yolo')]"

# The other who-shot models (vision/pickup/detect.py): download them now and convert the two YOLO
# ones, so a new container has them all. Only the converted copies are used, so the .pt files go.
RUN python -c "from reid import ReIDModel; from ultralytics import YOLO; \
ReIDModel.from_pretrained('osnet_x1_0_msmt17_combineall', device='cpu'); \
[YOLO(f'{name}.pt').export(format='openvino', dynamic=True) for name in ('yolo26l', 'yolo26s-pose')]" \
    && rm yolo26l.pt yolo26s-pose.pt
# Use the saved copy of the looks model without asking its website for a newer one.
ENV HF_HUB_OFFLINE=1

COPY db db
COPY vision vision
COPY backend backend

COPY --from=frontend /frontend/dist frontend/dist

CMD ["uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000"]
