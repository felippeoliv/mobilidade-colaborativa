# API + front do Monitor Colaborativo e o coletor ao vivo (mesma imagem, comando diferente no compose).
# O banco é o serviço "banco" do compose.yml da raiz (Postgres/PostGIS, base "mobilidade").
FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend ./backend
COPY web ./web
COPY pipeline ./pipeline
EXPOSE 8000
CMD ["uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
