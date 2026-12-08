"""Em qual traçado (sentido) da linha cada ônibus está, minuto a minuto, pelo movimento.

O GPS da SMTR traz o mesmo ônibus por mais de um fornecedor no mesmo minuto: um manda o shape_id, outro não, e o
shape_id informado erra o sentido com frequência (03/12/2026: certo em 18 de 59 ônibus, contra o movimento). Por isso o
traçado não vem do campo informado: entre os traçados da linha a até TRACADO_M da posição, fica aquele em que o ônibus
avança nos minutos ao redor. Sem avanço claro (parado, terminal), mantém o anterior; o informado só desempata.
Longe de todos os traçados, mantém o último por até MANTER_MIN (desvio no meio da viagem); depois disso, sem traçado.

Cada posição recebe:
  shape_id         traçado atribuído ("" quando longe de todos e sem viagem recente)
  origem_tracado   movimento | unico | mantido | informado | proximidade | mantido_fora | ""
  shape_informado  o shape_id mais informado pelo GPS naquele minuto ("" se nenhum fornecedor mandou)
  dist_tracado_m, progresso_m   no traçado atribuído
"""
from collections import Counter

TRACADO_M = 300          # até aqui de um traçado da linha, o ônibus está nele
JANELA = 5               # posições antes e depois usadas para medir o avanço
JANELA_S = 12 * 60       # e no máximo este tempo de distância
DECISAO_M = 300          # vantagem mínima de avanço para um traçado vencer o outro
MANTER_MIN = 20          # fora de todos os traçados, mantém o último por até 20 min


def atribuir(posicoes, tracados):
    """posicoes: as de UM veículo, em ordem de minuto, com lat, lon, minuto e shapes_informados (lista).
    tracados: {shape_id: Tracado} da linha. Altera as posições no lugar e devolve a lista."""
    perto = [{sid: tr.projeta_perto(p["lat"], p["lon"], TRACADO_M) for sid, tr in tracados.items()} for p in posicoes]
    perto = [{sid: r for sid, r in d.items() if r[1] is not None} for d in perto]
    anterior, ultimo_perto = "", None
    for k, p in enumerate(posicoes):
        inf = Counter(s for s in p.get("shapes_informados", ()) if s)
        p["shape_informado"] = inf.most_common(1)[0][0] if inf else ""
        cand, sid, origem = perto[k], "", ""
        if len(cand) == 1:
            sid, origem = next(iter(cand)), "unico"
        elif cand:
            avanco = {s: _avanco(posicoes, perto, k, s) for s in cand}
            melhor = max(avanco, key=lambda s: avanco[s])
            resto = max(v for s, v in avanco.items() if s != melhor)
            if avanco[melhor] - resto > DECISAO_M:
                sid, origem = melhor, "movimento"
            elif anterior in cand:
                sid, origem = anterior, "mantido"
            elif any(s in cand for s in inf):
                sid, origem = next(s for s, _ in inf.most_common() if s in cand), "informado"
            else:
                sid, origem = min(cand, key=lambda s: cand[s][0]), "proximidade"
        elif anterior and ultimo_perto is not None and p["minuto"] - ultimo_perto <= MANTER_MIN * 60:
            sid, origem = anterior, "mantido_fora"
        if cand:
            ultimo_perto = p["minuto"]
        p["shape_id"], p["origem_tracado"] = sid, origem
        if sid:
            d, prog = cand[sid] if sid in cand else tracados[sid].projeta(p["lat"], p["lon"])
            p["dist_tracado_m"], p["progresso_m"] = round(d), round(prog)
            anterior = sid
        else:
            p["dist_tracado_m"] = p["progresso_m"] = ""
            anterior = ""
    return posicoes


def _avanco(posicoes, perto, k, sid):
    """Metros que o ônibus avança no traçado sid entre ~JANELA posições antes e depois de k (negativo: anda ao contrário)."""
    t0, prog = posicoes[k]["minuto"], perto[k][sid][1]
    total = 0.0
    for j in range(k + JANELA, k, -1):                       # a posição mais adiante ainda perto deste traçado
        if j < len(posicoes) and posicoes[j]["minuto"] - t0 <= JANELA_S and sid in perto[j]:
            total += perto[j][sid][1] - prog
            break
    for j in range(max(0, k - JANELA), k):                   # a mais atrás
        if t0 - posicoes[j]["minuto"] <= JANELA_S and sid in perto[j]:
            total += prog - perto[j][sid][1]
            break
    return total
