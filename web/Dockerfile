FROM node:22-bookworm-slim AS build

WORKDIR /repo

ENV NPM_CONFIG_FUND=false \
    NPM_CONFIG_AUDIT=false

# Манифесты workspace-пакетов нужны npm ci для воспроизводимой установки зависимостей.
COPY package.json package-lock.json tsconfig.base.json ./
COPY packages/contracts/package.json ./packages/contracts/package.json
COPY packages/api-client/package.json ./packages/api-client/package.json
COPY web/package.json ./web/package.json
COPY mobile/package.json ./mobile/package.json

RUN npm ci \
    --workspace @salttalk/contracts \
    --workspace @salttalk/api-client \
    --workspace @salttalk/web \
    --include-workspace-root

COPY scripts/with-node.sh ./scripts/with-node.sh
COPY packages ./packages
COPY web ./web

# Пустое значение = same-origin через reverse proxy (Nginx).
ARG VITE_API_URL=
ARG VITE_DEMO_ACCESS_CODE=
ENV VITE_API_URL=${VITE_API_URL} \
    VITE_DEMO_ACCESS_CODE=${VITE_DEMO_ACCESS_CODE}

RUN npm run build -w @salttalk/contracts \
    && npm run build -w @salttalk/api-client \
    && npm run build -w @salttalk/web

FROM nginx:1.27-alpine AS runtime

COPY web/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /repo/web/dist /usr/share/nginx/html

EXPOSE 8080

HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=5 \
    CMD wget -q -O /dev/null http://127.0.0.1:8080/web-health || exit 1

CMD ["nginx", "-g", "daemon off;"]
