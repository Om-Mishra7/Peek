FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /srv/peek

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY agent ./agent
COPY wsgi.py ./

EXPOSE 8080

# Gunicorn serves the Flask app. A single worker with several threads keeps the
# in-process retention thread and shared state simple and correct.
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "1", "--threads", "8", \
     "--timeout", "60", "wsgi:app"]
