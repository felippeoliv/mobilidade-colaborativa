#!/usr/bin/env python3
"""Detector de ATRASO DE PERCURSO e VIAGEM QUE NÃO SAIU, em replay minuto a minuto.

Regra de disponibilidade: no tick T (início de cada minuto) só vale registro com
datetime < T e minuto_utc <= T - 60 (recebido num minuto anterior).

atraso (trecho aberto): o veículo passou no ponto A às tA, o GPS continua chegando,
ele está no traçado e ainda não chegou ao ponto B (seguinte). Se T - tA passa da mediana
histórica do trecho A->B em mais de max(180 s, 5 sigma robusto), vira candidato.

viagem_nao_saiu: nenhuma partida (passagem nos 3 primeiros pontos do traçado) há mais de
max(2 x intervalo programado, intervalo + 10 min) e nenhum veículo do serviço, com ou sem
shape, a menos de 400 m do 1º ponto nos últimos 5 min.

uso: detector_atraso.py --gps exemplos/linha-629/gps.jsonl.gz --saida eventos.csv [--excluir-dia 2026-11-21]
"""
import argparse, csv, collections, json, math, os, sys, zipfile, io
import numpy as np, pandas as pd

AQUI = os.path.dirname(os.path.abspath(__file__))
BDR = os.path.expanduser("~/Projects/Personal/builders-day-rio/mobilidade")
sys.path.insert(0, os.path.join(BDR, "scripts"))
import chegadas_observadas as co   # carrega GTFS, projeção no traçado, leitura do GPS

MODELO = "regra-atraso-trecho-v1"
LIM_EXC, LIM_Z, SIG_MIN, N_MIN = 180, 5, 15, 8


def estat_trechos(excluir):
    P = pd.read_csv(os.path.join(AQUI, "trechos_pares.csv.gz"), dtype={"servico": str})
    P = P[(P.salto == 1) & (P.dia != excluir)]          # não usa o próprio dia (validação honesta)
    S = P.groupby(["shape_id", "seq", "seq_n"]).dt.agg(
        n="size", med="median", p95=lambda x: x.quantile(.95),
        mad=lambda x: float(np.median(np.abs(x - np.median(x))))).reset_index()
    S = S[S.n >= N_MIN]
    S["sig"] = np.maximum(1.4826 * S.mad, SIG_MIN)
    return {(r.shape_id, int(r.seq)): r for r in S.itertuples()}


def oferta(gtfs, excluir):
    z = zipfile.ZipFile(gtfs); rd = lambda n: pd.read_csv(io.TextIOWrapper(z.open(n), "utf-8-sig"), dtype=str)
    cal = rd("calendar.txt"); sab = set(cal[cal.saturday == "1"].service_id)
    tr = rd("trips.txt"); tr = tr[tr.service_id.isin(sab)]
    fr = rd("frequencies.txt").merge(tr, on="trip_id")
    sec = lambda s: s.str.split(":").apply(lambda p: int(p[0]) * 3600 + int(p[1]) * 60 + int(p[2]))
    fr["a"], fr["b"], fr["h"] = sec(fr.start_time), sec(fr.end_time), fr.headway_secs.astype(int)
    hist = pd.read_csv(os.path.join(AQUI, "oferta_por_shape.csv"), dtype={"shape_id": str})
    hist = hist[hist.dia != excluir].groupby("shape_id").agg(prog=("prog", "first"), obs=("obs", "mean"))
    hist["razao_hist"] = hist.obs / hist.prog
    return fr[["shape_id", "trip_short_name", "a", "b", "h"]], hist.razao_hist.to_dict()


def hm(t):  # UTC epoch -> hora do Rio
    return pd.Timestamp(t - 3 * 3600, unit="s").strftime("%Hh%M")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gps", required=True); ap.add_argument("--saida", required=True)
    ap.add_argument("--gtfs", default=os.path.join(BDR, "referencias/gtfs_schedule.zip"))
    ap.add_argument("--excluir-dia", default="2026-11-21", help="dia do histórico a não usar nas estatísticas")
    a = ap.parse_args()
    stops, seq, shapes, info = co.carrega_gtfs(a.gtfs)
    ST = estat_trechos(a.excluir_dia)
    FR, RAZ = oferta(a.gtfs, a.excluir_dia)
    gps = co.le_gps(a.gps)       # {veiculo: [(t, lat, lon, shape, servico, modo, minuto_utc)]}, já sem relógio errado/reenvio
    nome_arq = os.path.basename(a.gps)

    # 1) chegadas com o instante em que ficam disponíveis (minuto seguinte ao recebimento do 2º registro)
    cache = {}; cheg = []        # (disp, veic, servico, shape, seq, stop_id, nome, t, t1, t2)
    trilha = collections.defaultdict(list)   # veic -> [(t, m, shape, servico, along|None, off, x, y)]
    for vid, regs in gps.items():
        regs = sorted(set(regs)); i = 0
        while i < len(regs):
            j = i; s = regs[i][3]
            while j < len(regs) and regs[j][3] == s: j += 1
            run = regs[i:j]; i = j
            X, Y = co.xy([r[1] for r in run], [r[2] for r in run])
            if not s or s not in shapes or s not in seq:
                for k, r in enumerate(run): trilha[vid].append((r[0], r[6], "", r[4], None, None, X[k], Y[k]))
                continue
            if s not in cache: cache[s] = co.pontos_no_shape(seq[s], stops, shapes[s])
            pts = cache[s]; sd = np.array([p[3] for p in pts]) if pts else np.array([])
            vistos = set(); prev = None; pt = pd_ = pm = None
            for k, r in enumerate(run):
                dist, off = co.projeta(float(X[k]), float(Y[k]), shapes[s], prev)
                trilha[vid].append((r[0], r[6], s, r[4], dist if off <= 60 else None, off, X[k], Y[k]))
                if off > 60: pt = None; continue
                if prev is not None and dist < prev - 400: vistos = set(); pt = None
                if pt is not None and 0 < r[0] - pt <= 90 and 0 < dist - pd_ <= 1500:
                    for q in np.flatnonzero((sd > pd_) & (sd <= dist)):
                        if q in vistos: continue
                        vistos.add(q); f = (sd[q] - pd_) / (dist - pd_); n, sid, nm, _ = pts[q]
                        cheg.append((max(pm, r[6]) + 60, vid, r[4] or info[s][0], s, n, sid, nm, pt + f * (r[0] - pt), pt, r[0]))
                prev = dist; pt = r[0]; pd_ = dist; pm = r[6]
    cheg.sort()
    for v in trilha: trilha[v].sort(key=lambda r: r[0])
    tmin = min(r[1] for v in trilha.values() for r in v); tmax = max(r[1] for v in trilha.values() for r in v)
    pts_por_shape = {s: cache[s] for s in cache}

    eventos = []; ja = set(); ultima = {}; partidas = collections.defaultdict(list)
    ic = 0; ticks = range(int(tmin // 60 * 60) + 120, int(tmax) + 61, 60)
    for T in ticks:
        while ic < len(cheg) and cheg[ic][0] <= T:
            c = cheg[ic]; ic += 1
            if c[7] >= T: continue
            ultima[c[1]] = c
            if c[4] <= 3: partidas[c[3]].append((c[7], c[1]))
        # ---------- atraso em trecho aberto ----------
        for vid, c in ultima.items():
            _, _, serv, s, sq, sid, nm, tA, _, _ = c
            st = ST.get((s, sq))
            if st is None: continue
            disp = [r for r in trilha[vid] if r[0] < T and r[1] <= T - 60]
            if not disp: continue
            last = disp[-1]
            if last[2] != s or last[4] is None or T - last[0] > 180: continue   # sem GPS recente ou fora do traçado: não acusa
            pts = pts_por_shape[s]; ib = next((k for k, p in enumerate(pts) if p[0] == st.seq_n), None)
            if ib is None or last[4] >= pts[ib][3]: continue
            el = T - tA; exc = el - st.med; z = exc / st.sig
            if exc <= LIM_EXC or z <= LIM_Z: continue
            chave = (vid, s, sq, int(tA))
            if chave in ja: continue
            ja.add(chave)
            jan = [r for r in disp if r[0] >= T - 300 and r[2] == s and r[4] is not None]
            avanco = (jan[-1][4] - jan[0][4]) if len(jan) >= 2 else 0
            gap = np.median(np.diff([r[0] for r in jan])) if len(jan) >= 3 else 99
            falta = pts[ib][3] - last[4]
            terminal = sq <= 3 or st.seq_n >= pts[-1][0] - 2
            outros = sum(1 for e in eventos if e["servico"] == serv and e["tipo"] == "atraso" and e["_vid"] != vid
                         and T - e["_T"] <= 1800 and abs(e["_seq"] - sq) <= 5)
            conf = 0.35 + 0.10 * min(math.log2(exc / LIM_EXC), 2) + (0.10 if st.n >= 20 else 0) \
                + (0.10 if gap <= 30 else 0) + (0.15 if outros else 0) - (0.25 if terminal else 0)
            conf = round(min(max(conf, 0.05), 0.95), 2)
            nmB = pts[ib][2]
            eventos.append(dict(
                _T=T, _vid=vid, _seq=sq, tipo="atraso", servico=serv, id_veiculo=vid, stop_id=pts[ib][1], detectado_em=T,
                descricao=(f"{vid} está há {el/60:.1f} min no trecho {nm} -> {nmB} (seq {sq}->{int(st.seq_n)}); "
                           f"o típico em sábados 10h-11h30 é {st.med/60:.1f} min (p95 {st.p95/60:.1f}). "
                           f"Faltam {falta:.0f} m; andou {avanco:.0f} m nos últimos 5 min."
                           + (" Trecho de terminal: pode ser regulagem." if terminal else "")),
                evidencia=(f"{nome_arq}: passagem por {nm} ({sid}) às {co.iso(tA)} interpolada entre registros {co.iso(c[8])} e {co.iso(c[9])}; "
                           f"último registro {co.iso(last[0])} no traçado {s} a {last[4]:.0f} m (ponto B a {pts[ib][3]:.0f} m), "
                           f"{len(jan)} registros nos últimos 5 min, intervalo mediano {gap:.0f} s; "
                           f"histórico: n={int(st.n)} passagens em 2 sábados, mediana {st.med:.0f} s, sigma robusto {st.sig:.0f} s, z={z:.1f}"
                           + (f"; {outros} outro(s) veículo(s) da linha com atraso perto nos últimos 30 min" if outros else "")),
                confianca=conf))
        # ---------- viagem que não saiu ----------
        hoje = (T - 3 * 3600) % 86400
        for s in pts_por_shape:
            f = FR[(FR.shape_id == s) & (FR.a <= hoje) & (FR.b > hoje)]
            if f.empty or s not in RAZ: continue
            h = int(f.h.min()); serv = f.trip_short_name.iloc[0]
            limite = max(2 * h, h + 600)
            if T - tmin < limite + 300: continue                              # aquecimento: sem base pra afirmar ausência
            deps = [p for p in partidas[s] if p[0] < T]
            ult = deps[-1][0] if deps else tmin
            if T - ult <= limite: continue
            chave = ("vns", s, int(ult))
            if chave in ja: continue
            pts = pts_por_shape[s]; p0 = pts[0]; la, lo = stops[p0[1]][1], stops[p0[1]][2]; x0, y0 = co.xy(la, lo)
            perto, sem_shape_serv, tot_serv = [], set(), set()
            for vid, tr in trilha.items():
                d = [r for r in tr if r[0] < T and r[1] <= T - 60 and r[0] >= T - 1800]
                if not d or d[-1][3] != serv: continue
                tot_serv.add(vid)
                if d[-1][2] == "": sem_shape_serv.add(vid)
                if any(math.hypot(r[6] - x0, r[7] - y0) < 400 for r in d if r[0] >= T - 300): perto.append(vid)
            if perto: continue
            ja.add(chave)
            frac = len(sem_shape_serv) / len(tot_serv) if tot_serv else 1
            conf = 0.30 + 0.10 * min((T - ult) / h - 2, 3) + (0.15 if RAZ[s] >= 0.8 else 0) - 0.40 * frac
            conf = round(min(max(conf, 0.05), 0.9), 2)
            eventos.append(dict(
                _T=T, _vid="", _seq=0, tipo="viagem_nao_saiu", servico=serv, id_veiculo="", stop_id=p0[1], detectado_em=T,
                descricao=(f"Nenhuma partida observada de {p0[2]} (início do traçado {s}, sentido {info[s][3]}) "
                           f"desde {hm(ult)}{' (início dos dados)' if not deps else ''}: {(T-ult)/60:.0f} min, "
                           f"para intervalo programado de {h/60:.0f} min. Pode ser viagem que não saiu."),
                evidencia=(f"{nome_arq}: última passagem nos 3 primeiros pontos às {co.iso(ult)}"
                           + (f" por {deps[-1][1]}" if deps else "") + f"; frequencies.txt sábado: headway {h} s; "
                           f"nenhum veículo do serviço {serv} a menos de 400 m do 1º ponto nos últimos 5 min; "
                           f"{len(sem_shape_serv)} de {len(tot_serv)} veículos ativos do serviço sem shape_id válido (podem estar rodando sem traçado); "
                           f"razão partidas observadas/programadas nos outros sábados: {RAZ[s]:.2f}"),
                confianca=conf))

    cols = ["id_evento", "detectado_em", "tipo", "servico", "id_veiculo", "stop_id", "descricao", "evidencia", "confianca", "modelo_detector"]
    with open(a.saida, "w", newline="", encoding="utf-8") as fo:
        w = csv.writer(fo); w.writerow(cols)
        for k, e in enumerate(sorted(eventos, key=lambda e: e["detectado_em"]), 1):
            w.writerow([f"at-{k:04d}", co.iso(e["detectado_em"]), e["tipo"], e["servico"], e["id_veiculo"], e["stop_id"],
                        e["descricao"], e["evidencia"], e["confianca"], MODELO])
    c = collections.Counter(e["tipo"] for e in eventos)
    print(f"{len(eventos)} eventos {dict(c)} em {(tmax - tmin)/3600:.1f} h de dados -> {a.saida}")


if __name__ == "__main__":
    main()
