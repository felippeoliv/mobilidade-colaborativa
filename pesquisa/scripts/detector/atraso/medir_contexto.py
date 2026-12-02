#!/usr/bin/env python3
"""Onde caem os alertas de trecho (terminal x meio), quantos viram evento após agrupar
por veículo, e quantos são corroborados por outro veículo da mesma linha."""
import pandas as pd, numpy as np
P = pd.read_csv("trechos_pares.csv.gz", dtype={"servico": str}); P = P[P.salto == 1]
mx = P.groupby("shape_id").seq_n.max().rename("seqmax")
K = ["shape_id", "seq", "seq_n"]; out = []
for d in sorted(P.dia.unique()):
    tr, te = P[P.dia != d], P[P.dia == d]
    S = tr.groupby(K).dt.agg(n="size", med="median", mad=lambda x: np.median(np.abs(x - np.median(x)))).reset_index()
    J = te.merge(S, on=K).merge(mx, on="shape_id"); J = J[J.n >= 8]
    J["sig"] = np.maximum(1.4826 * J.mad, 15); J["z"] = (J.dt - J.med) / J.sig; J["exc"] = J.dt - J.med
    A = J[(J.z > 5) & (J.exc > 180)].copy()
    A["terminal"] = (A.seq <= 3) | (A.seq_n >= A.seqmax - 2)
    # agrupa: mesmo veículo, alertas a menos de 15 min = 1 evento
    A = A.sort_values(["id_veiculo", "t"]); A["novo"] = A.groupby("id_veiculo").t.diff().fillna(1e9) > 900
    A["ev"] = A.novo.cumsum()
    E = A.groupby("ev").agg(servico=("servico", "first"), shape_id=("shape_id", "first"), t=("t", "min"),
                            seq=("seq", "min"), exc=("exc", "sum"), terminal=("terminal", "all"), veic=("id_veiculo", "first"))
    # corroborado: outro veículo do mesmo shape com z>3 em trecho a até 5 pontos, até 30 min
    Z3 = J[J.z > 3][["shape_id", "seq", "t", "id_veiculo"]]
    M = E.reset_index().merge(Z3, on="shape_id", suffixes=("", "_o"))
    M = M[(M.veic != M.id_veiculo) & ((M.seq - M.seq_o).abs() <= 5) & ((M.t - M.t_o).abs() <= 1800)]
    E["corrob"] = E.index.isin(M.ev)
    out.append(dict(dia=d, alertas_trecho=len(A), pct_terminal=round(100 * A.terminal.mean(), 1), eventos=len(E),
                    eventos_meio=int((~E.terminal).sum()), meio_por_hora=round((~E.terminal).sum() / 1.5, 1),
                    meio_corroborados=int((~E.terminal & E.corrob).sum()), exc_mediano_s=int(E.exc.median())))
print(pd.DataFrame(out).to_string(index=False))
