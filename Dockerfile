FROM python:3.11-slim

WORKDIR /app

# Install the package (psycopg[binary] + numpy ship wheels, no build toolchain needed)
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .

# stdio MCP server: the MCP client launches this with `docker run -i`
ENTRYPOINT ["python", "-m", "smart_search.server"]
