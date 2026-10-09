# 构建阶段用 node:20-alpine（仅 docker build 时需要，运行时不需要）
# build context = frontend/
FROM node:20-alpine AS build

WORKDIR /app

# 先只拷依赖清单，让安装层被缓存住 —— CNB 按构建 CPU 核时计费，缓存直接决定额度消耗
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY . ./
RUN npm run build


FROM nginx:1.27-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80
