#!/usr/bin/env python3
"""Oferta programada (frequencies + calendar de sábado) x partidas observadas no início do traçado,
nos 3 sábados do histórico, janela 10h-11h30 (13:00-14:30 UTC). Saída: oferta_por_shape.csv"""
import zipfile, io, pandas as pd, numpy as np, sys
G = sys.argv[1] if len(sys.argv) > 1 else "/Users/felippeoliveira/Projects/Personal/builders-day-rio/mobilidade/referencias/gtfs_schedule.zip"
H = "/Users/felippeoliveira/Projects/Personal/builders-day-rio/mobilidade/historico/"
z = zipfile.ZipFile(G); rd = lambda n: pd.read_csv(io.TextIOWrapper(z.open(n), "utf-8-sig"), dtype=str)
cal = rd("calendar.txt"); sab = set(cal[cal.saturday == "1"].service_id)
trips = rd("trips.txt"); trips = trips[trips.service_id.isin(sab)]
fr = rd("frequencies.txt").merge(trips, on="trip_id")
sec = lambda s: s.str.split(":").apply(lambda p: int(p[0]) * 3600 + int(p[1]) * 60 + int(p[2]))
fr["a"], fr["b"], fr["h"] = sec(fr.start_time), sec(fr.end_time), fr.headway_secs.astype(int)
W0, W1 = 10 * 3600, 11.5 * 3600
fr["ov"] = (np.minimum(fr.b, W1) - np.maximum(fr.a, W0)).clip(lower=0)
fr["prog"] = fr.ov / fr.h
prog = fr.groupby(["shape_id", "trip_short_name", "direction_id"]).agg(prog=("prog", "sum"), headway_min=("h", lambda x: x.min() / 60)).reset_index()
print("shapes de sábado com frequência na janela:", (prog.prog > 0).sum(), "| partidas programadas na janela:", round(prog.prog.sum()))
rows = []
for d in ["2026-11-07", "2026-11-14", "2026-11-21"]:
    c = pd.read_csv(H + f"chegadas-observadas-{d}.csv.gz", dtype=str); c["seq"] = c.stop_sequence.astype(int)
    c["t"] = pd.to_datetime(c.chegada_observada, utc=True)
    smin = c.groupby("shape_id").seq.transform("min")
    # partida = passagem por um dos 3 primeiros pontos do traçado (1 por veículo e volta, 10 min de separação)
    p = c[c.seq <= 3].sort_values(["shape_id", "id_veiculo", "t"])
    p = p[p.groupby(["shape_id", "id_veiculo"]).t.diff().isna() | (p.groupby(["shape_id", "id_veiculo"]).t.diff() > pd.Timedelta("10min"))]
    obs = p.groupby("shape_id").size().rename("obs")
    # veículos distintos do shape em qualquer ponto
    vei = c.groupby("shape_id").id_veiculo.nunique().rename("veic")
    x = prog.merge(obs, on="shape_id", how="left").merge(vei, on="shape_id", how="left").fillna({"obs": 0, "veic": 0})
    x["dia"] = d; rows.append(x)
R = pd.concat(rows); R = R[R.prog >= 1]
R["razao"] = R.obs / R.prog
R.to_csv("oferta_por_shape.csv", index=False)
print("pares shape-dia com >=1 partida programada:", len(R))
print("razão observada/programada (partidas no início do traçado):", R.razao.describe(percentiles=[.1, .25, .5, .75, .9]).round(2).to_dict())
print("shapes-dia com 0 partida observada:", (R.obs == 0).sum(), f"({100*(R.obs==0).mean():.0f}%)", "| e 0 veículo no traçado inteiro:", ((R.obs == 0) & (R.veic == 0)).sum())
tot = R.groupby("dia")[["prog", "obs"]].sum(); tot["razao"] = tot.obs / tot.prog; print(tot.round(2))
