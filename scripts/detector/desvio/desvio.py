#!/usr/bin/env python3
"""Detector de mudança de itinerário (desvio) com concordância entre veículos.

python3 desvio.py GPS GTFS SAIDA.csv [--D 300 --N 4 --M 60 --conc 1] [--calibra]

Passos
 1. Camada de confiança (qualidade.py): descarta duplicatas, reenvios, fora do município; corrige relógio de 3 h.
 2. Distância perpendicular de cada registro ao traçado: ao próprio shape_id (off_m) e a QUALQUER traçado da mesma
    linha (off_linha_m). Usar off_linha tira o falso desvio de "shape_id do sentido errado".
 3. Episódio = registros seguidos do mesmo veículo e servico com off_linha > D, sem buraco > 180 s.
    Confirmado quando tem N registros e M segundos. detectado_em = instante em que o registro que confirma
    fica disponível pela regra do README (datetime < T e minuto_utc + 60 <= T).
 4. Concordância = nº de OUTROS veículos da mesma linha com registros fora do traçado (> D) nas mesmas células
    de 250 m (vizinhança 3x3), disponíveis nos 60 min antes de detectado_em.
 5. Pontos não atendidos: paradas do traçado entre a saída e o retorno ao traçado, e quantos veículos da linha
    passaram por elas (no traçado) nos 30 min anteriores.
"""
import sys, argparse, collections
import numpy as np, pandas as pd
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from qualidade import carrega_gps, marca_qualidade, limpa, xy
import gtfs_shapes as G

CEL = 250.0

def prepara(gps, gtfs):
    shapes, info, paradas = G.carrega(gtfs)
    raw = marca_qualidade(carrega_gps(gps), set(shapes))
    df = limpa(raw); df = df[df.modo == "onibus"]
    df = G.projeta_df(df, shapes, info)
    df = df[df.off_m.notna()].copy()                      # só quem informa traçado do GTFS
    df["off_ref"] = df.off_linha_m.fillna(df.off_m)
    df["avail"] = np.maximum(df.t_corr + 1, df.m + 60)   # primeiro instante em que o registro pode ser usado
    X, Y = xy(df.latitude.values, df.longitude.values)
    df["cx"] = np.floor(X / CEL).astype(int); df["cy"] = np.floor(Y / CEL).astype(int)
    df = df.sort_values(["id_veiculo", "t_corr"]).reset_index(drop=True)
    return df, raw, shapes, info, paradas

def episodios(df, D):
    fora = (df.off_ref > D).values
    v = df.id_veiculo.values; s = df.servico.values; t = df.t_corr.values
    novo = np.ones(len(df), bool)
    novo[1:] = (v[1:] != v[:-1]) | (s[1:] != s[:-1]) | (t[1:] - t[:-1] > 180) | (fora[1:] != fora[:-1])
    run = np.cumsum(novo)
    df = df.assign(run=run, fora=fora)
    return df

def filtra(ev, conc=1, exige_saida=True):
    """Regras de corte do alerta: em movimento, veio do traçado, concordância mínima."""
    if not len(ev): return ev
    x = ev[(ev.desloc >= 200) & (ev.frac_mov >= 0.5) & (ev.n_outros + 1 >= conc)]
    if exige_saida: x = x[~x.nunca_no_tracado]
    return x

def detecta(df, paradas, D=300, N=4, M=120, conc=2, janela_conc=3600):
    df = episodios(df, D)
    # movendo: velocidade informada > 3 ou implícita > 5 km/h. Garagem = parado fora do traçado.
    df["movendo"] = (df.velocidade.astype(float) > 3) | (df.vel_impl_kmh > 5)
    F = df[df.fora]
    Fm = F[F.movendo]
    # primeiro instante em que cada veículo esteve no traçado (para separar "saiu do traçado" de "nunca entrou")
    on = df[~df.fora & (df.off_m <= 60)]
    prim_on = on.groupby("id_veiculo").avail.min()
    # registros fora do traçado (para concordância): servico, veículo, célula, avail
    Fidx = collections.defaultdict(list)
    for r in Fm[["servico", "id_veiculo", "cx", "cy", "avail"]].itertuples(index=False):
        Fidx[(r.servico, r.cx, r.cy)].append((r.avail, r.id_veiculo))
    eventos = []
    for run, g in F.groupby("run"):
        if len(g) < N: continue
        dur = g.t_corr.values - g.t_corr.values[0]
        av = np.maximum.accumulate(g.avail.values)
        ok = np.flatnonzero((np.arange(len(g)) + 1 >= N) & (dur >= M))
        if not len(ok): continue
        k = ok[0]; T = float(av[k]); gg = g.iloc[:k + 1]
        Xg, Yg = xy(gg.latitude.values, gg.longitude.values)
        desloc = float(np.hypot(Xg[-1] - Xg[0], Yg[-1] - Yg[0])); frac_mov = float(gg.movendo.mean())
        v, s, sh = g.id_veiculo.iat[0], g.servico.iat[0], g.shape_id.iat[0]
        cel = set(zip(gg.cx, gg.cy)); outros = set()
        for (cx, cy) in cel:
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for a, ov in Fidx.get((s, cx + dx, cy + dy), ()):
                        if ov != v and T - janela_conc <= a <= T: outros.add(ov)
        # contexto: onde saiu do traçado e para onde voltou
        i0, i1 = g.index[0], g.index[-1]
        antes = df.loc[i0 - 1] if i0 - 1 in df.index and df.at[i0 - 1, "id_veiculo"] == v else None
        depois = df.loc[i1 + 1] if i1 + 1 in df.index and df.at[i1 + 1, "id_veiculo"] == v else None
        a_saida = antes.along_m if antes is not None and not antes.fora else np.nan
        a_volta = depois.along_m if depois is not None and not depois.fora else np.nan
        L = paradas.get(sh, []); comp = max([p[3] for p in L], default=np.nan)
        pulados, atend = [], 0
        if np.isfinite(a_saida) and np.isfinite(a_volta) and a_volta > a_saida + 100:
            pulados = [p for p in L if a_saida < p[3] < a_volta]
            o = on[(on.shape_id == sh) & (on.id_veiculo != v) & (on.along_m > a_saida) & (on.along_m < a_volta)
                   & (on.avail <= T) & (on.avail >= T - 1800)]
            atend = o.id_veiculo.nunique()
        nunca_no_tracado = not (v in prim_on.index and prim_on[v] <= T)
        perto_terminal = np.isfinite(a_saida) and (a_saida < 500 or (np.isfinite(comp) and a_saida > comp - 500))
        eventos.append(dict(run=run, servico=s, id_veiculo=v, shape_id=sh, detectado_em=T, t_ini=g.t_corr.iat[0],
                            t_conf=gg.t_corr.iat[-1], n_conf=k + 1, n_total=len(g), dur_total=float(dur[-1]),
                            off_med=float(gg.off_ref.median()), off_max=float(g.off_ref.max()),
                            lat=float(gg.latitude.iat[-1]), lon=float(gg.longitude.iat[-1]),
                            n_outros=len(outros), outros=sorted(outros)[:5], a_saida=a_saida, a_volta=a_volta,
                            pulados=pulados, outros_atenderam=atend, nunca_no_tracado=nunca_no_tracado,
                            perto_terminal=bool(perto_terminal), desloc=desloc, frac_mov=frac_mov, q_med=float(gg.q.mean()), conc_ok=len(outros) + 1 >= conc))
    return pd.DataFrame(eventos)

def confianca(e):
    c = 0.35
    c += min(0.30, 0.15 * e.n_outros)                     # concordância é o sinal principal
    c += 0.10 if e.off_med > 500 else 0.05 if e.off_med > 300 else 0
    c += 0.05 if e.dur_total >= 300 else 0
    if e.pulados: c += 0.10 if e.outros_atenderam == 0 else -0.10
    if e.nunca_no_tracado: c -= 0.15                      # pode ser garagem/deslocamento
    if e.perto_terminal: c -= 0.10
    c *= e.q_med
    if e.desloc < 200 or e.frac_mov < 0.5: c *= 0.5          # parado fora do traçado: garagem/terminal
    return round(float(np.clip(c, 0.05, 0.95)), 2)

def iso(t): return pd.Timestamp(t, unit="s", tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ")
def hm(t): return pd.Timestamp(t, unit="s", tz="UTC").strftime("%H:%M:%SZ")

def para_modelo(ev, nome_gps, modelo):
    rows = []
    for i, e in enumerate(ev.sort_values("detectado_em").itertuples(), 1):
        desc = (f"Veículo {e.id_veiculo} da linha {e.servico} a {e.off_med:.0f} m (mediana) do traçado da linha "
                f"por {e.t_conf - e.t_ini:.0f} s até a confirmação ({e.n_conf} registros seguidos).")
        if e.n_outros: desc += f" Outros {e.n_outros} veículo(s) da mesma linha passaram fora do traçado no mesmo trecho na última hora."
        else: desc += " Nenhum outro veículo da linha saiu do traçado nesse trecho: pode ser desvio isolado, garagem ou erro de GPS."
        desc += f" Deslocou {e.desloc:.0f} m durante a confirmação ({100*e.frac_mov:.0f}% dos registros em movimento)."
        if e.nunca_no_tracado: desc += " O veículo não esteve no traçado antes nesta janela (possível garagem ou deslocamento)."
        evid = (f"{nome_gps}: {e.n_conf} registros de {e.id_veiculo} entre {hm(e.t_ini)} e {hm(e.t_conf)}, shape {e.shape_id}, "
                f"distância ao traçado mediana {e.off_med:.0f} m (máx {e.off_max:.0f} m), última posição {e.lat:.5f},{e.lon:.5f}")
        if e.n_outros: evid += f"; também fora do traçado nas mesmas células de 250 m: {', '.join(e.outros)}"
        if e.pulados:
            nomes = "; ".join(p[2] for p in e.pulados[:4])
            evid += f"; pontos entre a saída ({e.a_saida:.0f} m) e o retorno ({e.a_volta:.0f} m) do traçado: {len(e.pulados)} ({nomes}); outros veículos que passaram por esse trecho nos 30 min anteriores: {e.outros_atenderam}"
        evid += f"; score de qualidade do dado {e.q_med:.2f}"
        stop = e.pulados[0][1] if e.pulados else ""
        rows.append(dict(id_evento=f"desv-{i:04d}", detectado_em=iso(e.detectado_em), tipo="desvio", servico=e.servico,
                         id_veiculo=e.id_veiculo, stop_id=stop, descricao=desc, evidencia=evid,
                         confianca=confianca(e), modelo_detector=modelo))
    return pd.DataFrame(rows)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("gps"); ap.add_argument("gtfs"); ap.add_argument("saida")
    ap.add_argument("--D", type=float, default=300); ap.add_argument("--N", type=int, default=4)
    ap.add_argument("--M", type=float, default=60); ap.add_argument("--conc", type=int, default=1)
    ap.add_argument("--calibra", action="store_true")
    a = ap.parse_args()
    df, raw, shapes, info, paradas = prepara(a.gps, a.gtfs)
    horas = (df.t_corr.max() - df.t_corr.min()) / 3600
    if a.calibra:
        linhas = []
        for D in (150, 300, 500):
            for N, M in ((3, 30), (4, 60), (4, 120), (8, 240)):
                ev = detecta(df, paradas, D, N, M)
                if not len(ev): continue
                for filt in ("bruto", "movendo+saiu"):
                  for c in (1, 2, 3):
                    x = ev[ev.n_outros + 1 >= c] if filt == "bruto" else filtra(ev, c)
                    linhas.append(dict(D=D, N=N, M=M, filtro=filt, conc=c, alertas=len(x), por_hora=round(len(x) / horas, 1),
                                       linhas=x.servico.nunique(), veiculos=x.id_veiculo.nunique(),
                                       frac_garagem=round(x.nunca_no_tracado.mean(), 2) if len(x) else np.nan,
                                       lat_p50_s=round((x.detectado_em - x.t_ini).median()) if len(x) else np.nan,
                                       lat_p90_s=round((x.detectado_em - x.t_ini).quantile(.9)) if len(x) else np.nan))
        tab = pd.DataFrame(linhas); print(tab.to_string(index=False)); tab.to_csv(a.saida, index=False)
        sys.exit()
    ev = detecta(df, paradas, a.D, a.N, a.M)
    ev = filtra(ev, a.conc)
    nome = a.gps.rsplit("/", 1)[-1]
    out = para_modelo(ev, nome, f"desvio-concordancia-v1(D={a.D:.0f},N={a.N},M={a.M:.0f})") if len(ev) else pd.DataFrame()
    out.to_csv(a.saida, index=False)
    print(len(out), "eventos em", round(horas, 2), "h | registros com traçado:", len(df))
    if len(out): print(out[["detectado_em", "servico", "id_veiculo", "confianca"]].to_string(index=False))
