"""Etapa 6: carrega a linha no Postgres (banco "mobilidade" na VPS, ver backend/esquema.sql).

Lê o lake da linha (bruto, prata, ouro) e troca tudo o que é dessa linha numa transação só:
apaga a linha (as tabelas filhas caem em cascata) e insere de novo. Decisões e gestão de alertas,
que são escritas pelo operador, não são tocadas.

Ids ganham o prefixo da linha (629-ev-0004, 629-r01, 629-vg-0012) para não colidir entre linhas.
Precisa de DATABASE_URL (arquivo prototipo/.env) e do psycopg (prototipo/.venv).
"""
import json, os, re
from collections import defaultdict
from catalogo_alertas import CATALOGO, RESPONSAVEIS
from comum import BRUTO, OURO, PRATA, RAIZ, Tracado, gtfs_linhas, le_csv, le_json

# uma cor por linha na tela; a do GTFS é do consórcio e se repete (629 e 483 têm a mesma)
# ordem fixa da paleta categórica validada (skill dataviz); a linha sempre aparece com o número ao lado da cor
PALETA = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]


def _env():
    arq = os.path.join(RAIZ, ".env")
    if os.path.exists(arq):
        for l in open(arq, encoding="utf-8"):
            if "=" in l and not l.lstrip().startswith("#"):
                k, v = l.strip().split("=", 1)
                os.environ.setdefault(k, v)
    return os.environ["DATABASE_URL"]


def conectar():
    import psycopg
    return psycopg.connect(_env())


def garantir_esquema(con):
    with open(os.path.join(RAIZ, "backend", "esquema.sql"), encoding="utf-8") as f:
        con.execute(f.read())
    for k, v in RESPONSAVEIS.items():
        con.execute("INSERT INTO responsaveis VALUES (%s,%s) ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome", (k, v))
    for tipo, c in CATALOGO.items():
        con.execute("""INSERT INTO alerta_tipos VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (tipo) DO UPDATE SET nome=EXCLUDED.nome, categoria=EXCLUDED.categoria, prioridade=EXCLUDED.prioridade,
              sla_min=EXCLUDED.sla_min, horizonte=EXCLUDED.horizonte, aviso_publico=EXCLUDED.aviso_publico,
              dado_sensivel=EXCLUDED.dado_sensivel, nota=EXCLUDED.nota, acoes=EXCLUDED.acoes, responsaveis=EXCLUDED.responsaveis""",
                    (tipo, c["nome"], c["categoria"], c["prioridade"], c["sla_min"], c["horizonte"], c["aviso_publico"],
                     bool(c.get("dado_sensivel")), c.get("nota"), json.dumps([{"id": a, "rotulo": r} for a, r in c["acoes"]],
                     ensure_ascii=False), list(c["responsaveis"])))


def _pt(lat, lon):
    return None if lat in (None, "") or lon in (None, "") else f"SRID=4326;POINT({float(lon)} {float(lat)})"


def _ts(t):
    return None if t in (None, "") else float(t)


def rodar(linha):
    gtfs = le_json(os.path.join(BRUTO, "gtfs.json"))
    posicoes = le_csv(os.path.join(PRATA, "posicoes.csv"))
    viagens = le_csv(os.path.join(PRATA, "viagens.csv"))
    emb_arq = os.path.join(PRATA, "embarques.csv")
    embarques = le_csv(emb_arq) if os.path.exists(emb_arq) else []
    frota = le_json(os.path.join(OURO, "frota.json"))
    eventos = le_json(os.path.join(OURO, "eventos_detalhe.json"))
    triagem = {t["id_evento"]: t for t in le_json(os.path.join(OURO, "triagem.json"))}
    relatos = le_json(os.path.join(OURO, "relatos.json"))
    chegadas = le_csv(os.path.join(BRUTO, "chegadas.csv"))
    P = lambda x: f"{linha}-{x}" if x else None

    rota = next((r for r in gtfs_linhas("routes.txt") if r["route_short_name"] == linha), {})
    nome = rota.get("route_long_name") or linha

    # ---------- traçados e sentido (ida = direction_id 0, volta = 1; linha de um traçado só = circular) ----------
    sent_gps = defaultdict(lambda: defaultdict(int))
    for p in posicoes:
        if p["shape_id"]:
            sent_gps[p["shape_id"]][p["sentido"]] += 1
    tracados, sentido_shape, destino_sentido = {}, {}, {}
    for sid, tr in gtfs["tracados"].items():
        if len(tr["pontos"]) < 2:
            continue
        d = tr.get("direction_id")
        if len(gtfs["tracados"]) == 1:
            s = "circular"
        elif d in ("0", "1"):
            s = "ida" if d == "0" else "volta"
        else:
            g = sent_gps.get(sid)
            s = max(g, key=g.get) if g else "ida"
        tracados[sid] = Tracado([tuple(x) for x in tr["pontos"]])
        sentido_shape[sid] = s
        if tr.get("destino"):
            destino_sentido[tr["destino"]] = s

    # ---------- estado de cada veículo em cada minuto ----------
    minutos_pos = sorted({int(p["minuto"]) for p in posicoes})
    ini, fim = minutos_pos[0], minutos_pos[-1]
    janela = list(range(ini, fim + 60, 60))
    pos_v = defaultdict(dict)
    for p in posicoes:
        pos_v[p["id_veiculo"]][int(p["minuto"])] = p
    viag_v = defaultdict(list)
    for v in viagens:
        viag_v[v["id_veiculo"]].append(v)
    estados = []
    for veic, pm in pos_v.items():
        primeiro, ultimo = min(pm), max(pm)
        ult = None
        for m in janela:
            p = pm.get(m)
            if p is None and ult is not None and m - int(ult["minuto"]) <= 120:
                p = ult                                         # buraco de 1 a 2 min no GPS: mantém o último estado
            if p is None:
                if m < primeiro:
                    estados.append((linha, veic, m, "fora", None, None, None, None, None, None, None, None))
                else:                                           # já operou e sumiu
                    lat, lon = (float(ult["lat"]), float(ult["lon"])) if ult else (None, None)
                    estados.append((linha, veic, m, "sem_sinal", None, None, None, lat, lon, None, None, None))
                continue
            ult = p
            lat, lon, vel = float(p["lat"]), float(p["lon"]), float(p["velocidade"] or 0)
            if p["em_garagem"] == "1":
                estados.append((linha, veic, m, "garagem", None, None, None, lat, lon, vel, None, None))
                continue
            vg = next((v for v in viag_v[veic] if int(v["inicio"]) <= m <= int(v["fim"])), None)
            sid = (vg["shape_id"] if vg else None) or p["shape_id"] or None
            if not sid or sid not in tracados:
                estados.append((linha, veic, m, "sem_tracado", None, None, None, lat, lon, vel, P(vg["id_viagem"]) if vg else None, None))
                continue
            dist, prog = tracados[sid].projeta(lat, lon)
            pct = round(prog / (tracados[sid].acum[-1] or 1), 4)
            estados.append((linha, veic, m, "em_viagem", sid, sentido_shape[sid], pct, lat, lon, vel, P(vg["id_viagem"]) if vg else None, round(dist)))

    con = conectar()
    with con, con.cursor() as cur:
        garantir_esquema(con)
        cur.execute("""INSERT INTO replay VALUES (1, to_timestamp(%s), to_timestamp(%s), %s)
                       ON CONFLICT (id) DO UPDATE SET inicio = LEAST(replay.inicio, EXCLUDED.inicio), fim = GREATEST(replay.fim, EXCLUDED.fim)""",
                    (ini, fim + 60, "GPS real da SMTR, replay de sábado 21/11/2026 das 10h às 11h30 (hora do Rio)"))
        cur.execute("SELECT linha FROM linhas ORDER BY linha")
        existentes = [r[0] for r in cur.fetchall()]
        ordem = sorted(set(existentes) | {linha})
        cor = PALETA[ordem.index(linha) % len(PALETA)]
        cur.execute("DELETE FROM linhas WHERE linha = %s", (linha,))
        vs = frota["veiculos"]
        cur.execute("INSERT INTO linhas (linha, nome, cor, cor_gtfs, consorcio, operadoras) VALUES (%s,%s,%s,%s,%s,%s)",
                    (linha, nome, cor, "#" + rota["route_color"] if rota.get("route_color") else None,
                     max((v["consorcio"] for v in vs if v.get("consorcio")), key=[v.get("consorcio") for v in vs].count, default=None),
                     sorted({v["operadora"] for v in vs if v.get("operadora")})))

        for sid, tr in tracados.items():
            g = gtfs["tracados"][sid]
            wkt = "SRID=4326;LINESTRING(" + ",".join(f"{lon} {lat}" for lat, lon in tr.pts) + ")"
            cur.execute("INSERT INTO tracados VALUES (%s,%s,%s,%s,%s,%s,%s)",
                        (sid, linha, int(g["direction_id"]) if g.get("direction_id") not in (None, "") else None,
                         sentido_shape[sid], g.get("destino"), round(tr.acum[-1]), wkt))
        for sid, pt in gtfs["pontos"].items():
            cur.execute("""INSERT INTO pontos VALUES (%s,%s,%s) ON CONFLICT (stop_id) DO UPDATE SET nome = EXCLUDED.nome""",
                        (sid, pt["nome"], _pt(pt["lat"], pt["lon"])))
        seqs = {(c["shape_id"], int(c["stop_sequence"])): c["stop_id"] for c in chegadas if c["shape_id"] in tracados}
        for (sid, seq), stop in sorted(seqs.items()):
            pt = gtfs["pontos"].get(stop)
            pct = round(tracados[sid].projeta(pt["lat"], pt["lon"])[1] / (tracados[sid].acum[-1] or 1), 4) if pt else None
            cur.execute("INSERT INTO linha_pontos VALUES (%s,%s,%s,%s,%s)", (linha, sid, seq, stop, pct))

        for v in vs:
            mi = v["minutos"]
            cur.execute("INSERT INTO veiculos VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        (linha, v["id_veiculo"], v.get("consorcio"), v.get("operadora"), mi["em_viagem"], mi["sem_tracado"],
                         mi["garagem"], mi["sem_sinal"], v["viagens_completas"], v["km"], v["embarques"], v["sinal_pct"],
                         v["tracado_pct"], json.dumps(v.get("perfil_usuario") or {}, ensure_ascii=False), v.get("validadores") or []))
        conhecidos = {v["id_veiculo"] for v in vs}
        with cur.copy("COPY estado_minuto (linha, id_veiculo, minuto, estado, shape_id, sentido, pct, lat, lon, velocidade, id_viagem, dist_m) FROM STDIN") as cp:
            from datetime import datetime, timezone
            for e in estados:
                if e[1] in conhecidos:
                    cp.write_row((e[0], e[1], datetime.fromtimestamp(e[2], timezone.utc), *e[3:]))
        for v in viagens:
            if v["id_veiculo"] not in conhecidos:
                continue
            cur.execute("""INSERT INTO viagens VALUES (%s,%s,%s,%s,%s,%s,to_timestamp(%s),to_timestamp(%s),%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (P(v["id_viagem"]), linha, v["id_veiculo"], v["shape_id"], sentido_shape.get(v["shape_id"]), v["sentido"],
                         _ts(v["inicio"]), _ts(v["fim"]), int(v["minutos"]), int(v["inicio_pct"]), int(v["fim_pct"]), v["situacao"],
                         int(v["pontos_atendidos"]), float(v["km"]), float(v["velocidade_kmh"]), int(v["embarques"] or 0)))
        with cur.copy("COPY embarques (linha, t, id_veiculo, id_viagem, tipo_usuario, geom) FROM STDIN") as cp:
            from datetime import datetime, timezone
            for b in embarques:
                cp.write_row((linha, datetime.fromtimestamp(int(b["t"]), timezone.utc), b["id_veiculo"],
                              P(b["id_viagem"]), b["tipo_usuario"], _pt(b.get("lat"), b.get("lon"))))

        for e in eventos:
            cur.execute("""INSERT INTO eventos VALUES (%s,%s,%s,to_timestamp(%s),%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (P(e["id_evento"]), linha, e["tipo"], e["detectado_em"], e.get("id_veiculo") or None, e.get("stop_id") or None,
                         e["descricao"], e.get("evidencia"), e.get("confianca"), e.get("modelo_detector"), e.get("sentido") or None,
                         destino_sentido.get(e.get("sentido")) or ("circular" if len(tracados) == 1 else None),
                         _pt(e.get("lat"), e.get("lon")), [x for x in e.get("veiculos", []) if x],
                         json.dumps(e.get("metricas") or {}, ensure_ascii=False), bool(e.get("dado_sensivel"))))
            t = triagem[e["id_evento"]]
            cur.execute("""INSERT INTO triagem VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (P(t["id_evento"]), t["avaliado_em"], t["modelo_triagem"], t["confianca_triagem"], t["recomendacao"],
                         t["texto_sugerido"] or None, re.sub(r"\bev-(\d{4})", linha + r"-ev-\1", t["justificativa"] or ""), t["acao_operacional"], [P(x) for x in t["relacionados"]],
                         t["prioridade"], t["categoria"], t["sla_min"], t["horizonte"], t["aviso_publico"],
                         t["responsavel_sugerido"], t["acoes_sugeridas"]))
        for r in relatos:
            cur.execute("""INSERT INTO relatos VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (P(r["id_relato"]), linha, r["recebido_em"], r["canal"], r["contato"], r["texto"],
                         json.dumps(r["extraido"], ensure_ascii=False), _pt(r.get("lat"), r.get("lon")), r["conferencia"],
                         r["nota"], P(r["id_evento"]), r["resposta"], bool(r.get("dado_sensivel"))))
    con.close()
    print(f"  banco: linha {linha} ({nome}) com {len(tracados)} traçados, {len(vs)} veículos, {len(estados)} estados por minuto, "
          f"{len(viagens)} viagens, {len(embarques)} embarques, {len(eventos)} alertas e {len(relatos)} relatos")
