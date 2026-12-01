"""Camadas de contexto da cidade: o que acontece em volta da frota e ajuda a explicar um alerta.

Camada ativa: chuva, dos 33 pluviômetros do Alerta Rio (leitura a cada 5 min, pública).
  coletar_chuva()        baixa a leitura atual de todas as estações
  gravar_chuva(con, xs)  acumula em public.contexto_chuva (uma linha por estação e leitura)
  janela_chuva(con, ...) leituras de uma janela, para o lake da linha (bruto/contexto.json)
  chuva_em(ctx, ...)     a leitura da estação mais próxima de um lugar, num instante

Camada nova (estágio da cidade, ocorrências na via) entra do mesmo jeito: uma função que coleta, uma tabela que
acumula e uma chave em bruto/contexto.json. O registro fica em crivo.CAMADAS.

Intensidade (escala do Alerta Rio, em mm/h): fraca até 5, moderada até 25, forte até 50, muito forte acima.
A taxa usada é a maior entre o acumulado de 1 h e o de 15 min levado a hora (pancada curta também conta).
"""
import json, os, urllib.request
from datetime import datetime
from comum import BRUTO, dist_m, le_json

URL_CHUVA = os.environ.get("MC_URL_CHUVA", "https://websempre.rio.rj.gov.br/json/chuvas")
RAIO_ESTACAO_M = 5000          # além disso a estação não fala pelo lugar
VALIDADE_S = 25 * 60           # leitura mais antiga que isso não entra no alerta
NIVEIS = ["sem_chuva", "fraca", "moderada", "forte", "muito_forte"]
ROTULO = {"sem_chuva": "sem chuva", "fraca": "chuva fraca", "moderada": "chuva moderada", "forte": "chuva forte",
          "muito_forte": "chuva muito forte"}


def taxa_mm_h(m15, h01):
    return round(max(float(h01 or 0), 4 * float(m15 or 0)), 1)


def nivel(mm_h):
    return "sem_chuva" if mm_h < 0.2 else "fraca" if mm_h < 5 else "moderada" if mm_h <= 25 else "forte" if mm_h <= 50 else "muito_forte"


def forte(n):
    return NIVEIS.index(n) >= NIVEIS.index("forte")


def coletar_chuva(timeout=20):
    req = urllib.request.Request(URL_CHUVA, headers={"User-Agent": "monitor-colaborativo/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        objs = json.loads(r.read().decode("utf-8")).get("objects", [])
    out = []
    for o in objs:
        d, loc = o.get("data") or {}, o.get("location") or []
        if len(loc) != 2 or not o.get("read_at"):
            continue
        out.append({"estacao": o["name"], "lido_em": int(datetime.fromisoformat(o["read_at"]).timestamp()),
                    "lat": float(loc[0]), "lon": float(loc[1]),
                    **{k: float(d.get(k) or 0) for k in ("m05", "m15", "h01", "h04", "h24", "h96")}})
    return out


def gravar_chuva(con, leituras):
    with con.cursor() as cur:
        cur.executemany("""INSERT INTO public.contexto_chuva (estacao, lido_em, geom, m05, m15, h01, h04, h24, h96)
                           VALUES (%s, to_timestamp(%s), ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s, %s, %s, %s, %s, %s)
                           ON CONFLICT (estacao, lido_em) DO NOTHING""",
                        [(x["estacao"], x["lido_em"], x["lon"], x["lat"], x["m05"], x["m15"], x["h01"], x["h04"], x["h24"], x["h96"])
                         for x in leituras])


def janela_chuva(con, ini, fim):
    rs = con.execute("""SELECT estacao, extract(epoch FROM lido_em)::bigint, ST_Y(geom), ST_X(geom), m05, m15, h01, h04, h24, h96
                        FROM public.contexto_chuva WHERE lido_em >= to_timestamp(%s) AND lido_em <= to_timestamp(%s)
                        ORDER BY lido_em""", (ini - VALIDADE_S, fim)).fetchall()
    return [dict(zip(("estacao", "lido_em", "lat", "lon", "m05", "m15", "h01", "h04", "h24", "h96"), r)) for r in rs]


def carregar():
    """Contexto da linha no lake (bruto/contexto.json). Sem arquivo, sem contexto: as regras seguem sem ele."""
    arq = os.path.join(BRUTO, "contexto.json")
    return le_json(arq) if os.path.exists(arq) else {}


def chuva_em(ctx, lat, lon, t):
    """Leitura da estação mais próxima de (lat, lon), a mais recente até t. None sem estação perto ou sem leitura válida."""
    if lat is None or lon is None:
        return None
    perto = {}
    for x in ctx.get("chuva") or []:
        if x["lido_em"] > t or t - x["lido_em"] > VALIDADE_S:
            continue
        d = dist_m(lat, lon, x["lat"], x["lon"])
        if d <= RAIO_ESTACAO_M and (x["estacao"] not in perto or x["lido_em"] > perto[x["estacao"]][1]["lido_em"]):
            perto[x["estacao"]] = (d, x)
    if not perto:
        return None
    d, x = min(perto.values(), key=lambda p: p[0])
    mm = taxa_mm_h(x["m15"], x["h01"])
    return {"estacao": x["estacao"], "dist_m": round(d), "lido_em": x["lido_em"], "mm_15min": x["m15"], "mm_1h": x["h01"],
            "mm_24h": x["h24"], "mm_h": mm, "nivel": nivel(mm)}


def anotar(evento, ctx):
    """Contexto do alerta: o que as camadas de contexto dizem do lugar e da hora dele."""
    c = {}
    ch = chuva_em(ctx, evento.get("lat"), evento.get("lon"), evento["detectado_em"])
    if ch:
        c["chuva"] = ch
    return c


def frase_chuva(ch):
    return f"{ROTULO[ch['nivel']]} na região ({ch['estacao']}, {ch['mm_h']:.0f} mm/h)".replace(".", ",")
