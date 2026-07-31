FROM node:23.7-slim AS build
WORKDIR /app

ENV PNPM_HOME="/pnpm"
ENV PATH="$PNPM_HOME:$PATH"
RUN corepack enable

COPY package.json pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile

COPY . .

# Pull the shared VERSION file from the repo root (exposed via the
# ``repo`` additional build context). Compose ``docker compose build``
# resolves it automatically; no env vars or wrapper script needed.
COPY --from=repo VERSION ./public/version
RUN mkdir -p public && \
    echo "{\"component\":\"graphrag-ui\",\"version\":\"$(cat public/version | tr -d '\n')\",\"build_date\":\"$(date -u +%Y-%m-%dT%H:%M:%SZ)\"}" > public/version.json && \
    rm public/version

RUN pnpm run build

FROM nginx

COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 3000
