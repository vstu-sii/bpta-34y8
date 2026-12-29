FROM python:3.13-slim
WORKDIR /app
COPY ml/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && mkdir /jobs && chown 65534 /jobs && chmod 700 /jobs
COPY api/openapi.yaml api/
COPY ml ml
COPY backend/routers backend/routers
COPY backend/observability.py backend/
USER 65534
CMD ["python","-m","uvicorn","backend.routers.ai:app","--host","0.0.0.0","--no-access-log"]
