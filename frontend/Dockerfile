# FreshGuard frontend production image.
#
# The build is same-origin by default: empty VITE_* values make the dashboard
# call /api/... on Django and /health, /metrics, /predict, /results/ on FastAPI,
# and the bundled Nginx proxies those paths. Override the build args to point at
# separate hosts instead.

FROM node:20-alpine AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY tsconfig.json vite.config.ts index.html ./
COPY public ./public
COPY src ./src

ARG VITE_API_BASE_URL=""
ARG VITE_AI_BASE_URL=""
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL \
    VITE_AI_BASE_URL=$VITE_AI_BASE_URL

RUN npm run build

FROM nginx:1.27-alpine

RUN rm /etc/nginx/conf.d/default.conf
COPY nginx.conf /etc/nginx/conf.d/freshguard.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1/ || exit 1

CMD ["nginx", "-g", "daemon off;"]
