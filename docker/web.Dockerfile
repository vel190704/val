# syntax=docker/dockerfile:1
# Built web app served by `vite preview`, which proxies /api to the api service (same as native dev).
FROM node:22-bookworm-slim
RUN corepack enable
WORKDIR /app
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY packages/composition/package.json packages/composition/
COPY web/package.json web/
RUN pnpm install --frozen-lockfile --filter @studio/web...
COPY packages/composition packages/composition
COPY web web
RUN pnpm --dir web build
ENV STUDIO_API_URL=http://api:8000 VITE_HOST=0.0.0.0
EXPOSE 5173
CMD ["pnpm", "--dir", "web", "exec", "vite", "preview", "--port", "5173", "--strictPort"]
