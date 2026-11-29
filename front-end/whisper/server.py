"""Transcrição local (faster-whisper, open source) para o MOBI.

POST /transcribe  (corpo = bytes do áudio, ex. ogg/opus do WhatsApp)  →  {"text": "..."}
GET  /health      →  {"ok": true, "model": "small"}

Variáveis: WHISPER_MODEL (tiny|base|small|medium, padrão small), WHISPER_PORT (3200), WHISPER_THREADS (2).
Escuta só em 127.0.0.1: só o bot no mesmo servidor usa.
"""
import io
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from faster_whisper import WhisperModel

MODEL = os.environ.get("WHISPER_MODEL", "small")
PORT = int(os.environ.get("WHISPER_PORT", "3200"))
HOST = os.environ.get("WHISPER_HOST", "127.0.0.1")  # no Docker: 0.0.0.0 (só a rede interna do Valeu enxerga)
THREADS = int(os.environ.get("WHISPER_THREADS", "2"))
MAX_BYTES = 8 * 1024 * 1024  # ~8 MB: áudio de WhatsApp de vários minutos

print(f"[whisper] carregando modelo {MODEL} (int8, {THREADS} threads)…", flush=True)
model = WhisperModel(MODEL, device="cpu", compute_type="int8", cpu_threads=THREADS)
lock = threading.Lock()  # uma transcrição por vez: protege CPU/RAM do servidor
print(f"[whisper] pronto em http://{HOST}:{PORT}", flush=True)


class Handler(BaseHTTPRequestHandler):
    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            return self._json(200, {"ok": True, "model": MODEL})
        self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/transcribe":
            return self._json(404, {"error": "not found"})
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_BYTES:
            return self._json(400, {"error": "áudio vazio ou grande demais"})
        audio = io.BytesIO(self.rfile.read(n))
        # vocabulário do contexto (linhas, paradas): melhora nomes próprios do Rio
        from urllib.parse import unquote
        dica = unquote(self.headers.get("X-Prompt") or "")[:800] or None
        t0 = time.time()
        try:
            with lock:
                segments, info = model.transcribe(audio, language="pt", beam_size=1, vad_filter=True, initial_prompt=dica)
                text = " ".join(s.text.strip() for s in segments).strip()
        except Exception as e:  # áudio corrompido etc.
            return self._json(422, {"error": str(e)})
        print(f"[whisper] {info.duration:.1f}s de áudio em {time.time() - t0:.1f}s: {text[:80]!r}", flush=True)
        self._json(200, {"text": text, "duration": info.duration})

    def log_message(self, *args):
        pass


ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
