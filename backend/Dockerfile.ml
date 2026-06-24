# Optional heavy-AI worker image. Build only when you want real
# Whisper / PaddleOCR / YOLOv11 / InsightFace inference.
#
#   docker build -f backend/Dockerfile.ml -t amw-backend-ml ./backend
#
# On a GPU host, base this on an nvidia/cuda image and install a CUDA torch wheel.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# System libraries needed by ffmpeg (audio extraction), OpenCV and PaddleOCR.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        curl ffmpeg libgl1 libglib2.0-0 tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements-ml.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir -r requirements-ml.txt \
    && python -m spacy download en_core_web_sm

COPY . .

# Model cache dir (mount a volume here in production to persist downloads).
ENV MODEL_DIR=/app/models
RUN mkdir -p /app/models

EXPOSE 8000
CMD ["celery", "-A", "app.celery_app.celery", "worker", "--loglevel=info", "--concurrency=2", "-Q", "ml"]
