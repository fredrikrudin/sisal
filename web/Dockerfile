# Two images with the same content: the web app and the built frontend.
#   demo      in-memory sample data. The logins are public (see README.md). Keep it on localhost and never enter real people.
#   release   production mode, signed and started with tools/sisal_release.py (docs/RELEASES.md). Stops at the start until PgRepo exists.
#
#   docker compose -f compose.demo.yml up --build
#
# The build context is the repository root, so that LICENSE can be included:
#   docker build -f web/Dockerfile --target demo .

FROM node:24-slim AS frontend
WORKDIR /src
COPY web/frontend/package.json web/frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/frontend/ ./
RUN npm run build && node scripts/collect-licenses.mjs /src/frontend-licenses.txt

FROM python:3.14-slim AS app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /opt/sisal-web
COPY web/requirements.txt ./
RUN pip install --no-cache-dir --root-user-action=ignore -r requirements.txt
COPY web/sisal_web/ sisal_web/
# What the set-up script for a site server carries (sisal_web/site_script.py)
COPY tools/sisal_site.py tools/sisal_keys.py tools/site_requirements.txt db/site_database.sql db/site_offline_local.sql db/site_admin.sql db/site_visitors.sql web/deploy/systemd/sisal-site.service sisal_web/site_files/

# docker build -f web/Dockerfile --target test .   runs the test suite and is not part of the demo image
FROM app AS test
COPY web/requirements-dev.txt ./
RUN pip install --no-cache-dir --root-user-action=ignore -r requirements-dev.txt
COPY web/tests/ tests/
RUN python -m pytest -q -p no:cacheprovider tests

# Everything the two images share. Nothing in it can be written to by the user it runs as.
FROM app AS runtime
LABEL org.opencontainers.image.source="https://github.com/fredrikrudin/sisal" \
      org.opencontainers.image.licenses="LicenseRef-SISAL-Proprietary"
# The Python packages keep their license texts in site-packages/*.dist-info/licenses.
COPY LICENSE THIRD-PARTY-NOTICES.md /licenses/
COPY --from=frontend /src/frontend-licenses.txt /licenses/
COPY --from=frontend /src/dist/ frontend/dist/
ENV SISAL_SERVE_STATIC=/opt/sisal-web/frontend/dist
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s \
    CMD ["python", "-c", "import os, urllib.request as u; u.urlopen(u.Request('http://127.0.0.1:8000/api/health', headers={'Host': os.environ.get('SISAL_PUBLIC_HOST', 'localhost')}), timeout=2)"]
# One worker only: sessions and sample data live in memory.
CMD ["uvicorn", "sisal_web.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-server-header", "--no-proxy-headers", "--no-access-log"]

FROM runtime AS release
LABEL org.opencontainers.image.title="SISAL"
ENV SISAL_MODE=production

# Last, so that a build without --target gives the demo
FROM runtime AS demo
LABEL org.opencontainers.image.title="SISAL demo" \
      org.opencontainers.image.description="Demo with sample data and public logins. Not for production."
# Plain http is only accepted for localhost names, so the app refuses any other host name.
ENV SISAL_MODE=demo \
    SISAL_SCHEME=http \
    SISAL_PORT=8000 \
    SISAL_PUBLIC_HOST=localhost \
    SISAL_ADMIN_HOST=admin.localhost \
    SISAL_PHONE_HOST=phone.admin.localhost
# Encrypted backups. compose.demo.yml puts a volume here; without one the folder is read-only and the page says so
USER 0
RUN install -d -m 700 -o 10001 -g 10001 /backups
ENV SISAL_BACKUP_DIR=/backups
USER 10001:10001
