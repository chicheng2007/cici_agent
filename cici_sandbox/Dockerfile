FROM python:3.12-slim
WORKDIR /sandbox/v3
COPY worker.py limits.py process.py filenames.py isolation.py /sandbox/v3/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1 HOME=/tmp
ENTRYPOINT ["/usr/local/bin/python", "-u", "/sandbox/v3/worker.py"]
