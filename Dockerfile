# interview-reels-mcp 원격 서버 (Render · Fly · Railway 등 Docker 호스팅용)
FROM python:3.12-slim

# ffmpeg/ffprobe: 렌더·검증에 필요. fonts는 패키지에 번들돼 있다.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir .

# 결과물·설정은 컨테이너 안 임시 폴더. 영구 보관이 필요하면 디스크를 /data에 붙인다.
ENV INTERVIEW_REELS_REMOTE=1 \
    INTERVIEW_REELS_OUTPUT=/data/reels \
    INTERVIEW_REELS_PUBLISHER_CONFIG=/data/config/publishers.json \
    INTERVIEW_REELS_SOURCES=/data/config/sources.json \
    PYTHONUNBUFFERED=1 \
    PORT=8765
RUN mkdir -p /data/reels /data/config && useradd -m app && chown -R app /data
USER app

EXPOSE 8765
CMD ["interview-reels-mcp", "--http"]
