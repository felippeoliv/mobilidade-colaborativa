#!/usr/bin/env python3
"""Por serviço, num dia do histórico: veículos no GPS, quantos têm shape válido, e
fração de registros sem shape. Cruza com a razão de oferta para medir quanto o 'sem shape'
infla o falso 'viagem não saiu'."""
import lzma, json, zipfile, io, sys, pandas as pd, numpy as np
H = "/Users/felippeoliveira/Projects/Personal/builders-day-rio/mobilidade/"
d = sys.argv[1] if len(sys.argv) > 1 else "2026-11-21"
z = zipfile.ZipFile(H + "referencias/gtfs_schedule.zip")
shapes = set(pd.read_csv(io.TextIOWrapper(z.open("trips.txt"), "utf-8-sig"), dtype=str, usecols=["shape_id"]).shape_id)
rows = []
with lzma.open(H + f"historico/gps-{d}.jsonl.xz", "rt") as f:
    for ln in f:
        o = json.loads(ln)
        for r in o["registros"]:
            rows.append((r.get("servico") or "", r["id_veiculo"], (r.get("shape_id") or "") in shapes))
g = pd.DataFrame(rows, columns=["servico", "v", "ok"])
S = g.groupby("servico").agg(regs=("ok", "size"), pct_sem_shape=("ok", lambda x: 1 - x.mean()), veic=("v", "nunique"))
S["veic_com_shape"] = g[g.ok].groupby("servico").v.nunique(); S = S.fillna(0)
S["pct_veic_sem_shape"] = 1 - S.veic_com_shape / S.veic
S.to_csv(f"cobertura_servico_{d}.csv")
R = pd.read_csv("oferta_por_shape.csv", dtype=str); R = R[R.dia == d]
for c in ["prog", "obs"]: R[c] = R[c].astype(float)
L = R.groupby("trip_short_name")[["prog", "obs"]].sum(); L["razao"] = L.obs / L.prog
L = L.join(S, how="left")
L["faixa_sem_shape"] = pd.cut(L.pct_veic_sem_shape, [-.01, .05, .2, .5, 1.01], labels=["<5%", "5-20%", "20-50%", ">50%"])
print("veículos sem shape válido na rede:", round(1 - g[g.ok].v.nunique() / g.v.nunique(), 3), "| serviço vazio:", round((g.servico == "").mean(), 3))
print(L.groupby("faixa_sem_shape", observed=True).agg(linhas=("razao", "size"), razao_mediana=("razao", "median"),
      linhas_razao_abaixo_05=("razao", lambda x: (x < .5).sum())).to_string())
print("linhas sem nenhum registro de GPS com aquele serviço:", L.regs.isna().sum(), "de", len(L))
