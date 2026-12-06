"""API pública do app do passageiro (PWA em /passageiro/): só leitura, sem login, sem dado pessoal.
Rotas em /api/publico/* (o middleware do app força a fonte ao vivo). Nunca sai daqui contato, telefone, relato,
usuário, operador ou token: os avisos passam por `filtrar_avisos`, que copia só os campos públicos.

  GET /api/publico/linhas                          linha, nome, cor e destino de cada sentido
  GET /api/publico/linha/{linha}                   traçados (GeoJSON simplificado) e pontos por sentido
  GET /api/publico/pontos/perto?lat=&lon=[&raio=]  pontos das linhas atendidas num raio (600 m), com a distância
  GET /api/publico/previsao?ponto=&linha=          próximos ônibus no ponto (mesma regra de /api/bot/previsao)
  GET /api/publico/onibus/{linha}                  onde estão agora os ônibus em viagem da linha
  GET /api/publico/avisos[?linha=]                 avisos publicados pelo operador nas últimas 2 h

Linhas: as do coletor contínuo (tabela linhas do schema vivo) saem do banco, como sempre; qualquer outra linha do GTFS
sai de backend/sob_demanda.py, que consulta a SMTR na hora com cache por minuto (campo "continua" em /linhas diz qual é).

A lógica fica em funções puras (validar_*, calcular_previsao, filtrar_avisos, onibus_atuais, pontos_por_sentido),
testadas sem banco em qa/test_publico.py. O SQL fica só nas rotas, sempre com parâmetros.
"""
import math, re
from collections import defaultdict
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Response

from backend import sob_demanda

router = APIRouter(prefix="/api/publico")

_conexao = None

CACHE = "public, max-age=30"
VEL_PADRAO_KMH = 15.0
JANELA_AVISOS_S = 2 * 3600
ATRASADO_MIN = 5            # dado com mais de 5 min: o app avisa "dado atrasado"
RECENTE_S = 180             # ônibus sem posição há mais de 3 min não conta


demanda = sob_demanda.Demanda()


def configurar(conexao, carregar_catalogo=True):
    """Recebe do app o gerenciador de conexão (já no schema da fonte da requisição). Evita import circular.
    Começa a ler o catálogo do GTFS em segundo plano (uns segundos), para a primeira lista de linhas já sair completa."""
    global _conexao
    _conexao = conexao
    if carregar_catalogo:
        demanda.carregar_em_segundo_plano()


# ---------------------------------------------------------------- validação
RE_LINHA = re.compile(r"^[A-Z0-9]{1,8}(-[A-Z0-9]{1,3})?$")
RE_PONTO = re.compile(r"^[A-Za-z0-9_.\-]{1,40}$")


def validar_linha(v):
    s = v.strip().upper() if isinstance(v, str) else ""
    if not RE_LINHA.match(s):
        raise ValueError("linha inválida")
    return s


def validar_ponto(v):
    s = v.strip() if isinstance(v, str) else ""
    if not RE_PONTO.match(s):
        raise ValueError("ponto inválido")
    return s


def validar_coord(lat, lon):
    try:
        la, lo = float(lat), float(lon)
    except (TypeError, ValueError):
        raise ValueError("lat e lon devem ser números")
    if not (math.isfinite(la) and math.isfinite(lo) and -90 <= la <= 90 and -180 <= lo <= 180):
        raise ValueError("lat e lon fora do intervalo")
    return la, lo


def validar_raio(v):
    if v in (None, ""):
        return 600
    try:
        r = float(v)
    except (TypeError, ValueError):
        raise ValueError("raio deve ser número (metros)")
    if not math.isfinite(r):
        raise ValueError("raio inválido")
    return int(min(1500, max(100, r)))


def _ou_400(f, *a):
    try:
        return f(*a)
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---------------------------------------------------------------- funções puras
def distancia_m(lat1, lon1, lat2, lon2):
    """Haversine em metros."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371008.8 * math.asin(math.sqrt(a))


def velocidade_efetiva(v):
    """Velocidade média das viagens recentes, limitada a 8–30 km/h (sem dado: 15)."""
    return min(30.0, max(8.0, float(v if v is not None else VEL_PADRAO_KMH)))


def _epoch(d):
    return int(d.timestamp()) if d else None


def calcular_previsao(alvo, regs, ult, vel_kmh, agora):
    """Próximos ônibus a caminho do ponto: a mesma regra de /api/bot/previsao (app.py), sem o estado de um veículo.
    alvo: traçados que passam no ponto [{shape_id, pct, comprimento_m, destino, sentido}]
    regs: estado_minuto dos últimos 15 min da linha [{id_veiculo, minuto, estado, shape_id, pct}]
    ult: último minuto carregado da linha. Previsão = distância pelo traçado / velocidade, descontada a idade do dado."""
    if not ult:
        return {"dado_de": None, "idade_min": None, "atrasado": True, "velocidade_kmh": None, "proximos": []}
    vel = velocidade_efetiva(vel_kmh)
    idade_min = max(0.0, (agora - ult).total_seconds() / 60)
    por_shape = {a["shape_id"]: a for a in alvo}
    trilhas = {}
    for r in sorted(regs, key=lambda r: r["minuto"]):
        trilhas.setdefault(r["id_veiculo"], []).append(r)
    proximos = []
    for vid, tr in trilhas.items():
        u = tr[-1]
        recente = (ult - u["minuto"]).total_seconds() <= RECENTE_S and u["estado"] != "sem_sinal"
        a = por_shape.get(u["shape_id"]) if recente and u["estado"] == "em_viagem" and u["pct"] is not None else None
        if not a:
            continue
        falta = (a["pct"] - u["pct"]) * a["comprimento_m"]
        # quem anda para trás no mesmo traçado está no sentido contrário: não vem para o ponto
        antes = [x for x in tr[-5:-1] if x["shape_id"] == u["shape_id"] and x["pct"] is not None]
        recuando = bool(antes) and (u["pct"] - antes[0]["pct"]) * a["comprimento_m"] < -60
        if falta > 40 and not recuando:
            proximos.append({"id_veiculo": vid, "dist_m": round(falta), "destino": a["destino"], "sentido": a["sentido"],
                             "eta_min": max(0, round(falta / (vel * 1000 / 60) - idade_min))})
    proximos.sort(key=lambda x: x["dist_m"])
    return {"dado_de": _epoch(ult), "idade_min": round(idade_min, 1), "atrasado": idade_min > ATRASADO_MIN,
            "velocidade_kmh": round(vel, 1), "proximos": proximos[:3]}


CAMPOS_AVISO = ("id", "linha", "sentido", "destino", "stop_id", "ponto", "texto", "publicado_em")
RE_TELEFONE = re.compile(r"\+?\(?\d[\d\s().\-]{6,}\d")


def _sem_telefone(texto):
    def troca(mt):
        return "[telefone removido]" if sum(ch.isdigit() for ch in mt.group(0)) >= 8 else mt.group(0)
    return RE_TELEFONE.sub(troca, texto)


def filtrar_avisos(rows, agora):
    """Só avisos publicados (aceitou/ajustou, com texto, tipo não proibido, sem dado sensível) das últimas 2 h,
    com os campos públicos copiados um a um (contatos, operador e relatos ficam de fora). Mais novo primeiro."""
    limite = agora.timestamp() - JANELA_AVISOS_S
    out = []
    for r in rows:
        texto = (r.get("texto") or "").strip()
        if not texto or r.get("decisao_humana") not in ("aceitou", "ajustou") or r.get("aviso_publico") == "proibido" \
                or r.get("dado_sensivel") or (r.get("publicado_em") or 0) < limite:
            continue
        x = {"id": r.get("id_evento"), "linha": r.get("linha"), "sentido": r.get("sentido"), "destino": r.get("destino"),
             "stop_id": r.get("stop_id"), "ponto": r.get("ponto"), "texto": _sem_telefone(texto),
             "publicado_em": r.get("publicado_em")}
        out.append({k: x[k] for k in CAMPOS_AVISO})
    out.sort(key=lambda x: -x["publicado_em"])
    return out


def onibus_atuais(regs, ult, agora):
    """Última posição de cada ônibus em viagem, se for dos últimos 3 min antes do último minuto carregado."""
    if not ult:
        return {"dado_de": None, "idade_min": None, "atrasado": True, "onibus": []}
    ultimo = {}
    for r in regs:
        if r["id_veiculo"] not in ultimo or r["minuto"] > ultimo[r["id_veiculo"]]["minuto"]:
            ultimo[r["id_veiculo"]] = r
    out = []
    for vid in sorted(ultimo):
        r = ultimo[vid]
        if r["estado"] != "em_viagem" or r["lat"] is None or r["lon"] is None or (ult - r["minuto"]).total_seconds() > RECENTE_S:
            continue
        out.append({"id": vid, "lat": round(r["lat"], 5), "lon": round(r["lon"], 5), "sentido": r.get("sentido"),
                    "destino": r.get("destino"), "idade_min": round(max(0.0, (agora - r["minuto"]).total_seconds() / 60), 1)})
    idade = max(0.0, (agora - ult).total_seconds() / 60)
    return {"dado_de": _epoch(ult), "idade_min": round(idade, 1), "atrasado": idade > ATRASADO_MIN, "onibus": out}


def pontos_por_sentido(rows):
    """Pontos de cada sentido na ordem do trajeto, sem repetir o ponto que aparece em mais de um traçado."""
    out = {}
    for r in sorted(rows, key=lambda r: (r["sentido"], r["shape_id"], r["seq"])):
        lst = out.setdefault(r["sentido"], [])
        if any(p["stop_id"] == r["stop_id"] for p in lst):
            continue
        lst.append({"stop_id": r["stop_id"], "nome": r["nome"], "lat": round(r["lat"], 6), "lon": round(r["lon"], 6)})
    return out


# ---------------------------------------------------------------- rotas (SQL sempre com parâmetros, nunca concatenado)
def _q(sql, params=()):
    with _conexao() as c:
        return c.execute(sql, params).fetchall()


def _agora():
    return datetime.now(timezone.utc)


def _continua(linha):
    """A linha está no coletor contínuo (schema vivo)? As outras são servidas sob demanda."""
    return bool(_q("SELECT 1 AS ok FROM linhas WHERE linha = %s", (linha,)))


def _sob_demanda(linha):
    """Linha fora do coletor: precisa existir no catálogo do GTFS."""
    if not demanda.linha(linha):
        raise HTTPException(404, "linha não encontrada")


def linhas_do_catalogo(cat, ja):
    """Linhas do GTFS que não estão no coletor, no mesmo formato de /linhas (sentidos sem repetir destino)."""
    out = []
    for ln, l in (cat or {}).get("linhas", {}).items():
        if ln in ja:
            continue
        sent = sorted({(t["sentido"], t["destino"]) for t in l["tracados"].values()})
        out.append({"linha": ln, "nome": l["nome"], "cor": l["cor"], "continua": False,
                    "sentidos": [{"sentido": a, "destino": b} for a, b in sent]})
    return out


def _ordem_linha(ln):
    """Ordena 100 antes de 1000 e SP805 perto de 805: número primeiro, prefixo depois."""
    m = re.match(r"^([A-Z]*)(\d*)(.*)$", ln)
    return (int(m.group(2)) if m.group(2) else 10 ** 6, m.group(1), m.group(3), ln)


def pontos_perto_catalogo(cat, la, lo, raio):
    """Pontos do GTFS a até *raio* metros, com as linhas e sentidos que passam neles (para as linhas sob demanda)."""
    if not cat:
        return []
    if "por_ponto" not in cat:                                   # índice ponto -> linhas, montado uma vez
        idx = defaultdict(set)
        for ln, l in cat["linhas"].items():
            for sid, t in l["tracados"].items():
                for stop, _ in cat["seq"].get(sid, ()):
                    idx[stop].add((ln, t["sentido"], t["destino"]))
        cat["por_ponto"] = idx
    dlat = raio / 111000
    out = []
    for stop, (nome, a, b) in cat["pontos"].items():
        if abs(a - la) > dlat or abs(b - lo) > dlat * 1.1:
            continue
        d = distancia_m(la, lo, a, b)
        if d <= raio:
            out.append({"stop_id": stop, "nome": nome, "lat": a, "lon": b, "dist_m": d,
                        "linhas": [{"linha": x, "sentido": y, "destino": z} for x, y, z in cat["por_ponto"].get(stop, ())]})
    return out


@router.get("/linhas")
def linhas(response: Response):
    response.headers["Cache-Control"] = CACHE
    rows = _q("""SELECT l.linha, l.nome, l.cor, true AS continua,
                        coalesce((SELECT json_agg(json_build_object('sentido', s.sentido, 'destino', s.destino) ORDER BY s.sentido)
                                  FROM (SELECT DISTINCT t.sentido, t.destino FROM tracados t WHERE t.linha = l.linha) s), '[]') AS sentidos
                 FROM linhas l ORDER BY l.linha""")
    todas = list(rows) + linhas_do_catalogo(demanda.carregar(), {r["linha"] for r in rows})
    return sorted(todas, key=lambda r: _ordem_linha(r["linha"]))


@router.get("/linha/{linha}")
def linha(linha: str, response: Response):
    ln = _ou_400(validar_linha, linha)
    cab = _q("SELECT linha, nome, cor FROM linhas WHERE linha = %s", (ln,))
    if not cab:
        return _linha_sob_demanda(ln, response)
    feats = _q("""SELECT shape_id, sentido, destino, round(comprimento_m) AS comprimento_m,
                         ST_AsGeoJSON(ST_SimplifyPreserveTopology(geom, 0.00005), 5)::json AS geom
                  FROM tracados WHERE linha = %s ORDER BY sentido, shape_id""", (ln,))
    pts = _q("""SELECT t.sentido, lp.shape_id, lp.seq, lp.stop_id, p.nome, ST_Y(p.geom) AS lat, ST_X(p.geom) AS lon
                FROM linha_pontos lp JOIN tracados t USING (shape_id) JOIN pontos p USING (stop_id)
                WHERE lp.linha = %s ORDER BY t.sentido, lp.shape_id, lp.seq""", (ln,))
    response.headers["Cache-Control"] = CACHE
    return {**cab[0], "continua": True,
            "tracados": {"type": "FeatureCollection", "features": [
                {"type": "Feature", "geometry": f.pop("geom"), "properties": f} for f in feats]},
            "pontos": pontos_por_sentido(pts)}


def _linha_sob_demanda(ln, response):
    _sob_demanda(ln)
    l, des = demanda.linha(ln), demanda.desenhos(ln)
    demanda.registrar("linha", ln)
    feats = [{"type": "Feature",
              "geometry": {"type": "LineString", "coordinates": [[round(b, 5), round(a, 5)] for a, b in des[sid].pts]},
              "properties": {"shape_id": sid, "sentido": t["sentido"], "destino": t["destino"],
                             "comprimento_m": round(des[sid].comprimento)}}
             for sid, t in sorted(l["tracados"].items(), key=lambda x: (x[1]["sentido"], x[0])) if sid in des]
    response.headers["Cache-Control"] = "public, max-age=3600"
    return {"linha": ln, "nome": l["nome"], "cor": l["cor"], "continua": False,
            "tracados": {"type": "FeatureCollection", "features": feats},
            "pontos": pontos_por_sentido(demanda.pontos_da_linha(ln))}


@router.get("/pontos/perto")
def pontos_perto(response: Response, lat: str = "", lon: str = "", raio: str = ""):
    la, lo = _ou_400(validar_coord, lat, lon)
    r = _ou_400(validar_raio, raio)
    rows = _q("""SELECT p.stop_id, p.nome, ST_Y(p.geom) AS lat, ST_X(p.geom) AS lon,
                        ST_Distance(p.geom::geography, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography) AS dist_m,
                        json_agg(DISTINCT jsonb_build_object('linha', lp.linha, 'sentido', t.sentido, 'destino', t.destino)) AS linhas
                 FROM pontos p JOIN linha_pontos lp USING (stop_id) JOIN tracados t ON t.shape_id = lp.shape_id
                 WHERE ST_DWithin(p.geom::geography, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, %s)
                 GROUP BY p.stop_id, p.nome, p.geom ORDER BY dist_m LIMIT 30""", (lo, la, lo, la, r))
    por = {x["stop_id"]: x for x in rows}
    for x in pontos_perto_catalogo(demanda.carregar(), la, lo, r):         # as linhas sob demanda nos mesmos pontos
        y = por.setdefault(x["stop_id"], {**x, "linhas": []})
        y["linhas"] = list(y["linhas"] or []) + x["linhas"]
    out = sorted(por.values(), key=lambda x: x["dist_m"])[:30]
    for x in out:
        x["dist_m"] = round(x["dist_m"])
        vistos, ls = set(), []
        for y in sorted(x["linhas"] or [], key=lambda y: (_ordem_linha(y["linha"]), y["sentido"] or "", y["destino"] or "")):
            k = (y["linha"], y["sentido"], y["destino"])
            if k not in vistos:
                vistos.add(k)
                ls.append(y)
        x["linhas"] = ls
    response.headers["Cache-Control"] = CACHE
    return {"raio_m": r, "pontos": out}


@router.get("/previsao")
def previsao(response: Response, ponto: str = "", linha: str = ""):
    pt, ln = _ou_400(validar_ponto, ponto), _ou_400(validar_linha, linha)
    if not _continua(ln):
        return _previsao_sob_demanda(pt, ln, response)
    with _conexao() as c:
        alvo = c.execute("""SELECT lp.shape_id, min(lp.pct) AS pct, t.comprimento_m, t.destino, t.sentido
                            FROM linha_pontos lp JOIN tracados t USING (shape_id)
                            WHERE lp.linha = %s AND lp.stop_id = %s AND lp.pct IS NOT NULL
                            GROUP BY lp.shape_id, t.comprimento_m, t.destino, t.sentido""", (ln, pt)).fetchall()
        if not alvo:
            raise HTTPException(404, "esse ponto não é da linha")
        nome = c.execute("SELECT nome FROM pontos WHERE stop_id = %s", (pt,)).fetchone()
        ult = (c.execute("SELECT max(minuto) AS m FROM estado_minuto WHERE linha = %s", (ln,)).fetchone() or {}).get("m")
        vel, regs = None, []
        if ult:
            vel = c.execute("""SELECT avg(velocidade_kmh) AS v FROM viagens
                               WHERE linha = %s AND velocidade_kmh BETWEEN 5 AND 45 AND fim > %s - interval '90 min'""",
                            (ln, ult)).fetchone()["v"]
            regs = c.execute("""SELECT id_veiculo, minuto, estado, shape_id, pct FROM estado_minuto
                                WHERE linha = %s AND minuto > %s - interval '15 min' ORDER BY id_veiculo, minuto""",
                             (ln, ult)).fetchall()
    r = calcular_previsao(alvo, regs, ult, vel, _agora())
    response.headers["Cache-Control"] = CACHE
    return {"linha": ln, "ponto": {"stop_id": pt, "nome": nome["nome"] if nome else None}, "continua": True, **r}


def alvo_do_ponto(pontos, desenhos, stop_id):
    """Traçados da linha que passam no ponto, no formato de calcular_previsao (o primeiro registro de cada traçado)."""
    alvo = {}
    for p in pontos:
        if p["stop_id"] == stop_id and p["pct"] is not None and p["shape_id"] in desenhos and p["shape_id"] not in alvo:
            alvo[p["shape_id"]] = {"shape_id": p["shape_id"], "pct": p["pct"], "destino": p["destino"],
                                   "sentido": p["sentido"], "comprimento_m": desenhos[p["shape_id"]].comprimento}
    return list(alvo.values())


def _previsao_sob_demanda(pt, ln, response):
    _sob_demanda(ln)
    pts = demanda.pontos_da_linha(ln)
    alvo = alvo_do_ponto(pts, demanda.desenhos(ln), pt)
    if not alvo:
        raise HTTPException(404, "esse ponto não é da linha")
    demanda.registrar("previsao", ln, pt)
    regs, ult, vel = demanda.estado(ln)
    r = calcular_previsao(alvo, regs, ult, vel, _agora())
    response.headers["Cache-Control"] = CACHE
    nome = next((p["nome"] for p in pts if p["stop_id"] == pt), None)
    return {"linha": ln, "ponto": {"stop_id": pt, "nome": nome}, "continua": False, **r}


@router.get("/onibus/{linha}")
def onibus(linha: str, response: Response):
    ln = _ou_400(validar_linha, linha)
    response.headers["Cache-Control"] = CACHE
    if not _continua(ln):
        _sob_demanda(ln)
        regs, ult, _ = demanda.estado(ln)
        return {"linha": ln, "continua": False, **onibus_atuais(regs, ult, _agora())}
    with _conexao() as c:
        ult = (c.execute("SELECT max(minuto) AS m FROM estado_minuto WHERE linha = %s", (ln,)).fetchone() or {}).get("m")
        regs = c.execute("""SELECT DISTINCT ON (e.id_veiculo) e.id_veiculo, e.minuto, e.estado, e.sentido, e.lat, e.lon, t.destino
                            FROM estado_minuto e LEFT JOIN tracados t ON t.shape_id = e.shape_id
                            WHERE e.linha = %s AND e.minuto > %s - interval '4 min' AND e.estado <> 'sem_sinal'
                            ORDER BY e.id_veiculo, e.minuto DESC""", (ln, ult)).fetchall() if ult else []
    return {"linha": ln, "continua": True, **onibus_atuais(regs, ult, _agora())}


@router.get("/avisos")
def avisos(response: Response, linha: str = ""):
    ln = _ou_400(validar_linha, linha) if linha else ""
    rows = _q("""SELECT d.id_evento, e.linha, e.sentido, e.destino, e.stop_id, p.nome AS ponto, d.texto_final AS texto,
                        extract(epoch FROM d.gravado_em)::bigint AS publicado_em, d.decisao_humana, t.aviso_publico, e.dado_sensivel
                 FROM decisoes d JOIN eventos e USING (id_evento) JOIN alerta_tipos t ON t.tipo = e.tipo
                 LEFT JOIN pontos p ON p.stop_id = e.stop_id
                 WHERE d.texto_final IS NOT NULL AND d.decisao_humana IN ('aceitou', 'ajustou') AND t.aviso_publico <> 'proibido'
                   AND NOT e.dado_sensivel AND d.gravado_em > now() - interval '2 hours'
                   AND (%s::text = '' OR e.linha = %s)
                 ORDER BY d.gravado_em DESC LIMIT 50""", (ln, ln))
    response.headers["Cache-Control"] = CACHE
    return filtrar_avisos(rows, _agora())
