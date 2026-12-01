# hub: the Popote Control Room. FastAPI + static files, no build step, nothing from the internet at run time.
# The world (city, customers, simulation) is NOT copied in: compose mounts ./world at /world, read-only.
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 WORLD_DIR=/world
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py services.json ./
COPY static ./static

EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
