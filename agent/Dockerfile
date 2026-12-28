# Build context is the repo root (see docker-compose.yml: context: ., dockerfile: agent/Dockerfile)
# because this image needs the sibling ml_service/ package as a local dependency.
FROM python:3.11-slim

WORKDIR /app

COPY ml_service/ ./ml_service/
COPY agent/ ./agent/

RUN pip install --no-cache-dir -e "./ml_service[local]" && \
    pip install --no-cache-dir fastapi uvicorn pydantic httpx langgraph langchain-core && \
    pip install --no-cache-dir -e ./agent

WORKDIR /app/agent

EXPOSE 8100
CMD ["uvicorn", "acutrader_agent.main:app", "--host", "0.0.0.0", "--port", "8100"]
