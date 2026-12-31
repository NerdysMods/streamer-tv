FROM denoland/deno:bin AS deno

FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg tini fonts-dejavu-core fonts-roboto-unhinted fonts-noto-color-emoji fonts-wqy-microhei && rm -rf /var/lib/apt/lists/*
COPY --from=deno /deno /usr/local/bin/deno
WORKDIR /srv
# Sites change often, so every build takes the newest streamlink and yt-dlp. Change the number to force it
ARG FRESH=0
RUN echo "$FRESH" >/dev/null && pip install --no-cache-dir -U streamlink "yt-dlp[default,curl-cffi]" pillow requests websocket-client
COPY app ./app
RUN useradd -M -u 10001 tv && mkdir /data && chown tv /data
USER tv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/healthz', timeout=4)" || exit 1
ENTRYPOINT ["tini", "-g", "--"]
CMD ["python", "-m", "app"]
