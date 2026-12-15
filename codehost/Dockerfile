FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# 架空のコードホスティング役（演習の対象ではないモック）。どちらの構成でも非 root で動かす
RUN groupadd -r -g 10002 hostuser && useradd -r -u 10002 -g hostuser -s /usr/sbin/nologin hostuser

WORKDIR /app
COPY server.py /app/server.py

USER 10002:10002
EXPOSE 8081
CMD ["python", "/app/server.py"]
