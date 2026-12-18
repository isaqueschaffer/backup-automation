# Imagem do Frontend usada pelo Dokploy (tipo de build "Dockerfile", desde 18/12/2026; antes Railpack).
# O `npm ci` fica numa camada só dele: só roda de novo quando o package.json ou o package-lock.json mudam.
FROM node:20-alpine AS builder
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
# VITE_API_URL entra no build (o Vite grava o valor no JavaScript): no Dokploy fica em "Build-time Arguments".
# Vazio = mesmo host via nginx.
ARG VITE_API_URL=""
ENV VITE_API_URL=${VITE_API_URL}
RUN npm run build

FROM nginx:1.25-alpine
COPY --from=builder /app/dist /usr/share/nginx/html
COPY nginx-spa.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
