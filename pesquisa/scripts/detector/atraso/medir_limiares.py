#!/usr/bin/env python3
"""Validação deixando um dia de fora: estatística do trecho com 2 sábados, aplicada no 3º.
Mede quantos trechos viram alerta para cada regra e o volume por hora na rede."""
import pandas as pd, numpy as np
P = pd.read_csv("trechos_pares.csv.gz", dtype={"servico": str})
P = P[P.salto == 1]   # só pontos realmente consecutivos
dias = sorted(P.dia.unique()); K = ["shape_id", "seq", "seq_n"]
print("pares consecutivos:", len(P), "| dt mediano", P.dt.median(), "s | p95", P.dt.quantile(.95))
res = []
for d in dias:
    tr, te = P[P.dia != d], P[P.dia == d]
    S = tr.groupby(K).dt.agg(n="size", med="median", p95=lambda x: x.quantile(.95),
                             mad=lambda x: np.median(np.abs(x - np.median(x)))).reset_index()
    J = te.merge(S, on=K, how="left")
    cob = J.n.ge(8).mean()
    J = J[J.n >= 8]
    J["sig"] = np.maximum(1.4826 * J.mad, 15)    # piso de 15 s (ruído da própria chegada, p95 14 s)
    J["z"] = (J.dt - J.med) / J.sig
    J["exc"] = J.dt - J.med
    for nome, m in {
        "p95": J.dt > J.p95,
        "z>3": J.z > 3,
        "z>5": J.z > 5,
        "exc>120s": J.exc > 120,
        "z>3 & exc>120s": (J.z > 3) & (J.exc > 120),
        "z>5 & exc>180s": (J.z > 5) & (J.exc > 180),
        "z>5 & exc>300s": (J.z > 5) & (J.exc > 300),
    }.items():
        res.append(dict(dia=d, regra=nome, cobertura=round(cob, 3), pares=len(J), alertas=int(m.sum()),
                        pct=round(100 * m.mean(), 2), por_hora=round(m.sum() / 1.5, 1),
                        linhas=J[m].servico.nunique(), veiculos=J[m].id_veiculo.nunique()))
R = pd.DataFrame(res)
print(R.to_string(index=False))
print("\nmédia nos 3 dias:")
print(R.groupby("regra")[["pct", "por_hora", "linhas", "veiculos"]].mean().round(2).to_string())
