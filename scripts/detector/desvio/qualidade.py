#!/usr/bin/env python3
"""Camada de confiança do dado (pré-detector), reutilizável por todos os detectores.

Uso como módulo:
    from qualidade import carrega_gps, marca_qualidade, limpa, score_janela
    df = carrega_gps("gps.jsonl.gz")          # um registro por linha, com t (datetime) e m (minuto_utc) em epoch
    df = marca_qualidade(df)                    # colunas f_* (flags), t_corr (datetime corrigido) e q (score 0..1)
    ok = limpa(df)                              # tira o que deve ser descartado
    sj = score_janela(ok, T, janela_s=600)      # score por veículo nos últimos 10 min disponíveis em T

Uso direto (mede cada problema num arquivo):
    python3 qualidade.py historico/gps-2026-11-14.jsonl.xz

Regras (ver analise/detector/desvio.md):
  DESCARTAR : duplicata exata; mesmo veículo+datetime (fica o primeiro recebido); fora do município;
              sem lat/lon; reenvio antigo (>10 min de atraso) e datetime no futuro (>2 min) que não seja o caso do relógio de 3 h.
  CORRIGIR  : relógio com 3 h (datetime ~ minuto_utc - 3h): soma 3 h e rebaixa a confiança.
  REBAIXAR  : velocidade nula/absurda (>100, não usar o campo); salto impossível (velocidade implícita > 120 km/h
              entre registros seguidos); gap > 60 s antes do registro; sem shape_id do GTFS; atraso de recebimento 3..10 min;
              troca de servico do veículo na janela.
"""
import gzip, json, lzma, sys, os, pickle, hashlib
import numpy as np, pandas as pd

LAT0 = -22.9
KX = 111320 * np.cos(np.radians(LAT0)); KY = 110540
# Caixa do município do Rio (folga pequena). Fora disso: descartar.
BBOX = (-23.09, -22.74, -43.80, -43.09)   # lat_min, lat_max, lon_min, lon_max

def xy(lat, lon):
    return (np.asarray(lon, float) + 43.2) * KX, (np.asarray(lat, float) - LAT0) * KY

def _abre(c):
    if c.endswith(".xz"): return lzma.open(c, "rt", encoding="utf-8")
    if c.endswith(".gz"): return gzip.open(c, "rt", encoding="utf-8")
    return open(c, encoding="utf-8")

def carrega_gps(caminho, cache_dir="/tmp/mc-cache"):
    """Achata o jsonl (uma linha por minuto) em DataFrame. Cacheia em pickle."""
    os.makedirs(cache_dir, exist_ok=True)
    chave = hashlib.md5((os.path.abspath(caminho) + str(os.path.getmtime(caminho))).encode()).hexdigest()[:10]
    pk = os.path.join(cache_dir, f"gps-{chave}.pkl")
    if os.path.exists(pk): return pd.read_pickle(pk)
    linhas = []
    with _abre(caminho) as f:
        for i, linha in enumerate(f):
            try: obj = json.loads(linha)
            except Exception: break
            m = obj["minuto_utc"]
            for j, r in enumerate(obj["registros"]):
                linhas.append((m, i, j, r.get("id_veiculo"), r.get("modo"), r.get("servico") or "", r.get("sentido") or "",
                               r.get("latitude"), r.get("longitude"), r.get("velocidade"), r.get("datetime"),
                               r.get("shape_id") or "", r.get("route_id") or "", r.get("trip_id") or ""))
    df = pd.DataFrame(linhas, columns=["minuto_utc", "linha_arq", "pos_linha", "id_veiculo", "modo", "servico", "sentido",
                                       "latitude", "longitude", "velocidade", "datetime", "shape_id", "route_id", "trip_id"])
    ep = pd.Timestamp("1970-01-01", tz="UTC")
    df["m"] = (pd.to_datetime(df.minuto_utc, utc=True, format="ISO8601") - ep).dt.total_seconds()
    df["t"] = (pd.to_datetime(df.datetime, utc=True, errors="coerce", format="ISO8601") - ep).dt.total_seconds()
    df.to_pickle(pk)
    return df

def marca_qualidade(df, shapes_validos=None):
    """Adiciona flags f_* e score q por registro. Não remove nada."""
    df = df.copy()
    df["f_sem_pos"] = df.latitude.isna() | df.longitude.isna() | df.t.isna()
    lat, lon = df.latitude.astype(float), df.longitude.astype(float)
    df["f_fora_municipio"] = ~df.f_sem_pos & ~((lat.between(BBOX[0], BBOX[1])) & (lon.between(BBOX[2], BBOX[3])))
    cols = ["id_veiculo", "latitude", "longitude", "velocidade", "datetime", "servico", "shape_id", "sentido", "trip_id", "route_id"]
    df["f_dup_exata"] = df.duplicated(subset=cols, keep="first")
    df["f_dup_veic_dt"] = ~df.f_dup_exata & df.duplicated(subset=["id_veiculo", "datetime"], keep="first")
    atraso = df.m - df.t                                     # >0: chegou depois de ter sido feito
    df["atraso_s"] = atraso
    df["f_relogio_3h"] = atraso.between(3 * 3600 - 900, 3 * 3600 + 900) | atraso.between(-3 * 3600 - 900, -3 * 3600 + 900)
    df["f_reenvio"] = ~df.f_relogio_3h & (atraso > 600)        # reenvio antigo
    df["f_futuro"] = ~df.f_relogio_3h & (atraso < -120)        # datetime no futuro sem explicação
    df["f_atraso_medio"] = atraso.between(180, 600)            # 3 a 10 min de atraso: usa, mas com cautela
    # correção do relógio de 3 h: datetime menos 3 h (ou mais) -> traz para o eixo do minuto_utc
    df["t_corr"] = df.t
    k = df.f_relogio_3h
    df.loc[k, "t_corr"] = df.t[k] + np.round(atraso[k] / 3600) * 3600
    v = df.velocidade.astype(float)
    df["f_vel_nula"] = v.isna()
    df["f_vel_absurda"] = v > 100
    df["f_sem_shape"] = df.shape_id.eq("") if shapes_validos is None else ~df.shape_id.isin(shapes_validos)
    # salto e gap: só entre registros que sobrevivem à limpeza
    base = ~(df.f_sem_pos | df.f_fora_municipio | df.f_dup_exata | df.f_dup_veic_dt | df.f_reenvio | df.f_futuro)
    s = df[base].sort_values(["id_veiculo", "t_corr", "m"])
    x, y = xy(s.latitude.values, s.longitude.values)
    mesmo = s.id_veiculo.values[1:] == s.id_veiculo.values[:-1]
    dt_ = np.diff(s.t_corr.values.astype(float)); dd = np.hypot(np.diff(x), np.diff(y))
    gap = np.where(mesmo, dt_, np.nan)
    vimp = np.where(mesmo & (dt_ > 0), dd / np.maximum(dt_, 1) * 3.6, np.nan)
    s_gap = pd.Series(np.concatenate([[np.nan], gap]), index=s.index)
    s_vimp = pd.Series(np.concatenate([[np.nan], vimp]), index=s.index)
    s_dd = pd.Series(np.concatenate([[np.nan], np.where(mesmo, dd, np.nan)]), index=s.index)
    df["gap_s"] = s_gap; df["vel_impl_kmh"] = s_vimp; df["salto_m"] = s_dd
    # salto impossível: > 120 km/h implícitos e > 200 m (evita ruído de poucos metros com dt de 1 s)
    df["f_salto"] = (df.vel_impl_kmh > 120) & (df.salto_m > 200)
    df["f_gap_longo"] = df.gap_s > 60
    # troca de serviço: veículo com mais de um servico não vazio no arquivo/janela
    nserv = df[df.servico != ""].groupby("id_veiculo").servico.nunique()
    df["f_troca_servico"] = df.id_veiculo.map(nserv).fillna(0) > 1
    # score por registro (multiplicativo). Descartes viram 0.
    q = np.ones(len(df))
    q[(df.f_sem_pos | df.f_fora_municipio | df.f_dup_exata | df.f_dup_veic_dt | df.f_reenvio | df.f_futuro).values] = 0
    q *= np.where(df.f_relogio_3h, 0.7, 1)
    q *= np.where(df.f_salto, 0.2, 1)
    q *= np.where(df.f_atraso_medio, 0.8, 1)
    q *= np.where(df.f_gap_longo, 0.85, 1)
    q *= np.where(df.f_sem_shape, 0.8, 1)
    q *= np.where(df.f_vel_absurda, 0.9, 1)
    df["q"] = q
    return df

DESCARTE = ["f_sem_pos", "f_fora_municipio", "f_dup_exata", "f_dup_veic_dt", "f_reenvio", "f_futuro"]

def limpa(df):
    """Fica só com o que pode ser usado (q > 0), já com t_corr."""
    return df[df.q > 0].copy()

def disponivel(df, T):
    """Regra do README: datetime < T e recebido num minuto anterior ao de T (minuto_utc + 60 <= T)."""
    return df[(df.t < T) & (df.m + 60 <= T)]

def score_janela(df, T, janela_s=600):
    """Score por veículo nos últimos `janela_s` segundos disponíveis em T.
    qv = média(q dos registros) x cobertura x (1 - penalidade de troca de servico)
    cobertura = min(1, registros_validos / (janela_s/15)) [esperado ~1 registro a cada 15 s]."""
    d = disponivel(df, T); d = d[(d.t_corr >= T - janela_s) & (d.q > 0)]
    g = d.groupby("id_veiculo")
    r = pd.DataFrame({"n": g.size(), "q_med": g.q.mean(), "max_gap_s": g.gap_s.max(),
                      "n_serv": g.servico.nunique(), "frac_sem_shape": g.f_sem_shape.mean(),
                      "ultimo_s": T - g.t_corr.max()})
    r["cobertura"] = np.minimum(1, r.n / (janela_s / 15))
    r["qv"] = (r.q_med * r.cobertura * np.where(r.n_serv > 1, 0.7, 1) * np.where(r.ultimo_s > 180, 0.5, 1)).round(3)
    return r

if __name__ == "__main__":
    df = carrega_gps(sys.argv[1])
    df = marca_qualidade(df)
    N = len(df); print(f"{N} registros, {df.id_veiculo.nunique()} veículos")
    for c in [c for c in df.columns if c.startswith("f_")]:
        n = int(df[c].sum()); print(f"{c:20s} {n:9d}  {100*n/N:6.2f}%")
    print("veículos com troca de servico:", df[df.f_troca_servico].id_veiculo.nunique())
    print("veículos com relógio 3h:", df[df.f_relogio_3h].id_veiculo.nunique(), "| reenvio:", df[df.f_reenvio].id_veiculo.nunique())
    print("gap (s) p50/p90/p99:", df.gap_s.quantile([.5, .9, .99]).round(1).tolist())
    print("atraso recebimento (s) p50/p90/p99 dos válidos:", df[df.q > 0].atraso_s.quantile([.5, .9, .99]).round(1).tolist())
    print("descartados:", int((df.q == 0).sum()), f"({100*(df.q==0).mean():.2f}%) | q médio dos mantidos: {df[df.q>0].q.mean():.3f}")
    print("q faixas:", pd.cut(df.q, [-.01, 0, .5, .8, .99, 1]).value_counts().sort_index().to_dict())
