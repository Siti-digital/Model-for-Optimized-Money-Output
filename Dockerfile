# Stage 1: build the React frontend
FROM node:22-slim AS web
WORKDIR /app/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npx vite build

# Stage 2: Python API that also serves the built frontend
FROM python:3.12-slim
WORKDIR /app
# OpenSSL 3.5 in this image offers a post-quantum key share by default, which makes the TLS ClientHello larger than
# one packet; some network paths (seen on Azure India South Central to pypi.org) drop it and every HTTPS call hangs.
# Use the classic groups only: same security as the host's OpenSSL 3.0.
RUN printf 'openssl_conf = momo_init\n[momo_init]\nssl_conf = momo_ssl\n[momo_ssl]\nsystem_default = momo_tls\n[momo_tls]\nGroups = X25519:secp256r1:X448:secp384r1\n' > /etc/ssl/momo.cnf
ENV OPENSSL_CONF=/etc/ssl/momo.cnf
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src/ src/
COPY api/ api/
COPY data/ data/
COPY docs/decision_register.json docs/decision_register.json
COPY --from=web /app/web/dist web/dist
ENV PORT=10000
EXPOSE 10000
CMD uvicorn api.server:app --host 0.0.0.0 --port ${PORT}
