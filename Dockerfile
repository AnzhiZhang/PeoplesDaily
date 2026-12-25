FROM node:22-bookworm AS frontend
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.14
WORKDIR /peoplesdaily
RUN apt-get update && apt-get install -y --no-install-recommends fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
RUN pip install -r requirements.txt --no-cache-dir
COPY . .
COPY --from=frontend /frontend/dist ./frontend/dist
VOLUME ["/peoplesdaily/data"]
ENV LANG=C.UTF-8
ENV PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["python", "-m", "backend", "serve", "--host", "0.0.0.0"]
