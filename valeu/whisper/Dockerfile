# Transcrição local do Valeu (faster-whisper, open source). Dependências fixas: av<14 por compatibilidade com 1.1.1.
FROM python:3.12-slim
RUN pip install --no-cache-dir --root-user-action=ignore faster-whisper==1.1.1 "av<14" requests
WORKDIR /srv
COPY server.py .
CMD ["python", "server.py"]
