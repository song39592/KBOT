FROM python:3.12-slim AS base
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
FROM base AS knowledge
ENV OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 TOKENIZERS_PARALLELISM=false
COPY requirements-notes-lab.txt .
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu "torch>=2.6,<2.10" \
    && pip install --no-cache-dir -r requirements-notes-lab.txt
COPY . .
CMD ["python", "-m", "knowledge_service.run"]

FROM base AS runtime
COPY . .
CMD ["python", "-m", "student_app.run"]

