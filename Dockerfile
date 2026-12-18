# The API, CPU only. The embedding model is not baked in: it is mounted read-only from the
# host's Hugging Face cache, so the image stays small and the model is never downloaded twice.
FROM python:3.12-slim

WORKDIR /app
# CPU build of PyTorch first: the default wheel brings GPU libraries of several GB.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
COPY pyproject.toml ./
COPY lawsearch ./lawsearch
RUN pip install --no-cache-dir ".[embed,api]"

# Not root: a hole in the app should not give root in the container.
RUN useradd --create-home app
USER app
ENV HF_HOME=/models HF_HUB_OFFLINE=1 PYTHONUNBUFFERED=1
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"
CMD ["uvicorn", "lawsearch.api:app", "--host", "0.0.0.0", "--port", "8000"]
