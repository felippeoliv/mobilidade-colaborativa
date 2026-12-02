"""Etapa 2b, camada prata: visão de frota. Divide o trajeto de cada ônibus em viagens e liga os embarques do Jaé.

Entradas: prata/posicoes.csv, bruto/chegadas.csv, bruto/jae.csv (transações reais do Jaé, sem colunas protegidas).
Saídas:
  prata/viagens.csv       uma linha por viagem: veículo, traçado, sentido, início, fim, % do trajeto, pontos, km, embarques
  prata/embarques.csv     cada embarque do Jaé ligado à viagem (ou marcado sem viagem)
  ouro/frota.json         resumo por veículo: tempo em cada estado, viagens, embarques, perfil de usuário, qualidade do GPS

Regra de viagem: minutos seguidos do mesmo veículo com o mesmo shape_id. Abre viagem nova quando o traçado muda,
quando o sinal some por mais de 10 min ou quando o progresso no traçado volta mais de 2 km (recomeçou do início).
Trecho com menos de 10 min e menos de 3 km vira "fragmento" (ruído). Uma viagem é "completa" quando cobre de antes de 10% até depois de 90% do traçado; na janela de 90 min, muitas
ficam "parcial" porque começaram antes das 10h ou terminam depois das 11h30.
"""
import os
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from comum import BRUTO, OURO, PRATA, RIO, dist_m, grava_csv, grava_json, le_csv, le_json, pasta

GAP_MAX, VOLTA_M = 10 * 60, 2000


def _t_jae(s):
    """datetime_transacao vem em hora do Rio sem fuso."""
    return datetime.fromisoformat(s[:19]).replace(tzinfo=RIO).timestamp()


def rodar(linha):
    pasta(PRATA); pasta(OURO)
    gtfs = le_json(os.path.join(BRUTO, "gtfs.json"))
    comp = {}
    for sid, tr in gtfs["tracados"].items():
        p = tr["pontos"]; comp[sid] = sum(dist_m(*a, *b) for a, b in zip(p, p[1:]))
    destino = {k: v["destino"] for k, v in gtfs["tracados"].items()}

    por_v = defaultdict(list)
    for p in le_csv(os.path.join(PRATA, "posicoes.csv")):
        p["minuto"], p["lat"], p["lon"] = int(p["minuto"]), float(p["lat"]), float(p["lon"])
        p["prog"] = float(p["progresso_m"]) if p["progresso_m"] else None
        por_v[p["id_veiculo"]].append(p)
    cheg_v = defaultdict(list)
    for c in le_csv(os.path.join(BRUTO, "chegadas.csv")):
        cheg_v[c["id_veiculo"]].append((datetime.fromisoformat(c["chegada_observada"].replace("Z", "+00:00")).timestamp(), c))

    # --- suaviza o traçado informado: o GPS alterna shape_id e perde o campo por alguns minutos ---
    for ps in por_v.values():
        bruto = [p["shape_id"] for p in ps]
        for i, p in enumerate(ps):                       # voto da maioria em 7 min, ignorando vazios
            viz = [x for x in bruto[max(0, i - 3): i + 4] if x]
            p["shape_id"] = Counter(viz).most_common(1)[0][0] if bruto[i] and viz else bruto[i]
        for i, p in enumerate(ps):                       # vazio curto entre trechos do mesmo traçado
            if p["shape_id"] or p["em_garagem"] == "1":
                continue
            ant = next((q for q in reversed(ps[:i]) if q["shape_id"]), None)
            dep = next((q for q in ps[i + 1:] if q["shape_id"]), None)
            if ant and dep and ant["shape_id"] == dep["shape_id"] and dep["minuto"] - ant["minuto"] <= 8 * 60:
                p["shape_id"], p["preenchido"] = ant["shape_id"], True

    # --- viagens ---
    viagens = []
    for v, ps in por_v.items():
        atual = None
        for p in ps:
            nova = (not p["shape_id"] or p["em_garagem"] == "1" or atual is None or p["shape_id"] != atual["shape_id"]
                    or p["minuto"] - atual["pts"][-1]["minuto"] > GAP_MAX
                    or (p["prog"] is not None and atual["pts"][-1]["prog"] is not None and atual["pts"][-1]["prog"] - p["prog"] > VOLTA_M))
            if nova:
                if atual: viagens.append(atual)
                atual = {"id_veiculo": v, "shape_id": p["shape_id"], "pts": [p]} if p["shape_id"] and p["em_garagem"] == "0" else None
            else:
                atual["pts"].append(p)
        if atual: viagens.append(atual)
    viagens = [x for x in viagens if len(x["pts"]) >= 3]            # menos de 3 min não é viagem

    saida = []
    for n, x in enumerate(sorted(viagens, key=lambda x: (x["id_veiculo"], x["pts"][0]["minuto"])), 1):
        pts, sid = x["pts"], x["shape_id"]
        progs = [p["prog"] for p in pts if p["prog"] is not None]
        ini, fim = pts[0]["minuto"], pts[-1]["minuto"] + 59
        L = comp.get(sid) or 1
        p0, p1 = (min(progs) / L, max(progs) / L) if progs else (0, 0)
        km = sum(dist_m(a["lat"], a["lon"], b["lat"], b["lon"]) for a, b in zip(pts, pts[1:])) / 1000
        pontos = [c for t, c in cheg_v[x["id_veiculo"]] if ini - 60 <= t <= fim and c["shape_id"] == sid]
        saida.append({
            "id_viagem": f"vg-{n:04d}", "id_veiculo": x["id_veiculo"], "shape_id": sid, "sentido": destino.get(sid, ""),
            "inicio": ini, "fim": fim, "minutos": len(pts), "inicio_pct": round(100 * p0), "fim_pct": round(100 * p1),
            # fragmento: trecho curto, em geral ruído do traçado informado; a tela esconde por padrão
            "situacao": "completa" if p0 < .1 and p1 > .9 else "fragmento" if len(pts) < 10 and km < 3 else "parcial",
            "pontos_atendidos": len({c["stop_id"] for c in pontos}), "km": round(km, 1),
            "velocidade_kmh": round(km / (len(pts) / 60), 1) if len(pts) > 1 else 0, "embarques": 0})

    # --- embarques do Jaé ---
    jae = le_csv(os.path.join(BRUTO, "jae.csv")) if os.path.exists(os.path.join(BRUTO, "jae.csv")) else []
    letra = {v[1:]: v for v in por_v}                                  # no Jaé o veículo vem sem a letra
    vg_por_v = defaultdict(list)
    for vg in saida:
        vg_por_v[vg["id_veiculo"]].append(vg)
    t0 = min(p["minuto"] for ps in por_v.values() for p in ps)
    t1 = max(p["minuto"] for ps in por_v.values() for p in ps) + 60
    fora = sum(1 for j in jae if not t0 <= _t_jae(j["datetime_transacao"]) < t1)
    jae = [j for j in jae if t0 <= _t_jae(j["datetime_transacao"]) < t1]   # só a janela do GPS
    embarques = []
    for j in jae:
        t = _t_jae(j["datetime_transacao"])
        v = letra.get(j["id_veiculo"], j["id_veiculo"])
        vg = next((g for g in vg_por_v.get(v, []) if g["inicio"] - 60 <= t <= g["fim"] + 60), None)
        if vg:
            vg["embarques"] += 1
        embarques.append({"t": int(t), "id_veiculo": v, "id_viagem": vg["id_viagem"] if vg else "", "sentido_jae": j["sentido"],
                          "lat": j["latitude"], "lon": j["longitude"], "tipo_usuario": j["tipo_usuario"] or "?",
                          "tipo_transacao": j["tipo_transacao"], "meio_pagamento": j["meio_pagamento"], "id_validador": j["id_validador"]})
    grava_csv(os.path.join(PRATA, "viagens.csv"), saida)
    grava_csv(os.path.join(PRATA, "embarques.csv"), embarques)

    # --- resumo por veículo ---
    meta_v = {}
    for j in jae:
        meta_v.setdefault(letra.get(j["id_veiculo"], j["id_veiculo"]), (j["consorcio"], j["operadora"]))
    emb_v = defaultdict(list)
    for e in embarques:
        emb_v[e["id_veiculo"]].append(e)
    janela = max(p["minuto"] for ps in por_v.values() for p in ps) - min(p["minuto"] for ps in por_v.values() for p in ps) + 60
    frota = []
    for v in sorted(set(por_v) | set(emb_v)):
        ps, es, vgs = por_v.get(v, []), emb_v.get(v, []), vg_por_v.get(v, [])
        estados = Counter("garagem" if p["em_garagem"] == "1" else "sem_tracado" if not p["shape_id"] else "em_viagem" for p in ps)
        consorcio, operadora = meta_v.get(v, ("", ""))
        if not consorcio and v[:1] == "B": consorcio = "Internorte (pela letra do número de ordem)"
        frota.append({
            "id_veiculo": v, "consorcio": consorcio, "operadora": operadora,
            "minutos": {"em_viagem": estados["em_viagem"], "sem_tracado": estados["sem_tracado"], "garagem": estados["garagem"],
                        "sem_sinal": max(0, round(janela / 60) - len(ps))},
            "viagens": [g["id_viagem"] for g in vgs], "viagens_completas": sum(g["situacao"] == "completa" for g in vgs),
            "km": round(sum(g["km"] for g in vgs), 1), "embarques": len(es),
            "embarques_sem_viagem": sum(1 for e in es if not e["id_viagem"]),
            "perfil_usuario": dict(Counter(e["tipo_usuario"] for e in es).most_common()),
            "validadores": sorted({e["id_validador"] for e in es}),
            "sinal_pct": round(100 * len(ps) / max(1, round(janela / 60))),
            "tracado_pct": round(100 * sum(1 for p in ps if p["shape_id"]) / max(1, len(ps))),
            "sem_gps_com_embarque": not ps and bool(es)})
    grava_json(os.path.join(OURO, "frota.json"), {"viagens": saida, "veiculos": frota})
    print(f"  frota: {len(frota)} veículos, {len(saida)} viagens ({sum(g['situacao'] == 'completa' for g in saida)} completas), "
          f"{len(embarques)} embarques do Jaé na janela ({sum(1 for e in embarques if e['id_viagem'])} ligados a viagem; "
          f"{fora} fora da janela do GPS descartados)")
