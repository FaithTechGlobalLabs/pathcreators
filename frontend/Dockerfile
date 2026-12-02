# syntax=docker/dockerfile:1.7
# The web app: a static Vite build served by unprivileged nginx on port 8080.
# The browser calls /api on the same host; the ingress routes /api to the api service.
# The user guide (docs/guide) is built in its own stage and served at /guide/.
#
# The build context is the repository root, narrowed to frontend/ and docs/guide/ by
# frontend/Dockerfile.dockerignore:
#
#   docker build -f frontend/Dockerfile -t pathcreators-web .

# Base images pinned by digest (multi-arch index); bump tag and digest together.
ARG NODE_IMAGE=node:22.23.4-alpine@sha256:0e1754758c2df4cfa3e68d59e2e1b7374bb7fd9ea6328eaaacf15cc934af8202
ARG PYTHON_IMAGE=python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ARG NGINX_IMAGE=nginxinc/nginx-unprivileged:1.29-alpine@sha256:0c79d56aee561a1d81c63f00eee5fb5fe29279560cdc55e91425133104c7fbe6

# The user guide: Markdown to a static site (standard library only), served at /guide/.
FROM ${PYTHON_IMAGE} AS guide
WORKDIR /src
COPY docs/guide ./docs/guide
RUN python3 docs/guide/tools/build_site.py --out /guide

FROM ${NODE_IMAGE} AS build
RUN npm install --global --no-fund --no-audit pnpm@9.15.9
WORKDIR /app
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN --mount=type=cache,id=pnpm-store,target=/root/.local/share/pnpm/store \
    pnpm install --frozen-lockfile
COPY frontend/ .
# `build` regenerates the typed API client from the committed OpenAPI document first. The guide
# comes from its own stage, so Vite doesn't build it here (scripts/guide-plugin.ts).
ENV PC_GUIDE_PREBUILT=1
RUN pnpm run build

FROM ${NGINX_IMAGE} AS runtime
ARG VERSION=0.0.0-dev
ARG REVISION=unknown
LABEL org.opencontainers.image.title="pathcreators-web" \
      org.opencontainers.image.description="PathCreators web app and console" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}"
COPY frontend/docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
COPY --from=guide /guide /usr/share/nginx/html/guide
EXPOSE 8080
