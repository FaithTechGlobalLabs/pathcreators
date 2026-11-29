# How your app is packaged to run on the internet. You rarely need to change it.
#
# The base image is pinned by digest (a tag can change under you, a digest can't). To update:
# `docker pull python:3.12-alpine`, then
# `docker image inspect python:3.12-alpine --format '{{index .RepoDigests 0}}'`, and replace the
# digest below.
FROM python:3.12-alpine@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
# Database changes, run by `python -m app.migrate` before the app starts (deploy/k8s/app.yaml).
COPY migrations ./migrations

# Runs as an ordinary user, not root (the platform refuses root).
USER 10001:10001
EXPOSE 8080
CMD ["python", "-m", "app.main"]
