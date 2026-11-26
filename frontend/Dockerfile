FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY index.html tsconfig.json vite.config.ts ./
COPY src ./src
COPY public ./public
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY nginx.tls.conf /etc/nginx/templates/default.tls.conf
COPY docker-entrypoint.d/40-tls-config.sh /docker-entrypoint.d/40-tls-config.sh
RUN chmod +x /docker-entrypoint.d/40-tls-config.sh
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80 443
