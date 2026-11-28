# The MCP server image. Digests run inside it as a subprocess, so nothing else is needed.
# Both stages, by exact tag and multi-platform index digest; CI tests on the same Python
ARG PYTHON=python:3.13.18-slim-trixie@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90

FROM ${PYTHON} AS build
WORKDIR /app
COPY requirements.lock .
# Every package from the hashed lock, as wheels. langdetect ships none, so it builds against the
# lock's setuptools, installed first, and no build step fetches a package the lock did not hash
RUN pip install --no-cache-dir --require-hashes --only-binary :all: -c requirements.lock setuptools \
 && pip install --no-cache-dir --prefix=/install --ignore-installed --require-hashes \
      --only-binary :all: --no-binary langdetect --no-build-isolation -r requirements.lock

FROM ${PYTHON}
RUN useradd -m app
COPY --from=build /install /usr/local
# NFR-PRIV-01: TikToken's encoding, fetched at build, so the container never fetches it
ENV TIKTOKEN_CACHE_DIR=/opt/tiktoken
RUN python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"
COPY --chown=app:app . /app
# The project is not installed: the server and its digest job run `python -m core.*` from here
WORKDIR /app
# An empty named volume takes the owner of its mount point, so /data must belong to app
RUN mkdir -p /data /docs /workspace /app/graph \
 && chown app:app /data /docs /app/graph
USER app
CMD ["python", "-m", "core.server"]
