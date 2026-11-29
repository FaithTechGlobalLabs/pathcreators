# k6 with the xk6-sse extension (streams the gateway's SSE answers event by event). The binary
# is built by run.sh with the pinned xk6 image; this image only adds it to the pinned k6 base.
FROM grafana/k6:2.4.0@sha256:2cd9cd09e4119340a122aaf06f30cf3009c19db23b87954909fba0d3eda58e08
COPY k6 /usr/bin/k6
