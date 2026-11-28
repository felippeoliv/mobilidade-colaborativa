"""Etapa 3, camada ouro: detectores de evento sobre a camada prata.

Cada detector é uma função (ctx) -> lista de eventos no contrato de eventos.csv da trilha,
mais campos extras para a tela (lat, lon, sentido, veiculos, metricas).

ESTES DETECTORES SÃO DE REFERÊNCIA (mock). As versões calibradas no histórico estão sendo feitas em
scripts/detector/ (headway, desvio, atraso). Para trocar, basta registrar a função nova em DETECTORES
devolvendo o mesmo formato.
"""
import os, statistics
from collections import defaultdict
from comum import BRUTO, OURO, PRATA, dist_m, grava_json, hora_rio, le_csv, le_json, pasta, proximo_minuto

COMBOIO_S, COMBOIO_N = 120, 8            # menos de min(120 s, 25% da referência) em 8 pontos ou mais
BURACO_K, BURACO_PISO_S, BURACO_N = 2.0, 15 * 60, 5   # mais de 2x a referência e de 15 min, em 5 pontos ou mais
DESVIO_M, DESVIO_MIN = 300, 4
SEM_TRACADO_MIN, SEM_TRACADO_KM = 15, 2.0
MUDO_MIN = 8


def _ponto(ctx, stop_id):
    p = ctx["pontos"].get(stop_id, {})
    return p.get("lat"), p.get("lon"), p.get("nome", stop_id)


def _referencia(ctx):
    """Intervalo de referência por sentido. Mock: mediana da própria janela.
    O detector real (scripts/detector/headway) usa o programado do GTFS e a mediana dos outros sábados."""
    ref = defaultdict(list)
    for i in ctx["intervalos"]:
        ref[i["direction_id"]].append(i["intervalo_s"])
    return {d: statistics.median(v) for d, v in ref.items()}


def comboio(ctx):
    ref = _referencia(ctx)
    eps = defaultdict(list)
    for i in ctx["intervalos"]:
        if i["intervalo_s"] < min(COMBOIO_S, 0.25 * ref[i["direction_id"]]):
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
            "descricao": f"{a} e {b} andando juntos sentido {gat['destino']}: {len(xs)} pontos com intervalo mediano de {med:.0f} s.",
            "evidencia": f"chegadas: {a} e {b} em {len(xs)} pontos a menos de {min(COMBOIO_S, 0.25 * ref[dir_]):.0f} s; o {COMBOIO_N}º foi {nome} às "
                         f"{hora_rio(gat['t_anterior'])} e {hora_rio(gat['t_atual'])}",
            "confianca": round(min(0.9, 0.4 + 0.02 * len(xs)), 2), "modelo_detector": "regra-intervalo-mock",
            "sentido": gat["destino"], "lat": lat, "lon": lon, "veiculos": [a, b],
            "metricas": {"pontos": len(xs), "intervalo_mediano_s": med}})
    return out


def buraco(ctx):
    ref = _referencia(ctx)
    eps = defaultdict(list)
    for i in ctx["intervalos"]:
        lim = max(BURACO_K * ref[i["direction_id"]], BURACO_PISO_S)
        if i["intervalo_s"] > lim and "ponto final" not in i["stop_name"].lower():   # no terminal é espera de partida
            eps[(i["direction_id"], i["atual"])].append((i, lim))
    out = []
    for (dir_, b), xs in eps.items():
        if len(xs) < BURACO_N:
            continue
        xs.sort(key=lambda x: x[0]["t_anterior"] + x[1])
        i, lim = xs[0]
        a = i["anterior"]
        lat, lon, nome = _ponto(ctx, i["stop_id"])
        maior = max(x[0]["intervalo_s"] for x in xs)
        out.append({
            # em tempo real o buraco aparece quando o limiar passa sem nenhum ônibus no ponto
            "detectado_em": proximo_minuto(i["t_anterior"] + lim), "tipo": "buraco", "id_veiculo": b, "stop_id": i["stop_id"],
            "descricao": f"Intervalo de até {maior / 60:.0f} min sentido {i['destino']}, em {len(xs)} pontos. "
                         f"A mediana da janela é {ref[dir_] / 60:.0f} min.",
            "evidencia": f"chegadas: {a} passou em {nome} às {hora_rio(i['t_anterior'])}; "
                         f"o próximo, {b}, só às {hora_rio(i['t_atual'])}",
            "confianca": round(min(0.9, 0.45 + 0.1 * maior / ref[dir_] / BURACO_K), 2), "modelo_detector": "regra-intervalo-mock",
            "sentido": i["destino"], "lat": lat, "lon": lon, "veiculos": [a, b],
            "metricas": {"pontos": len(xs), "maior_intervalo_s": maior, "referencia_s": ref[dir_],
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


def desvio(ctx):
    out = []
    for v, pos in ctx["por_veiculo"].items():
        for run in _corridas(pos, lambda p: p["dist_tracado_m"] != "" and int(p["dist_tracado_m"]) > DESVIO_M
                             and p["em_garagem"] == "0"):
            andou = sum(dist_m(a["lat"], a["lon"], b["lat"], b["lon"]) for a, b in zip(run, run[1:]))
            if len(run) < DESVIO_MIN or andou < 500:      # parado longe do traçado não é desvio
                continue
            saiu_garagem = any(p["em_garagem"] == "1" and 0 <= run[0]["minuto"] - p["minuto"] <= 15 * 60 for p in pos)
            if saiu_garagem:                              # indo da garagem para o início da linha
                continue
            gat, pior = run[DESVIO_MIN - 1], max(run, key=lambda p: int(p["dist_tracado_m"]))
            out.append({
                "detectado_em": gat["minuto"] + 60, "tipo": "desvio", "id_veiculo": v, "stop_id": "",
                "descricao": f"{v} a mais de {DESVIO_M} m do traçado {run[0]['shape_id']} por {len(run)} min seguidos "
                             f"(até {int(pior['dist_tracado_m'])} m).",
                "evidencia": f"posicoes: {len(run)} minutos de {v} entre {hora_rio(run[0]['minuto'])} e {hora_rio(run[-1]['minuto'])}",
                "confianca": round(min(0.8, 0.35 + 0.05 * len(run)), 2), "modelo_detector": "distancia-ao-tracado-mock",
                "sentido": ctx["destino"].get(run[0]["shape_id"], ""), "lat": pior["lat"], "lon": pior["lon"], "veiculos": [v],
                "metricas": {"minutos": len(run), "maior_distancia_m": int(pior["dist_tracado_m"])}})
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
                "descricao": f"{v} rodou {km:.1f} km em {len(run)} min sem informar traçado. Pode ser viagem não registrada ou deslocamento.",
                "evidencia": f"posicoes: {len(run)} minutos de {v} com shape_id vazio entre {hora_rio(run[0]['minuto'])} e {hora_rio(run[-1]['minuto'])}",
                "confianca": 0.5, "modelo_detector": "regra-sem-tracado-mock",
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
                    "descricao": f"{v} parou de transmitir por {gap:.0f} min no meio da viagem.",
                    "evidencia": f"posicoes: último registro às {hora_rio(a['minuto'])}, volta às {hora_rio(b['minuto'])}, "
                                 f"{dist_m(a['lat'], a['lon'], b['lat'], b['lon']) / 1000:.1f} km adiante",
                    "confianca": 0.6, "modelo_detector": "regra-gps-mudo-mock",
                    "sentido": ctx["destino"].get(a["shape_id"], ""), "lat": a["lat"], "lon": a["lon"], "veiculos": [v],
                    "metricas": {"minutos_sem_sinal": round(gap)}})
    return out


DETECTORES = [comboio, buraco, desvio, sem_tracado, gps_mudo]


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
    return {"linha": linha, "pontos": gtfs["pontos"], "intervalos": ints, "por_veiculo": por_veiculo,
            "destino": {k: v["destino"] for k, v in gtfs["tracados"].items()}}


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
