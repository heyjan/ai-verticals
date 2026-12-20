FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY mcp-server/pyproject.toml ./pyproject.toml
COPY mcp-server/uv.lock ./uv.lock
COPY mcp-server/src ./src

# pip is bootstrapped by URL + sha256 (same pin as analytics/): the base image's own pip may still
# trust the compromised eMudhra intermediates through its vendored certifi.
RUN pip install --no-cache-dir "pip @ https://files.pythonhosted.org/packages/3f/06/3e4420302363fbb71be3c7f35ce042f54bfca330e3e66b3a2e3c4cca579f/pip-26.2.2-py3-none-any.whl#sha256=fd7f4dfa8190e014013b9f08f3e973f4e4c26ffd179a204895533a7254813a70" \
    && pip install --no-cache-dir uv==0.13.5 \
    && uv sync --frozen --no-dev \
    && useradd --system --uid 10001 --home /nonexistent mcp \
    && mkdir -p /data && chown mcp /data

USER mcp
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s \
    CMD ["/app/.venv/bin/python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2)"]
CMD ["/app/.venv/bin/uvicorn", "jobs_mcp.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--no-server-header"]
