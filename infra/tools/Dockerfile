# The seed job's image: loads the demo data into ClickHouse.
FROM python:3.13-slim

WORKDIR /app
COPY tools/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --root-user-action=ignore -r requirements.txt
COPY seed ./seed

ENV PYTHONDONTWRITEBYTECODE=1
