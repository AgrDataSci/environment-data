# The MCP server (mcp/server.py) as a container, for any host that runs one: a Hugging Face Docker space,
# Fly, Render, Cloud Run or a server of your own. It listens on $PORT and serves the endpoint at $MCP_PATH (/mcp).
#
#   docker build -f mcp/Dockerfile -t environment-data-mcp . && docker run -p 7860:7860 environment-data-mcp
#
# Settings are the environment variables listed at the top of mcp/server.py. Give CDSAPI_KEY as a secret.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

# rasterio, which the elevation and soil scripts read with, needs libexpat, and the slim image leaves it out
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --uid 1000 user
USER user
ENV HOME=/home/user UV_CACHE_DIR=/home/user/.cache/uv UV_LINK_MODE=copy HOST=0.0.0.0 PORT=7860
WORKDIR /home/user/app

# the packages first, so a change to the skills' code does not install them again; each script has its own
COPY --chown=user mcp/server.py mcp/server.py
RUN uv sync --script mcp/server.py
COPY --chown=user skills skills
RUN for script in skills/*/scripts/fetch.py; do uv sync --script "$script"; done

COPY --chown=user . .
EXPOSE 7860
CMD ["uv", "run", "mcp/server.py", "--http"]
