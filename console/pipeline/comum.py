"""Caminhos, leitura de arquivos e geometria compartilhados por todas as etapas.

Só biblioteca padrão do Python 3.9+.
"""
import csv, gzip, io, json, lzma, math, os, zipfile
from datetime import datetime, timedelta, timezone

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))          # console/
LAKE = os.environ.get("MC_LAKE") or os.path.join(RAIZ, "lake")     # rodar.py aponta para lake/linhas/<linha>
BRUTO, PRATA, OURO = (os.path.join(LAKE, c) for c in ("bruto", "prata", "ouro"))
APP = os.path.join(RAIZ, "app")
SIMULADOS = os.path.join(RAIZ, "dados-simulados")
DADOS_PROJ = os.path.join(os.path.dirname(RAIZ), "pesquisa", "dados")                    # extrações nossas (ex.: Jaé no BigQuery)

# Dados da organização do evento (repo público jucmaluco/builders-day-rio, só leitura), baixados por scripts/baixar-evento.sh
# em evento/ na raiz do repo. Pode trocar por variável de ambiente.
ORG = os.environ.get("MC_DADOS_ORG") or os.path.join(os.path.dirname(RAIZ), "evento", "mobilidade")
GTFS = os.environ.get("MC_GTFS") or os.path.join(ORG, "referencias", "gtfs_schedule.zip")   # ao vivo: recorte das linhas

UTC = timezone.utc
RIO = timezone(timedelta(hours=-3))

COLUNAS_EVENTOS = ["id_evento", "detectado_em", "tipo", "servico", "id_veiculo", "stop_id",
                   "descricao", "evidencia", "confianca", "modelo_detector"]
COLUNAS_DECISOES = ["id_evento", "avaliado_em", "modelo_triagem", "confianca_triagem", "recomendacao",
                    "texto_sugerido", "justificativa", "decisao_humana", "operador", "decidido_em", "texto_final"]


def pasta(*p):
    os.makedirs(os.path.join(*p), exist_ok=True)
    return os.path.join(*p)


def abre(caminho):
    if caminho.endswith(".gz"):
        return io.TextIOWrapper(gzip.open(caminho), "utf-8")
    if caminho.endswith(".xz"):
        return io.TextIOWrapper(lzma.open(caminho), "utf-8")
    return open(caminho, encoding="utf-8")


def le_csv(caminho):
    with abre(caminho) as f:
        return list(csv.DictReader(f))


def grava_csv(caminho, linhas, colunas=None):
    colunas = colunas or (list(linhas[0].keys()) if linhas else [])
    with open(caminho, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=colunas, extrasaction="ignore")
        w.writeheader()
        w.writerows(linhas)


def grava_json(caminho, obj):
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def le_json(caminho):
    with open(caminho, encoding="utf-8") as f:
        return json.load(f)


def gtfs_linhas(nome):
    with zipfile.ZipFile(GTFS) as z, z.open(nome) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, "utf-8-sig"))


# ---------- tempo ----------
def ts(iso):
    """'2026-11-21T13:04:32Z' -> epoch em segundos."""
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def iso(t):
    return datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def hora_rio(t):
    return datetime.fromtimestamp(t, RIO).strftime("%H:%M")


def proximo_minuto(t):
    """Um dado gerado em t só está disponível depois que o minuto dele fecha (regra da trilha)."""
    return (math.floor(t / 60) + 1) * 60


# ---------- geometria (aproximação plana, suficiente dentro do município) ----------
LAT0 = -22.9
KX = 111320 * math.cos(math.radians(LAT0))
KY = 110540


def xy(lat, lon):
    return lon * KX, lat * KY


def dist_m(lat1, lon1, lat2, lon2):
    return math.hypot((lon1 - lon2) * KX, (lat1 - lat2) * KY)


class Tracado:
    """Polilinha de um shape do GTFS com projeção de pontos (distância e progresso em metros)."""

    def __init__(self, pontos):                       # [(lat, lon), ...] em ordem
        self.pts = pontos
        self.xy = [xy(a, b) for a, b in pontos]
        self.acum = [0.0]
        for (x1, y1), (x2, y2) in zip(self.xy, self.xy[1:]):
            self.acum.append(self.acum[-1] + math.hypot(x2 - x1, y2 - y1))

        self._grade = None

    @property
    def comprimento(self):
        return self.acum[-1]

    def _segmento(self, i, px, py):
        (x1, y1), (x2, y2) = self.xy[i], self.xy[i + 1]
        dx, dy = x2 - x1, y2 - y1
        L2 = dx * dx + dy * dy
        u = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / L2))
        return math.hypot(px - (x1 + u * dx), py - (y1 + u * dy)), self.acum[i] + u * math.sqrt(L2)

    def projeta(self, lat, lon):
        px, py = xy(lat, lon)
        melhor = (float("inf"), 0.0)
        for i in range(len(self.xy) - 1):
            r = self._segmento(i, px, py)
            if r[0] < melhor[0]:
                melhor = r
        return melhor                                  # (distância ao traçado, progresso ao longo dele)

    CELULA_M = 300

    def projeta_perto(self, lat, lon, raio=300):
        """Como projeta, mas só olha os segmentos das células vizinhas (índice em grade de 300 m): rápido para
        as milhares de posições por volta. Mais longe que *raio*: (inf, None)."""
        C = self.CELULA_M
        if self._grade is None:
            self._grade = {}
            for i in range(len(self.xy) - 1):
                (x1, y1), (x2, y2) = self.xy[i], self.xy[i + 1]
                for cx in range(int(min(x1, x2) // C), int(max(x1, x2) // C) + 1):
                    for cy in range(int(min(y1, y2) // C), int(max(y1, y2) // C) + 1):
                        self._grade.setdefault((cx, cy), []).append(i)
        px, py = xy(lat, lon)
        cx, cy = int(px // C), int(py // C)
        alcance = int(raio // C) + 1
        melhor = (float("inf"), None)
        for i in {i for dx in range(-alcance, alcance + 1) for dy in range(-alcance, alcance + 1)
                  for i in self._grade.get((cx + dx, cy + dy), ())}:
            r = self._segmento(i, px, py)
            if r[0] < melhor[0]:
                melhor = r
        return melhor if melhor[0] <= raio else (float("inf"), None)
