FROM python:3.12-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends iputils-ping \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir pyats==26.11
WORKDIR /lab
COPY smoke.py .
