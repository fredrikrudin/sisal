# SISAL demo image: the web app and the built frontend, with in-memory sample data.
# The demo logins are public (see README.md). Keep it on localhost and never enter real people.
#
#   docker compose -f compose.demo.yml up --build

FROM node:24-slim AS frontend
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.14-slim AS app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /opt/sisal-web
COPY requirements.txt ./
RUN pip install --no-cache-dir --root-user-action=ignore -r requirements.txt
COPY sisal_web/ sisal_web/

# docker build --target test .   runs the test suite and is not part of the demo image
FROM app AS test
COPY requirements-dev.txt ./
RUN pip install --no-cache-dir --root-user-action=ignore -r requirements-dev.txt
COPY tests/ tests/
RUN python -m pytest -q -p no:cacheprovider tests

FROM app AS demo
LABEL org.opencontainers.image.title="SISAL demo" \
      org.opencontainers.image.description="Demo with sample data and public logins. Not for production." \
      org.opencontainers.image.source="https://github.com/fredrikrudin/sisal"
COPY --from=frontend /src/dist/ frontend/dist/
# Plain http is only accepted for localhost names, so the app refuses any other host name.
ENV SISAL_MODE=demo \
    SISAL_SCHEME=http \
    SISAL_PORT=8000 \
    SISAL_PUBLIC_HOST=localhost \
    SISAL_ADMIN_HOST=admin.localhost \
    SISAL_SERVE_STATIC=/opt/sisal-web/frontend/dist
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health', timeout=2)"]
# One worker only: sessions and sample data live in memory.
CMD ["uvicorn", "sisal_web.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-server-header", "--no-proxy-headers"]
