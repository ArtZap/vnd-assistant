FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 VND_HOST=0.0.0.0
WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install ".[postgres,gigachat,openai,ui]"

COPY db ./db
COPY app ./app
COPY data ./data

EXPOSE 7860
CMD ["python", "app/gradio_app.py"]
