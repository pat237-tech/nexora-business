# Image backend. Deux cibles :
#   runtime : dépendances de production uniquement (gunicorn). Cible par défaut en production.
#   dev     : ajoute les outils de test et de qualité. Utilisée par docker-compose (développement, tests).
FROM python:3.13.18-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client \
 && rm -rf /var/lib/apt/lists/* && useradd --create-home --uid 10001 nexora
# Point de montage des clés du journal : un volume vide reprend ces droits (écriture par l'utilisateur nexora).
RUN mkdir -p /keys && chown nexora:nexora /keys
WORKDIR /app

FROM base AS runtime
COPY requirements.txt ./
RUN pip install --require-hashes -r requirements.txt
COPY --chown=nexora:nexora . .
RUN mkdir -p /app/var && chown nexora:nexora /app/var
USER nexora
EXPOSE 8000
CMD ["gunicorn", "config.wsgi", "--bind", "0.0.0.0:8000", "--workers", "3"]

FROM base AS dev
COPY requirements.txt requirements-dev.txt ./
RUN pip install --require-hashes -r requirements.txt \
 && pip install --require-hashes -r requirements-dev.txt
COPY --chown=nexora:nexora . .
RUN mkdir -p /app/var && chown nexora:nexora /app/var
USER nexora
EXPOSE 8000
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]
