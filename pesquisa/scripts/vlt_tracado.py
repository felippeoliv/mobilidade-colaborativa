"""Constrói o traçado de cada linha e sentido do VLT a partir das posições de GPS.

Por que não usar a trajetória de cada veículo: no VLT o mesmo id_veiculo é reportado por
vários bondes ao mesmo tempo (mediana de 3 por código), então a trajetória de um código salta
entre pontos a quilômetros de distância.

Método:
  1. Separa os bondes que dividem um código, pela continuidade da posição no tempo.
  2. Desenha a malha de trilhos: posições e segmentos entre posições seguidas do mesmo bonde
     viram uma imagem de densidade de 4 m, que é limpa e afinada até a linha central.
  3. Transforma a linha central num grafo de pixels e liga pontas soltas a pixels até 450 m
     em linha reta que só seriam alcançados por uma volta longa na malha.
  4. Para cada linha e sentido, mede a intensidade de passagem em movimento em cada
     pixel e escolhe o caminho de maior nota, que cresce com a intensidade e cai em trechos sem passagem.
     Sentido com menos de 2.000 pontos em movimento usa o desenho da linha inteira.
  5. Orienta o caminho pelo movimento dos bondes daquele sentido.

Uso:
  python3 vlt_tracado.py gps-vlt.csv pasta_saida [--validar NOME_DO_ARQUIVO_RESERVADO]
Com --validar, o arquivo indicado fica fora da construção e é usado só para medir.
As medidas usam só pontos em movimento (acima de 2 m/s): parado, o bonde manda posição a cada
segundo e o pátio dominaria a conta.
Depende só de numpy, pandas e scipy.
"""
import argparse, heapq, json, os
import numpy as np, pandas as pd
from scipy import ndimage as ndi
from scipy.spatial import cKDTree

LAT0 = -22.9
KX = 111320 * np.cos(np.radians(LAT0)); KY = 110540
CELL = 4.0  # metros por pixel da malha


def to_xy(lat, lon): return np.c_[(np.asarray(lon) + 43.2) * KX, (np.asarray(lat) - LAT0) * KY]
def to_ll(P): return P[:, 1] / KY + LAT0, P[:, 0] / KX - 43.2


# ---------------------------------------------------------------- 1. dados e bondes
def carrega(caminho):
    d = pd.read_csv(caminho, dtype={"veiculo": str, "servico": str, "sentido": str, "arquivo": str})
    d = d[(d.minuto - d.t).abs() <= 600]
    d = d.drop_duplicates(["arquivo", "veiculo", "t", "lat", "lon"]).sort_values(["arquivo", "veiculo", "t"])
    P = to_xy(d.lat.values, d.lon.values); d["x"] = P[:, 0]; d["y"] = P[:, 1]
    return d.reset_index(drop=True)


def separa_bondes(d):
    """Atribui cada registro a um bonde: a trilha ativa do mesmo código mais próxima e alcançável."""
    bonde = np.zeros(len(d), int); prox = 0
    t, x, y = d.t.values, d.x.values, d.y.values
    for _, idx in d.groupby(["arquivo", "veiculo"]).indices.items():
        ativos = []  # [id, t, x, y]
        for i in idx:
            ativos = [r for r in ativos if t[i] - r[1] <= 180]
            melhor, md = None, np.inf
            for r in ativos:
                dist = np.hypot(x[i] - r[2], y[i] - r[3])
                if dist <= 50 + 20 * max(t[i] - r[1], 0) and dist < md: melhor, md = r, dist
            if melhor is None:
                melhor = [prox, t[i], x[i], y[i]]; ativos.append(melhor); prox += 1
            melhor[1:] = [t[i], x[i], y[i]]; bonde[i] = melhor[0]
    d = d.copy(); d["bonde"] = bonde
    d = d.sort_values(["bonde", "t"]).reset_index(drop=True)
    # velocidade do bonde numa janela de cerca de 16 s; parado no terminal ou no pátio fica perto de zero
    v = np.full(len(d), np.nan)
    for _, idx in d.groupby("bonde").indices.items():
        tt, xx, yy = d.t.values[idx], d.x.values[idx], d.y.values[idx]
        a = np.searchsorted(tt, tt - 8); b = np.clip(np.searchsorted(tt, tt + 8), 0, len(tt) - 1)
        dt_ = tt[b] - tt[a]; ok = dt_ >= 5
        v[idx[ok]] = np.hypot(xx[b] - xx[a], yy[b] - yy[a])[ok] / dt_[ok]
    d["v"] = v
    return d


# ---------------------------------------------------------------- 2. malha de trilhos
def zhang_suen(img):
    img = img.astype(np.uint8).copy(); mudou = True
    while mudou:
        mudou = False
        for passo in (0, 1):
            P = np.pad(img, 1)
            p2, p3, p4, p5 = P[:-2, 1:-1], P[:-2, 2:], P[1:-1, 2:], P[2:, 2:]
            p6, p7, p8, p9 = P[2:, 1:-1], P[2:, :-2], P[1:-1, :-2], P[:-2, :-2]
            viz = [p2, p3, p4, p5, p6, p7, p8, p9]
            B = sum(v.astype(int) for v in viz)
            seq = viz + [p2]
            A = sum(((seq[k] == 0) & (seq[k + 1] == 1)).astype(int) for k in range(8))
            c = ((p2 * p4 * p6 == 0) & (p4 * p6 * p8 == 0)) if passo == 0 else ((p2 * p4 * p8 == 0) & (p2 * p6 * p8 == 0))
            rem = (img == 1) & (B >= 2) & (B <= 6) & (A == 1) & c
            if rem.any(): img[rem] = 0; mudou = True
    return img.astype(bool)


def malha(d):
    x0, y0 = d.x.min() - 60, d.y.min() - 60
    pts = [d[["x", "y"]].values]
    # segmentos entre posições seguidas do mesmo bonde (até 45 s e 250 m), amostrados a cada 4 m
    g = d.groupby("bonde")
    dx, dy, dt = g.x.diff().values, g.y.diff().values, g.t.diff().values
    L = np.hypot(dx, dy)
    ok = (dt > 0) & (dt <= 45) & (L > CELL) & (L <= 250)
    for i in np.where(ok)[0]:
        n = int(L[i] // CELL); f = np.arange(1, n + 1)[:, None] / (n + 1)
        a = np.array([d.x.values[i] - dx[i], d.y.values[i] - dy[i]]); pts.append(a + f * np.array([dx[i], dy[i]]))
    P = np.vstack(pts)
    ix = ((P[:, 0] - x0) / CELL).astype(int); iy = ((P[:, 1] - y0) / CELL).astype(int)
    H = np.zeros((iy.max() + 30, ix.max() + 30)); np.add.at(H, (iy, ix), 1)
    Hs = ndi.gaussian_filter(H, 1.5)
    M = ndi.binary_closing(Hs > 1.0, iterations=2)
    lab, n = ndi.label(M, structure=np.ones((3, 3)))
    tam = ndi.sum(M, lab, range(1, n + 1))
    M = np.isin(lab, 1 + np.where(tam >= 100)[0])
    S = zhang_suen(M)
    return S, (x0, y0)


# ---------------------------------------------------------------- 3. grafo
VIZ = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def grafo(S, poda=8, ponte=450.0):
    """Vizinhança 8 entre pixels do esqueleto, com poda de ramos curtos."""
    S = S.copy()
    for _ in range(3):
        ys, xs = np.where(S); idx = {p: k for k, p in enumerate(zip(ys, xs))}
        grau = {p: sum((p[0] + a, p[1] + b) in idx for a, b in VIZ) for p in idx}
        pontas = [p for p, g in grau.items() if g == 1]
        removidos = 0
        for p in pontas:
            ramo = [p]; cur = p; prev = None
            while True:
                nb = [(cur[0] + a, cur[1] + b) for a, b in VIZ if (cur[0] + a, cur[1] + b) in idx and (cur[0] + a, cur[1] + b) != prev]
                nb = [q for q in nb if q not in ramo]
                if len(nb) != 1 or grau[nb[0]] > 2: break
                prev, cur = cur, nb[0]; ramo.append(cur)
                if len(ramo) > poda: break
            if len(ramo) <= poda and grau.get(ramo[-1], 0) <= 2 and len(ramo) < poda:
                for q in ramo: S[q] = False
                removidos += 1
        if not removidos: break
    ys, xs = np.where(S); nos = list(zip(ys, xs)); idx = {p: k for k, p in enumerate(nos)}
    adj = [[] for _ in nos]
    for k, p in enumerate(nos):
        for a, b in VIZ:
            q = (p[0] + a, p[1] + b)
            if q in idx: adj[k].append((idx[q], CELL * (1.4142 if a and b else 1.0)))
    # pontes: cada ponta solta liga ao pixel mais próximo, até `ponte` metros em linha reta, que
    # pela malha fique pelo menos 3 vezes mais longe. Cobre trechos em que o GPS quase não registra
    # posição. Custo da ponte: 3 vezes a distância em linha reta.
    A = np.array(nos, float); arv = cKDTree(A)
    # ponta: pixel com uma única transição vazio-cheio ao redor (vizinhos formam um bloco só)
    ordem = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1)]
    cheio = set(nos); pontas = []
    for k, p in enumerate(nos):
        anel = [(p[0] + a, p[1] + b) in cheio for a, b in ordem]
        if sum(anel) and sum((not anel[i]) and anel[(i + 1) % 8] for i in range(8)) == 1: pontas.append(k)
    for k in pontas:
        cand = arv.query_ball_point(A[k], ponte / CELL)
        if not cand: continue
        dist_g = _dist_limitada(adj, k, limite=4 * ponte)
        ok = [j for j in cand if dist_g.get(j, np.inf) > 3 * CELL * np.hypot(*(A[j] - A[k])) + 40]
        if ok:
            j = min(ok, key=lambda j: np.hypot(*(A[j] - A[k])))
            c = 3 * CELL * float(np.hypot(*(A[j] - A[k])))
            adj[k].append((j, c)); adj[j].append((k, c))
    return nos, adj


def _dist_limitada(adj, fonte, limite):
    dist = {fonte: 0.0}; h = [(0.0, fonte)]
    while h:
        dd, u = heapq.heappop(h)
        if dd > dist.get(u, np.inf) or dd > limite: continue
        for v, c in adj[u]:
            nd = dd + c
            if nd < dist.get(v, np.inf): dist[v] = nd; heapq.heappush(h, (nd, v))
    return dist


def dijkstra(adj, peso, fonte):
    dist = np.full(len(adj), np.inf); prev = np.full(len(adj), -1); dist[fonte] = 0; h = [(0.0, fonte)]
    while h:
        dd, u = heapq.heappop(h)
        if dd > dist[u]: continue
        for v, c in adj[u]:
            nd = dd + c * peso[v]
            if nd < dist[v]: dist[v] = nd; prev[v] = u; heapq.heappush(h, (nd, v))
    return dist, prev


# ---------------------------------------------------------------- 4 e 5. caminho por linha e sentido
def reamostra(P, passo):
    seg = np.hypot(*np.diff(P, axis=0).T); s = np.r_[0, np.cumsum(seg)]
    q = np.arange(0, s[-1], passo)
    return np.c_[np.interp(q, s, P[:, 0]), np.interp(q, s, P[:, 1])]


def comprimento(P): return float(np.hypot(*np.diff(P, axis=0).T).sum())


def caminho_da_linha(sub, nos, adj, origem, rel_min=0.15, n_cand=120):
    """Caminho que cobre o máximo de trechos com passagem forte da linha.

    Intensidade de cada pixel: passagens em movimento da linha num raio de 40 m, dividida pelo
    percentil 90 da linha. Pixels abaixo de `rel_min` são ruído (registros com a linha trocada,
    comuns no VLT porque vários bondes dividem o mesmo código).
    Para pares de pontas candidatas, calcula o caminho de menor custo (barato onde a passagem é
    forte) e pontua cada metro pela intensidade: zero no corte, até +4 nos trechos mais fortes e
    -1 sem passagem. Fica o par de maior nota.
    """
    XY = np.array([(origem[0] + (c + .5) * CELL, origem[1] + (r + .5) * CELL) for r, c in nos])
    arv = cKDTree(XY)
    mov = sub[sub.v > 2]
    cnt = np.zeros(len(nos))
    _, near = arv.query(mov[["x", "y"]].values, distance_upper_bound=20)
    near = near[near < len(nos)]; np.add.at(cnt, near, 1)
    viz = arv.query_ball_point(XY, 40)
    sm = np.array([cnt[v].mean() for v in viz])
    if not (sm > 0).any(): return None
    rel = np.clip(sm / np.quantile(sm[sm > 0], 0.9), 0, 1)
    forte = rel >= rel_min
    if forte.sum() < 20: return None
    peso = 1.0 + 10.0 * (1.0 - rel)
    ganho = np.clip(rel / rel_min - 1.0, -1.0, 4.0) * CELL  # 0 no corte, positivo e crescente acima, -1 sem passagem
    # candidatas: pixels fortes espalhados, mais os fortes que são extremos da região forte
    idx_f = np.where(forte)[0]
    rng = np.random.default_rng(0)
    cand = set(rng.choice(idx_f, min(n_cand, len(idx_f)), replace=False).tolist())
    for k in idx_f:
        if sum(forte[j] for j, _ in adj[k]) <= 1: cand.add(k)
    cand = sorted(cand)
    melhor = (-np.inf, None)
    for a in cand:
        dist, prev = dijkstra(adj, peso, a)
        for b in cand:
            if b <= a or not np.isfinite(dist[b]): continue
            cam = [b]
            while cam[-1] != a: cam.append(prev[cam[-1]])
            nota = ganho[cam].sum()
            if nota > melhor[0]: melhor = (nota, cam)
    cam = melhor[1][::-1]
    P = XY[cam]
    P = reamostra(P, 2)
    P = pd.DataFrame(P).rolling(9, center=True, min_periods=1).mean().values  # suaviza degraus de pixel
    return reamostra(P, 5)


def orienta(L, sub):
    """Inverte o traçado se os bondes deste sentido andam, em média, do fim para o começo."""
    arv = cKDTree(L); _, k = arv.query(sub[["x", "y"]].values)
    s = pd.Series(k, index=sub.index)
    passo = s.groupby(sub.bonde).diff().clip(-40, 40)  # ignora saltos grandes
    return L if passo.sum() >= 0 else L[::-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gps"); ap.add_argument("saida"); ap.add_argument("--validar", default=None)
    a = ap.parse_args()
    d = separa_bondes(carrega(a.gps))
    reserva = d[d.arquivo == a.validar] if a.validar else None
    treino = d[d.arquivo != a.validar] if a.validar else d
    S, origem = malha(treino)
    nos, adj = grafo(S)
    linhas, feats, resumo = [], [], []
    for serv, sub_linha in treino.groupby("servico"):
        base_linha = None
        for sent, sub in sub_linha.groupby("sentido"):
            # cada sentido tem o próprio desenho: em parte da malha, ida e volta usam ruas diferentes.
            # Se o sentido tiver poucos pontos em movimento, usa o desenho da linha inteira.
            if (sub.v > 2).sum() >= 2000:
                base = caminho_da_linha(sub, nos, adj, origem)
            else:
                if base_linha is None: base_linha = caminho_da_linha(sub_linha, nos, adj, origem)
                base = base_linha
            if base is None: continue
            L = orienta(base, sub)
            sid = f"vlt-l{serv.split()[-1]}-{sent}"
            arv = cKDTree(reamostra(L, 1))
            sm_ = sub[sub.v > 2]; dist, _ = arv.query(sm_[["x", "y"]].values)
            r = {"shape_id": sid, "servico": serv, "sentido": sent, "comprimento_m": round(comprimento(L)),
                 "pontos_em_movimento": int(len(sm_)), "dist_mediana_m": round(float(np.median(dist)), 1),
                 "ate_15m_pct": round(100 * float(np.mean(dist <= 15)), 1), "ate_30m_pct": round(100 * float(np.mean(dist <= 30)), 1)}
            if reserva is not None:
                rv = reserva[(reserva.servico == serv) & (reserva.sentido == sent) & (reserva.v > 2)]
                if len(rv):
                    dv, _ = arv.query(rv[["x", "y"]].values)
                    r.update({"val_pontos": int(len(rv)), "val_dist_mediana_m": round(float(np.median(dv)), 1),
                              "val_ate_15m_pct": round(100 * float(np.mean(dv <= 15)), 1),
                              "val_ate_30m_pct": round(100 * float(np.mean(dv <= 30)), 1)})
            resumo.append(r)
            lat, lon = to_ll(L); acc = np.r_[0, np.cumsum(np.hypot(*np.diff(L, axis=0).T))]
            linhas += [(sid, round(la, 7), round(lo, 7), i + 1, round(s_, 1)) for i, (la, lo, s_) in enumerate(zip(lat, lon, acc))]
            feats.append({"type": "Feature", "properties": r,
                          "geometry": {"type": "LineString", "coordinates": [[round(lo, 7), round(la, 7)] for la, lo in zip(lat, lon)]}})
    os.makedirs(a.saida, exist_ok=True)
    pd.DataFrame(linhas, columns=["shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence", "shape_dist_traveled"]).to_csv(f"{a.saida}/shapes-vlt.txt", index=False)
    json.dump({"type": "FeatureCollection", "features": feats}, open(f"{a.saida}/tracados-vlt.geojson", "w"), ensure_ascii=False)
    # malha completa, para conferência
    XY = np.array([(origem[0] + (c + .5) * CELL, origem[1] + (r + .5) * CELL) for r, c in nos])
    la, lo = to_ll(XY)
    pd.DataFrame({"lat": la.round(7), "lon": lo.round(7)}).to_csv(f"{a.saida}/malha-vlt-pixels.csv", index=False)
    pd.DataFrame(resumo).to_csv(f"{a.saida}/resumo.csv", index=False)
    print(f"malha: {len(nos)} pixels, cerca de {len(nos) * CELL / 1000:.1f} km de trilho")
    print(pd.DataFrame(resumo).to_string(index=False))


if __name__ == "__main__":
    main()
