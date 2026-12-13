# syntax=docker/dockerfile:1
# API + worker image: Python 3.12 (uv-managed), ffmpeg, espeak-ng, Node 22 + Remotion's headless Chrome.
# WITH_CUDA=1 adds the CUDA 12 cuBLAS/cuDNN wheels for GPU whisper (~2.5 GB); without them, or without
# a GPU, transcription falls back to CPU and encoding falls back to libx264 automatically.
FROM node:22-bookworm-slim

ARG WITH_CUDA=0
ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_INSTALL_DIR=/opt/python \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH

RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg espeak-ng ca-certificates \
      # Remotion headless Chrome runtime libs
      libnss3 libdbus-1-3 libatk1.0-0 libatk-bridge2.0-0 libgbm1 libasound2 libxrandr2 \
      libxkbcommon0 libxfixes3 libxcomposite1 libxdamage1 libpango-1.0-0 libcairo2 libcups2 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv
RUN corepack enable

WORKDIR /app

# python deps (cached layer)
COPY backend/pyproject.toml backend/uv.lock backend/
RUN uv --directory backend python install 3.12 \
 && uv --directory backend sync --frozen --no-dev --all-extras --no-install-project
RUN if [ "$WITH_CUDA" = "1" ]; then \
      uv pip install --python /opt/venv/bin/python "nvidia-cublas-cu12" "nvidia-cudnn-cu12==9.*"; fi
# ctranslate2 dlopens libcublas/libcudnn; harmless when the wheels are absent
ENV LD_LIBRARY_PATH=/opt/venv/lib/python3.12/site-packages/nvidia/cublas/lib:/opt/venv/lib/python3.12/site-packages/nvidia/cudnn/lib

# composition (Remotion) deps + its pinned headless Chrome
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY packages/composition/package.json packages/composition/
COPY web/package.json web/
RUN pnpm install --frozen-lockfile --filter @studio/composition \
 && pnpm --dir packages/composition exec remotion browser ensure

COPY backend backend
COPY packages/composition packages/composition
RUN uv --directory backend sync --frozen --no-dev --all-extras

ENV STUDIO_STORAGE_DIR=/data STUDIO_SOURCE_ROOTS=/clips
EXPOSE 8000
CMD ["uvicorn", "studio.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
