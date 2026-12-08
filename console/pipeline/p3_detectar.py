"""Etapa 3, camada ouro: detectores de evento sobre a camada prata.

Cada detector é uma função (ctx) -> lista de eventos no contrato de eventos.csv da trilha,
mais campos extras para a tela (lat, lon, sentido, veiculos, metricas).

Intervalo (comboio e intervalo longo) e desvio usam os limiares calibrados no histórico (analise/detector/headway.md
e desvio.md), aplicados sobre a camada prata do pipeline: passagens por ponto e posição por minuto.
O que NÃO veio dos scripts de scripts/detector/: o intervalo pela trajetória do líder (aqui o intervalo é medido nas
passagens por ponto, então o alerta sai quando o limiar estoura no ponto) e a mediana de outros dias (aqui a mediana
é a da própria janela). Sem sinal segue regra simples.
Para trocar um detector, basta registrar a função nova em DETECTORES devolvendo o mesmo formato.
"""
import csv, io, os, statistics, zipfile
from collections import defaultdict
from datetime import datetime
from comum import BRUTO, GTFS, OURO, PRATA, RIO, Tracado, dist_m, grava_json, hora_rio, le_csv, le_json, pasta, proximo_minuto

MODELO_INTERVALO, MODELO_DESVIO = "regra-headway-v1", "regra-desvio-v1"
COMBOIO_S, COMBOIO_N = 90, 5             # menos de 90 s em 5 pontos ou mais, fora dos terminais
TERMINAL_PONTOS = 3                      # pontos de cada ponta do traçado tratados como terminal (ônibus enfileirados)
BURACO_K, BURACO_KPROG, BURACO_PISO_S, BURACO_N = 2.5, 2.0, 15 * 60, 5   # > max(2,5x mediana, 2x programado, 15 min) em 5 pontos
DESVIO_M, DESVIO_MIN, DESVIO_ANDOU_M, CELULA = 300, 4, 200, 0.00225      # 300 m por 4 min, andando; célula de ~250 m
SEM_TRACADO_MIN, SEM_TRACADO_KM = 15, 2.0
MUDO_MIN = 8


def _ponto(ctx, stop_id):
    p = ctx["pontos"].get(stop_id, {})
    return p.get("lat"), p.get("lon"), p.get("nome", stop_id)


def _referencia(ctx):
    """Mediana dos intervalos da janela, por sentido (no lugar da mediana de outros dias, que o ao vivo não guarda)."""
    ref = defaultdict(list)
    for i in ctx["intervalos"]:
        ref[i["direction_id"]].append(i["intervalo_s"])
    return {d: statistics.median(v) for d, v in ref.items()}


def _hms(x):
    h, m, s = map(int, x.split(":"))
    return h * 3600 + m * 60 + s


def frequencias(linha):
    """Intervalo programado do GTFS (frequencies.txt) por tipo de dia e sentido: {(servico, direction_id): [(ini, fim, s)]}."""
    out = defaultdict(list)
    try:
        with zipfile.ZipFile(GTFS) as z:
            ler = lambda n: csv.DictReader(io.TextIOWrapper(z.open(n), "utf-8-sig"))
            trips = {t["trip_id"]: t for t in ler("trips.txt") if t["trip_short_name"] == linha}
            for f in ler("frequencies.txt"):
                t = trips.get(f["trip_id"])
                if t:
                    out[(t["service_id"], t["direction_id"])].append((_hms(f["start_time"]), _hms(f["end_time"]), int(f["headway_secs"])))
    except (OSError, KeyError):
        pass
    return out


def programado(ctx, direction_id, t):
    """Intervalo programado no instante t (s). None = sentido fora da operação programada nessa hora.
    Sem frequências da linha no GTFS, devolve 0 (o limiar fica só com a mediana e o piso)."""
    if not ctx["frequencias"]:
        return 0
    d = datetime.fromtimestamp(t, RIO)
    seg = d.hour * 3600 + d.minute * 60 + d.second
    dia = lambda wd: "D_REG" if wd == 6 else "S_REG" if wd == 5 else "U_REG"
    achados = [h for a, b, h in ctx["frequencias"].get((dia(d.weekday()), str(direction_id)), []) if a <= seg < b]
    # faixa que passa da meia-noite (25:00) pertence ao dia de serviço anterior
    achados += [h for a, b, h in ctx["frequencias"].get((dia((d.weekday() - 1) % 7), str(direction_id)), []) if a <= seg + 86400 < b]
    return min(achados) if achados else None


def _cobertura(ctx, t):
    """Parte dos veículos da linha vistos nos últimos 30 min que informa traçado: sem traçado, um ônibus fecha o intervalo sem aparecer."""
    com = tot = 0
    for pos in ctx["por_veiculo"].values():
        ult = [p for p in pos if t - 1800 <= p["minuto"] <= t and p["em_garagem"] == "0"]
        if ult:
            tot += 1; com += bool(ult[-1]["shape_id"])
    return com / tot if tot else 1.0


def _no_terminal(ctx, i):
    n = ctx["n_pontos"].get(str(i["direction_id"]), 0)
    return i["stop_sequence"] < TERMINAL_PONTOS or (n and i["stop_sequence"] >= n - TERMINAL_PONTOS)


def comboio(ctx):
    ref = _referencia(ctx)
    eps = defaultdict(list)
    for i in ctx["intervalos"]:
        if i["intervalo_s"] < COMBOIO_S and not _no_terminal(ctx, i):
            eps[(i["direction_id"], *sorted((i["anterior"], i["atual"])))].append(i)   # A-B e B-A: um episódio
    out = []
    for (dir_, a, b), xs in eps.items():
        if len(xs) < COMBOIO_N:
            continue
        xs.sort(key=lambda i: i["t_atual"])
        gat = xs[COMBOIO_N - 1]                        # só dá para afirmar depois do N-ésimo ponto
        a, b = gat["anterior"], gat["atual"]
        lat, lon, nome = _ponto(ctx, gat["stop_id"])
        med = statistics.median(i["intervalo_s"] for i in xs)
        out.append({
            "detectado_em": proximo_minuto(gat["t_atual"]), "tipo": "comboio", "id_veiculo": b, "stop_id": gat["stop_id"],
            "descricao": f"{a} e {b} colados · sentido {gat['destino']} · {len(xs)} pontos",
            "evidencia": f"{a} e {b} em {len(xs)} pontos a menos de {COMBOIO_S} s; o {COMBOIO_N}º foi {nome} às "
                         f"{hora_rio(gat['t_anterior'])} e {hora_rio(gat['t_atual'])}",
            "confianca": round(min(0.9, 0.55 + 0.03 * (len(xs) - COMBOIO_N)) * (0.7 + 0.3 * _cobertura(ctx, gat["t_atual"])), 2),
            "modelo_detector": MODELO_INTERVALO,
            "sentido": gat["destino"], "lat": lat, "lon": lon, "veiculos": [a, b],
            "metricas": {"pontos": len(xs), "intervalo_mediano_s": med}})
    return out


def buraco(ctx):
    ref = _referencia(ctx)
    eps = defaultdict(list)
    for i in ctx["intervalos"]:
        prog = programado(ctx, i["direction_id"], i["t_anterior"])
        if prog is None:                               # fora da operação programada: espera longa é o esperado
            continue
        lim = max(BURACO_K * ref[i["direction_id"]], BURACO_KPROG * prog, BURACO_PISO_S)
        if i["intervalo_s"] > lim and not _no_terminal(ctx, i) and "ponto final" not in i["stop_name"].lower():
            eps[(i["direction_id"], i["atual"])].append((i, lim, prog))
    out = []
    for (dir_, b), xs in eps.items():
        if len(xs) < BURACO_N:
            continue
        xs.sort(key=lambda x: x[0]["t_anterior"] + x[1])
        i, lim, prog = xs[0]
        a = i["anterior"]
        normal = prog or ref[dir_]                      # o normal mostrado ao operador é o programado, quando existe
        lat, lon, nome = _ponto(ctx, i["stop_id"])
        maior = max(x[0]["intervalo_s"] for x in xs)
        out.append({
            # em tempo real o buraco aparece quando o limiar passa sem nenhum ônibus no ponto
            "detectado_em": proximo_minuto(i["t_anterior"] + lim), "tipo": "buraco", "id_veiculo": b, "stop_id": i["stop_id"],
            "descricao": f"Espera de até {maior / 60:.0f} min ({'programado' if prog else 'normal'} {normal / 60:.0f} min) · sentido {i['destino']}",
            "evidencia": f"{a} passou em {nome} às {hora_rio(i['t_anterior'])}; "
                         f"o próximo, {b}, só às {hora_rio(i['t_atual'])}",
            # base pela margem sobre o limiar (0,45 a 0,85), vezes a cobertura de traçado da linha
            "confianca": round(min(0.85, 0.45 + 0.4 * (maior / lim - 1)) * (0.5 + 0.5 * _cobertura(ctx, i["t_anterior"] + lim)), 2),
            "modelo_detector": MODELO_INTERVALO,
            "sentido": i["destino"], "lat": lat, "lon": lon, "veiculos": [a, b],
            "metricas": {"pontos": len(xs), "maior_intervalo_s": maior, "referencia_s": normal, "limiar_s": round(lim),
                         "programado_s": prog or None, "mediana_janela_s": ref[dir_],
                         "proximo_chega_em": i["t_atual"]}})
    return out


def _corridas(pos, cond):
    """Agrupa minutos consecutivos de um veículo em que cond(p) é verdadeira."""
    run = []
    for p in pos + [None]:
        if p and cond(p) and (not run or p["minuto"] - run[-1]["minuto"] <= 60):
            run.append(p); continue
        if run:
            yield run
        run = [p] if p and cond(p) else []


def _fora(ctx, p):
    """Distância ao traçado mais próximo da MESMA LINHA: 6,6% do 'fora do traçado' é só o traçado do outro sentido."""
    if p["dist_tracado_m"] == "" or int(p["dist_tracado_m"]) <= DESVIO_M:
        return 0
    if "_fora" not in p:
        p["_fora"] = round(min(tr.projeta(p["lat"], p["lon"])[0] for tr in ctx["tracados"].values()))
    return p["_fora"]


def _cel(p):
    return (round(p["lat"] / CELULA), round(p["lon"] / CELULA))


def desvio(ctx):
    cand = []
    for v, pos in ctx["por_veiculo"].items():
        for run in _corridas(pos, lambda p: _fora(ctx, p) > DESVIO_M and p["em_garagem"] == "0"):
            if len(run) < DESVIO_MIN:
                continue
            passos = [dist_m(a["lat"], a["lon"], b["lat"], b["lon"]) for a, b in zip(run, run[1:])]
            # parado longe do traçado não é desvio: andou na confirmação e esteve em movimento em metade dos minutos
            if sum(passos[:DESVIO_MIN - 1]) < DESVIO_ANDOU_M or sum(d > 80 for d in passos) < len(passos) / 2:
                continue
            # tem que ter vindo do traçado (senão é garagem ou deslocamento) e não estar saindo da garagem
            antes = [p for p in pos if 0 < run[0]["minuto"] - p["minuto"] <= 30 * 60]
            if not any(p["dist_tracado_m"] != "" and int(p["dist_tracado_m"]) <= DESVIO_M for p in antes) or \
                    any(p["em_garagem"] == "1" for p in antes[-15:]):
                continue
            cand.append((v, run))
    # recolhimento: o trecho fora do traçado que termina na garagem (até 30 min depois) não é desvio, e as células dele
    # viram "caminho de garagem": outro veículo no mesmo caminho é descartado antes mesmo de chegar lá
    def recolheu(v, run):
        return any(p["em_garagem"] == "1" and 0 <= p["minuto"] - run[0]["minuto"] <= 30 * 60 + 60 * len(run) for p in ctx["por_veiculo"][v])
    caminho = {_cel(p) for v, run in cand if recolheu(v, run) for p in run}
    cand = [(v, run) for v, run in cand if not recolheu(v, run)
            and sum(_cel(p) in caminho for p in run) < len(run) / 2]
    out = []
    for v, run in cand:
        gat, pior = run[DESVIO_MIN - 1], max(run, key=lambda p: _fora(ctx, p))
        # concordância: outros veículos da linha, em movimento e fora do traçado, nas mesmas células na última hora
        cels = {(a + da, b + db) for a, b in map(_cel, run) for da in (-1, 0, 1) for db in (-1, 0, 1)}
        conc = sorted({o for o, r2 in cand if o != v and any(_cel(p) in cels and abs(p["minuto"] - gat["minuto"]) <= 3600 for p in r2)})
        maior = _fora(ctx, pior)
        conf = 0.35 + min(0.30, 0.15 * len(conc)) + (0.10 if maior > 1000 else 0.05 if maior > 500 else 0) + (0.05 if len(run) > 5 else 0)
        out.append({
            "detectado_em": gat["minuto"] + 60, "tipo": "desvio", "id_veiculo": v, "stop_id": "",
            "descricao": f"{v} fora do traçado por {len(run)} min · até {maior} m"
                         + (f" · {len(conc) + 1} veículos no mesmo caminho" if conc else ""),
            "evidencia": f"GPS: {len(run)} minutos de {v} entre {hora_rio(run[0]['minuto'])} e {hora_rio(run[-1]['minuto'])}, "
                         f"a mais de {DESVIO_M} m de qualquer traçado da linha"
                         + (f"; no mesmo caminho: {', '.join(conc)}" if conc else "; nenhum outro veículo da linha no mesmo caminho"),
            "confianca": round(conf, 2), "modelo_detector": MODELO_DESVIO,
            "sentido": ctx["destino"].get(run[0]["shape_id"], ""), "lat": pior["lat"], "lon": pior["lon"], "veiculos": [v] + conc,
            "metricas": {"minutos": len(run), "maior_distancia_m": maior, "concordantes": len(conc)}})
    return out


def sem_tracado(ctx):
    out = []
    for v, pos in ctx["por_veiculo"].items():
        for run in _corridas(pos, lambda p: not p["shape_id"] and p["em_garagem"] == "0"):
            km = sum(dist_m(a["lat"], a["lon"], b["lat"], b["lon"]) for a, b in zip(run, run[1:])) / 1000
            if len(run) < SEM_TRACADO_MIN or km < SEM_TRACADO_KM:
                continue
            gat = run[SEM_TRACADO_MIN - 1]
            out.append({
                "detectado_em": gat["minuto"] + 60, "tipo": "sem_tracado", "id_veiculo": v, "stop_id": "",
                "descricao": f"{v} sem traçado · {km:.1f} km em {len(run)} min",
                "evidencia": f"GPS: {len(run)} minutos de {v} sem traçado informado entre {hora_rio(run[0]['minuto'])} e {hora_rio(run[-1]['minuto'])}",
                "confianca": 0.5, "modelo_detector": "regra-sem-tracado-v0",
                "sentido": "", "lat": run[-1]["lat"], "lon": run[-1]["lon"], "veiculos": [v],
                "metricas": {"minutos": len(run), "km": round(km, 1)}})
    return out


def gps_mudo(ctx):
    out = []
    for v, pos in ctx["por_veiculo"].items():
        for a, b in zip(pos, pos[1:]):
            gap = (b["minuto"] - a["minuto"]) / 60
            andou = dist_m(a["lat"], a["lon"], b["lat"], b["lon"])
            if gap >= MUDO_MIN and a["shape_id"] and b["shape_id"] and andou > 1000 and a["em_garagem"] == "0":
                out.append({
                    "detectado_em": a["minuto"] + MUDO_MIN * 60, "tipo": "gps_mudo", "id_veiculo": v, "stop_id": "",
                    "descricao": f"{v} sem sinal por {gap:.0f} min em viagem",
                    "evidencia": f"GPS: último registro às {hora_rio(a['minuto'])}, volta às {hora_rio(b['minuto'])}, "
                                 f"{dist_m(a['lat'], a['lon'], b['lat'], b['lon']) / 1000:.1f} km adiante",
                    "confianca": 0.6, "modelo_detector": "regra-gps-mudo-v0",
                    "sentido": ctx["destino"].get(a["shape_id"], ""), "lat": a["lat"], "lon": a["lon"], "veiculos": [v],
                    "metricas": {"minutos_sem_sinal": round(gap)}})
    return out


# sem_tracado não é mais alerta: o traçado vem do movimento (pipeline/tracado.py) e ônibus longe de todos os traçados da
# linha é o desvio; o quanto o GPS informa (e acerta) o traçado vira dado de qualidade na Frota, não alerta operacional
DETECTORES = [comboio, buraco, desvio, gps_mudo]


def contexto(linha):
    gtfs = le_json(os.path.join(BRUTO, "gtfs.json"))
    pos = le_csv(os.path.join(PRATA, "posicoes.csv"))
    por_veiculo = defaultdict(list)
    for p in pos:
        p["minuto"], p["lat"], p["lon"] = int(p["minuto"]), float(p["lat"]), float(p["lon"])
        por_veiculo[p["id_veiculo"]].append(p)
    ints = le_csv(os.path.join(PRATA, "intervalos.csv"))
    for i in ints:
        for k in ("intervalo_s", "t_anterior", "t_atual", "stop_sequence"):
            i[k] = int(i[k])
    n_pontos = defaultdict(int)                          # maior stop_sequence visto por sentido: onde ficam os terminais
    for c in le_csv(os.path.join(BRUTO, "chegadas.csv")):
        n_pontos[c["direction_id"]] = max(n_pontos[c["direction_id"]], int(c["stop_sequence"]) + 1)
    for sid, seq in (gtfs.get("sequencias") or {}).items():
        d = str((gtfs["tracados"].get(sid) or {}).get("direction_id"))
        n_pontos[d] = max(n_pontos[d], max((n for n, _ in seq), default=-1) + 1)
    return {"linha": linha, "pontos": gtfs["pontos"], "intervalos": ints, "por_veiculo": por_veiculo,
            "destino": {k: v["destino"] for k, v in gtfs["tracados"].items()},
            "tracados": {k: Tracado(v["pontos"]) for k, v in gtfs["tracados"].items() if len(v["pontos"]) >= 2},
            "frequencias": frequencias(linha), "n_pontos": n_pontos}


def rodar(linha):
    pasta(OURO)
    ctx = contexto(linha)
    eventos = sorted((e for d in DETECTORES for e in d(ctx)), key=lambda e: e["detectado_em"])
    for e in eventos:
        e["servico"], e["relatos"] = linha, []
    grava_json(os.path.join(OURO, "eventos_detectores.json"), eventos)
    tipos = defaultdict(int)
    for e in eventos:
        tipos[e["tipo"]] += 1
    print(f"  ouro: {len(eventos)} eventos dos detectores {dict(tipos)}")
