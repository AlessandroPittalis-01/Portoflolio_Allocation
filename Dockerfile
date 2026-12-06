# Container of the demo site (Google Cloud Run, or any host that runs containers).
# Contains NO market data and NO tokens: demo mode uses invented data. Real data are added only through
# a private snapshot (see docs/DEPLOY_CLOUD_RUN_it.md) and always need tokens.
FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
COPY config ./config
RUN pip install --no-cache-dir -e .   # editable: the code finds config/ next to src/
ENV PRM_HOST=0.0.0.0 PRM_BEHIND_PROXY=1 PYTHONUNBUFFERED=1
# Cloud Run sets PORT; the server reads it.
CMD ["python", "-m", "prm.service.serve"]
