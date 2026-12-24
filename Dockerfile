# Production frontend is built against the same origin as the API.
ARG TARGETARCH
FROM node:22-bookworm-slim AS frontend
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY index.html vite.config.ts tsconfig*.json .oxlintrc.json .gitignore ./
COPY src ./src
COPY public ./public
RUN npm run lint -- src vite.config.ts && VITE_API_BASE_URL= npm run build

# Blender and MPFB versions match the versions used to calibrate Vestora.
FROM python:3.11-slim-bookworm AS blender-amd64
ARG BLENDER_VERSION=4.5.13
ARG BLENDER_SHA256=da4e69b06b75b9e642d106496c50e7e240218b411d2f6e18271c1d1d819cef91
ENV BLENDER_USER_RESOURCES=/home/vestora/.config/blender/4.5 \
    BLENDER_USER_CONFIG=/home/vestora/.config/blender/4.5/config \
    BLENDER_EXECUTABLE=/opt/blender/blender

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl xz-utils libgl1 libegl1 libglx-mesa0 libgl1-mesa-dri \
    libx11-6 libx11-xcb1 libxcb1 libxext6 libxrender1 libxi6 libxfixes3 \
    libxxf86vm1 libxkbcommon0 libwayland-client0 libwayland-cursor0 \
    libwayland-egl1 libsm6 libice6 libdbus-1-3 libfontconfig1 libfreetype6 \
    libglib2.0-0 libgomp1 libpulse0 libxrandr2 libxau6 libxdmcp6 libxinerama1 \
    && rm -rf /var/lib/apt/lists/*

RUN curl --fail --location --retry 3 --connect-timeout 30 \
    "https://download.blender.org/release/Blender4.5/blender-${BLENDER_VERSION}-linux-x64.tar.xz" -o /tmp/blender.tar.xz \
    && echo "$BLENDER_SHA256  /tmp/blender.tar.xz" | sha256sum --check \
    && mkdir -p /opt/blender \
    && tar -xJf /tmp/blender.tar.xz -C /opt/blender --strip-components=1 \
    && rm /tmp/blender.tar.xz \
    && "$BLENDER_EXECUTABLE" --version

# Native ARM64 for OCI Ampere A1. Blender uses Debian's system Python.
FROM python:3.11-slim-trixie AS blender-arm64
ENV BLENDER_USER_RESOURCES=/home/vestora/.config/blender/4.3 \
    BLENDER_USER_CONFIG=/home/vestora/.config/blender/4.3/config \
    BLENDER_EXECUTABLE=/usr/bin/blender
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl 'blender=4.3.2+dfsg-*' python3-numpy \
    && rm -rf /var/lib/apt/lists/* \
    && "$BLENDER_EXECUTABLE" --version

FROM blender-${TARGETARCH} AS runtime
ARG MPFB_SHA256=c075b3e9b94b8e5556a5f03f4653602d02ea306de08126e8f55ed6dee28a2dad
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/home/vestora \
    VESTORA_DATA_DIR=/data \
    VESTORA_FRONTEND_DIR=/app/dist \
    VESTORA_BLENDER_THREADS=2 \
    VESTORA_CORS_ORIGINS=""

WORKDIR /app
COPY backend/requirements.txt ./backend/requirements.txt
RUN python -m pip install -r backend/requirements.txt \
    && useradd --create-home --uid 10001 --shell /usr/sbin/nologin vestora \
    && mkdir -p /data/generated /data/generated_records "$BLENDER_USER_RESOURCES" \
    && chown -R vestora:vestora /data /home/vestora /app

# Verify the archive against the extension repository's published SHA256.
USER vestora
RUN curl --fail --location --retry 3 --connect-timeout 30 --user-agent 'Blender/4.5.13' \
    "https://extensions.blender.org/download/sha256:${MPFB_SHA256}/add-on-mpfb-v2.0.18.zip" -o /tmp/mpfb.zip \
    && echo "$MPFB_SHA256  /tmp/mpfb.zip" | sha256sum --check \
    && "$BLENDER_EXECUTABLE" --command extension install-file -r user_default -e /tmp/mpfb.zip \
    && rm /tmp/mpfb.zip \
    && "$BLENDER_EXECUTABLE" --background --python-exit-code 1 --python-expr \
       'import sys; assert any(n.endswith("mpfb.entities.objectproperties") for n in sys.modules); assert any(n.endswith("mpfb.services.targetservice") for n in sys.modules); print("MPFB ready")'

COPY --chown=vestora:vestora backend ./backend
COPY --chown=vestora:vestora public ./public
COPY --from=frontend --chown=vestora:vestora /app/dist ./dist
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=4 \
    CMD python -c 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8000/api/ready", timeout=3).read()'
# The SQLite queue belongs to one API process and one replica per data volume.
CMD ["python", "-m", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
