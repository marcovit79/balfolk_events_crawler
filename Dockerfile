FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CRON_EXPRESSION="0 8 * * *" \
    RUN_ON_STARTUP="true"

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY src ./src
RUN mkdir -p /app/output

VOLUME ["/app/output"]

ENTRYPOINT ["python3", "src/scheduler.py"]
CMD ["--output-folder", "/app/output"]
