FROM node:26-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build
# Precompressed copies for nginx (gzip_static): the VAD wasm goes from 15 MB to 4 MB.
RUN find dist -type f \( -name '*.wasm' -o -name '*.onnx' -o -name '*.js' -o -name '*.mjs' \
      -o -name '*.css' -o -name '*.html' -o -name '*.svg' -o -name '*.webmanifest' \) \
      -exec gzip -k -9 {} +

FROM nginx:stable-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
