FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# the loop runs the DAG once at start, then at RUN_AT (18:30) every day
CMD ["python", "dag.py", "--schedule"]
