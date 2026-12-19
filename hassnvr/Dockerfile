FROM python:3.12-alpine

ARG BUILD_ARCH=amd64
ARG BUILD_VERSION=dev
ARG GO2RTC_VERSION=1.9.15
ENV HASSNVR_VERSION=${BUILD_VERSION}

RUN apk add --no-cache ffmpeg tzdata curl \
    && case "${BUILD_ARCH}" in \
         amd64) G2R=amd64 ;; \
         aarch64) G2R=arm64 ;; \
         *) echo "unsupported arch ${BUILD_ARCH}" && exit 1 ;; \
       esac \
    && curl -fsSL -o /usr/local/bin/go2rtc \
         "https://github.com/AlexxIT/go2rtc/releases/download/v${GO2RTC_VERSION}/go2rtc_linux_${G2R}" \
    && chmod +x /usr/local/bin/go2rtc \
    && pip install --no-cache-dir "aiohttp>=3.9,<4"

COPY app /app
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1
CMD ["python", "-u", "/app/main.py", "/data/options.json"]
