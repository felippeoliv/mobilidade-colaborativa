"""Traçados do GTFS densificados (1 ponto a cada 10 m) + KD-tree, e pontos de parada por traçado. Cacheado em /tmp/mc-cache."""
import csv, io, zipfile, collections, os, pickle
import numpy as np
from scipy.spatial import cKDTree
from qualidade import xy

PASSO = 10.0

def carrega(gtfs, cache="/tmp/mc-cache/gtfs-shapes.pkl"):
    if os.path.exists(cache):
        with open(cache, "rb") as f: return pickle.load(f)
    z = zipfile.ZipFile(gtfs)
    rd = lambda n: csv.DictReader(io.TextIOWrapper(z.open(n), "utf-8-sig"))
    info, trip1 = {}, {}
    for r in rd("trips.txt"):
        info.setdefault(r["shape_id"], (r["trip_short_name"], r["direction_id"], r["trip_headsign"]))
        trip1.setdefault(r["shape_id"], r["trip_id"])
    pts = collections.defaultdict(list)
    for r in rd("shapes.txt"):
        pts[r["shape_id"]].append((int(r["shape_pt_sequence"]), float(r["shape_pt_lat"]), float(r["shape_pt_lon"])))
    shapes = {}
    for s, p in pts.items():
        p.sort(); a = np.array([(q[1], q[2]) for q in p]); x, y = xy(a[:, 0], a[:, 1])
        d = np.concatenate([[0], np.cumsum(np.hypot(np.diff(x), np.diff(y)))])
        dd = np.arange(0, d[-1] + PASSO, PASSO)
        shapes[s] = (np.interp(dd, d, x), np.interp(dd, d, y), dd)
    stops = {r["stop_id"]: (r["stop_name"], float(r["stop_lat"]), float(r["stop_lon"])) for r in rd("stops.txt")}
    alvo = {t: s for s, t in trip1.items()}
    seq = collections.defaultdict(list)
    for r in rd("stop_times.txt"):
        s = alvo.get(r["trip_id"])
        if s: seq[s].append((int(r["stop_sequence"]), r["stop_id"]))
    # paradas projetadas no traçado: (stop_sequence, stop_id, nome, along_m)
    paradas = {}
    for s, lst in seq.items():
        if s not in shapes: continue
        X, Y, D = shapes[s]; tr = cKDTree(np.c_[X, Y]); out = []
        for n, sid in sorted(lst):
            if sid not in stops: continue
            nm, la, lo = stops[sid]; px, py = xy(la, lo); dist, i = tr.query([float(px), float(py)])
            if dist <= 80: out.append((n, sid, nm, float(D[i])))
        paradas[s] = out
    res = (shapes, info, paradas)
    os.makedirs(os.path.dirname(cache), exist_ok=True)
    with open(cache, "wb") as f: pickle.dump(res, f)
    return res

def projeta_df(df, shapes, info):
    """Para cada registro: off_m (distância ao próprio shape), along_m, off_linha_m (menor distância a qualquer shape
    da mesma linha, pega shape_id trocado/sentido errado)."""
    df = df.copy(); X, Y = xy(df.latitude.values, df.longitude.values)
    off = np.full(len(df), np.nan); along = np.full(len(df), np.nan); offl = np.full(len(df), np.nan)
    pos = {k: i for i, k in enumerate(df.index)}
    for s, g in df.groupby("shape_id"):
        if s not in shapes: continue
        idx = np.array([pos[k] for k in g.index]); sx, sy, sd = shapes[s]
        dist, i = cKDTree(np.c_[sx, sy]).query(np.c_[X[idx], Y[idx]]); off[idx] = dist; along[idx] = sd[i]
    por_linha = collections.defaultdict(list)
    for s, (lin, _, _) in info.items():
        if s in shapes: por_linha[lin].append(s)
    for lin, g in df.groupby("servico"):
        ss = por_linha.get(lin)
        if not ss: continue
        idx = np.array([pos[k] for k in g.index])
        P = np.vstack([np.c_[shapes[s][0], shapes[s][1]] for s in ss])
        offl[idx] = cKDTree(P).query(np.c_[X[idx], Y[idx]])[0]
    df["off_m"] = off; df["along_m"] = along; df["off_linha_m"] = offl
    return df
