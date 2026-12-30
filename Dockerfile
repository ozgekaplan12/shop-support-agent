FROM python:3.13-slim
WORKDIR /app
COPY --chmod=755 requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chmod=755 shopdesk shopdesk
COPY --chmod=755 policies policies
COPY --chmod=755 prompts prompts
COPY --chmod=755 evals evals
USER nobody
CMD ["python", "-m", "uvicorn", "shopdesk.web:app", "--host", "0.0.0.0", "--port", "8000"]
