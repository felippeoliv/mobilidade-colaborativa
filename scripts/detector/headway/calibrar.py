#!/usr/bin/env python3
"""Calibra limiares de comboio e buraco no histórico (3 sábados, 4,5 h de rede).

Lê dados/detector/headway/headways_observados.csv.gz (gerado por medir_headway.py).
Um "episódio" é um par de veículos consecutivos (anterior > atual) na mesma linha/sentido/dia.
Comboio: o par fica abaixo do limiar em >= N pontos. Buraco: o par fica acima de k x referência em >= N pontos.
Referência: programado (frequencies.txt) ou mediana histórica da linha/sentido nos OUTROS dias (leave-one-day-out).
"""
import os
import pandas as pd, numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))
D = os.path.abspath(os.path.join(AQUI, "..", "..", "..", "dados", "detector", "headway"))
h = pd.read_csv(os.path.join(D, "headways_observados.csv.gz"), dtype={"servico": str, "stop_id": str})
HORAS = h.dia.nunique() * 1.5
h["par"] = h.veic_ant + ">" + h.id_veiculo

# mediana histórica por linha/sentido, sem o próprio dia
med = h.groupby(["dia", "servico", "direction_id"]).hw.agg(["sum", "count", "median"]).reset_index()
ref = []
for d in h.dia.unique():
    o = h[h.dia != d].groupby(["servico", "direction_id"]).hw.median().rename("ref_hist").reset_index()
    o["dia"] = d; ref.append(o)
h = h.merge(pd.concat(ref), on=["dia", "servico", "direction_id"], how="left")
print(f"horas de rede: {HORAS} | linhas/sentido: {h.groupby(['servico','direction_id']).ngroups}")
print("cobertura da referência: programado %.0f%%, histórico %.0f%%" % (100 * h.hw_prog.notna().mean(), 100 * h.ref_hist.notna().mean()))
print("razão hw/programado p50 %.2f | hw/ref_hist p50 %.2f" % (h.razao.median(), (h.hw / h.ref_hist).median()))

def episodios(mask, nmin):
    g = h[mask].groupby(["dia", "servico", "direction_id", "par"]).size()
    return int((g >= nmin).sum())

print("\nCOMBOIO (episódios por hora na rede)")
print("limiar  N>=1  N>=3  N>=5  N>=8")
for lim in [30, 60, 90, 120, 180]:
    m = h.hw < lim
    print(f"<{lim:>3}s  " + "  ".join(f"{episodios(m, n) / HORAS:5.0f}" for n in [1, 3, 5, 8]))
for f in [0.15, 0.25]:
    m = h.hw < np.minimum(120, f * h.hw_prog.fillna(600))
    print(f"<min(120s,{f}xprog) " + "  ".join(f"{episodios(m, n) / HORAS:5.0f}" for n in [1, 3, 5, 8]))

print("\nBURACO (episódios por hora na rede)")
print("referência     k   N>=1  N>=3  N>=5  N>=8")
for nome, r in [("programado", h.hw_prog), ("mediana_hist", h.ref_hist)]:
    for k in [1.5, 2, 2.5, 3]:
        m = (h.hw > k * r) & (h.hw > 15 * 60)       # piso absoluto: buraco < 15 min não é notícia pro passageiro
        print(f"{nome:13s} {k:3}  " + "  ".join(f"{episodios(m, n) / HORAS:5.0f}" for n in [1, 3, 5, 8]))
m = (h.hw > 2 * h.hw_prog) & (h.hw > 20 * 60)
print("programado 2x e >20min N>=5:", round(episodios(m, 5) / HORAS))

# gêmeos: pares com intervalo mediano < 20 s em >= 10 pontos (suspeita de veículo duplicado)
g = h[h.hw < 20].groupby(["dia", "servico", "direction_id", "par"]).size()
print("\npares 'gêmeos' (<20 s em >=10 pontos):", int((g >= 10).sum()), g[g >= 10].sort_values().tail(5).to_dict())

# exemplos concretos
e = h[(h.hw > 2.5 * h.hw_prog) & (h.hw > 20 * 60)].groupby(["dia", "servico", "direction_id", "par"]).agg(
    n=("hw", "size"), hw_min=("hw", "median"), prog=("hw_prog", "median"), ponto=("stop_name", "first"), t=("t", "min"))
e["hw_min"] = (e.hw_min / 60).round(1); e["prog"] = (e.prog / 60).round(1)
print("\nexemplos de buraco (>2,5x prog e >20 min):"); print(e[e.n >= 8].sort_values("n", ascending=False).head(8).to_string())
c = h[h.hw < 60].groupby(["dia", "servico", "direction_id", "par"]).agg(n=("hw", "size"), hw_s=("hw", "median"), prog=("hw_prog", "median"), ponto=("stop_name", "first"))
c["prog"] = (c.prog / 60).round(1)
print("\nexemplos de comboio (<60 s em muitos pontos):"); print(c[(c.n >= 8) & (c.hw_s >= 20)].sort_values("n", ascending=False).head(8).to_string())

# fração por linha: quanto do intervalo mediano por linha/sentido diverge do programado
ls = h.groupby(["servico", "direction_id"]).agg(med=("hw", "median"), prog=("hw_prog", "median"))
print("\nlinhas/sentido com mediana < 0,5x programado:", int((ls.med < .5 * ls.prog).sum()), "| > 1,5x:", int((ls.med > 1.5 * ls.prog).sum()), "de", int(ls.prog.notna().sum()))
