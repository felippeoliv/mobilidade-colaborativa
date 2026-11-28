#!/usr/bin/env python3
"""Detector de COMBOIO e BURACO DE INTERVALO (headway), em replay minuto a minuto.

Ideia: a cada ciclo T (de minuto em minuto), com só os registros disponíveis em T
(datetime < T e minuto_utc num minuto anterior a T), projeta cada veículo da linha no traçado
do seu sentido e mede o INTERVALO ATUAL de cada par líder/seguidor:

    intervalo_atual(seguidor) = T - instante em que o líder passou pela posição atual do seguidor

Esse é o intervalo que o passageiro que está no ponto onde o seguidor está acabou de viver, e é o
intervalo que os pontos À FRENTE vão viver se os dois mantiverem o ritmo. Por isso o buraco é
anunciado antes de chegar no ponto: os pontos entre o seguidor e o líder ficam sem ônibus por
`intervalo_atual - (tempo que o líder já tem de vantagem)`.

Se o líder ainda não tem histórico na posição do seguidor (entrou agora), usa distância / velocidade
mediana da linha.

Regras (calibradas no histórico, ver analise/detector/headway.md):
  comboio: intervalo_atual < 90 s (ou distância < 300 m) por 2 ciclos seguidos, os dois em movimento,
           longe dos terminais (> 1 km do início e do fim do traçado).
  buraco:  intervalo_atual > max(2,5 x ref, 2 x programado, 15 min) por 2 ciclos seguidos.
           ref = mediana histórica da linha/sentido (3 sábados) quando há >= 20 intervalos; senão programado.
           Também o "buraco de cauda": o último veículo do sentido já saiu do início do traçado há mais
           que o limiar e nenhum outro apareceu atrás (sinal fraco, pode ser veículo sem traçado).

Uso:
  python3 detector_headway.py --gps <gps.jsonl.gz> --gtfs <gtfs_schedule.zip> --servico 629 \
      --saida eventos-headway-629.csv [--refs dados/detector/headway/headways_observados.csv.gz] \
      [--chegadas <chegadas-observadas.csv>]   # opcional: confere os eventos contra o que aconteceu depois
"""
import argparse, csv, gzip, io, json, lzma, os, zipfile, datetime as dt, collections
import numpy as np, pandas as pd

MODELO = "regra-headway-v1"
LAT0 = -22.9
KX = 111320 * np.cos(np.radians(LAT0)); KY = 110540
COMBOIO_S, COMBOIO_M = 90, 300
BURACO_K, BURACO_KPROG, BURACO_PISO = 2.5, 2.0, 15 * 60
TERMINAL_M = 1000
JANELA_ATIVO = 300          # veículo some do quadro se o último registro tem mais de 5 min
PERSISTE = 2                # ciclos seguidos para disparar
REPETE = 20 * 60            # não repete o mesmo evento (mesmo par, em qualquer ordem) antes disso
AQUECE = 20 * 60            # replay: só começa a detectar depois de 20 min de dados (histórico do líder)


def xy(lat, lon): return (np.asarray(lon, float) + 43.2) * KX, (np.asarray(lat, float) - LAT0) * KY
def ts(s): return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
def iso(t): return dt.datetime.fromtimestamp(round(t), dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
def hm(t): return dt.datetime.fromtimestamp(round(t), dt.timezone.utc).strftime("%H:%M:%SZ")
def hms(x): h, m, s = map(int, x.split(":")); return h * 3600 + m * 60 + s


def abre(c):
    if c.endswith(".xz"): return lzma.open(c, "rt", encoding="utf-8")
    if c.endswith(".gz"): return gzip.open(c, "rt", encoding="utf-8")
    return open(c, encoding="utf-8")


# ---------------------------------------------------------------- GTFS da linha
def carrega_linha(gtfs, servico):
    z = zipfile.ZipFile(gtfs)
    rd = lambda n, **k: pd.read_csv(io.TextIOWrapper(z.open(n), "utf-8-sig"), dtype=str, **k)
    trips = rd("trips.txt"); trips = trips[trips.trip_short_name == servico]
    freq = rd("frequencies.txt").merge(trips, on="trip_id")
    freq = freq[freq.service_id == "S_REG"].copy()
    freq["ini"] = freq.start_time.map(hms); freq["fim"] = freq.end_time.map(hms); freq["h"] = freq.headway_secs.astype(int)
    shp_ids = set(trips.shape_id)
    sh = rd("shapes.txt"); sh = sh[sh.shape_id.isin(shp_ids)].copy()
    sh["seq"] = sh.shape_pt_sequence.astype(int); sh = sh.sort_values(["shape_id", "seq"])
    shapes = {}
    for s, g in sh.groupby("shape_id"):
        x, y = xy(g.shape_pt_lat.astype(float).values, g.shape_pt_lon.astype(float).values)
        d = np.concatenate([[0], np.cumsum(np.hypot(np.diff(x), np.diff(y)))])
        shapes[s] = (x, y, d)
    # pontos do traçado (uma viagem por shape)
    um = trips.drop_duplicates("shape_id").set_index("trip_id")
    st = rd("stop_times.txt", usecols=["trip_id", "stop_id", "stop_sequence", "arrival_time"])
    st = st[st.trip_id.isin(um.index)]
    stops = rd("stops.txt", usecols=["stop_id", "stop_name", "stop_lat", "stop_lon"]).set_index("stop_id")
    pontos = {}
    for tid, g in st.groupby("trip_id"):
        s = um.loc[tid, "shape_id"]
        if s not in shapes: continue
        g = g.assign(n=g.stop_sequence.astype(int)).sort_values("n")
        out, prev = [], -1
        for sid in g.stop_id:
            if sid not in stops.index: continue
            px, py = xy(float(stops.loc[sid, "stop_lat"]), float(stops.loc[sid, "stop_lon"]))
            dd, off = projeta(float(px), float(py), shapes[s])
            if off > 80 or dd <= prev: continue
            out.append((dd, sid, stops.loc[sid, "stop_name"])); prev = dd
        pontos[s] = out
    info = {r.shape_id: (r.direction_id, r.trip_headsign) for r in trips.drop_duplicates("shape_id").itertuples()}
    return shapes, pontos, info, freq


def projeta(px, py, shp):
    x, y, d = shp
    ax, ay, bx, by = x[:-1], y[:-1], x[1:], y[1:]
    vx, vy = bx - ax, by - ay; L2 = vx * vx + vy * vy; L2[L2 == 0] = 1e-9
    t = np.clip(((px - ax) * vx + (py - ay) * vy) / L2, 0, 1)
    qx, qy = ax + t * vx, ay + t * vy
    off = np.hypot(px - qx, py - qy); i = int(np.argmin(off))
    return float(d[i] + t[i] * np.sqrt(L2[i])), float(off[i])


def prog_headway(freq, direction_id, T):
    """Headway programado no instante T (hora local), para o sentido."""
    loc = (T - 3 * 3600) % 86400
    f = freq[(freq.direction_id == direction_id) & (freq.ini <= loc) & (freq.fim > loc)]
    return int(f.h.min()) if len(f) else None


# ---------------------------------------------------------------- GPS com regra de disponibilidade
def le_gps(caminho, servico):
    regs, descartes = [], collections.Counter()
    with abre(caminho) as f:
        for linha in f:
            o = json.loads(linha); m = ts(o["minuto_utc"])
            for r in o["registros"]:
                if (r.get("servico") or "") != servico: continue
                if r.get("latitude") is None or not r.get("datetime"): descartes["sem_posicao"] += 1; continue
                t = ts(r["datetime"])
                if t < m - 600 or t > m + 120: descartes["relogio_ou_reenvio"] += 1; continue
                regs.append((r["id_veiculo"], t, m, float(r["latitude"]), float(r["longitude"]), r.get("shape_id") or ""))
    df = pd.DataFrame(regs, columns=["veic", "t", "m", "lat", "lon", "shape"])
    n0 = len(df); df = df.drop_duplicates(["veic", "t"]); descartes["duplicado"] = n0 - len(df)
    return df.sort_values(["veic", "t"]).reset_index(drop=True), descartes


def projeta_tudo(df, shapes):
    """Projeta cada registro no próprio shape; registros sem shape conhecido ficam com s=NaN."""
    X, Y = xy(df.lat.values, df.lon.values)
    s = np.full(len(df), np.nan); off = np.full(len(df), np.nan)
    for i, (sh, px, py) in enumerate(zip(df["shape"].values, X, Y)):
        if sh in shapes:
            s[i], off[i] = projeta(px, py, shapes[sh])
    df["s"], df["off"], df["x"], df["y"] = s, off, X, Y
    return df


def tempo_passagem(traj, s_alvo):
    """Instante em que a trajetória (t, s) passou por s_alvo, interpolando; None se não passou."""
    t, s = traj
    k = np.flatnonzero((s[:-1] <= s_alvo) & (s[1:] >= s_alvo) & (t[1:] - t[:-1] <= 120))
    if not len(k): return None
    k = k[-1]
    if s[k + 1] == s[k]: return float(t[k])
    return float(t[k] + (s_alvo - s[k]) / (s[k + 1] - s[k]) * (t[k + 1] - t[k]))


# ---------------------------------------------------------------- detector
def roda(a):
    shapes, pontos, info, freq = carrega_linha(a.gtfs, a.servico)
    gps, desc = le_gps(a.gps, a.servico)
    gps = projeta_tudo(gps, shapes)
    ref_hist = {}
    if a.refs and os.path.exists(a.refs):
        h = pd.read_csv(a.refs, dtype={"servico": str, "stop_id": str})
        h = h[(h.servico == a.servico) & (h.dia != a.excluir_dia)]
        for d, g in h.groupby("direction_id"):
            if len(g) >= 20: ref_hist[str(d)] = (float(g.hw.median()), len(g))
    # velocidade mediana no traçado (m/s), só para fallback distância/tempo
    t0, t1 = gps.m.min() + AQUECE, gps.m.max() + 60
    eventos, ativos, ultimo = [], collections.Counter(), {}
    n_ev = 0
    for T in np.arange(np.ceil(t0 / 60) * 60, t1, 60):
        disp = gps[(gps.t < T) & (gps.m < T - 59)]           # minuto_utc anterior ao minuto de T
        vis = disp[disp.t >= T - 3600]
        ult = vis.groupby("veic").tail(1)
        ult = ult[ult.t >= T - JANELA_ATIVO]
        sem_tracado = ult[~ult["shape"].isin(shapes.keys())]
        vistos = set()
        for shp, g in ult[ult["shape"].isin(shapes.keys())].groupby("shape"):
            g = g[g.off <= 60]
            L = shapes[shp][2][-1]; dirid, destino = info[shp]
            hp = prog_headway(freq, dirid, T)
            rh = ref_hist.get(str(dirid))
            ref = rh[0] if rh else hp
            if ref is None: continue
            lim_buraco = max(BURACO_K * ref, BURACO_KPROG * (hp or 0), BURACO_PISO)
            g = g.sort_values("s", ascending=False)               # do mais adiantado ao mais atrasado
            trajs = {}
            for v in g.veic:
                tr = vis[(vis.veic == v) & (vis["shape"] == shp) & (vis.off <= 60)]
                trajs[v] = (tr.t.values, np.maximum.accumulate(tr.s.values), len(tr))
            # velocidade típica: mediana das velocidades recentes no traçado
            vels = []
            for v, (tt, ss, n) in trajs.items():
                if n >= 3 and tt[-1] - tt[0] > 120: vels.append((ss[-1] - ss[0]) / (tt[-1] - tt[0]))
            vmed = float(np.median([x for x in vels if x > 0.5] or [4.0]))
            # cobertura: veículos no traçado agora / veículos da linha vistos nos últimos 30 min (qualquer estado)
            vistos30 = disp[(disp.t >= T - 1800)].veic.nunique()
            cobertura = min(1.0, len(g) / max(1, vistos30 / max(1, len(shapes))))
            linhas = list(g.itertuples())
            for lider, seg in zip(linhas[:-1], linhas[1:]):
                tp = tempo_passagem(trajs[lider.veic][:2], seg.s)
                metodo = "trajetória do líder"
                if tp is None:
                    hw = (lider.s - seg.s) / vmed; metodo = f"distância/velocidade ({vmed * 3.6:.0f} km/h)"
                else:
                    hw = T - tp
                gap_m = lider.s - seg.s
                idade = max(T - lider.t, T - seg.t)
                mov = all(trajs[v][1][-1] - trajs[v][1][max(0, len(trajs[v][1]) - 7)] > 50 for v in (lider.veic, seg.veic))
                longe_term = seg.s > TERMINAL_M and lider.s < L - TERMINAL_M
                proximos = [p for p in pontos.get(shp, []) if seg.s < p[0] <= lider.s]
                a_frente = [p for p in pontos.get(shp, []) if p[0] > lider.s]
                cand = []
                if (hw < COMBOIO_S or (gap_m < COMBOIO_M and hw < 2 * COMBOIO_S)) and mov and longe_term:
                    cand.append("comboio")
                # buraco exige que a distância também seja grande: líder parado há muito tempo perto do
                # seguidor dá intervalo alto pela trajetória, mas isso é veículo parado, não buraco
                if hw > lim_buraco and gap_m / vmed > 0.5 * lim_buraco:
                    cand.append("buraco")
                for tipo in cand:
                    chave = (tipo, shp) + tuple(sorted((lider.veic, seg.veic))); vistos.add(chave)
                    ativos[chave] += 1
                    if ativos[chave] < PERSISTE or T - ultimo.get(chave, -1e9) < REPETE: continue
                    ultimo[chave] = T; n_ev += 1
                    # veículos da linha sem traçado que podem estar no meio do buraco
                    perto = 0
                    if tipo == "buraco" and len(sem_tracado):
                        for r in sem_tracado.itertuples():
                            s_, off_ = projeta(r.x, r.y, shapes[shp])
                            if off_ < 100 and seg.s < s_ < lider.s: perto += 1
                    conf = confianca(tipo, hw, lim_buraco, ref, cobertura, idade, ativos[chave], rh, perto, metodo)
                    ponto = (proximos[0] if proximos else None) if tipo == "buraco" else (a_frente[0] if a_frente else None)
                    ponto = ponto or (None, "", "")
                    if tipo == "comboio":
                        desc_ = (f"Linha {a.servico} sentido {destino}: {seg.veic} está {hw:.0f} s atrás de {lider.veic} "
                                 f"({gap_m:.0f} m no traçado) há {ativos[chave]} ciclos de 1 min. Intervalo de referência {ref / 60:.0f} min "
                                 f"(programado {hp / 60 if hp else float('nan'):.0f} min). Próximo ponto: {ponto[2]}.")
                    else:
                        afetados = len(proximos)
                        desc_ = (f"Linha {a.servico} sentido {destino}: intervalo atual de {hw / 60:.0f} min entre {lider.veic} e {seg.veic} "
                                 f"(limiar {lim_buraco / 60:.0f} min; referência {ref / 60:.0f} min, programado {hp / 60 if hp else float('nan'):.0f} min). "
                                 f"{afetados} pontos à frente de {seg.veic} ficam sem ônibus até ele chegar, a começar por {ponto[2]}.")
                    evid = (f"{os.path.basename(a.gps)}: {lider.veic} último registro {hm(lider.t)} a {lider.s:.0f} m no traçado {shp}; "
                            f"{seg.veic} último registro {hm(seg.t)} a {seg.s:.0f} m; intervalo por {metodo}"
                            + (f" (líder passou em {seg.s:.0f} m às {hm(tp)})" if tp else "")
                            + f"; {len(g)} veículos da linha no traçado e {len(sem_tracado)} sem traçado neste ciclo (cobertura estimada {cobertura:.0%})"
                            + (f"; {perto} veículo(s) sem traçado dentro do buraco" if tipo == "buraco" and perto else "")
                            + (f"; referência = mediana de {rh[1]} intervalos em 3 sábados" if rh else "; referência = frequencies.txt"))
                    eventos.append(dict(id_evento=f"hw-{a.servico}-{n_ev:04d}", detectado_em=iso(T), tipo=tipo, servico=a.servico,
                                        id_veiculo=seg.veic, stop_id=ponto[1], descricao=desc_, evidencia=evid,
                                        confianca=round(conf, 2), modelo_detector=MODELO,
                                        _lider=lider.veic, _hw=hw, _shape=shp, _s_seg=seg.s, _s_lid=lider.s, _T=T,
                                        _afetados=[p[1] for p in proximos], _lim=lim_buraco))
            # buraco de cauda: último veículo já longe do início, ninguém atrás
            if len(linhas):
                cauda = linhas[-1]
                tp0 = tempo_passagem(trajs[cauda.veic][:2], 300.0)
                if tp0 is not None and T - tp0 > lim_buraco:
                    chave = ("buraco-cauda", shp, cauda.veic); vistos.add(chave); ativos[chave] += 1
                    if ativos[chave] >= PERSISTE and T - ultimo.get(chave, -1e9) >= REPETE:
                        ultimo[chave] = T; n_ev += 1
                        conf = 0.35 * min(1, cobertura) * (0.6 if len(sem_tracado) else 1.0)
                        p0 = pontos.get(shp, [(0, "", "")])[0]
                        eventos.append(dict(id_evento=f"hw-{a.servico}-{n_ev:04d}", detectado_em=iso(T), tipo="buraco", servico=a.servico,
                                            id_veiculo="", stop_id=p0[1],
                                            descricao=(f"Linha {a.servico} sentido {destino}: nenhum veículo saiu do início do traçado desde "
                                                       f"{cauda.veic} ({(T - tp0) / 60:.0f} min; limiar {lim_buraco / 60:.0f} min). Pode ser viagem que não saiu "
                                                       f"ou veículo sem traçado."),
                                            evidencia=(f"{os.path.basename(a.gps)}: {cauda.veic} passou a 300 m do início do traçado {shp} às {hm(tp0)}; "
                                                       f"nenhum outro veículo com esse traçado atrás dele; {len(sem_tracado)} veículos da linha sem traçado no ciclo"),
                                            confianca=round(conf, 2), modelo_detector=MODELO,
                                            _lider=cauda.veic, _hw=T - tp0, _shape=shp, _s_seg=0, _s_lid=cauda.s, _T=T,
                                            _afetados=[p[1] for p in pontos.get(shp, []) if p[0] < cauda.s], _lim=lim_buraco))
        for k in list(ativos):
            if k not in vistos: del ativos[k]
    return eventos, desc, shapes, pontos


def confianca(tipo, hw, lim_buraco, ref, cobertura, idade, ciclos, rh, perto, metodo):
    """0 a 1. Parte do quão longe do limiar o sinal está e desconta incertezas dos dados."""
    if tipo == "comboio":
        base = 0.55 + 0.35 * max(0, min(1, (COMBOIO_S - hw) / COMBOIO_S))
    else:
        base = 0.45 + 0.4 * max(0, min(1, (hw / lim_buraco - 1) / 1.0))
    base *= 0.6 + 0.4 * cobertura                 # linha com veículos sem traçado: menos certeza
    base *= 1.0 if idade <= 60 else (0.85 if idade <= 180 else 0.7)
    base *= min(1.0, 0.85 + 0.05 * ciclos)        # persistência
    if tipo == "buraco":
        base *= 1.0 if rh else 0.85               # sem histórico só temos o programado
        base *= 0.5 if perto else 1.0             # há ônibus sem traçado dentro do buraco
        base *= 1.0 if metodo.startswith("traj") else 0.85
    return max(0.05, min(0.95, base))


def confere(eventos, chegadas, servico):
    """Valida cada evento com o que as chegadas observadas mostraram DEPOIS da detecção (só para medir)."""
    c = pd.read_csv(chegadas, dtype=str); c = c[c.servico == servico]
    c["t"] = (pd.to_datetime(c.chegada_observada, utc=True) - pd.Timestamp("1970-01-01", tz="UTC")).dt.total_seconds()
    res = collections.defaultdict(list)
    for e in eventos:
        a = c[(c.id_veiculo == e["_lider"]) & (c.t > e["_T"])]
        b = c[(c.id_veiculo == e["id_veiculo"]) & (c.t > e["_T"])]
        j = a.merge(b, on="stop_id", suffixes=("_l", "_s"))
        j = j[(j.t_s > j.t_l)]
        if not len(j) and e["tipo"] == "comboio": res[e["tipo"]].append(None); continue
        hw_fut = float((j.t_s - j.t_l).median()) if len(j) else None
        if e["tipo"] == "comboio":
            ok = hw_fut < 120
        else:
            # buraco: nos pontos entre seguidor e líder, intervalo real = 1a passagem de QUALQUER veículo
            # da linha depois de T menos a última antes de T. Confirma se passa do limiar.
            obs = []
            for sid in e["_afetados"]:
                cs = c[c.stop_id == sid]
                ant, dep = cs[cs.t < e["_T"]].t, cs[cs.t >= e["_T"]].t
                if len(ant) and len(dep): obs.append(dep.min() - ant.max())
            if not obs: res[e["tipo"]].append(None); continue
            hw_fut = float(np.median(obs)); ok = hw_fut > e["_lim"]
        e["_hw_obs"] = hw_fut
        res[e["tipo"]].append(ok)
        e["_hw_fut"] = hw_fut
    for k, v in res.items():
        m = [x for x in v if x is not None]
        print(f"conferência {k}: {len(v)} eventos, {len(m)} conferíveis, {sum(m)} confirmados ({100 * sum(m) / max(1, len(m)):.0f}%)")
    alta = [e for e in eventos if e["confianca"] >= 0.5 and "_hw_obs" in e]
    for k in ("comboio", "buraco"):
        m = [(e["_hw_obs"] < 120) if k == "comboio" else (e["_hw_obs"] > e["_lim"]) for e in alta if e["tipo"] == k]
        print(f"  confiança >= 0,5 {k}: {sum(m)}/{len(m)} confirmados")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--gps", required=True); p.add_argument("--gtfs", required=True)
    p.add_argument("--servico", required=True); p.add_argument("--saida", required=True)
    p.add_argument("--refs", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "dados", "detector", "headway", "headways_observados.csv.gz"))
    p.add_argument("--excluir-dia", default="2026-11-21", help="dia que não entra na referência histórica (o próprio dia do replay)")
    p.add_argument("--chegadas")
    a = p.parse_args()
    ev, desc, *_ = roda(a)
    print("descartes:", dict(desc))
    print("eventos:", collections.Counter(e["tipo"] for e in ev))
    if a.chegadas: confere(ev, a.chegadas, a.servico)
    cols = ["id_evento", "detectado_em", "tipo", "servico", "id_veiculo", "stop_id", "descricao", "evidencia", "confianca", "modelo_detector"]
    with open(a.saida, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore"); w.writeheader(); w.writerows(ev)
    print("gravado:", a.saida)
