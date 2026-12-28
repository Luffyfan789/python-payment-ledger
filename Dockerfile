FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY ledger ./ledger
RUN pip install --no-cache-dir .
RUN useradd --create-home appuser
USER appuser
WORKDIR /home/appuser
EXPOSE 8000
CMD ["uvicorn", "ledger.main:app", "--host", "0.0.0.0", "--port", "8000"]
