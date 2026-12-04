FROM node:22-bookworm-slim

ENV NODE_ENV=production \
    LUAUXOM_TOOLS_DIR=/app/vendor/tools \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:${PATH}"

RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-venv python3-dev build-essential lua5.3 ca-certificates git \
    && rm -rf /var/lib/apt/lists/* \
    && python3 -m venv /opt/venv

WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --omit=dev

COPY . .

# Install the selected upstream Python packages into the same runtime as the API.
RUN python -m pip install --no-cache-dir \
      'luaparser==4.2.0' \
      'tree-sitter==0.27.0' \
      'tree-sitter-luau==1.2.0' \
      'Flask>=2.0.0' \
    && python -m pip install --no-cache-dir -e /app/vendor/tools/moonveil-axom/moonveil-deobfuscator \
    && python -m pip install --no-cache-dir -e /app/vendor/tools/wynfuscate-axom

# Legacy adapters resolve Node packages relative to their own upstream repository.
RUN for dir in \
      /app/vendor/tools/caomod-luraph \
      "/app/vendor/tools/jayfuscator/jayfuscator 1.2.1" \
      /app/vendor/tools/memcpython/goofyscator \
      /app/vendor/tools/memcpython/luaobfuscator \
      /app/vendor/tools/prom-axom \
      /app/vendor/tools/prom-prostone \
      /app/vendor/tools/psu-memcpython; do \
        if [ -f "$dir/package.json" ]; then npm install --omit=dev --no-audit --no-fund --prefix "$dir"; fi; \
      done

EXPOSE 10000
CMD ["node", "server.mjs"]
