#!/usr/bin/env python3
"""Coletor ao vivo: GPS da SMTR minuto a minuto nas linhas do app, janela móvel no schema "vivo" do Postgres.

A cada minuto, depois que o minuto fecha:
  1. baixa da API its.mobilidade.rio o minuto que acabou de fechar, uma consulta por linha (filtro servico),
     e grava no lake: lake/vivo/<linha>/bruto/gps/<dia UTC>.jsonl, um minuto por linha do arquivo, no formato
     da organização ({"minuto_utc", "registros"}). Dia que já saiu da janela é comprimido (.jsonl.gz).
     Na mesma volta, as camadas de contexto: chuva dos pluviômetros do Alerta Rio (pipeline/contexto.py), acumulada
     em public.contexto_chuva.
  2. monta a camada bruta da janela (os últimos MC_JANELA_MIN minutos): gps.csv, chegadas.csv (mesmo método do
     gabarito da organização, scripts/chegadas_observadas.py), gtfs.json, jae.csv (da carga do Jaé) e relatos.csv
     (feedbacks do bot de WhatsApp da janela, já estruturados), contexto.json (chuva da janela) e retro.json
     (decisões do operador por tipo de alerta, para o ajuste de confiança da triagem)
  3. roda as etapas 2 a 8 do pipeline (rodar.py --de 2: o Crivo e a carga) e troca a linha no schema vivo
  4. histórico (schema historico): a carga consolida na mesma transação as posições que amadureceram, as viagens, os
     alertas e os relatos (p6_carregar.consolidar); o coletor registra a cobertura da coleta (o que a API devolveu em
     cada minuto) e a volta (duração, linhas com falha). O vivo é trocado a cada minuto; o historico só cresce.

Na primeira volta, completa a janela com o histórico da API (ela guarda dias). Minuto que falha é tentado de novo
na volta seguinte. O GTFS é recortado uma vez para as linhas (lake/vivo/gtfs/gtfs.zip).

O Jaé não chega em tempo real (horas de atraso no BigQuery): entra pela carga pipeline/carga_jae.py, que grava
lake/vivo/<linha>/bruto/jae/<dia>.csv. Relatos simulados do replay não entram no ao vivo: os relatos daqui são os
feedbacks do bot de WhatsApp (public.feedbacks), que a etapa 4 confere no GPS e liga aos alertas.

  python pipeline/ao_vivo.py                 # contínuo (serviço "coletor" do deploy)
  python pipeline/ao_vivo.py --uma-volta     # uma volta e sai

Variáveis: MC_LINHAS (880,862,863,565,692), MC_JANELA_MIN (180), MC_LAKE_VIVO (console/lake/vivo),
MC_DADOS_ORG (GTFS completo e scripts da organização), DATABASE_URL, MC_HISTORICO (0 desliga o histórico),
MC_HIST_MATURACAO_MIN (10).
"""
import argparse, csv, gzip, importlib.util, io, json, os, subprocess, sys, time, urllib.parse, urllib.request, zipfile
from collections import defaultdict
from datetime import datetime, timezone

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
from comum import GTFS, ORG, RAIZ, RIO, grava_csv, grava_json, pasta  # noqa: E402

URL = "https://its.mobilidade.rio/v1/geolocalizacao/veiculos"
CAMPOS = ["id_veiculo", "modo", "servico", "sentido", "latitude", "longitude", "velocidade", "route_id", "trip_id",
          "shape_id", "direction_id", "datetime"]
CAMPOS_GPS = ["minuto_utc", "datetime", "id_veiculo", "servico", "sentido", "latitude", "longitude", "velocidade",
              "shape_id", "trip_id"]                                        # o mesmo bruto/gps.csv da etapa 1
LINHAS = [x.strip() for x in (os.environ.get("MC_LINHAS") or "880,862,863,565,692").split(",") if x.strip()]
JANELA_MIN = int(os.environ.get("MC_JANELA_MIN", "180"))
VIVO = os.environ.get("MC_LAKE_VIVO") or os.path.join(RAIZ, "lake", "vivo")
GTFS_VIVO = os.path.join(VIVO, "gtfs", "gtfs.zip")
CHEGADAS_PY = os.environ.get("MC_CHEGADAS_PY") or os.path.join(ORG, "scripts", "chegadas_observadas.py")
FOLGA_S = 20                                   # espera depois da virada do minuto antes de pedir o minuto que fechou


def log(*a):
    print(datetime.now(RIO).strftime("%H:%M:%S"), *a, flush=True)


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def epoch(s):
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())


# ---------------------------------------------------------------- API da SMTR
def consulta(params, tentativas=4):
    alvo = URL + "?" + urllib.parse.urlencode(params)
    for i in range(tentativas):
        try:
            req = urllib.request.Request(alvo, headers={"User-Agent": "monitor-colaborativo/1.0"})
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:
            if i == tentativas - 1:
                raise
            time.sleep(2 * (i + 1))


def baixa_minuto(linha, minuto):
    regs, cursor = [], None
    for _ in range(20):
        p = {"minuto_utc": iso(minuto), "limit": 5000, "servico": linha}
        if cursor:
            p["cursor"] = cursor
        j = consulta(p)
        regs += j.get("data", [])
        cursor = j.get("next_cursor")
        if not cursor:
            break
        time.sleep(0.25)
    return [{k: r.get(k) for k in CAMPOS} for r in regs]


# ---------------------------------------------------------------- lake
class Lake:
    """Minutos baixados de uma linha: em disco (jsonl por dia UTC) e na memória só a janela."""

    def __init__(self, linha):
        self.linha = linha
        self.dir = os.path.join(VIVO, linha)
        self.dir_gps = pasta(self.dir, "bruto", "gps")
        self.minutos = {}                                # epoch do minuto -> registros
        self.registrados = set()                         # minutos já gravados em historico.coleta

    def arquivo(self, minuto):
        return os.path.join(self.dir_gps, datetime.fromtimestamp(minuto, timezone.utc).strftime("%Y-%m-%d") + ".jsonl")

    def carregar(self, ini):
        for nome in sorted(os.listdir(self.dir_gps)):
            if not nome.endswith(".jsonl"):
                continue
            with open(os.path.join(self.dir_gps, nome), encoding="utf-8") as f:
                for l in f:
                    try:
                        o = json.loads(l)
                    except ValueError:
                        continue                         # última linha cortada por queda do processo
                    m = epoch(o["minuto_utc"])
                    if m >= ini:
                        self.minutos[m] = o["registros"]

    def gravar(self, minuto, regs):
        with open(self.arquivo(minuto), "a", encoding="utf-8") as f:
            f.write(json.dumps({"minuto_utc": iso(minuto), "registros": regs}, ensure_ascii=False, separators=(",", ":")) + "\n")
        self.minutos[minuto] = regs

    def podar(self, ini):
        for m in [m for m in self.minutos if m < ini]:
            del self.minutos[m]
        self.registrados = {m for m in self.registrados if m >= ini}
        dia_ini = datetime.fromtimestamp(ini, timezone.utc).strftime("%Y-%m-%d")
        for nome in os.listdir(self.dir_gps):           # dia fora da janela: comprime e fica no lake
            if nome.endswith(".jsonl") and nome[:10] < dia_ini:
                orig = os.path.join(self.dir_gps, nome)
                with open(orig, "rb") as a, gzip.open(orig + ".gz", "wb") as b:
                    b.write(a.read())
                os.remove(orig)


# ---------------------------------------------------------------- GTFS recortado e chegadas
def recortar_gtfs():
    """GTFS só com as linhas do app (o completo tem 25 MB e o stop_times inteiro não cabe no ciclo de um minuto)."""
    marca = os.path.join(VIVO, "gtfs", "linhas.json")
    if os.path.exists(GTFS_VIVO) and os.path.exists(marca) and json.load(open(marca)) == sorted(LINHAS) \
            and os.path.getmtime(GTFS_VIVO) >= os.path.getmtime(GTFS):
        return
    pasta(VIVO, "gtfs")
    log(f"recortando o GTFS para {', '.join(LINHAS)}")
    z = zipfile.ZipFile(GTFS)

    def ler(n):
        return list(csv.DictReader(io.TextIOWrapper(z.open(n), "utf-8-sig")))

    def texto(cab, linhas):
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=cab, extrasaction="ignore")
        w.writeheader()
        w.writerows(linhas)
        return buf.getvalue()

    def cab(n):
        return next(csv.reader(io.TextIOWrapper(z.open(n), "utf-8-sig")))

    trips = [t for t in ler("trips.txt") if t["trip_short_name"] in LINHAS]
    ids_trip = {t["trip_id"] for t in trips}
    shapes = {t["shape_id"] for t in trips}
    rotas = {t["route_id"] for t in trips}
    servicos = {t["service_id"] for t in trips}
    st = []
    with z.open("stop_times.txt") as f:
        for r in csv.DictReader(io.TextIOWrapper(f, "utf-8-sig")):
            if r["trip_id"] in ids_trip:
                st.append(r)
    paradas = {r["stop_id"] for r in st}
    filtro = {
        "trips.txt": trips, "stop_times.txt": st,
        "routes.txt": [r for r in ler("routes.txt") if r["route_id"] in rotas],
        "stops.txt": [r for r in ler("stops.txt") if r["stop_id"] in paradas],
        "shapes.txt": [r for r in ler("shapes.txt") if r["shape_id"] in shapes],
        "calendar.txt": [r for r in ler("calendar.txt") if r["service_id"] in servicos],
        "frequencies.txt": [r for r in ler("frequencies.txt") if r["trip_id"] in ids_trip],
    }
    tmp = GTFS_VIVO + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as out:
        for n in z.namelist():
            out.writestr(n, texto(cab(n), filtro[n]) if n in filtro else z.read(n))
    os.replace(tmp, GTFS_VIVO)
    json.dump(sorted(LINHAS), open(marca, "w"))
    log(f"GTFS recortado: {len(trips)} viagens, {len(shapes)} traçados, {len(paradas)} pontos")


def modulo_chegadas():
    spec = importlib.util.spec_from_file_location("chegadas_observadas", CHEGADAS_PY)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def gtfs_da_linha(linha, stops, seq):
    """O mesmo bruto/gtfs.json da etapa 1, com a sequência completa de pontos de cada traçado."""
    z = zipfile.ZipFile(GTFS_VIVO)
    trips = [t for t in csv.DictReader(io.TextIOWrapper(z.open("trips.txt"), "utf-8-sig")) if t["trip_short_name"] == linha]
    shapes = {t["shape_id"] for t in trips}
    dir_shape = {t["shape_id"]: t["direction_id"] for t in trips}
    destino = {t["shape_id"]: t["trip_headsign"] for t in trips}
    pts = defaultdict(list)
    for s in csv.DictReader(io.TextIOWrapper(z.open("shapes.txt"), "utf-8-sig")):
        if s["shape_id"] in shapes:
            pts[s["shape_id"]].append((int(s["shape_pt_sequence"]), float(s["shape_pt_lat"]), float(s["shape_pt_lon"])))
    sequencias = {sid: sorted(seq[sid]) for sid in shapes if sid in seq}
    ids = {stop for xs in sequencias.values() for _, stop in xs if stop in stops}
    sequencias = {sid: [[n, stop] for n, stop in xs if stop in ids] for sid, xs in sequencias.items()}
    return {
        "linha": linha,
        "tracados": {k: {"direction_id": dir_shape.get(k), "destino": destino.get(k),
                         "pontos": [(a, b) for _, a, b in sorted(v)]} for k, v in pts.items()},
        "pontos": {s: {"nome": stops[s][0], "lat": stops[s][1], "lon": stops[s][2]} for s in ids},
        "sequencias": sequencias,
    }


# ---------------------------------------------------------------- relatos do bot
# Vocabulário do bot (Valeu) e o do Monitor: aceita os dois.
LOTADO = {"lotado", "cheio"}
AR_RUIM = {"quebrado": "Ar-condicionado quebrado", "sem": "Ônibus sem ar", "sem_ar": "Ônibus sem ar"}
ORIGENS_BOT = ("whatsapp", "simulado")          # conversa real e celular simulado do bot; simulado_replay fica no replay


def feedbacks_janela(ini, fim):
    """Feedbacks do bot de WhatsApp (public.feedbacks) dentro da janela, por linha. Banco fora do ar: segue sem relatos."""
    import psycopg
    from psycopg.rows import dict_row
    import p6_carregar
    try:
        with psycopg.connect(p6_carregar._env(), row_factory=dict_row, connect_timeout=8) as con:
            regs = con.execute(
                """SELECT id, origem, extract(epoch FROM ts)::bigint AS t, ponto_id, ponto_nome, linha, onibus, tipo, lotacao,
                          ar_condicionado, relato_livre, tags, atraso_min, contato
                   FROM public.feedbacks WHERE origem = ANY(%s) AND ts >= to_timestamp(%s) AND ts < to_timestamp(%s)
                   ORDER BY ts""", (list(ORIGENS_BOT), ini, fim + 60)).fetchall()
    except Exception as e:
        log(f"  feedbacks: banco indisponível ({str(e)[:80]})")
        return {}
    por = defaultdict(list)
    for f in regs:
        por[f["linha"]].append(f)
    return por


def relatos_do_bot(feedbacks):
    """Cada feedback do bot vira um ou mais relatos já estruturados (a etapa 4 confere no GPS e liga aos alertas)."""
    out = []
    for f in feedbacks:
        veic, ponto, livre = (f["onibus"] or "").upper(), f["ponto_nome"] or "", (f["relato_livre"] or "").strip()
        tags = set(f["tags"] or [])
        itens = []                                    # (sufixo, tipo_relato, texto)
        if f["tipo"] == "atraso":
            m = f" · {f['atraso_min']:.0f} min além da previsão" if f["atraso_min"] else ""
            itens.append(("atr", "espera", f"Atraso no ponto {ponto}{m}"))
        elif f["tipo"] == "abandono":
            itens.append(("aba", "espera", f"Desistência da espera no ponto {ponto}"))
        elif f["tipo"] == "nao_parou":
            itens.append(("np", "nao_parou", f"{veic or 'Ônibus'} não parou no ponto {ponto}"))
        elif f["tipo"] == "checkin":
            cauda = f" · “{livre}”" if livre else ""
            if "assedio" in tags:
                itens.append(("ass", "assedio", livre or "Assédio a bordo"))
            if f["lotacao"] in LOTADO or "superlotacao" in tags:
                itens.append(("lot", "lotacao", f"Lotado · {veic}{cauda}"))
            if f["ar_condicionado"] in AR_RUIM:
                itens.append(("ar", "ar_condicionado", f"{AR_RUIM[f['ar_condicionado']]} · {veic}{cauda}"))
            if "direcao_perigosa" in tags:
                itens.append(("dir", "conducao", f"Direção perigosa · {veic}{cauda}"))
        for suf, tipo, texto in itens:
            out.append({
                "id_relato": f"fb-{f['id']}-{suf}", "recebido_em": iso(f["t"]),
                "canal": "whatsapp" if f["origem"] == "whatsapp" else "simulador", "contato": f["contato"] or "", "texto": texto,
                "estruturado": json.dumps({
                    "tipo_relato": tipo, "linha": f["linha"], "id_veiculo": "" if tipo == "espera" else veic,
                    "stop_id": f["ponto_id"] or "", "ponto": ponto, "sentido": "",
                    "espera_min": round(f["atraso_min"]) if f["atraso_min"] else None, "extrator": "bot-valeu"}, ensure_ascii=False)})
    return out


# ---------------------------------------------------------------- contexto e retroalimentação
def camadas_de_contexto(ini, fim):
    """Coleta as camadas de contexto, acumula no banco e devolve a janela. Fonte ou banco fora do ar: segue sem contexto."""
    import psycopg
    import contexto, p6_carregar
    novas = []
    try:
        novas = contexto.coletar_chuva()
    except Exception as e:
        log(f"  chuva: fonte indisponível ({str(e)[:80]})")
    try:
        with psycopg.connect(p6_carregar._env(), connect_timeout=8) as con:
            if novas:
                contexto.gravar_chuva(con, novas)
            return {"chuva": contexto.janela_chuva(con, ini, fim)}
    except Exception as e:
        log(f"  chuva: banco indisponível ({str(e)[:80]})")
        return {"chuva": novas} if novas else {}


def decisoes_por_tipo():
    """Decisões do operador no ao vivo, por tipo de alerta: quantas e em quantas a recomendação foi mantida sem ajuste."""
    import psycopg
    import p6_carregar
    from backend.fontes import HISTORICO as H
    try:
        with psycopg.connect(p6_carregar._env(), connect_timeout=8) as con:
            rs = con.execute(f"""SELECT e.tipo, count(*), count(*) FILTER (WHERE d.decisao_humana = 'aceitou')
                                 FROM vivo.decisoes d
                                 JOIN (SELECT id_evento, tipo FROM vivo.eventos UNION SELECT id_evento, tipo FROM {H}.eventos) e USING (id_evento)
                                 GROUP BY 1""").fetchall()
        return {t: {"decisoes": n, "mantidas": k} for t, n, k in rs}
    except Exception as e:
        log(f"  decisões: banco indisponível ({str(e)[:80]})")
        return {}


# ---------------------------------------------------------------- uma volta
def tracado_por_movimento(trilha, gtfs_json):
    """Troca o shape_id de cada registro da trilha pelo traçado atribuído pelo movimento ao veículo naquele minuto."""
    from comum import Tracado
    from tracado import atribuir
    tracados = {sid: Tracado(tr["pontos"]) for sid, tr in gtfs_json["tracados"].items()}
    if not tracados:
        return trilha
    nova = {}
    for v, regs in trilha.items():
        por_min, informados = {}, defaultdict(list)
        for r in sorted(regs):                                # o último registro de cada minuto de recebimento
            por_min[r[6]] = r
            if r[3]:
                informados[r[6]].append(r[3])
        ps = [{"minuto": m, "lat": float(r[1]), "lon": float(r[2]), "shapes_informados": informados[m]}
              for m, r in sorted(por_min.items())]
        atribuido = {p["minuto"]: p["shape_id"] for p in atribuir(ps, tracados)}
        nova[v] = [(t, lat, lon, atribuido.get(m, ""), servico, modo, m) for t, lat, lon, _, servico, modo, m in regs]
    return nova


def montar_bruto(lake, gtfs_json, ch, g, ini, fim, feedbacks=(), ctx=None, retro=None):
    bruto = pasta(lake.dir, "bruto")
    for nome, obj in (("contexto.json", ctx), ("retro.json", retro)):
        if obj:
            grava_json(os.path.join(bruto, nome), obj)
        elif os.path.exists(os.path.join(bruto, nome)):
            os.remove(os.path.join(bruto, nome))
    gps, trilha = [], defaultdict(list)
    for m in sorted(x for x in lake.minutos if ini <= x < fim):
        mi = iso(m)
        for r in lake.minutos[m]:
            gps.append({"minuto_utc": mi, **r})
            if r.get("latitude") is None or not r.get("datetime"):
                continue
            t = epoch(r["datetime"])
            if t < m - 600 or t > m + 120:              # relógio errado ou registro antigo (mesma regra do gabarito)
                continue
            trilha[r["id_veiculo"]].append((t, r["latitude"], r["longitude"], r.get("shape_id") or "", r.get("servico") or "",
                                            r.get("modo") or "", m))
    grava_csv(os.path.join(bruto, "gps.csv"), gps, CAMPOS_GPS)
    grava_json(os.path.join(bruto, "gtfs.json"), gtfs_json)

    # as chegadas aos pontos usam o traçado pelo movimento (pipeline/tracado.py), não o shape_id informado: um
    # fornecedor não manda o campo e o outro erra o sentido, o que punha a chegada nos pontos do sentido errado
    trilha = tracado_por_movimento(trilha, gtfs_json)
    chegadas, _ = ch.chegadas(trilha, *g)
    chegadas.sort(key=lambda r: (r[2], r[0], r[9]))
    with open(os.path.join(bruto, "chegadas.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id_veiculo", "modo", "servico", "shape_id", "direction_id", "destino", "stop_sequence", "stop_id", "stop_name",
                    "chegada_observada"])
        for r in chegadas:
            w.writerow(list(r[:9]) + [iso(round(r[9]))])

    jae, dir_jae = [], os.path.join(bruto, "jae")
    dias = {datetime.fromtimestamp(t, RIO).strftime("%Y-%m-%d") for t in (ini, fim - 1)}   # o Jaé vem em hora do Rio
    for d in sorted(dias):
        arq = os.path.join(dir_jae, f"{d}.csv")
        if os.path.exists(arq):
            with open(arq, encoding="utf-8") as f:
                jae += list(csv.DictReader(f))
    if jae:
        grava_csv(os.path.join(bruto, "jae.csv"), jae)
    elif os.path.exists(os.path.join(bruto, "jae.csv")):
        os.remove(os.path.join(bruto, "jae.csv"))
    grava_csv(os.path.join(bruto, "relatos.csv"), relatos_do_bot(feedbacks),
              ["id_relato", "recebido_em", "canal", "contato", "texto", "estruturado"])
    return len(gps), len(chegadas), len(jae)


def processar(linha, ini, fim):
    env = {**os.environ, "MC_LAKE": os.path.join(VIVO, linha), "MC_SCHEMA": "vivo", "MC_JANELA": f"{ini},{fim}",
           "MC_IDS_ESTAVEIS": "1", "MC_GTFS": GTFS_VIVO, "MC_SEM_ESQUEMA": "1",
           "MC_FONTE_TEXTO": f"GPS ao vivo da SMTR (its.mobilidade.rio), janela móvel de {JANELA_MIN} min"}
    r = subprocess.run([sys.executable, os.path.join(AQUI, "rodar.py"), "--uma", linha, "--de", "2"], env=env,
                       capture_output=True, text=True, timeout=300)
    if r.returncode:
        log(f"  {linha}: pipeline falhou\n{(r.stdout + r.stderr)[-1500:]}")
        return False
    banco = next((l.strip() for l in r.stdout.splitlines() if l.strip().startswith("banco:")), "")
    log(f"  {linha}: {banco.replace('banco: ', '')}")
    return True


def baixar(lakes, ini, fim, simultaneas=4):
    """Minutos que faltam na janela, todas as linhas juntas. A API leva de 1 s (minuto recente) a 5 s (horas atrás)
    por consulta; 4 simultâneas ficam abaixo do limite de 5 por segundo. Do mais recente para trás."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    pedidos = sorted(((l, m) for l, lk in lakes.items() for m in range(ini, fim, 60) if m not in lk.minutos),
                     key=lambda x: -x[1])
    if not pedidos:
        return
    ok, falhas = defaultdict(int), defaultdict(int)
    with ThreadPoolExecutor(simultaneas) as ex:
        fut = {ex.submit(baixa_minuto, l, m): (l, m) for l, m in pedidos}
        for f in as_completed(fut):
            l, m = fut[f]
            try:
                lakes[l].gravar(m, f.result())           # gravação só nesta thread
                ok[l] += 1
            except Exception:
                falhas[l] += 1                           # fica para a próxima volta
    if len(pedidos) > len(lakes) or falhas:
        log("  baixados: " + ", ".join(f"{l} {ok[l]}" + (f" ({falhas[l]} falhas)" if falhas[l] else "") for l in lakes))


HISTORICO = os.environ.get("MC_HISTORICO", "1") != "0"


def registrar_volta(lakes, fim, duracao, ok, falha):
    """Cobertura da coleta (um registro por linha e minuto baixado) e a volta, no schema historico.
    Banco fora do ar: fica para a próxima volta (os minutos continuam marcados como não registrados)."""
    if not HISTORICO:
        return
    import psycopg
    import p6_carregar
    from backend.fontes import HISTORICO as H
    novos = [(l, m, len(lk.minutos[m]), len({r.get("id_veiculo") for r in lk.minutos[m]}))
             for l, lk in lakes.items() for m in lk.minutos if m not in lk.registrados]
    try:
        with psycopg.connect(p6_carregar._env(), connect_timeout=8) as con, con.cursor() as cur:
            cur.executemany(f"""INSERT INTO {H}.coleta (linha, minuto, registros, veiculos) VALUES (%s, to_timestamp(%s), %s, %s)
                                ON CONFLICT (linha, minuto) DO NOTHING""", novos)
            cur.execute(f"""INSERT INTO {H}.voltas (minuto, duracao_s, linhas_ok, linhas_falha) VALUES (to_timestamp(%s), %s, %s, %s)
                            ON CONFLICT (minuto) DO UPDATE SET duracao_s = EXCLUDED.duracao_s, linhas_ok = EXCLUDED.linhas_ok,
                              linhas_falha = EXCLUDED.linhas_falha, gravado_em = now()""", (fim - 60, round(duracao, 1), ok, falha))
    except Exception as e:
        log(f"  histórico: volta não registrada ({str(e)[:80]})")
        return
    for l, m, _, _ in novos:
        lakes[l].registrados.add(m)


def preparar_banco():
    """Esquema dos dois schemas e catálogo de alertas, uma vez ao subir (as cargas de cada minuto pulam essa parte)."""
    import psycopg
    import p6_carregar
    with psycopg.connect(p6_carregar._env()) as con:
        p6_carregar.garantir_esquema(con)
        # linha que saiu de MC_LINHAS sai da tela ao vivo (o resto cai junto por cascata); o histórico fica
        fora = con.execute("DELETE FROM vivo.linhas WHERE NOT (linha = ANY(%s)) RETURNING linha", (LINHAS,)).fetchall()
        if fora:
            log(f"fora do ao vivo: {', '.join(sorted(r[0] for r in fora))}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--uma-volta", action="store_true")
    a = ap.parse_args()

    recortar_gtfs()
    ch = modulo_chegadas()
    g = ch.carrega_gtfs(GTFS_VIVO)                       # (stops, seq, shapes, info) para as chegadas
    gtfs_json = {l: gtfs_da_linha(l, g[0], g[1]) for l in LINHAS}
    preparar_banco()
    agora = int(time.time()) // 60 * 60
    lakes = {l: Lake(l) for l in LINHAS}
    for lk in lakes.values():
        lk.carregar(agora - JANELA_MIN * 60)
    log(f"coletor: linhas {', '.join(LINHAS)}, janela {JANELA_MIN} min, lake {VIVO}")

    while True:
        agora = int(time.time()) // 60 * 60
        fim = agora                                      # o minuto agora-60 é o último fechado
        ini = fim - JANELA_MIN * 60
        t0 = time.time()
        baixar(lakes, ini, fim)
        fbs = feedbacks_janela(ini, fim)
        ctx, retro = camadas_de_contexto(ini, fim), decisoes_por_tipo()
        ok, falha = [], []
        for l, lk in lakes.items():
            lk.podar(ini)
            n_gps, n_ch, n_jae = montar_bruto(lk, gtfs_json[l], ch, g, ini, fim, fbs.get(l, ()), ctx, retro)
            if n_gps:
                (ok if processar(l, ini, fim) else falha).append(l)
            else:
                log(f"  {l}: nenhum registro de GPS na janela")
        registrar_volta(lakes, fim, time.time() - t0, ok, falha)
        log(f"volta {datetime.fromtimestamp(fim - 60, RIO):%H:%M} em {time.time() - t0:.0f} s")
        if a.uma_volta:
            return
        prox = (int(time.time()) // 60 + 1) * 60 + FOLGA_S
        time.sleep(max(1, prox - time.time()))


if __name__ == "__main__":
    main()
