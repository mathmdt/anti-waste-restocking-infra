# notify (from the course lab): sends the order to the supplier and messages the store manager. FastAPI + redis.
# Same base image and first lines as the hub, so Docker shares those layers.
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 WORLD_DIR=/world
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# From here on, notify's own lines. The code is copied in (no mount: the image runs on any laptop).
ENV SERVICE_NAME=notify QUEUE_URL=redis://queue:6379/0
COPY *.py ./

EXPOSE 8003
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8003", "--no-access-log"]
