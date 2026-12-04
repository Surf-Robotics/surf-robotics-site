FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SURF_DATA_DIR=/app/data
WORKDIR /app
COPY requirements.txt .
COPY surf_chat/requirements.txt ./surf_chat/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --gid 10001 surf \
    && useradd --uid 10001 --gid 10001 --no-create-home surf
COPY app ./app
COPY surf_chat ./surf_chat
COPY migrations ./migrations
COPY outreach_forms.py manage.py wsgi.py ./
RUN mkdir -p /app/data && chown 10001:10001 /app/data
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/chat/healthz', timeout=4)"
CMD ["uvicorn", "surf_chat.asgi:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers"]
