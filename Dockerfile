FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv/sgsi
COPY requirements.txt .
RUN --mount=type=secret,id=pip_ca \
    if [ -s /run/secrets/pip_ca ]; then export PIP_CERT=/run/secrets/pip_ca; fi && \
    python -m pip install --no-cache-dir -r requirements.txt && \
    groupadd -r sgsi && useradd -r -g sgsi sgsi
COPY app/ ./app/
RUN mkdir -p /appdata /backups && chown -R sgsi:sgsi /appdata /backups /srv/sgsi
USER sgsi
EXPOSE 8000
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000","--workers","1"]
