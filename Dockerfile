# The MCP server image. Digests run inside it as a subprocess, so nothing else is needed.
# The same exact tag in both stages, and the version CI tests on
FROM python:3.13.18-slim-trixie AS build
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.13.18-slim-trixie
RUN useradd -m app
COPY --from=build /install /usr/local
# NFR-PRIV-01: TikToken's encoding, fetched at build, so the container never fetches it
ENV TIKTOKEN_CACHE_DIR=/opt/tiktoken
RUN python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"
COPY --chown=app:app . /app
WORKDIR /app
# An empty named volume takes the owner of its mount point, so /data must belong to app
RUN pip install --no-cache-dir --no-deps -e . \
 && mkdir -p /data /docs /workspace /app/graph \
 && chown app:app /data /docs /app/graph
USER app
CMD ["python", "-m", "core.server"]
