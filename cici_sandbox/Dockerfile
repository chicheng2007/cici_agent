FROM python:3.12-slim
WORKDIR /sandbox
COPY worker.py limits.py process.py /sandbox/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1 HOME=/tmp
USER 65534:65534
ENTRYPOINT ["/usr/local/bin/python", "-u", "/sandbox/worker.py"]
