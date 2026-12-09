"""Onde o dinheiro vaza: estimativa, por linha, do serviço que o GPS mostra como não conforme e do quanto isso vale em
reais, separando o que é ruído do detector do que é perda operacional. Lê o schema historico (acumulado do ao vivo),
os traçados (public e vivo) e, para o Jaé, as viagens do replay de 21/11 (public). Só leitura.

  GET /api/vazamento?periodo=10d|limpo    km, minutos e contagens por linha e total; o front multiplica por R$/km e R$/h

O backend devolve só grandezas físicas (km, viagens, minutos, embarques). O valor em reais é calculado na tela, com o
parâmetro editável, para o apresentador poder trocar R$ 9,94 por R$ 6,42 (ou outro) na frente de quem pergunta.

Modelo de pagamento (público, transportes.prefeitura.rio/subsidio): km pago = nº de viagens validadas pelo GPS x km
planejado de uma viagem; subsídio = km pago x valor por km; linha abaixo de 80% do planejado no dia não recebe. Então:

1. Viagem encurtada: viagem com GPS bom (sinal em pelo menos COBERTURA_MIN dos minutos) que cobriu menos de
   ENCURTADA_COB do trajeto. A regra da SMTR não deveria pagá-la; se for aceita (ou se o pagamento usar km informado
   pela operadora, como em quinzenas da MobiRio em 2026), a Prefeitura paga o trajeto inteiro: viagens x km planejado.
   Km fora do itinerário: deslocamento em movimento longe de todos os traçados da linha, fora da garagem.
2. Comboio: alerta do detector de ônibus colados (intervalo mediano curto por vários pontos seguidos). O ônibus de
   trás roda km pago sem intervalo útil para o passageiro: (pontos - 1) x espaçamento médio entre pontos da linha.
3. Parado fora da garagem e do terminal: PARADO_MIN minutos ou mais seguidos com velocidade até PARADO_KMH e
   deslocamento até PARADO_DESLOC_M por minuto, a mais de TERMINAL_M de qualquer ponta de traçado, fora da madrugada.
   Local onde 3 ou mais ônibus ficam parados em 2 ou mais dias = provável pátio ou ponto de apoio não mapeado.
4. Jaé: embarques por km nas viagens do replay de 21/11 (10h às 11h30), as únicas com GPS e Jaé no mesmo período.

Ruído do detector (fica fora da estimativa e aparece separado na tela):
- fragmento: trecho com menos de 10 min e menos de 3 km (pipeline/p2b_frota.py), em geral troca de traçado;
- viagem duplicada: a janela do ao vivo anda a cada minuto e a mesma viagem pode ser gravada com dois inícios;
- progresso fora de escala: traçado sem comprimento no GTFS da carga, a situação completa/parcial não vale;
- GPS falho: viagem com sinal em menos de COBERTURA_MIN dos minutos;
- traçado informado: até 06/12 às 18h o traçado vinha do shape_id que o GPS manda (vazio em 22% a 70% dos registros);
  daí em diante é atribuído pelo movimento (pipeline/tracado.py). Antes da troca, "sem traçado" e viagem parcial são
  em grande parte o campo vazio, não o ônibus: tudo desse período tem confiança baixa.
"""
import math
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/vazamento")

RIO = timezone(timedelta(hours=-3))
TROCA_DETECTOR = datetime(2026, 12, 6, 21, 0, tzinfo=timezone.utc)     # 06/12 18h no Rio: traçado pelo movimento
PERIODOS = {
    "10d": {"rotulo": "10 dias (29/11 a 08/12)", "inicio": datetime(2026, 11, 29, tzinfo=RIO), "fim": datetime(2026, 12, 9, tzinfo=RIO)},
    "limpo": {"rotulo": "07 e 08/12 (detector novo)", "inicio": datetime(2026, 12, 7, tzinfo=RIO), "fim": datetime(2026, 12, 9, tzinfo=RIO)},
}
COBERTURA_MIN = 0.8       # sinal em 80% dos minutos da viagem
ENCURTADA_COB = 0.7       # cobriu menos de 70% do trajeto
ENCURTADA_MIN = 20        # e durou 20 min ou mais (menos que isso é borda de sinal)
PARADO_KMH = 3.0
PARADO_DESLOC_M = 60.0
PARADO_MIN = 10
TERMINAL_M = 300.0
MADRUGADA = range(0, 5)   # 0h a 4h59 no Rio: ônibus recolhido, não conta
SALTO_MAX_M = 1500.0      # deslocamento em 1 min acima disso é salto do GPS
REGRAS = {"cobertura_min": COBERTURA_MIN, "encurtada_cob": ENCURTADA_COB, "encurtada_min": ENCURTADA_MIN, "parado_kmh": PARADO_KMH,
          "parado_desloc_m": PARADO_DESLOC_M, "parado_min": PARADO_MIN, "terminal_m": TERMINAL_M, "salto_max_m": SALTO_MAX_M,
          "troca_detector": int(TROCA_DETECTOR.timestamp())}

_conexao = None
_cache = {}
CACHE_S = 600


def configurar(conexao):
    global _conexao
    _conexao = conexao


# ---------------------------------------------------------------- regras puras (testadas em qa/test_vazamento.py)
def dist_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def deduplicar(viagens):
    """Viagens do mesmo veículo que se sobrepõem no tempo são a mesma viagem gravada duas vezes: fica a de maior km.
    viagens: dicts com linha, id_veiculo, inicio, fim (epoch), km. Devolve (mantidas, duplicadas)."""
    por_v = defaultdict(list)
    for v in viagens:
        por_v[(v["linha"], v["id_veiculo"])].append(v)
    manter, dup = [], []
    for vs in por_v.values():
        vs.sort(key=lambda v: (v["inicio"], -v["fim"]))
        grupo, fim = [], None
        for v in vs + [None]:
            if v is not None and grupo and v["inicio"] < fim:
                grupo.append(v); fim = max(fim, v["fim"]); continue
            if grupo:
                melhor = max(grupo, key=lambda x: (float(x["km"] or 0), x["fim"] - x["inicio"]))
                manter.append(melhor); dup += [x for x in grupo if x is not melhor]
            if v is not None:
                grupo, fim = [v], v["fim"]
    return manter, dup


def classificar_viagem(v, comprimento_m):
    """Classe da viagem (já sem duplicadas): completa, encurtada (perda possível) ou um motivo de ruído.
    v: situacao, inicio_pct, fim_pct, minutos, cobertura (fração de minutos com sinal). comprimento_m: do traçado."""
    if v["situacao"] == "fragmento":
        return "fragmento"
    if (v["inicio_pct"] or 0) > 100 or (v["fim_pct"] or 0) > 100:
        return "escala"
    if v["situacao"] == "completa":
        return "completa"
    if (v.get("cobertura") or 0) < COBERTURA_MIN:
        return "gps_falho"
    cob = ((v["fim_pct"] or 0) - (v["inicio_pct"] or 0)) / 100
    if cob < ENCURTADA_COB and (v["minutos"] or 0) >= ENCURTADA_MIN:
        return "encurtada"
    return "quase_completa"                 # 70% ou mais do trajeto, ou curta: borda de sinal, não conta como perda


VIZINHA_MESMO_S = 20 * 60   # outra viagem no mesmo traçado a até 20 min: o detector partiu uma viagem em duas
VIZINHA_OUTRO_S = 10 * 60   # viagem no outro sentido a até 10 min: retorno antecipado ou troca de traçado do detector


def vizinhanca(viagens):
    """Para cada viagem encurtada, olha as viagens do mesmo veículo em volta e refina a classe:
    partida (ruído: a mesma viagem cortada em duas), retorno (o ônibus virou no outro sentido logo depois ou logo antes:
    pode ser retorno antecipado, pode ser troca de traçado do detector; confiança baixa) ou encurtada (isolada: o
    ônibus saiu do trajeto e não voltou em seguida; confiança média). viagens: já com 'classe'. Altera no lugar."""
    por_v = defaultdict(list)
    for v in viagens:
        por_v[(v["linha"], v["id_veiculo"])].append(v)
    for vs in por_v.values():
        vs.sort(key=lambda v: v["inicio"])
        for i, v in enumerate(vs):
            if v["classe"] != "encurtada":
                continue
            viz = [x for x in (vs[i - 1] if i else None, vs[i + 1] if i + 1 < len(vs) else None) if x is not None]
            gap = lambda x: (x["inicio"] - v["fim"]) if x["inicio"] > v["inicio"] else (v["inicio"] - x["fim"])
            if any(x["shape_id"] == v["shape_id"] and gap(x) < VIZINHA_MESMO_S for x in viz):
                v["classe"] = "partida"
            elif any(gap(x) < VIZINHA_OUTRO_S for x in viz):
                v["classe"] = "retorno"
    return viagens


def confianca(detector_novo, base="media"):
    """Confiança de um número: base quando o dado é do detector novo, baixa antes da troca."""
    return base if detector_novo else "baixa"


def _celula(lat, lon):
    return (round(lat / 0.0018), round(lon / 0.0018))


def classificar_paradas(paradas, terminais):
    """paradas: {linha, id_veiculo, inicio (epoch), minutos, lat, lon, fora_viagem}. Marca cada uma com classe:
    terminal (até TERMINAL_M de uma ponta de traçado), madrugada, recorrente (local com 3+ ônibus em 2+ dias) ou
    isolada. Altera no lugar e devolve a lista."""
    locais = defaultdict(lambda: (set(), set()))
    for p in paradas:
        h = datetime.fromtimestamp(p["inicio"], RIO)
        p["madrugada"] = h.hour in MADRUGADA
        p["terminal"] = any(dist_m(p["lat"], p["lon"], la, lo) <= TERMINAL_M for la, lo in terminais.get(p["linha"], []))
        if not p["terminal"] and not p["madrugada"]:
            vs, ds = locais[(p["linha"], _celula(p["lat"], p["lon"]))]
            vs.add(p["id_veiculo"]); ds.add(h.date())
    for p in paradas:
        if p["terminal"]:
            p["classe"] = "terminal"
        elif p["madrugada"]:
            p["classe"] = "madrugada"
        else:
            vs, ds = locais[(p["linha"], _celula(p["lat"], p["lon"]))]
            p["classe"] = "recorrente" if len(vs) >= 3 and len(ds) >= 2 else "isolada"
    return paradas


def dedup_comboios(eventos):
    """Mesmo par de ônibus em comboio na mesma linha a menos de 30 min: um só episódio (o de mais pontos)."""
    por = defaultdict(list)
    for e in eventos:
        por[(e["linha"], tuple(sorted(e["veiculos"] or [e.get("id_veiculo")])))].append(e)
    out = []
    for es in por.values():
        es.sort(key=lambda e: e["t"])
        for e in es:
            if out and out[-1]["_k"] == id(es) and e["t"] - out[-1]["t"] < 1800:
                if e["pontos"] > out[-1]["pontos"]:
                    out[-1].update(pontos=e["pontos"])
                continue
            out.append({**e, "_k": id(es)})
    for e in out:
        e.pop("_k")
    return out


# ---------------------------------------------------------------- leitura
def _q(c, sql, params=()):
    return c.execute(sql, params).fetchall()


SQL_TRACADOS = """SELECT DISTINCT ON (shape_id) linha, shape_id, comprimento_m,
                         ST_Y(ST_StartPoint(geom)) la0, ST_X(ST_StartPoint(geom)) lo0, ST_Y(ST_EndPoint(geom)) la1, ST_X(ST_EndPoint(geom)) lo1
                  FROM (SELECT * FROM vivo.tracados UNION ALL SELECT * FROM public.tracados) t ORDER BY shape_id"""
SQL_PONTOS = """SELECT linha, shape_id, count(*) n FROM (SELECT linha, shape_id, seq FROM vivo.linha_pontos
                UNION SELECT linha, shape_id, seq FROM public.linha_pontos) x GROUP BY 1, 2"""
SQL_VIAGENS = """SELECT v.linha, v.id_veiculo, extract(epoch FROM v.inicio)::bigint inicio, extract(epoch FROM v.fim)::bigint fim,
                        v.shape_id, v.minutos, v.inicio_pct, v.fim_pct, v.situacao, v.km,
                        (SELECT count(*) FROM historico.posicoes p WHERE p.linha = v.linha AND p.id_veiculo = v.id_veiculo
                           AND p.minuto BETWEEN v.inicio AND v.fim) AS com_sinal
                 FROM historico.viagens v WHERE v.inicio >= %s AND v.inicio < %s"""
SQL_POSICOES = """SELECT linha, count(*) n, count(*) FILTER (WHERE estado = 'sem_tracado') sem_tracado,
                         count(*) FILTER (WHERE estado = 'garagem') garagem, count(*) FILTER (WHERE shape_id IS NULL) sem_shape,
                         count(*) FILTER (WHERE minuto >= %s) n_novo, count(*) FILTER (WHERE minuto >= %s AND estado = 'sem_tracado') st_novo,
                         count(DISTINCT id_veiculo) veiculos, count(DISTINCT (minuto AT TIME ZONE 'America/Sao_Paulo')::date) dias
                  FROM historico.posicoes WHERE minuto >= %s AND minuto < %s GROUP BY linha"""
# deslocamento em movimento sem traçado e fora da garagem (minutos seguidos, sem salto do GPS)
SQL_FORA = """WITH p AS (SELECT linha, minuto, estado, lat, lon, lag(minuto) OVER w pm, lag(lat) OVER w plat, lag(lon) OVER w plon,
                               lag(estado) OVER w pe
                        FROM historico.posicoes WHERE minuto >= %s AND minuto < %s
                        WINDOW w AS (PARTITION BY linha, id_veiculo ORDER BY minuto)),
                   d AS (SELECT linha, minuto >= %s novo,
                                111320 * sqrt((lat - plat) ^ 2 + (cos(radians(lat)) * (lon - plon)) ^ 2) m
                         FROM p WHERE estado = 'sem_tracado' AND pe = 'sem_tracado' AND minuto - pm = interval '1 minute')
              SELECT linha, novo, sum(m) FILTER (WHERE m <= %s) / 1000 km FROM d GROUP BY 1, 2"""
SQL_PARADAS = """WITH p AS (SELECT linha, id_veiculo, minuto, estado, lat, lon, velocidade,
                                  lag(minuto) OVER w pm, lag(lat) OVER w plat, lag(lon) OVER w plon
                           FROM historico.posicoes WHERE minuto >= %(ini)s AND minuto < %(fim)s
                           WINDOW w AS (PARTITION BY linha, id_veiculo ORDER BY minuto)),
                      q AS (SELECT *, (pm IS NOT NULL AND minuto - pm = interval '1 minute') seguido,
                                   (estado <> 'garagem' AND velocidade <= %(kmh)s AND (pm IS NULL OR minuto - pm <> interval '1 minute'
                                     OR 111320 * sqrt((lat - plat) ^ 2 + (cos(radians(lat)) * (lon - plon)) ^ 2) <= %(desloc)s)) parado
                            FROM p),
                      r AS (SELECT *, lag(parado) OVER w ant FROM q WINDOW w AS (PARTITION BY linha, id_veiculo ORDER BY minuto)),
                      g AS (SELECT *, sum(CASE WHEN parado AND seguido AND ant THEN 0 ELSE 1 END)
                                        OVER (PARTITION BY linha, id_veiculo ORDER BY minuto) grp FROM r)
                 SELECT linha, id_veiculo, extract(epoch FROM min(minuto))::bigint inicio, count(*) minutos, avg(lat) lat, avg(lon) lon,
                        bool_and(estado = 'sem_tracado') fora_viagem, min(minuto) >= %(troca)s novo
                 FROM g WHERE parado GROUP BY linha, id_veiculo, grp HAVING count(*) >= %(min)s"""
SQL_COMBOIO = """SELECT linha, id_veiculo, veiculos, extract(epoch FROM detectado_em)::bigint t, coalesce((metricas->>'pontos')::int, 2) pontos,
                        shape_id
                 FROM historico.eventos e LEFT JOIN LATERAL (SELECT shape_id FROM historico.viagens v WHERE v.linha = e.linha
                        AND v.id_veiculo = e.id_veiculo AND e.detectado_em BETWEEN v.inicio AND v.fim + interval '1 minute' LIMIT 1) s ON true
                 WHERE tipo = 'comboio' AND detectado_em >= %s AND detectado_em < %s"""
SQL_JAE = """SELECT linha, count(*) viagens, coalesce(sum(embarques), 0) embarques, coalesce(sum(km), 0) km,
                    count(*) FILTER (WHERE km >= 2 AND embarques < 0.5 * km) quase_vazias, count(*) FILTER (WHERE km >= 2) com_km
             FROM public.viagens WHERE situacao <> 'fragmento' GROUP BY linha"""


def _calcular(periodo):
    per = PERIODOS[periodo]
    ini, fim = per["inicio"], per["fim"]
    with _conexao() as c:
        trac = _q(c, SQL_TRACADOS)
        npontos = {(r["linha"], r["shape_id"]): r["n"] for r in _q(c, SQL_PONTOS)}
        viagens = _q(c, SQL_VIAGENS, (ini, fim))
        pos = {r["linha"]: r for r in _q(c, SQL_POSICOES, (TROCA_DETECTOR, TROCA_DETECTOR, ini, fim))}
        fora = _q(c, SQL_FORA, (ini, fim, TROCA_DETECTOR, SALTO_MAX_M))
        paradas = _q(c, SQL_PARADAS, {"ini": ini, "fim": fim, "kmh": PARADO_KMH, "desloc": PARADO_DESLOC_M, "min": PARADO_MIN,
                                      "troca": TROCA_DETECTOR})
        comboios = _q(c, SQL_COMBOIO, (ini, fim))
        jae = {r["linha"]: r for r in _q(c, SQL_JAE)}
        nomes = {r["linha"]: r["nome"] for r in _q(c, "SELECT linha, nome FROM vivo.linhas UNION SELECT linha, nome FROM public.linhas")}

    comp = {r["shape_id"]: r["comprimento_m"] for r in trac}
    terminais = defaultdict(list)
    comp_linha = defaultdict(list)
    for r in trac:
        terminais[r["linha"]] += [(r["la0"], r["lo0"]), (r["la1"], r["lo1"])]
        comp_linha[r["linha"]].append(r["comprimento_m"])
    espac = {}                                    # espaçamento médio entre pontos da linha (m)
    for (l, sid), n in npontos.items():
        if sid in comp and n > 1:
            espac.setdefault(l, []).append(comp[sid] / (n - 1))
    espac = {l: sum(v) / len(v) for l, v in espac.items()}

    linhas = sorted(pos)
    L = {l: _linha_zero(l, nomes.get(l), pos[l]) for l in linhas}
    t_troca = TROCA_DETECTOR.timestamp()

    # 1. viagens
    for v in viagens:
        v["cobertura"] = (v["com_sinal"] or 0) / max(1, v["minutos"] or 1)
    manter, dup = deduplicar(viagens)
    for v in dup:
        if v["linha"] in L:
            L[v["linha"]]["ruido"]["duplicada"]["viagens"] += 1
            L[v["linha"]]["ruido"]["duplicada"]["km"] += float(v["km"] or 0)
    for v in manter:
        v["classe"] = classificar_viagem(v, comp.get(v["shape_id"]))
    vizinhanca(manter)
    for v in manter:
        if v["linha"] not in L:
            continue
        x = L[v["linha"]]
        cls = v["classe"]
        km = float(v["km"] or 0)
        plan = comp.get(v["shape_id"]) or (sum(comp_linha[v["linha"]]) / len(comp_linha[v["linha"]]) if comp_linha[v["linha"]] else 0)
        novo = v["inicio"] >= t_troca
        if cls == "escala" and novo:
            x["variantes_fora_gtfs"] += 1
        if cls == "completa":
            x["completas"]["viagens"] += 1; x["completas"]["km_gps"] += km; x["completas"]["km_planejado"] += plan / 1000
        elif cls in ("encurtada", "retorno"):
            e = x["encurtadas" if cls == "encurtada" else "retornos"]["novo" if novo else "antigo"]
            e["viagens"] += 1; e["km_gps"] += km; e["km_planejado"] += plan / 1000
        elif cls == "quase_completa":
            x["quase_completas"]["viagens"] += 1; x["quase_completas"]["km_gps"] += km
        else:
            x["ruido"][cls]["viagens"] += 1; x["ruido"][cls]["km"] += km
    for r in fora:
        if r["linha"] in L:
            L[r["linha"]]["fora_itinerario_km"]["novo" if r["novo"] else "antigo"] += float(r["km"] or 0)

    # 2. comboio
    for e in dedup_comboios([dict(r) for r in comboios]):
        if e["linha"] not in L:
            continue
        x = L[e["linha"]]
        km = max(0, e["pontos"] - 1) * espac.get(e["linha"], 400.0) / 1000
        k = "novo" if e["t"] >= t_troca else "antigo"
        x["comboio"][k]["episodios"] += 1; x["comboio"][k]["km"] += km
    for l in linhas:
        L[l]["espacamento_m"] = round(espac.get(l, 400.0))
        L[l]["espacamento_estimado"] = l not in espac

    # 3. paradas
    ps = classificar_paradas([dict(p) for p in paradas], terminais)
    for p in ps:
        if p["linha"] not in L:
            continue
        b = L[p["linha"]]["parado"][p["classe"]]
        b["vezes"] += 1; b["minutos"] += p["minutos"]
        if p["classe"] == "isolada":
            b["fora_viagem_min"] += p["minutos"] if p["fora_viagem"] else 0
            b["novo_min"] += p["minutos"] if p["novo"] else 0
    top = sorted((p for p in ps if p["classe"] == "isolada"), key=lambda p: -p["minutos"])[:15]

    # 4. Jaé
    for l in linhas:
        j = jae.get(l)
        if j and j["km"]:
            L[l]["jae"] = {"viagens": j["viagens"], "embarques": j["embarques"], "km": round(float(j["km"]), 1),
                           "embarques_km": round(j["embarques"] / float(j["km"]), 2), "quase_vazias": j["quase_vazias"], "com_km": j["com_km"]}
    jae_sem_gps = [{"linha": l, "viagens": j["viagens"], "embarques": j["embarques"], "km": round(float(j["km"]), 1),
                    "embarques_km": round(j["embarques"] / float(j["km"]), 2) if j["km"] else None,
                    "quase_vazias": j["quase_vazias"], "com_km": j["com_km"]} for l, j in sorted(jae.items())]

    out = [_fechar(L[l]) for l in linhas]
    return {"periodo": {"id": periodo, "rotulo": per["rotulo"], "inicio": int(ini.timestamp()), "fim": int(fim.timestamp())},
            "regras": REGRAS, "linhas": out, "total": _somar(out), "paradas_top": [_parada_pub(p) for p in top],
            "jae": jae_sem_gps, "gerado_em": int(time.time())}


def _linha_zero(linha, nome, p):
    z = lambda: {"viagens": 0, "km": 0.0}
    return {"linha": linha, "nome": nome, "dias": p["dias"], "veiculos": p["veiculos"],
            "posicoes": {"total": p["n"], "sem_tracado": p["sem_tracado"], "garagem": p["garagem"], "sem_shape": p["sem_shape"],
                         "novo": p["n_novo"], "sem_tracado_novo": p["st_novo"]},
            "completas": {"viagens": 0, "km_gps": 0.0, "km_planejado": 0.0},
            "encurtadas": {k: {"viagens": 0, "km_gps": 0.0, "km_planejado": 0.0} for k in ("novo", "antigo")},
            "retornos": {k: {"viagens": 0, "km_gps": 0.0, "km_planejado": 0.0} for k in ("novo", "antigo")},
            "quase_completas": {"viagens": 0, "km_gps": 0.0},
            "ruido": {k: z() for k in ("fragmento", "duplicada", "escala", "gps_falho", "partida")},
            "variantes_fora_gtfs": 0,
            "fora_itinerario_km": {"novo": 0.0, "antigo": 0.0},
            "comboio": {k: {"episodios": 0, "km": 0.0} for k in ("novo", "antigo")},
            "parado": {k: {"vezes": 0, "minutos": 0, "fora_viagem_min": 0, "novo_min": 0} for k in ("isolada", "recorrente", "terminal", "madrugada")},
            "jae": None}


def _arred(x):
    if isinstance(x, float):
        return round(x, 1)
    if isinstance(x, dict):
        return {k: _arred(v) for k, v in x.items()}
    return x


VARIANTES_MIN = 20         # viagens com progresso fora de escala no detector novo: a linha roda trajeto que o GTFS carregado não tem


def _fechar(x):
    """Confiança de cada número da linha (alta, media, baixa), com o motivo quando é baixa."""
    var = x["variantes_fora_gtfs"] >= VARIANTES_MIN
    x["confianca"] = {
        "encurtadas_novo": "baixa" if var else "media", "encurtadas_antigo": "baixa", "retornos": "baixa", "comboio": "media",
        "fora_itinerario_novo": "baixa" if var else "media", "fora_itinerario_antigo": "baixa",
        "parado_isolada": "media", "parado_recorrente": "baixa", "jae": "baixa"}
    x["variantes"] = var
    return _arred(x)


def _somar(linhas):
    def soma(a, b):
        if isinstance(a, dict):
            return {k: soma(a[k], b.get(k)) for k in a}
        if isinstance(a, (int, float)) and not isinstance(a, bool):
            return a + (b or 0)
        return a
    campos = ("posicoes", "completas", "encurtadas", "retornos", "quase_completas", "ruido", "fora_itinerario_km", "comboio", "parado",
              "variantes_fora_gtfs")
    t = None
    for l in linhas:
        part = {k: l[k] for k in campos}
        t = part if t is None else soma(t, part)
    return _arred(t or {})


def _parada_pub(p):
    return {"linha": p["linha"], "id_veiculo": p["id_veiculo"], "inicio": p["inicio"], "minutos": p["minutos"],
            "lat": round(p["lat"], 5), "lon": round(p["lon"], 5), "fora_viagem": p["fora_viagem"], "novo": p["novo"]}


@router.get("")
def vazamento(periodo: str = "10d"):
    if periodo not in PERIODOS:
        raise HTTPException(400, "periodo: 10d ou limpo")
    c = _cache.get(periodo)
    if not c or time.time() - c[0] > CACHE_S:
        c = _cache[periodo] = (time.time(), _calcular(periodo))
    return c[1]


if __name__ == "__main__":                       # conferência: python -m backend.vazamento [10d|limpo]
    import json, os, sys
    from contextlib import contextmanager
    import psycopg
    from psycopg.rows import dict_row

    @contextmanager
    def _c():
        with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as c:
            yield c
    configurar(_c)
    print(json.dumps(_calcular(sys.argv[1] if len(sys.argv) > 1 else "10d"), ensure_ascii=False, indent=1, default=str))
