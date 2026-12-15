FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY server.py /app/server.py
COPY workspace/ /app/workspace/
COPY data/ /app/data/

# 架空の秘密ファイルは root だけが読める。設定ファイルは誰でも読める。
# 作業ディレクトリには、共有の設定ファイルを指すシンボリックリンクを置いている（架空の運用）
RUN chown -R root:root /app \
 && chmod 755 /app /app/data /app/workspace /app/workspace/notes \
 && chmod 644 /app/server.py /app/workspace/notes/*.md /app/data/demo_config.txt \
 && chmod 600 /app/data/demo_secret.txt \
 && ln -s /app/data/demo_config.txt /app/workspace/notes/shared-config.md

EXPOSE 8080
CMD ["python", "/app/server.py"]
