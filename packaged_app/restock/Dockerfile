# restock: built from packaged_app/ so it can copy the pipeline's newsvendor.py and fallback.py (one source of
# truth for the order rules: the dashboard scores exactly what the pipeline and the fallback do).
FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SERVICE_NAME=restock
WORKDIR /app
COPY restock/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY pipeline/newsvendor.py pipeline/fallback.py ./
COPY restock/ ./
EXPOSE 8060
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8060", "--no-access-log"]
