# Image MinIO du site B : serveur « minio » et client « mc » (initialisation), compilés depuis les tags publiés.
#
# Pourquoi compiler : les images officielles minio/minio et minio/mc ne sont plus publiées sur Docker Hub
# (le dépôt MinIO communautaire est archivé et dl.min.io répond 410 Gone). Le code est donc récupéré depuis
# le dépôt git à un tag fixe, et le commit obtenu doit correspondre exactement au commit attendu (ARG ci-dessous).
# Licence : AGPL-3.0 (MinIO communautaire). Aucune modification du code source n'est appliquée.
#
# Versions vérifiées :
#   minio : RELEASE.2025-10-15T17-29-55Z  commit 9e49d5e7a648f00e26f2246f4dc28e6b07f8c84a
#   mc    : RELEASE.2025-08-13T08-35-41Z  commit 7394ce0dd2a80935aded936b09fa12cbb3cb8096
ARG GOLANG_IMAGE=golang:1.24.13-bookworm@sha256:1a6d4452c65dea36aac2e2d606b01b4a029ec90cc1ae53890540ce6173ea77ac
ARG RUNTIME_IMAGE=debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e
ARG MINIO_TAG=RELEASE.2025-10-15T17-29-55Z
ARG MINIO_COMMIT=9e49d5e7a648f00e26f2246f4dc28e6b07f8c84a
ARG MC_TAG=RELEASE.2025-08-13T08-35-41Z
ARG MC_COMMIT=7394ce0dd2a80935aded936b09fa12cbb3cb8096

FROM ${GOLANG_IMAGE} AS build
ARG MINIO_TAG
ARG MINIO_COMMIT
ARG MC_TAG
ARG MC_COMMIT
RUN git clone --depth 1 --branch "${MINIO_TAG}" https://github.com/minio/minio.git /src/minio \
 && test "$(git -C /src/minio rev-parse HEAD)" = "${MINIO_COMMIT}" \
 && git clone --depth 1 --branch "${MC_TAG}" https://github.com/minio/mc.git /src/mc \
 && test "$(git -C /src/mc rev-parse HEAD)" = "${MC_COMMIT}"
WORKDIR /src/minio
RUN CGO_ENABLED=0 go build -trimpath -ldflags "-s -w" -o /out/minio . \
 && /out/minio --version >/dev/null
WORKDIR /src/mc
RUN CGO_ENABLED=0 go build -trimpath -ldflags "-s -w" -o /out/mc . \
 && /out/mc --version >/dev/null

FROM ${RUNTIME_IMAGE} AS minio
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --system --gid 10002 minio \
 && useradd --system --uid 10002 --gid minio --home-dir /data --shell /usr/sbin/nologin minio \
 && mkdir -p /data && chown minio:minio /data
COPY --from=build /out/minio /usr/local/bin/minio
COPY --from=build /out/mc /usr/local/bin/mc
USER minio
ENV HOME=/tmp
EXPOSE 9000 9001
