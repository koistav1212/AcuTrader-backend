# NOTE: app.py's /predict route currently fails at startup — it imports forecasting.ensemble,
# strategy, and market_data, none of which exist in this repo (pre-existing breakage, not
# introduced by this change). This image builds and the process starts; /predict is broken
# until that forecasting code is restored. The agent/ service does NOT depend on this container
# — it imports news/sentiment.py and news/impact.py directly as a library.
FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
