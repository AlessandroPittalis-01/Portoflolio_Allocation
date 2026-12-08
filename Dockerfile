# Container of the demo site (Google Cloud Run, or any host that runs containers).
# Contains NO market data and NO tokens: demo mode uses invented data. Real data come only on request of a token holder:
# either a private snapshot or, with PRM_REAL_LIVE=1, a download made by the server itself (docs/REAL_DATA_it.md).
FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
COPY config ./config
# only the sourcing stages 01-03 and 16 run from here, and only for token holders (PRM_REAL_LIVE=1)
COPY pipeline ./pipeline
RUN pip install --no-cache-dir -e .   # editable: the code finds config/ next to src/
ENV PRM_HOST=0.0.0.0 PRM_BEHIND_PROXY=1 PYTHONUNBUFFERED=1
# Cloud Run sets PORT; the server reads it.
CMD ["python", "-m", "prm.service.serve"]
