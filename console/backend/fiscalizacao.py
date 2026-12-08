"""Fiscalização das operadoras para a Prefeitura: quilometragem, viagens completas, paradas longas em viagem e qualidade
do sinal, pelo GPS da SMTR. Rotas em /api/fiscalizacao/* (exigem login do console, como o resto de /api/).

  GET /api/fiscalizacao/resumo?linhas=           totais por operadora e linha, ranking de veículos
  GET /api/fiscalizacao/paradas?linhas=          paradas longas em viagem (para mapa e tabela)
  GET /api/fiscalizacao/veiculo/{linha}/{id}     linha do tempo de um veículo (auditoria)

É estimativa pelo GPS, não a apuração oficial do subsídio (essa é da SMTR, com o algoritmo próprio de viagens).

Regras (as constantes abaixo; a tela mostra cada uma ao lado do número):
- Minuto parado: o ônibus tem registro no minuto e (a) andou no máximo PARADO_DESLOC_M desde o minuto anterior, quando
  esse minuto também tem registro, e (b) a velocidade informada é no máximo PARADO_KMH (sem velocidade informada, vale só
  o deslocamento). Velocidade zero com deslocamento grande não é parado: um dos fornecedores manda velocidade 0.
- Minuto sem registro (sem_sinal, ou ausente da sequência) nunca é parado e interrompe a contagem: não sabemos o que o
  ônibus fez naquele minuto.
- Parada longa em viagem: PARADA_MIN ou mais minutos parados seguidos, com o ônibus em viagem (estado em_viagem) e a
  mais de TERMINAL_M de qualquer terminal da linha (início e fim de cada traçado). Garagem e fora de viagem não contam.
- Possível retenção: outros RETENCAO_OUTROS ou mais ônibus (das linhas consultadas) parados a até RETENCAO_M no mesmo
  intervalo. Sugere trânsito, obra ou ponto movimentado; não é prova de falta do motorista.
- Sem sinal: minutos sem registro entre o primeiro e o último registro do veículo na janela (antes de aparecer e depois
  de recolher não conta). É qualidade do dado, mostrada à parte.
- Km realizado: soma do km das viagens completas e parciais (avanço ao longo do traçado, pipeline/p2b_frota.py);
  fragmentos ficam de fora. Viagem completa: de antes de 10% até depois de 90% do traçado.
- Intervalo irregular: alertas de comboio (ônibus colados) e buraco (intervalo longo) do detector (pipeline/p3_detectar.py).
- Ar-condicionado e atraso: só por relatos de passageiros (feedbacks), na janela; simulados são contados à parte.
"""
import math
from collections import defaultdict

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/fiscalizacao")

PARADO_KMH = 3.0          # velocidade informada até aqui = parado
PARADO_DESLOC_M = 60.0    # andou até isso em um minuto = parado (ruído do GPS parado fica abaixo)
PARADA_MIN = 5            # minutos parados seguidos para virar parada longa
TERMINAL_M = 300.0        # raio do terminal: parada aqui é regulagem de horário, não conta
RETENCAO_M = 250.0
RETENCAO_OUTROS = 2
TIPOS_INTERVALO = ("comboio", "buraco")
AR_RUIM = ("quebrado", "fraco", "sem")
ORIGEM_SIMULADA = ("simulado", "exemplo")
REGRAS = {"parado_kmh": PARADO_KMH, "parado_desloc_m": PARADO_DESLOC_M, "parada_min": PARADA_MIN, "terminal_m": TERMINAL_M,
          "retencao_m": RETENCAO_M, "retencao_outros": RETENCAO_OUTROS, "tipos_intervalo": list(TIPOS_INTERVALO),
          "ar_ruim": list(AR_RUIM)}

_conexao = None


def configurar(conexao):
    """Recebe do app o gerenciador de conexão (já no schema da fonte da requisição). Evita import circular."""
    global _conexao
    _conexao = conexao


# ---------------------------------------------------------------- regras puras (testadas em qa/test_fiscalizacao.py)
def dist_m(lat1, lon1, lat2, lon2):
    """Distância em metros (haversine)."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _tem_registro(m):
    return m.get("estado") not in ("sem_sinal", "fora") and m.get("lat") is not None and m.get("lon") is not None


def _perto_terminal(m, terminais, raio=TERMINAL_M):
    return any(dist_m(m["lat"], m["lon"], la, lo) <= raio for la, lo in terminais)


def classificar(minutos, terminais):
    """Categoria de cada minuto (lista ordenada por minuto, de um veículo): andando, parado, terminal (em viagem a até
    TERMINAL_M de um terminal), garagem, fora_viagem, sem_sinal ou fora (ainda não apareceu)."""
    out, ant = [], None
    for m in minutos:
        e = m.get("estado")
        if e == "fora":
            c = "fora"
        elif not _tem_registro(m):
            c = "sem_sinal"
        elif e == "garagem":
            c = "garagem"
        elif e == "sem_tracado":
            c = "fora_viagem"
        elif _perto_terminal(m, terminais):
            c = "terminal"
        else:
            desloc = None
            if ant is not None and _tem_registro(ant) and m["minuto"] - ant["minuto"] == 60:
                desloc = dist_m(ant["lat"], ant["lon"], m["lat"], m["lon"])
            v = m.get("velocidade")
            if desloc is not None and desloc > PARADO_DESLOC_M:
                parado = False
            elif v is not None:
                parado = float(v) <= PARADO_KMH
            else:
                parado = desloc is not None
            c = "parado" if parado else "andando"
        out.append(c)
        ant = m
    return out


def _trechos_parados(minutos, cats):
    """Índices [i, j) de minutos parados consecutivos (sem buraco de minuto entre eles)."""
    trechos, i = [], None
    for k, c in enumerate(cats):
        seguido = i is not None and minutos[k]["minuto"] - minutos[k - 1]["minuto"] == 60
        if c == "parado":
            if i is None or not seguido:
                if i is not None:
                    trechos.append((i, k))
                i = k
        elif i is not None:
            trechos.append((i, k))
            i = None
    if i is not None:
        trechos.append((i, len(cats)))
    return trechos


def detectar_paradas(minutos, terminais, minimo=PARADA_MIN, cats=None):
    """Paradas longas em viagem de um veículo: {inicio, fim (epoch, fim exclusivo), minutos, lat, lon, dist_tracado_m}."""
    cats = cats if cats is not None else classificar(minutos, terminais)
    out = []
    for i, j in _trechos_parados(minutos, cats):
        if j - i < minimo:
            continue
        xs = minutos[i:j]
        ds = [x["dist_m"] for x in xs if x.get("dist_m") is not None]
        out.append({"inicio": xs[0]["minuto"], "fim": xs[-1]["minuto"] + 60, "minutos": j - i,
                    "lat": sum(x["lat"] for x in xs) / len(xs), "lon": sum(x["lon"] for x in xs) / len(xs),
                    "dist_tracado_m": round(max(ds), 1) if ds else None})
    return out


def linha_do_tempo(minutos, terminais):
    """Trechos consecutivos da mesma categoria: {categoria, inicio, fim, minutos}. Parados que formam parada longa viram
    parado_longo; minuto ausente da sequência abre trecho sem_sinal."""
    if not minutos:
        return []
    cats = classificar(minutos, terminais)
    for i, j in _trechos_parados(minutos, cats):
        if j - i >= PARADA_MIN:
            cats[i:j] = ["parado_longo"] * (j - i)
    seq = []
    for k, m in enumerate(minutos):
        if k and m["minuto"] - minutos[k - 1]["minuto"] > 60:
            n = (m["minuto"] - minutos[k - 1]["minuto"]) // 60 - 1
            seq.append((minutos[k - 1]["minuto"] + 60, "sem_sinal", n))
        seq.append((m["minuto"], cats[k], 1))
    tl = []
    for ini, c, n in seq:
        if tl and tl[-1]["categoria"] == c:
            tl[-1]["minutos"] += n
            tl[-1]["fim"] = ini + 60 * n
        else:
            tl.append({"categoria": c, "inicio": ini, "fim": ini + 60 * n, "minutos": n})
    return tl


def resumo_veiculo(minutos, terminais):
    """Minutos observados (do primeiro ao último registro), sem sinal nesse intervalo, parado em viagem e paradas longas."""
    idx = [k for k, m in enumerate(minutos) if _tem_registro(m)]
    if not idx:
        return {"min_observados": 0, "min_sem_sinal": 0, "min_parado_viagem": 0, "paradas_longas": 0, "paradas": []}
    a, b = idx[0], idx[-1]
    obs = (minutos[b]["minuto"] - minutos[a]["minuto"]) // 60 + 1
    sem = obs - len(idx)                            # inclui minutos ausentes da sequência
    paradas = detectar_paradas(minutos, terminais)
    return {"min_observados": obs, "min_sem_sinal": sem, "min_parado_viagem": sum(p["minutos"] for p in paradas),
            "paradas_longas": len(paradas), "paradas": paradas}


def marcar_retencao(paradas):
    """Marca em cada parada quantos outros ônibus estavam parados perto no mesmo intervalo (possível trânsito)."""
    for p in paradas:
        outros = set()
        for q in paradas:
            if q is p or (q["linha"], q["id_veiculo"]) == (p["linha"], p["id_veiculo"]):
                continue
            if q["inicio"] < p["fim"] and p["inicio"] < q["fim"] and dist_m(p["lat"], p["lon"], q["lat"], q["lon"]) <= RETENCAO_M:
                outros.add((q["linha"], q["id_veiculo"]))
        p["outros_parados_perto"] = len(outros)
        p["possivel_retencao"] = len(outros) >= RETENCAO_OUTROS
    return paradas


_CAMPOS = ("veiculos", "km_realizado", "km_completas", "viagens_completas", "viagens_parciais", "min_parado_viagem",
           "paradas_longas", "paradas_retencao", "min_observados", "min_sem_sinal", "eventos_intervalo", "eventos_comboio",
           "eventos_buraco", "relatos", "relatos_simulados", "relatos_ar", "relatos_atraso")


def _zero():
    return {k: 0 for k in _CAMPOS}


def _fechar(x):
    x["km_realizado"] = round(x["km_realizado"], 1)
    x["km_completas"] = round(x["km_completas"], 1)
    x["sem_sinal_pct"] = round(100 * x["min_sem_sinal"] / x["min_observados"], 1) if x["min_observados"] else None
    return x


def agregar(veiculos, viagens, eventos, relatos):
    """Totais por (operadora, linha), por operadora e geral, e o ranking de veículos.
    veiculos: {linha, id_veiculo, operadora, consorcio, min_observados, min_sem_sinal, min_parado_viagem, paradas_longas,
    paradas_retencao?}. O % sem sinal é sempre soma de minutos sobre soma de minutos (não média de porcentagens).
    Viagem, alerta ou relato de ônibus desconhecido fica na linha, com operadora None."""
    por_v = {(v["linha"], v["id_veiculo"]): v for v in veiculos}
    grupos, consorcio_linha = {}, {}

    def grupo(linha, id_veiculo):
        v = por_v.get((linha, id_veiculo))
        op = v["operadora"] if v else None
        k = (op, linha)
        if k not in grupos:
            grupos[k] = {"operadora": op, "linha": linha, "consorcio": (v or {}).get("consorcio") or consorcio_linha.get(linha), **_zero()}
        return grupos[k]

    rank = {}
    for v in veiculos:
        if v.get("consorcio"):
            consorcio_linha.setdefault(v["linha"], v["consorcio"])
    for v in veiculos:
        g = grupo(v["linha"], v["id_veiculo"])
        g["veiculos"] += 1
        for c in ("min_observados", "min_sem_sinal", "min_parado_viagem", "paradas_longas"):
            g[c] += v.get(c) or 0
        g["paradas_retencao"] += v.get("paradas_retencao") or 0
        rank[(v["linha"], v["id_veiculo"])] = {
            "linha": v["linha"], "id_veiculo": v["id_veiculo"], "operadora": v.get("operadora"), "consorcio": v.get("consorcio"),
            "min_parado_viagem": v.get("min_parado_viagem") or 0, "paradas_longas": v.get("paradas_longas") or 0,
            "paradas_retencao": v.get("paradas_retencao") or 0, "min_observados": v.get("min_observados") or 0,
            "min_sem_sinal": v.get("min_sem_sinal") or 0, "km_realizado": 0.0, "viagens_completas": 0}
    for x in viagens:
        if x.get("situacao") == "fragmento":
            continue
        g, km = grupo(x["linha"], x["id_veiculo"]), float(x.get("km") or 0)
        g["km_realizado"] += km
        r = rank.get((x["linha"], x["id_veiculo"]))
        if r:
            r["km_realizado"] += km
        if x.get("situacao") == "completa":
            g["km_completas"] += km
            g["viagens_completas"] += 1
            if r:
                r["viagens_completas"] += 1
        else:
            g["viagens_parciais"] += 1
    for e in eventos:
        if e.get("tipo") not in TIPOS_INTERVALO:
            continue
        g = grupo(e["linha"], e.get("id_veiculo"))
        g["eventos_intervalo"] += 1
        g["eventos_" + e["tipo"]] += 1
    for f in relatos:
        g = grupo(f["linha"], f.get("onibus"))
        g["relatos"] += 1
        g["relatos_simulados"] += f.get("origem") in ORIGEM_SIMULADA
        g["relatos_ar"] += f.get("ar_condicionado") in AR_RUIM
        g["relatos_atraso"] += f.get("tipo") == "atraso"

    linhas = [_fechar(g) for g in sorted(grupos.values(), key=lambda g: (g["operadora"] is None, g["operadora"] or "", g["linha"]))]
    ops = {}
    for g in linhas:
        o = ops.setdefault(g["operadora"], {"operadora": g["operadora"], "consorcios": set(), "linhas": set(), **_zero()})
        o["linhas"].add(g["linha"])
        if g["consorcio"]:
            o["consorcios"].add(g["consorcio"])
        for c in _CAMPOS:
            o[c] += g[c]
    operadoras = []
    for o in ops.values():
        o["linhas"], o["consorcios"] = sorted(o["linhas"]), sorted(o["consorcios"])
        operadoras.append(_fechar(o))
    operadoras.sort(key=lambda o: (-o["min_parado_viagem"], o["operadora"] is None, o["operadora"] or ""))
    total = _zero()
    for g in linhas:
        for c in _CAMPOS:
            total[c] += g[c]
    total["linhas"] = len({g["linha"] for g in linhas})
    for r in rank.values():
        r["km_realizado"] = round(r["km_realizado"], 1)
        r["sem_sinal_pct"] = round(100 * r["min_sem_sinal"] / r["min_observados"], 1) if r["min_observados"] else None
    ranking = sorted(rank.values(), key=lambda r: (-r["min_parado_viagem"], -r["paradas_longas"], r["linha"], r["id_veiculo"]))
    return {"total": _fechar(total), "grupos": linhas, "operadoras": operadoras, "veiculos": ranking}


# ---------------------------------------------------------------- leitura do banco
def _q(c, sql, params=()):
    return c.execute(sql, params).fetchall()


def _linhas(c, linhas):
    xs = [x.strip() for x in (linhas or "").split(",") if x.strip()]
    return xs or [r["linha"] for r in _q(c, "SELECT linha FROM linhas")]


def _terminais(c, ls):
    out = defaultdict(list)
    for r in _q(c, """SELECT linha, ST_Y(ST_StartPoint(geom)) AS la0, ST_X(ST_StartPoint(geom)) AS lo0,
                             ST_Y(ST_EndPoint(geom)) AS la1, ST_X(ST_EndPoint(geom)) AS lo1
                      FROM tracados WHERE linha = ANY(%s)""", (ls,)):
        out[r["linha"]] += [(r["la0"], r["lo0"]), (r["la1"], r["lo1"])]
    return out


SQL_MINUTOS = """SELECT linha, id_veiculo, extract(epoch FROM minuto)::bigint AS minuto, estado, lat, lon, velocidade, dist_m
                 FROM estado_minuto WHERE linha = ANY(%s) {extra} ORDER BY linha, id_veiculo, minuto"""


def _janela(c):
    r = _q(c, """SELECT extract(epoch FROM inicio)::bigint AS inicio, extract(epoch FROM fim)::bigint AS fim,
                        inicio AS ini_ts, fim AS fim_ts FROM replay""")
    return r[0] if r else None


def _calcular(linhas):
    """Lê estado por minuto, viagens, alertas e relatos das linhas e aplica as regras."""
    with _conexao() as c:
        ls = _linhas(c, linhas)
        jan = _janela(c)
        term = _terminais(c, ls)
        cad = {(r["linha"], r["id_veiculo"]): r for r in
               _q(c, "SELECT linha, id_veiculo, operadora, consorcio FROM veiculos WHERE linha = ANY(%s)", (ls,))}
        mins = _q(c, SQL_MINUTOS.format(extra=""), (ls,))
        viagens = _q(c, "SELECT linha, id_veiculo, situacao, km FROM viagens WHERE linha = ANY(%s)", (ls,))
        eventos = _q(c, "SELECT linha, id_veiculo, tipo FROM eventos WHERE linha = ANY(%s) AND tipo = ANY(%s)",
                     (ls, list(TIPOS_INTERVALO)))
        relatos = _q(c, """SELECT linha, onibus, tipo, ar_condicionado, origem FROM feedbacks
                           WHERE linha = ANY(%s) AND ts >= %s AND ts < %s""",
                     (ls, jan["ini_ts"], jan["fim_ts"])) if jan else []
    por_v = defaultdict(list)
    for m in mins:
        por_v[(m["linha"], m["id_veiculo"])].append(m)
    veics, paradas = [], []
    for k, ms in por_v.items():
        r = resumo_veiculo(ms, term.get(k[0], []))
        cd = cad.get(k, {})
        for p in r.pop("paradas"):
            paradas.append({"linha": k[0], "id_veiculo": k[1], "operadora": cd.get("operadora"), **p})
        veics.append({"linha": k[0], "id_veiculo": k[1], "operadora": cd.get("operadora"), "consorcio": cd.get("consorcio"), **r})
    marcar_retencao(paradas)
    ret = defaultdict(int)
    for p in paradas:
        ret[(p["linha"], p["id_veiculo"])] += p["possivel_retencao"]
    for v in veics:
        v["paradas_retencao"] = ret[(v["linha"], v["id_veiculo"])]
    janela = {"inicio": jan["inicio"], "fim": jan["fim"]} if jan else None
    return janela, ls, veics, viagens, eventos, relatos, paradas


@router.get("/resumo")
def resumo(linhas: str = ""):
    janela, ls, veics, viagens, eventos, relatos, paradas = _calcular(linhas)
    return {"janela": janela, "linhas": ls, "regras": REGRAS, **agregar(veics, viagens, eventos, relatos)}


@router.get("/paradas")
def paradas(linhas: str = ""):
    janela, ls, *_, ps = _calcular(linhas)
    ps.sort(key=lambda p: (-p["minutos"], p["inicio"]))
    for p in ps:
        p["lat"], p["lon"] = round(p["lat"], 6), round(p["lon"], 6)
    return {"janela": janela, "regras": REGRAS, "paradas": ps}


@router.get("/veiculo/{linha}/{id_veiculo}")
def veiculo(linha: str, id_veiculo: str):
    with _conexao() as c:
        v = _q(c, "SELECT linha, id_veiculo, operadora, consorcio, km, viagens_completas, sinal_pct FROM veiculos "
                  "WHERE linha = %s AND id_veiculo = %s", (linha, id_veiculo))
        if not v:
            raise HTTPException(404, "veículo não encontrado")
        jan = _janela(c)
        term = _terminais(c, [linha]).get(linha, [])
        ms = _q(c, SQL_MINUTOS.format(extra="AND id_veiculo = %s"), ([linha], id_veiculo))
        viagens = _q(c, """SELECT id_viagem, sentido, destino, extract(epoch FROM inicio)::bigint AS inicio,
                                  extract(epoch FROM fim)::bigint AS fim, minutos, inicio_pct, fim_pct, situacao, km, velocidade_kmh
                           FROM viagens WHERE linha = %s AND id_veiculo = %s ORDER BY inicio""", (linha, id_veiculo))
        eventos = _q(c, """SELECT id_evento, tipo, extract(epoch FROM detectado_em)::bigint AS detectado_em, descricao
                           FROM eventos WHERE linha = %s AND (id_veiculo = %s OR %s = ANY(veiculos)) ORDER BY detectado_em""",
                     (linha, id_veiculo, id_veiculo))
    r = resumo_veiculo(ms, term)
    cats = classificar(ms, term)
    trilha = [[m["minuto"], round(m["lat"], 6), round(m["lon"], 6), cats[k]] for k, m in enumerate(ms) if _tem_registro(m)]
    ps = r.pop("paradas")
    return {"veiculo": v[0], "janela": {"inicio": jan["inicio"], "fim": jan["fim"]} if jan else None, "regras": REGRAS,
            "resumo": {**r, "sem_sinal_pct": round(100 * r["min_sem_sinal"] / r["min_observados"], 1) if r["min_observados"] else None},
            "linha_do_tempo": linha_do_tempo(ms, term), "paradas": ps, "trilha": trilha, "viagens": viagens, "eventos": eventos,
            "terminais": [[lo, la] for la, lo in term]}
