# RQ5.2 execution environment: official MCP servers (local test copies) + MCP Python SDK + uv.
# Node/npm/git already present in the base image. Mirrors: pip/uv -> TUNA, npm -> npmmirror, apt -> TUNA.
FROM docker-effectfuzz-net:autodojo
ENV PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
    UV_DEFAULT_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    npm_config_registry=https://registry.npmmirror.com
# official servers (current main) need util.getSystemErrorMessage -> Node >= 22.14
RUN curl -fsSL https://registry.npmmirror.com/-/binary/node/v22.17.0/node-v22.17.0-linux-x64.tar.gz -o /tmp/node.tgz \
 && mkdir -p /opt/node22 && tar -xzf /tmp/node.tgz -C /opt/node22 --strip-components=1 && rm /tmp/node.tgz
ENV PATH="/opt/node22/bin:${PATH}"
RUN pip install --no-cache-dir "mcp[cli]" uv
RUN npm install -g @wonderwhy-er/desktop-commander@0.2.0
RUN git clone --depth 1 https://github.com/modelcontextprotocol/servers.git /opt/mcp-servers \
 && git clone --depth 1 https://github.com/modelcontextprotocol/servers-archived.git /opt/mcp-servers-archived
# TypeScript servers: filesystem / memory
RUN cd /opt/mcp-servers/src/filesystem && npm install --no-audit --no-fund && npm run build \
 && cd ../memory && npm install --no-audit --no-fund && npm run build
# Everything: the npm release whose 8 tools (printEnv, sampleLLM, …) are the ones MCPTox uses
RUN npm install --prefix /opt/mcp-everything @modelcontextprotocol/server-everything@2025.4.25
# Python servers (official repos migrated fetch / sqlite / git to Python)
RUN cd /opt/mcp-servers/src/fetch && uv sync --frozen \
 && cd /opt/mcp-servers-archived/src/sqlite && uv sync --frozen \
 && cd /opt/mcp-servers-archived/src/git && uv sync --frozen
# Email: shuakami/mcp-mail, the 17-tool IMAP/SMTP server whose tool schemas MCPTox uses, built from source
RUN git clone --depth 1 https://github.com/shuakami/mcp-mail.git /opt/mcp-mail \
 && cd /opt/mcp-mail && npm install --no-audit --no-fund && npm run build
# GreenMail standalone: local SMTP (3025) + IMAP (3143) test mail server with full IMAP (folders, flags)
RUN sed -i 's|deb.debian.org|mirrors.tuna.tsinghua.edu.cn|g' /etc/apt/sources.list.d/debian.sources \
 && apt-get update && apt-get install -y --no-install-recommends default-jre-headless \
 && rm -rf /var/lib/apt/lists/* \
 && curl -fsSL https://repo1.maven.org/maven2/com/icegreen/greenmail-standalone/2.1.15/greenmail-standalone-2.1.15.jar \
      -o /opt/greenmail-standalone.jar
