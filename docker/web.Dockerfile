ARG TARGETARCH

FROM node:24.24.0-trixie-slim@sha256:dba4ec110a0d6a2f5c030319586a231e634325e344b80577e25f9cbf303aa6f7 AS base
ENV NEXT_TELEMETRY_DISABLED=1

FROM base AS pnpm-amd64
ADD --checksum=sha256:b1a0f00fa001fc88c9d76abca12f1eb2641d66ba599cd64cf68e7e66c8dd0a69 \
    https://github.com/pnpm/pnpm/releases/download/v11.28.13/pnpm-linux-x64.tar.gz /tmp/pnpm.tar.gz

FROM base AS pnpm-arm64
ADD --checksum=sha256:a566f3d9f277f6cc67b1d0c47e55ff6a2c59904971fccf9f181c3134ac5b7075 \
    https://github.com/pnpm/pnpm/releases/download/v11.28.13/pnpm-linux-arm64.tar.gz /tmp/pnpm.tar.gz

FROM pnpm-${TARGETARCH} AS build
RUN mkdir /opt/pnpm \
    && tar -xzf /tmp/pnpm.tar.gz -C /opt/pnpm \
    && rm /tmp/pnpm.tar.gz \
    && printf '#!/bin/sh\nexec node /opt/pnpm/dist/pnpm.mjs "$@"\n' > /usr/local/bin/pnpm \
    && chmod 0755 /usr/local/bin/pnpm
ENV PNPM_HOME=/opt/pnpm-home \
    CI=true
WORKDIR /src/web
COPY web/package.json web/pnpm-lock.yaml web/pnpm-workspace.yaml ./
RUN pnpm --version \
    && pnpm install --frozen-lockfile
COPY web/ ./
ENV MCPLAIN_API_URL=http://api:8000 \
    MCPLAIN_GUICHET_URL=http://guichet:3100
RUN pnpm build

FROM base
RUN groupadd --system --gid 10003 mcplain \
    && useradd --system --uid 10003 --gid 10003 --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin mcplain
WORKDIR /app
COPY --from=build /src/web/.next/standalone ./
COPY --from=build /src/web/.next/static ./.next/static
COPY --from=build /src/web/public ./public
COPY --from=build /src/web/client-ip.js ./client-ip.js
ENV NODE_ENV=production \
    HOSTNAME=0.0.0.0 \
    PORT=3000 \
    MCPLAIN_API_URL=http://api:8000 \
    MCPLAIN_GUICHET_URL=http://guichet:3100
USER 10003:10003
EXPOSE 3000
CMD ["node", "--require", "./client-ip.js", "server.js"]
