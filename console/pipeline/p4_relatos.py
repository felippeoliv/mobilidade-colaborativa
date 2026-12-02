"""Etapa 4: relatos do cidadão. Extrai campos, confere contra o GPS e liga aos eventos.

Três passos para cada relato:
  1. extrair   texto (ou transcrição do áudio) -> linha, veículo, ponto, sentido, tipo, minutos de espera
  2. conferir  o que o relato diz bate com o GPS? (último ônibus no ponto, veículo em operação, comboio no ponto)
  3. ligar     corrobora um evento dos detectores ou vira um evento próprio (lotação, ar-condicionado, condução)

No protótipo o passo 1 é feito por regras (extrator-regras-mock). No produto ele é um LLM, que também
transcreve o áudio. A função extrair() é o ponto de troca: mesma entrada, mesmos campos de saída.
Por fim grava o eventos.csv final, no formato da trilha, com os eventos dos detectores e dos relatos.
"""
import json, os, re, unicodedata
from collections import defaultdict
from comum import BRUTO, OURO, PRATA, COLUNAS_EVENTOS, dist_m, grava_csv, grava_json, hora_rio, iso, le_csv, le_json, ts

EXTRATOR = "extrator-regras-mock"

PALAVRAS = [   # ordem importa: o primeiro tipo que casar vence
    ("fora_de_escopo", ["recarregar", "cartao jae", "saldo"]),
    ("assedio", ["importunando", "assedio", "assediando", "passando a mao", "encoxando", "mexendo com as"]),
    ("ar_condicionado", ["ar condicionado", "ar-condicionado", "forno", "calor"]),
    ("conducao", ["correndo", "freada", "imprudente", "avancou o sinal"]),
    ("desvio", ["desviou", "outra rua", "nao passou no ponto"]),
    ("comboio", ["colados", "juntos", "um atras do outro"]),
    ("lotacao", ["lotado", "lotadao", "cheio", "pendurada", "nao da nem pra"]),
    ("espera", ["esperando", "demorando", "nao passa", "ninguem passa", "sumiu", "e nada"]),
]


def _norm(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


def extrair(texto, pontos, linha_padrao, destinos=()):
    t = _norm(texto)
    tipo = next((k for k, ps in PALAVRAS if any(p in t for p in ps)), "outro")
    linha = (re.search(r"\b(\d{3})\b", t) or [None, linha_padrao if tipo != "fora_de_escopo" else ""])[1]
    veic = re.search(r"\b([a-z]\d{5})\b", t)
    espera = re.search(r"(\d+)\s*min", t)
    sentido = next((d for d in destinos if re.search(r"(sentido|pra|para) " + re.escape(_norm(d).split()[0]), t)), "")
    # ponto: o nome de ponto mais longo que aparece no texto
    achados = sorted(((len(_norm(p["nome"])), sid) for sid, p in pontos.items() if _norm(p["nome"]) in t), reverse=True)
    stop_id = achados[0][1] if achados else ""
    return {"tipo_relato": tipo, "linha": linha, "id_veiculo": veic[1].upper() if veic else "", "stop_id": stop_id,
            "ponto": pontos[stop_id]["nome"] if stop_id else next((d + " (bairro)" for d in destinos if _norm(d).split()[0] in t and not sentido), ""),
            "sentido": sentido, "espera_min": int(espera[1]) if espera else None, "extrator": EXTRATOR}


def _ultima_passagem(chegadas, stop_nome, t, sentido=""):
    xs = [c for c in chegadas if c["stop_name"] == stop_nome and c["t"] <= t and (not sentido or c["destino"] == sentido)]
    return max(xs, key=lambda c: c["t"]) if xs else None


def estruturado(bruto, pontos, sentido_do_ponto):
    """Relato que já chega estruturado (bot de WhatsApp): mesmos campos de extrair(), sem passar pelo extrator de texto."""
    x = json.loads(bruto)
    sid = x.get("stop_id") or ""
    if sid not in pontos:                                # ponto de outra linha ou fora do GTFS recortado
        x["stop_id"] = ""
    else:
        x["ponto"] = pontos[sid]["nome"]
        x["sentido"] = x.get("sentido") or sentido_do_ponto.get(sid, "")
    return {"tipo_relato": x.get("tipo_relato") or "outro", "linha": x.get("linha") or "", "id_veiculo": x.get("id_veiculo") or "",
            "stop_id": x["stop_id"], "ponto": x.get("ponto") or "", "sentido": x.get("sentido") or "",
            "espera_min": x.get("espera_min"), "extrator": x.get("extrator") or "estruturado"}


def conferir(r, ctx):
    t, x = r["t"], r["extraido"]
    if x["tipo_relato"] == "fora_de_escopo":
        return "fora_de_escopo", "Pergunta de atendimento, sem dado de operação."
    if x["tipo_relato"] == "nao_parou" and x["stop_id"]:
        ps = [c for c in ctx["chegadas"] if c["stop_id"] == x["stop_id"] and abs(c["t"] - t) <= 600
              and (not x["id_veiculo"] or c["id_veiculo"] == x["id_veiculo"])]
        if ps:
            u = min(ps, key=lambda c: abs(c["t"] - t))
            return "confirmado", f"{u['id_veiculo']} passou em {x['ponto']} às {hora_rio(u['t'])}."
        return "nao_confirmado", f"Pelo GPS, sem passagem de {x['id_veiculo'] or ctx['linha']} em {x['ponto']} perto desse horário."
    if x["tipo_relato"] == "espera" and x["stop_id"]:
        u = _ultima_passagem(ctx["chegadas"], x["ponto"], t, x["sentido"])
        if not u:
            return "sem_dado", f"Nenhuma passagem observada em {x['ponto']} na janela."
        gap = (t - u["t"]) / 60
        if gap >= 12:
            return "confirmado", f"Último {ctx['linha']} passou em {x['ponto']} às {hora_rio(u['t'])} ({u['id_veiculo']}), há {gap:.0f} min."
        return "nao_confirmado", f"Pelo GPS, o último {ctx['linha']} passou em {x['ponto']} às {hora_rio(u['t'])} ({u['id_veiculo']}), há {gap:.0f} min."
    if x["tipo_relato"] == "comboio" and x["stop_id"]:
        juntos = [i for i in ctx["intervalos"] if i["stop_id"] == x["stop_id"] and abs(i["t_atual"] - t) <= 300 and i["intervalo_s"] < 120]
        if juntos:
            i = juntos[0]
            return "confirmado", f"{i['anterior']} e {i['atual']} passaram em {x['ponto']} com {i['intervalo_s']} s de diferença."
        return "nao_confirmado", f"Sem dois {ctx['linha']} juntos em {x['ponto']} perto desse horário."
    if x["id_veiculo"]:
        ps = [p for p in ctx["por_veiculo"].get(x["id_veiculo"], []) if abs(p["minuto"] - t) <= 180]
        if ps:
            return "confirmado", f"{x['id_veiculo']} estava em operação na linha às {hora_rio(ps[-1]['minuto'])}."
        return "nao_confirmado", f"{x['id_veiculo']} não aparece no GPS perto desse horário."
    if x["tipo_relato"] == "desvio":
        return "nao_confirmado", f"Pelo GPS, nenhum {ctx['linha']} saiu do traçado perto desse horário. Se puder, mande o nome do ponto."
    return "sem_conferencia", "Relato sem ponto ou veículo para conferir no GPS. Vale pela soma com outros relatos."


def _ligar(r, eventos):
    """Relato de espera, comboio ou desvio reforça um evento do mesmo tipo, perto no tempo e no espaço."""
    alvo = {"espera": "buraco", "comboio": "comboio", "desvio": "desvio"}.get(r["extraido"]["tipo_relato"])
    if not alvo:
        return None
    cands = []
    for e in eventos:
        if e["tipo"] != alvo or abs(e["detectado_em"] - r["t"]) > 15 * 60:
            continue
        if r["lat"] is not None and e["lat"] is not None:
            d = dist_m(r["lat"], r["lon"], e["lat"], e["lon"])
            if d > 4000:
                continue
        else:
            d = 9999                                   # sem posição: só o tempo e o tipo
        cands.append((d, abs(e["detectado_em"] - r["t"]), e))
    return min(cands, key=lambda c: c[:2])[2] if cands else None


RESPOSTA = {
    "confirmado": "Obrigado! Conferimos pelo GPS e o seu relato bate: {nota} A equipe de operação já está vendo.",
    "nao_confirmado": "Obrigado pelo aviso! {nota} Vamos seguir acompanhando a linha.",
    "sem_conferencia": "Obrigado! Registramos o seu relato e ele soma com outros da mesma linha.",
    "sem_dado": "Obrigado! Registramos o seu relato.",
    "assedio": "Recebemos seu relato e a equipe de segurança já foi acionada com a posição do ônibus. Se estiver em perigo, ligue 190. "
               "Para orientação e denúncia de violência contra a mulher, ligue 180. Você não está sozinha.",
    "fora_de_escopo": "Oi! A recarga do Jaé pode ser feita pelo app Jaé ou nos postos de atendimento. Por aqui você também pode avisar sobre ônibus, lotação e espera.",
}


# ao vivo a janela é recalculada a cada minuto: o id sai do próprio evento (tipo, minuto, veículo ou ponto, sentido),
# para a decisão e a gestão do operador continuarem ligadas ao mesmo alerta entre uma carga e outra
IDS_ESTAVEIS = os.environ.get("MC_IDS_ESTAVEIS") == "1"


def _id_estavel(e):
    import hashlib
    chave = "|".join(str(x) for x in (e["tipo"], int(e["detectado_em"]) // 60, e.get("id_veiculo") or "", e.get("stop_id") or "",
                                      e.get("sentido") or ""))
    return "ev-" + hashlib.sha1(chave.encode()).hexdigest()[:8]


def rodar(linha):
    gtfs = le_json(os.path.join(BRUTO, "gtfs.json"))
    pontos = gtfs["pontos"]
    chegadas = le_csv(os.path.join(BRUTO, "chegadas.csv"))
    for c in chegadas:
        c["t"] = ts(c["chegada_observada"])
    intervalos = le_csv(os.path.join(PRATA, "intervalos.csv"))
    for i in intervalos:
        i["t_atual"], i["intervalo_s"] = int(i["t_atual"]), int(i["intervalo_s"])
    por_veiculo = defaultdict(list)
    for p in le_csv(os.path.join(PRATA, "posicoes.csv")):
        p["minuto"] = int(p["minuto"]); por_veiculo[p["id_veiculo"]].append(p)
    ctx = {"chegadas": chegadas, "intervalos": intervalos, "por_veiculo": por_veiculo, "linha": linha}
    eventos = le_json(os.path.join(OURO, "eventos_detectores.json"))

    # ponto que só um sentido atende: o sentido do relato sai do ponto
    dest_ponto = defaultdict(set)
    for shape, seq in gtfs.get("sequencias", {}).items():
        for _, sid in seq:
            dest_ponto[sid].add((gtfs["tracados"].get(shape) or {}).get("destino") or "")
    sentido_do_ponto = {sid: next(iter(ds)) for sid, ds in dest_ponto.items() if len(ds) == 1}

    relatos = []
    for r in le_csv(os.path.join(BRUTO, "relatos.csv")):
        r["t"] = ts(r["recebido_em"])
        bruto = r.pop("estruturado", "")
        r["extraido"] = estruturado(bruto, pontos, sentido_do_ponto) if bruto else \
            extrair(r["texto"], pontos, linha, sorted({v["destino"] for v in gtfs["tracados"].values() if v["destino"]}))
        sid = r["extraido"]["stop_id"]
        r["lat"], r["lon"] = (pontos[sid]["lat"], pontos[sid]["lon"]) if sid else (None, None)
        if r["lat"] is None and r["extraido"]["id_veiculo"]:          # posição do veículo citado
            ps = [p for p in por_veiculo.get(r["extraido"]["id_veiculo"], []) if p["minuto"] <= r["t"]]
            if ps:
                r["lat"], r["lon"] = float(ps[-1]["lat"]), float(ps[-1]["lon"])
        r["conferencia"], r["nota"] = conferir(r, ctx)
        e = _ligar(r, eventos) if r["conferencia"] != "nao_confirmado" else None
        if e:
            e["relatos"].append(r["id_relato"]); r["evento"] = e
        relatos.append(r)

    # relatos que viram evento próprio: o GPS não enxerga lotação, ar-condicionado nem condução
    lot = defaultdict(list)
    for r in relatos:
        tr = r["extraido"]["tipo_relato"]
        if tr == "lotacao":
            lot[r["extraido"]["sentido"] or "?"].append(r)
        elif tr == "assedio":
            # segurança primeiro: vira evento mesmo sem confirmação; o GPS só ajuda a localizar o veículo
            v = r["extraido"]["id_veiculo"]
            e = {"detectado_em": r["t"] + 20, "tipo": "assedio", "servico": linha, "id_veiculo": v, "stop_id": r["extraido"]["stop_id"],
                 "descricao": f"Assédio · {v or 'linha ' + linha}"
                              + (f" · sentido {r['extraido']['sentido']}" if r["extraido"]["sentido"] else ""),
                 "evidencia": f"relato {r['id_relato']} ({r['canal']}) às {hora_rio(r['t'])}; GPS: {r['nota']}",
                 "confianca": 0.7 if r["conferencia"] == "confirmado" else 0.5, "modelo_detector": f"relato-cidadao+{r['extraido']['extrator']}",
                 "sentido": r["extraido"]["sentido"], "lat": r["lat"], "lon": r["lon"], "veiculos": [v] if v else [],
                 "metricas": {}, "relatos": [r["id_relato"]], "dado_sensivel": True}
            eventos.append(e); r["evento"] = e
        elif tr in ("ar_condicionado", "conducao") and r["conferencia"] == "confirmado":
            v = r["extraido"]["id_veiculo"]
            e = {"detectado_em": r["t"] + 30, "tipo": tr, "servico": linha, "id_veiculo": v, "stop_id": "",
                 "descricao": {"ar_condicionado": f"Ar-condicionado desligado · {v}",
                               "conducao": f"Direção perigosa · {v}"}[tr],
                 "evidencia": f"relato {r['id_relato']} ({r['canal']}) às {hora_rio(r['t'])}; GPS: {r['nota']}",
                 "confianca": 0.55, "modelo_detector": f"relato-cidadao+{r['extraido']['extrator']}", "sentido": "",
                 "lat": r["lat"], "lon": r["lon"], "veiculos": [v], "metricas": {}, "relatos": [r["id_relato"]]}
            eventos.append(e); r["evento"] = e
    # não parou no ponto: só vira alerta com a passagem do veículo confirmada no GPS; relatos do mesmo veículo e ponto somam
    np = {}
    for r in sorted(relatos, key=lambda r: r["t"]):
        x = r["extraido"]
        if x["tipo_relato"] != "nao_parou" or r["conferencia"] != "confirmado":
            continue
        v = x["id_veiculo"] or r["nota"].split(" ")[0]
        e = np.get((v, x["stop_id"]))
        if e and r["t"] - e["detectado_em"] <= 900:
            e["relatos"].append(r["id_relato"]); e["confianca"] = round(min(0.9, e["confianca"] + 0.15), 2)
            e["metricas"]["relatos"] = len(e["relatos"]); r["evento"] = e
            continue
        e = {"detectado_em": r["t"] + 30, "tipo": "nao_parou", "servico": linha, "id_veiculo": v, "stop_id": x["stop_id"],
             "descricao": f"Não parou no ponto · {v} · {x['ponto']}",
             "evidencia": f"relato {r['id_relato']} ({r['canal']}) às {hora_rio(r['t'])}; GPS: {r['nota']}",
             "confianca": 0.6, "modelo_detector": f"relato-cidadao+{x['extrator']}", "sentido": x["sentido"],
             "lat": r["lat"], "lon": r["lon"], "veiculos": [v], "metricas": {"relatos": 1}, "relatos": [r["id_relato"]]}
        np[(v, x["stop_id"])] = e
        eventos.append(e); r["evento"] = e

    for sentido, rs in lot.items():
        rs.sort(key=lambda r: r["t"])
        # relatos de lotação no mesmo sentido dentro de 60 min formam um evento; ele nasce no 2º relato
        if len(rs) >= 2 and rs[-1]["t"] - rs[0]["t"] <= 3600:
            ult = rs[-1]
            e = {"detectado_em": ult["t"] + 30, "tipo": "lotacao", "servico": linha, "id_veiculo": "", "stop_id": ult["extraido"]["stop_id"],
                 "descricao": f"Lotação · sentido {sentido} · {len(rs)} relatos · {hora_rio(rs[0]['t'])} a {hora_rio(ult['t'])}",
                 "evidencia": "relatos " + ", ".join(f"{r['id_relato']} em {r['extraido']['ponto'] or '?'} às {hora_rio(r['t'])}" for r in rs),
                 "confianca": round(min(0.85, 0.35 + 0.2 * len(rs)), 2), "modelo_detector": f"relato-cidadao+{ult['extraido']['extrator']}",
                 "sentido": sentido, "lat": ult["lat"], "lon": ult["lon"], "veiculos": [], "metricas": {"relatos": len(rs)},
                 "relatos": [r["id_relato"] for r in rs]}
            eventos.append(e)
            for r in rs:
                r["evento"] = e

    eventos.sort(key=lambda e: e["detectado_em"])
    usados = set()
    for n, e in enumerate(eventos, 1):
        i = _id_estavel(e) if IDS_ESTAVEIS else f"ev-{n:04d}"
        while i in usados:                                  # mesmo tipo, minuto e alvo: raro, mas o id não pode repetir
            i += "x"
        usados.add(i)
        e["id_evento"] = i
    for r in relatos:
        r["id_evento"] = r.pop("evento", {}).get("id_evento", "")
        chave = "assedio" if r["extraido"]["tipo_relato"] == "assedio" else r["conferencia"]
        r["resposta"] = RESPOSTA[chave].format(nota=r["nota"])
        r["dado_sensivel"] = r["extraido"]["tipo_relato"] == "assedio"

    grava_json(os.path.join(OURO, "eventos_detalhe.json"), eventos)
    grava_csv(os.path.join(OURO, "eventos.csv"), [{**e, "detectado_em": iso(e["detectado_em"])} for e in eventos], COLUNAS_EVENTOS)
    grava_json(os.path.join(OURO, "relatos.json"), relatos)
    conf = defaultdict(int)
    for r in relatos:
        conf[r["conferencia"]] += 1
    print(f"  relatos: {len(relatos)} processados {dict(conf)}; {sum(1 for r in relatos if r['id_evento'])} ligados a evento; "
          f"eventos.csv com {len(eventos)} eventos")
