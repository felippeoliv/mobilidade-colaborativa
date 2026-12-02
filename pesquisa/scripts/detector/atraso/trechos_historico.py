#!/usr/bin/env python3
"""Monta a distribuição de tempo de trecho (par de pontos consecutivos observados)
a partir das chegadas observadas do histórico. Saída: tabela por (shape_id, seq_a, seq_b)
com n, mediana, MAD, p90, p95, p99 e quantos dias contribuíram.

uso: trechos_historico.py SAIDA.csv chegadas1.csv.gz [chegadas2 ...]
"""
import sys, pandas as pd, numpy as np

def pares(arq, dia):
    d = pd.read_csv(arq, dtype=str)
    d["t"] = (pd.to_datetime(d["chegada_observada"], utc=True) - pd.Timestamp("1970-01-01", tz="UTC")).dt.total_seconds().round().astype("int64")
    d["seq"] = d["stop_sequence"].astype(int)
    d = d.sort_values(["id_veiculo", "t"])
    g = d.groupby("id_veiculo")
    for c in ["shape_id", "seq", "t", "stop_id"]:
        d[c + "_n"] = g[c].shift(-1)
    p = d[(d.shape_id == d.shape_id_n) & (d.seq_n > d.seq)].copy()
    p["dt"] = p.t_n - p.t
    p["salto"] = p.seq_n - p.seq          # quantos stop_sequence pulou (pontos sem chegada no meio)
    p["dia"] = dia
    p["hora"] = pd.to_datetime(p.t, unit="s").dt.hour
    return p[["dia", "servico", "id_veiculo", "shape_id", "seq", "seq_n", "stop_id", "stop_id_n", "t", "dt", "salto", "hora"]]

if __name__ == "__main__":
    saida, arqs = sys.argv[1], sys.argv[2:]
    P = pd.concat([pares(a, a.split("-")[-1][:5] if False else a.split("observadas-")[-1][:10]) for a in arqs])
    P.to_parquet(saida.replace(".csv", "_pares.parquet")) if False else P.to_csv(saida.replace(".csv", "_pares.csv.gz"), index=False)
    def mad(x): return float(np.median(np.abs(x - np.median(x))))
    T = P.groupby(["shape_id", "seq", "seq_n"]).dt.agg(
        n="size", med="median", mad=mad,
        p90=lambda x: x.quantile(.9), p95=lambda x: x.quantile(.95), p99=lambda x: x.quantile(.99),
        dias=lambda x: 0).reset_index()
    T["dias"] = P.groupby(["shape_id", "seq", "seq_n"]).dia.nunique().values
    T.to_csv(saida, index=False)
    print(len(P), "pares;", len(T), "trechos;", (T.n >= 5).sum(), "com n>=5")
