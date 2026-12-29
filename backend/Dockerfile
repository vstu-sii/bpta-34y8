FROM python:3.13-slim
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend backend
COPY migrations migrations
COPY database/schema.sql database/
COPY api/openapi.yaml api/
USER 65534
CMD ["python","-m","uvicorn","backend.main:app","--host","0.0.0.0","--no-access-log"]
