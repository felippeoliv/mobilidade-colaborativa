"""Etapa 8: carrega a linha no Postgres (banco "mobilidade" na VPS, ver backend/esquema.sql).

Lê o lake da linha (bruto, prata, ouro) e troca tudo o que é dessa linha numa transação só:
apaga a linha (as tabelas filhas caem em cascata) e insere de novo. Decisões e gestão de alertas,
que são escritas pelo operador, não são tocadas.

Ids ganham o prefixo da linha (629-ev-0004, 629-r01, 629-vg-0012) para não colidir entre linhas.
Precisa de DATABASE_URL (arquivo console/.env) e do psycopg (console/.venv).

Variáveis (o coletor ao vivo, pipeline/ao_vivo.py, usa todas; sem elas é a carga do replay no public):
  MC_SCHEMA        schema de destino (public = replay, vivo = ao vivo)
  MC_JANELA        "ini,fim" em epoch: janela fixa da tela; sem ela, do primeiro ao último minuto com posição
  MC_FONTE_TEXTO   descrição da fonte gravada em replay.fonte
  MC_SEM_ESQUEMA   1 = não reaplica o esquema nem o catálogo (o coletor aplica uma vez ao subir)
  MC_HISTORICO     0 = não consolida o histórico (padrão: consolida quando o destino é o schema vivo)
  MC_HIST_MATURACAO_MIN  minutos que uma posição espera na janela antes de ir para o histórico (10)
"""
import json, os, re, sys
from collections import defaultdict
import crivo
from catalogo_alertas import CATALOGO, RESPONSAVEIS
import episodios
from comum import BRUTO, OURO, PRATA, RAIZ, Tracado, gtfs_linhas, le_csv, le_json

sys.path.insert(0, RAIZ)
from backend.fontes import HISTORICO as H, aplicar_esquema, search_path  # noqa: E402

SCHEMA = os.environ.get("MC_SCHEMA", "public")
JANELA = os.environ.get("MC_JANELA", "")
FONTE_TEXTO = os.environ.get("MC_FONTE_TEXTO", "GPS real da SMTR, replay de sábado 21/11/2026 das 10h às 11h30 (hora do Rio)")

CONSOLIDA = SCHEMA == "vivo" and bool(JANELA) and os.environ.get("MC_HISTORICO", "1") != "0"
MATURACAO_S = int(os.environ.get("MC_HIST_MATURACAO_MIN", "10")) * 60
# Viagem e alerta só entram no histórico quando começam longe da borda antiga da janela: o que encosta nela está cortado
# (a viagem já vinha de antes, o alerta foi contado a partir do corte) e mudaria de identidade a cada minuto.
BORDA_VIAGEM_S = 10 * 60          # o mesmo GAP_MAX da etapa 3: além disso é viagem nova de qualquer jeito
BORDA_EVENTO_S = 30 * 60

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
    con = psycopg.connect(_env())
    con.execute(f"SET search_path TO {search_path(SCHEMA)}")
    return con


def garantir_esquema(con):
    aplicar_esquema(con)
    con.execute(f"SET search_path TO {search_path(SCHEMA)}")
    for k, v in RESPONSAVEIS.items():
        con.execute("INSERT INTO responsaveis VALUES (%s,%s) ON CONFLICT (id) DO UPDATE SET nome = EXCLUDED.nome", (k, v))
    crivo.gravar(con)
    for tipo, c in CATALOGO.items():
        con.execute("""INSERT INTO alerta_tipos VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (tipo) DO UPDATE SET nome=EXCLUDED.nome, categoria=EXCLUDED.categoria, prioridade=EXCLUDED.prioridade,
              sla_min=EXCLUDED.sla_min, horizonte=EXCLUDED.horizonte, aviso_publico=EXCLUDED.aviso_publico,
              dado_sensivel=EXCLUDED.dado_sensivel, nota=EXCLUDED.nota, acoes=EXCLUDED.acoes, responsaveis=EXCLUDED.responsaveis""",
                    (tipo, c["nome"], c["categoria"], c["prioridade"], c["sla_min"], c["horizonte"], c["aviso_publico"],
                     bool(c.get("dado_sensivel")), c.get("nota"), json.dumps([{"id": a, "rotulo": r} for a, r in c["acoes"]],
                     ensure_ascii=False), list(c["responsaveis"])))


def consolidar(cur, linha, ini, fim):
    """Leva para o schema historico o que acabou de ser carregado no vivo, na mesma transação. ini e fim: primeiro e
    último minuto da janela (epoch). Idempotente: posição entra uma vez (cursor por linha), o resto é upsert."""
    cur.execute(f"SELECT extract(epoch FROM ate)::bigint FROM {H}.consolidado WHERE linha = %s", (linha,))
    r = cur.fetchone()
    de, ate = (r[0] if r else ini - 60), fim - MATURACAO_S
    lacuna = max(0, (ini - 60 - de) // 60) if r else 0          # coletor parado mais tempo que a janela
    n_pos = 0
    if ate > de:
        cur.execute(f"""INSERT INTO {H}.posicoes (linha, id_veiculo, minuto, estado, shape_id, sentido, pct, lat, lon, velocidade, dist_m)
            SELECT linha, id_veiculo, minuto, estado, shape_id, sentido, pct, lat, lon, velocidade, dist_m FROM estado_minuto
            WHERE linha = %s AND estado IN ('em_viagem','sem_tracado','garagem')
              AND minuto > to_timestamp(%s) AND minuto <= to_timestamp(%s)
            ON CONFLICT DO NOTHING""", (linha, de, ate))
        n_pos = cur.rowcount
        cur.execute(f"""INSERT INTO {H}.consolidado (linha, ate) VALUES (%s, to_timestamp(%s))
            ON CONFLICT (linha) DO UPDATE SET ate = EXCLUDED.ate, atualizado_em = now()""", (linha, ate))
    cur.execute(f"""INSERT INTO {H}.viagens (linha, id_veiculo, inicio, fim, shape_id, sentido, destino, minutos, inicio_pct, fim_pct,
                                             situacao, pontos_atendidos, km, velocidade_kmh, embarques)
        SELECT linha, id_veiculo, inicio, fim, shape_id, sentido, destino, minutos, inicio_pct, fim_pct, situacao,
               pontos_atendidos, km, velocidade_kmh, embarques
        FROM viagens WHERE linha = %s AND inicio > to_timestamp(%s)
        ON CONFLICT (linha, id_veiculo, inicio) DO UPDATE SET fim = EXCLUDED.fim, shape_id = EXCLUDED.shape_id,
          sentido = EXCLUDED.sentido, destino = EXCLUDED.destino, minutos = EXCLUDED.minutos, inicio_pct = EXCLUDED.inicio_pct,
          fim_pct = EXCLUDED.fim_pct, situacao = EXCLUDED.situacao, pontos_atendidos = EXCLUDED.pontos_atendidos, km = EXCLUDED.km,
          velocidade_kmh = EXCLUDED.velocidade_kmh, embarques = EXCLUDED.embarques, atualizado_em = now()
        WHERE {H}.viagens.fim IS DISTINCT FROM EXCLUDED.fim OR {H}.viagens.situacao IS DISTINCT FROM EXCLUDED.situacao
           OR {H}.viagens.embarques IS DISTINCT FROM EXCLUDED.embarques""", (linha, ini + BORDA_VIAGEM_S))
    cur.execute(f"""INSERT INTO {H}.eventos (id_evento, linha, tipo, detectado_em, id_veiculo, stop_id, descricao, evidencia, confianca,
                                             modelo_detector, destino, sentido, geom, veiculos, metricas, dado_sensivel,
                                             prioridade, categoria, recomendacao, modelo_triagem, contexto, nivel_comunicacao)
        SELECT e.id_evento, e.linha, e.tipo, e.detectado_em, e.id_veiculo, e.stop_id, e.descricao, e.evidencia, e.confianca,
               e.modelo_detector, e.destino, e.sentido, e.geom, e.veiculos, e.metricas, e.dado_sensivel,
               t.prioridade, t.categoria, t.recomendacao, t.modelo_triagem, e.contexto, t.nivel_comunicacao
        FROM eventos e LEFT JOIN triagem t USING (id_evento)
        WHERE e.linha = %s AND (e.detectado_em >= to_timestamp(%s) OR EXISTS (SELECT 1 FROM {H}.eventos h WHERE h.id_evento = e.id_evento))
        ON CONFLICT (id_evento) DO UPDATE SET descricao = EXCLUDED.descricao, evidencia = EXCLUDED.evidencia,
          confianca = EXCLUDED.confianca, geom = EXCLUDED.geom, veiculos = EXCLUDED.veiculos, metricas = EXCLUDED.metricas,
          prioridade = EXCLUDED.prioridade, categoria = EXCLUDED.categoria, recomendacao = EXCLUDED.recomendacao,
          modelo_triagem = EXCLUDED.modelo_triagem, contexto = EXCLUDED.contexto, nivel_comunicacao = EXCLUDED.nivel_comunicacao,
          ultima_volta = now(), voltas = {H}.eventos.voltas + 1""",
                (linha, ini + BORDA_EVENTO_S))
    n_ev = cur.rowcount
    cur.execute(f"""INSERT INTO {H}.relatos (id_relato, linha, recebido_em, canal, texto, extraido, conferencia, nota, id_evento, dado_sensivel)
        SELECT id_relato, linha, recebido_em, canal, CASE WHEN dado_sensivel THEN NULL ELSE texto END, extraido, conferencia, nota,
               id_evento, dado_sensivel
        FROM relatos WHERE linha = %s
        ON CONFLICT (id_relato) DO UPDATE SET conferencia = EXCLUDED.conferencia, nota = EXCLUDED.nota, id_evento = EXCLUDED.id_evento,
          extraido = EXCLUDED.extraido, atualizado_em = now()
        WHERE {H}.relatos.conferencia IS DISTINCT FROM EXCLUDED.conferencia OR {H}.relatos.id_evento IS DISTINCT FROM EXCLUDED.id_evento""",
                (linha,))
    return n_pos, n_ev, lacuna


def _semear_episodios(cur, linha, agora):
    """Primeira carga depois da mudança: os alertas que já estão no banco viram episódios com o id que têm, para a tratativa
    em andamento não se perder."""
    cur.execute("SELECT 1 FROM alerta_episodios WHERE linha = %s LIMIT 1", (linha,))
    if cur.fetchone():
        return
    cur.execute("""SELECT id_evento, tipo, destino, veiculos, id_veiculo, stop_id, extract(epoch FROM detectado_em)
                   FROM eventos WHERE linha = %s""", (linha,))
    linhas = [(linha, i[len(linha) + 1:], episodios.chave({"tipo": t, "sentido": d, "veiculos": v, "id_veiculo": iv, "stop_id": st}, linha),
               float(em), agora) for i, t, d, v, iv, st, em in cur.fetchall()]
    cur.executemany("""INSERT INTO alerta_episodios (linha, id, chave, detectado_em, ultimo_visto)
                       VALUES (%s,%s,%s,to_timestamp(%s),to_timestamp(%s)) ON CONFLICT DO NOTHING""", [(a, b, c, d, e) for a, b, c, d, e in linhas])


def _unir_episodios(cur, linha, agora, eventos, triagem, relatos):
    """Troca os ids brutos do detector pelos ids dos episódios e guarda a chave de cada um (ver episodios.py).
    Mexe nas listas no lugar; a tratativa, ligada ao id do episódio, sobrevive à recarga."""
    cur.execute("""SELECT chave, id, extract(epoch FROM detectado_em), extract(epoch FROM ultimo_visto), reincidente_de
                   FROM alerta_episodios WHERE linha = %s""", (linha,))
    guardados = [{"chave": c, "id": i, "detectado_em": float(d), "ultimo_visto": float(u), "reincidente_de": r} for c, i, d, u, r in cur.fetchall()]
    mapa, grav = episodios.reconciliar(linha, eventos, guardados, agora)
    ids = {k: v["id"] for k, v in mapa.items()}
    for e in eventos:
        m = mapa[e["id_evento"]]
        e["reincidente_de"] = m["reincidente_de"]
        e["detectado_em"] = m["detectado_em"]
        e["id_evento"] = m["id"]
    for k in list(triagem):
        t = triagem.pop(k)
        t["id_evento"] = ids.get(k, k)
        t["relacionados"] = [ids.get(x, x) for x in t.get("relacionados") or []]
        t["justificativa"] = re.sub(r"(?<![\w-])(ev-[0-9a-f]{4,}x*)", lambda m: ids.get(m.group(1), m.group(1)), t.get("justificativa") or "")
        triagem[t["id_evento"]] = t
    for r in relatos:
        r["id_evento"] = ids.get(r["id_evento"], r["id_evento"]) if r.get("id_evento") else r.get("id_evento")
    cur.executemany("""INSERT INTO alerta_episodios (linha, id, chave, detectado_em, ultimo_visto, reincidente_de)
                       VALUES (%s,%s,%s,to_timestamp(%s),to_timestamp(%s),%s)
                       ON CONFLICT (linha, id) DO UPDATE SET ultimo_visto = EXCLUDED.ultimo_visto, detectado_em = EXCLUDED.detectado_em""",
                    [(linha, g["id"], g["chave"], g["detectado_em"], g["ultimo_visto"], g["reincidente_de"]) for g in grav])
    cur.execute("DELETE FROM alerta_episodios WHERE linha = %s AND ultimo_visto < to_timestamp(%s)", (linha, agora - 7 * 86400))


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
    trips_linha = [t for t in gtfs_linhas("trips.txt") if t["trip_short_name"] == linha]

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
    if JANELA:                                              # ao vivo: a janela é a do coletor, mesmo com minutos sem posição
        a, b = (int(x) for x in JANELA.split(","))
        ini, fim = a, b - 60
    else:
        ini, fim = minutos_pos[0], minutos_pos[-1]
    janela = list(range(ini, fim + 60, 60))
    # uma viagem do GTFS por traçado, para o GTFS-Realtime: a do tipo de dia do fim da janela, quando existe
    from datetime import datetime as _dt
    from comum import RIO
    wd = _dt.fromtimestamp(fim, RIO).weekday()
    servico_hoje = "D_REG" if wd == 6 else "S_REG" if wd == 5 else "U_REG"
    trip_do_shape = {}
    for t in sorted(trips_linha, key=lambda t: t["service_id"] != servico_hoje):
        trip_do_shape.setdefault(t["shape_id"], t["trip_id"])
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
        if os.environ.get("MC_SEM_ESQUEMA") != "1":
            garantir_esquema(con)
        if JANELA:                                          # ao vivo: a janela anda, troca inteira
            cur.execute("""INSERT INTO replay VALUES (1, to_timestamp(%s), to_timestamp(%s), %s)
                           ON CONFLICT (id) DO UPDATE SET inicio = EXCLUDED.inicio, fim = EXCLUDED.fim, fonte = EXCLUDED.fonte""",
                        (ini, fim + 60, FONTE_TEXTO))
        else:
            cur.execute("""INSERT INTO replay VALUES (1, to_timestamp(%s), to_timestamp(%s), %s)
                           ON CONFLICT (id) DO UPDATE SET inicio = LEAST(replay.inicio, EXCLUDED.inicio), fim = GREATEST(replay.fim, EXCLUDED.fim)""",
                        (ini, fim + 60, FONTE_TEXTO))
        cur.execute("SELECT linha FROM linhas ORDER BY linha")
        existentes = [r[0] for r in cur.fetchall()]
        ordem = sorted(set(existentes) | {linha})
        cor = PALETA[ordem.index(linha) % len(PALETA)]
        if JANELA:
            _semear_episodios(cur, linha, fim)
        cur.execute("DELETE FROM linhas WHERE linha = %s", (linha,))
        if JANELA:                                          # ao vivo: o alerta recalculado é o mesmo alerta, com a tratativa dele
            _unir_episodios(cur, linha, fim, eventos, triagem, relatos)
        vs = frota["veiculos"]
        cur.execute("INSERT INTO linhas (linha, nome, cor, cor_gtfs, route_id, consorcio, operadoras) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    (linha, nome, cor, "#" + rota["route_color"] if rota.get("route_color") else None, rota.get("route_id"),
                     max((v["consorcio"] for v in vs if v.get("consorcio")), key=[v.get("consorcio") for v in vs].count, default=None),
                     sorted({v["operadora"] for v in vs if v.get("operadora")})))

        # executemany: um lote por tabela (linha a linha, cada INSERT paga a ida e volta até o banco)
        cur.executemany("""INSERT INTO tracados (shape_id, linha, direction_id, sentido, destino, comprimento_m, geom, trip_id)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", [
            (sid, linha, int(g["direction_id"]) if g.get("direction_id") not in (None, "") else None,
             sentido_shape[sid], g.get("destino"), round(tr.acum[-1]),
             "SRID=4326;LINESTRING(" + ",".join(f"{lon} {lat}" for lat, lon in tr.pts) + ")", trip_do_shape.get(sid))
            for sid, tr in tracados.items() for g in [gtfs["tracados"][sid]]])
        cur.executemany("""INSERT INTO pontos VALUES (%s,%s,%s) ON CONFLICT (stop_id) DO UPDATE SET nome = EXCLUDED.nome""",
                        [(sid, pt["nome"], _pt(pt["lat"], pt["lon"])) for sid, pt in sorted(gtfs["pontos"].items())])
        if gtfs.get("sequencias"):                          # ao vivo: sequência completa do GTFS, não só os pontos já passados
            seqs = {(sid, int(n)): stop for sid, xs in gtfs["sequencias"].items() if sid in tracados for n, stop in xs}
        else:
            seqs = {(c["shape_id"], int(c["stop_sequence"])): c["stop_id"] for c in chegadas if c["shape_id"] in tracados}
        lp = []
        for (sid, seq), stop in sorted(seqs.items()):
            pt = gtfs["pontos"].get(stop)
            pct = round(tracados[sid].projeta(pt["lat"], pt["lon"])[1] / (tracados[sid].acum[-1] or 1), 4) if pt else None
            lp.append((linha, sid, seq, stop, pct))
        cur.executemany("INSERT INTO linha_pontos VALUES (%s,%s,%s,%s,%s)", lp)

        cur.executemany("""INSERT INTO veiculos (linha, id_veiculo, consorcio, operadora, min_em_viagem, min_sem_tracado,
              min_garagem, min_sem_sinal, viagens_completas, km, embarques, sinal_pct, tracado_pct, perfil_usuario,
              validadores, informado_pct, informado_certo_pct) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", [
            (linha, v["id_veiculo"], v.get("consorcio"), v.get("operadora"), mi["em_viagem"], mi["sem_tracado"],
             mi["garagem"], mi["sem_sinal"], v["viagens_completas"], v["km"], v["embarques"], v["sinal_pct"],
             v["tracado_pct"], json.dumps(v.get("perfil_usuario") or {}, ensure_ascii=False), v.get("validadores") or [],
             v.get("informado_pct"), v.get("informado_certo_pct"))
            for v in vs for mi in [v["minutos"]]])
        conhecidos = {v["id_veiculo"] for v in vs}
        from datetime import datetime, timezone
        with cur.copy("COPY estado_minuto (linha, id_veiculo, minuto, estado, shape_id, sentido, pct, lat, lon, velocidade, id_viagem, dist_m) FROM STDIN") as cp:
            for e in estados:
                if e[1] in conhecidos:
                    cp.write_row((e[0], e[1], datetime.fromtimestamp(e[2], timezone.utc), *e[3:]))
        cur.executemany("""INSERT INTO viagens VALUES (%s,%s,%s,%s,%s,%s,to_timestamp(%s),to_timestamp(%s),%s,%s,%s,%s,%s,%s,%s,%s)""", [
            (P(v["id_viagem"]), linha, v["id_veiculo"], v["shape_id"], sentido_shape.get(v["shape_id"]), v["sentido"],
             _ts(v["inicio"]), _ts(v["fim"]), int(v["minutos"]), int(v["inicio_pct"]), int(v["fim_pct"]), v["situacao"],
             int(v["pontos_atendidos"]), float(v["km"]), float(v["velocidade_kmh"]), int(v["embarques"] or 0))
            for v in viagens if v["id_veiculo"] in conhecidos])
        with cur.copy("COPY embarques (linha, t, id_veiculo, id_viagem, tipo_usuario, geom) FROM STDIN") as cp:
            for b in embarques:
                cp.write_row((linha, datetime.fromtimestamp(int(b["t"]), timezone.utc), b["id_veiculo"],
                              P(b["id_viagem"]), b["tipo_usuario"], _pt(b.get("lat"), b.get("lon"))))

        cur.executemany("""INSERT INTO eventos (id_evento, linha, tipo, detectado_em, id_veiculo, stop_id, descricao, evidencia, confianca,
                             modelo_detector, destino, sentido, geom, veiculos, metricas, dado_sensivel, contexto, reincidente_de)
                           VALUES (%s,%s,%s,to_timestamp(%s),%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", [
            (P(e["id_evento"]), linha, e["tipo"], e["detectado_em"], e.get("id_veiculo") or None, e.get("stop_id") or None,
             e["descricao"], e.get("evidencia"), e.get("confianca"), e.get("modelo_detector"), e.get("sentido") or None,
             destino_sentido.get(e.get("sentido")) or ("circular" if len(tracados) == 1 else None),
             _pt(e.get("lat"), e.get("lon")), [x for x in e.get("veiculos", []) if x],
             json.dumps(e.get("metricas") or {}, ensure_ascii=False), bool(e.get("dado_sensivel")),
             json.dumps(e.get("contexto") or {}, ensure_ascii=False), P(e.get("reincidente_de")))
            for e in eventos])
        cur.executemany("""INSERT INTO triagem (id_evento, avaliado_em, modelo_triagem, confianca_triagem, recomendacao, texto_sugerido,
                             justificativa, acao_operacional, relacionados, prioridade, categoria, sla_min, horizonte, aviso_publico,
                             responsavel_sugerido, acoes_sugeridas, nivel_comunicacao, parecer)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", [
            (P(t["id_evento"]), t["avaliado_em"], t["modelo_triagem"], t["confianca_triagem"], t["recomendacao"],
             t["texto_sugerido"] or None, re.sub(r"(?<![\w-])(ev-[0-9a-f]{4,}x*)", lambda m: linha + "-" + m.group(1), t["justificativa"] or ""),
             t["acao_operacional"], [P(x) for x in t["relacionados"]], t["prioridade"], t["categoria"], t["sla_min"], t["horizonte"],
             t["aviso_publico"], t["responsavel_sugerido"], t["acoes_sugeridas"], t.get("nivel_comunicacao"),
             json.dumps(t.get("parecer") or {}, ensure_ascii=False))
            for e in eventos for t in [triagem[e["id_evento"]]]])
        cur.executemany("""INSERT INTO relatos VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", [
            (P(r["id_relato"]), linha, r["recebido_em"], r["canal"], r["contato"], r["texto"],
             json.dumps(r["extraido"], ensure_ascii=False), _pt(r.get("lat"), r.get("lon")), r["conferencia"],
             r["nota"], P(r["id_evento"]), r["resposta"], bool(r.get("dado_sensivel")))
            for r in relatos])
        hist, erro_hist = None, ""
        if CONSOLIDA:
            try:
                with con.transaction():                     # savepoint: falha no histórico não derruba a carga do ao vivo
                    hist = consolidar(cur, linha, ini, fim)
            except Exception as e:
                erro_hist = f"; HISTÓRICO FALHOU: {str(e)[:160]}"
    con.close()
    print(f"  banco: linha {linha} ({nome}) com {len(tracados)} traçados, {len(vs)} veículos, {len(estados)} estados por minuto, "
          f"{len(viagens)} viagens, {len(embarques)} embarques, {len(eventos)} alertas e {len(relatos)} relatos"
          + (f"; histórico +{hist[0]} posições, {hist[1]} alertas" + (f", LACUNA de {hist[2]} min" if hist[2] else "") if hist else erro_hist))
