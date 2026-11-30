FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# TODO: run at 18:30 (cron or the lab runner); for now runs once
CMD ["python", "dag.py"]
