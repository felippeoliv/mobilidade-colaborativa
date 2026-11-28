#!/usr/bin/env python3
"""Mede headway observado (intervalo entre passagens) no histórico e compara com o programado.

Uso:
  python3 medir_headway.py <gtfs_schedule.zip> <chegadas-1.csv.gz> [<chegadas-2.csv.gz> ...]

Saídas (na pasta dados/detector/headway do projeto):
  programado.csv            headway programado por linha, sentido e janela (sábado, frequencies.txt)
  headways_observados.csv   cada intervalo medido: linha, sentido, ponto, veículos, intervalo, programado
  resumo impresso na tela   distribuições e volume de comboios/buracos por limiar
"""
import sys, os, io, zipfile
import numpy as np, pandas as pd

AQUI = os.path.dirname(os.path.abspath(__file__))
SAIDA = os.path.abspath(os.path.join(AQUI, "..", "..", "..", "dados", "detector", "headway"))


def hms(x):
    h, m, s = map(int, x.split(":")); return h * 3600 + m * 60 + s


def programado(gtfs):
    """Headway programado de sábado por (linha, direction_id): janelas [ini, fim) em segundos locais,
    deslocadas pelo tempo de viagem até cada ponto (stop_times relativos)."""
    z = zipfile.ZipFile(gtfs)
    rd = lambda n, **k: pd.read_csv(io.TextIOWrapper(z.open(n), "utf-8-sig"), dtype=str, **k)
    f = rd("frequencies.txt"); t = rd("trips.txt")
    m = f.merge(t, on="trip_id")
    m = m[m.service_id == "S_REG"].copy()
    m["ini"] = m.start_time.map(hms); m["fim"] = m.end_time.map(hms); m["h"] = m.headway_secs.astype(int)
    trips = set(m.trip_id)
    st = rd("stop_times.txt", usecols=["trip_id", "arrival_time", "stop_id", "stop_sequence"])
    st = st[st.trip_id.isin(trips)].copy()
    st["rel"] = st.arrival_time.map(hms)
    st["rel"] -= st.groupby("trip_id").rel.transform("min")
    return m[["trip_id", "trip_short_name", "direction_id", "shape_id", "trip_headsign", "ini", "fim", "h"]], st[["trip_id", "stop_id", "rel"]]


def headway_prog_no_ponto(freq, st):
    """Tabela (linha, direction_id, stop_id) -> lista de janelas (ini+rel, fim+rel, h)."""
    j = freq.merge(st, on="trip_id")
    j["a"] = j.ini + j.rel; j["b"] = j.fim + j.rel
    return j[["trip_short_name", "direction_id", "stop_id", "a", "b", "h"]]


def main():
    gtfs, arqs = sys.argv[1], sys.argv[2:]
    os.makedirs(SAIDA, exist_ok=True)
    freq, st = programado(gtfs)
    freq.to_csv(os.path.join(SAIDA, "programado.csv"), index=False)
    prog = headway_prog_no_ponto(freq, st)

    todos = []
    for a in arqs:
        c = pd.read_csv(a, dtype=str)
        c["t"] = (pd.to_datetime(c.chegada_observada, utc=True) - pd.Timestamp("1970-01-01", tz="UTC")).dt.total_seconds().astype(int)
        c["dia"] = c.chegada_observada.str[:10]
        c = c.drop_duplicates(["id_veiculo", "stop_id", "t"])
        c = c.sort_values(["servico", "direction_id", "stop_id", "t"])
        g = c.groupby(["servico", "direction_id", "stop_id"])
        c["t_ant"] = g.t.shift(); c["veic_ant"] = g.id_veiculo.shift()
        c["seq_ant"] = g.stop_sequence.shift()
        c = c.dropna(subset=["t_ant"])
        c = c[c.veic_ant != c.id_veiculo]           # mesma volta repetida do mesmo veículo não é intervalo
        c["hw"] = c.t - c.t_ant
        c["local_s"] = ((c.t - 3 * 3600) % 86400)
        todos.append(c)
    h = pd.concat(todos)
    # headway programado no ponto, no instante da passagem
    h = h.merge(prog, left_on=["servico", "direction_id", "stop_id"], right_on=["trip_short_name", "direction_id", "stop_id"], how="left")
    ok = h.a.isna() | ((h.local_s >= h.a) & (h.local_s < h.b))
    h = h[ok].drop_duplicates(["dia", "servico", "direction_id", "stop_id", "t"])
    h = h.drop(columns=["trip_short_name", "a", "b"]).rename(columns={"h": "hw_prog"})
    h["razao"] = h.hw / h.hw_prog
    h.to_csv(os.path.join(SAIDA, "headways_observados.csv.gz"), index=False)

    print("intervalos medidos:", len(h), "| com programado:", h.hw_prog.notna().sum())
    q = [.05, .1, .25, .5, .75, .9, .95]
    print("headway observado (min):", (h.hw.quantile(q) / 60).round(1).to_dict())
    print("razão observado/programado:", h.razao.quantile(q).round(2).to_dict())
    # mediana por linha/sentido vs programado
    ls = h.groupby(["servico", "direction_id"]).agg(med=("hw", "median"), prog=("hw_prog", "median"), n=("hw", "size"))
    ls["r"] = ls.med / ls.prog
    print("mediana por linha/sentido / programado:", ls.r.quantile(q).round(2).to_dict(), "linhas:", len(ls))


if __name__ == "__main__":
    main()
