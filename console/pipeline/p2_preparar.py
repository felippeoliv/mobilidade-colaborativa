"""Etapa 2, camada prata: limpa, padroniza e prepara as camadas para as regras do Crivo.

Saídas:
  prata/posicoes.csv    uma posição por veículo por minuto, já com distância e progresso no traçado
  prata/intervalos.csv  intervalo entre passagens consecutivas no mesmo ponto e sentido (headway)

O traçado (sentido) de cada posição é atribuído pelo movimento (pipeline/tracado.py), não pelo shape_id que o GPS
informa: o mesmo ônibus chega por mais de um fornecedor no minuto e o informado erra o sentido com frequência.

Regras de limpeza (resumo do qualidade.py da frente de detectores, em versão simples):
  - descarta registro repetido (mesmo veículo e mesmo datetime)
  - descarta relógio errado: datetime a mais de 10 min do minuto em que chegou ao servidor
  - descarta posição fora do município
"""
import os
from collections import Counter, defaultdict
from comum import BRUTO, PRATA, Tracado, grava_csv, le_csv, le_json, pasta, ts
from tracado import atribuir


def _celula(p):
    return (round(p["lat"] / 0.0018), round(p["lon"] / 0.0018))


def rodar(linha):
    pasta(PRATA)
    gtfs = le_json(os.path.join(BRUTO, "gtfs.json"))
    tracados = {k: Tracado(v["pontos"]) for k, v in gtfs["tracados"].items()}

    vistos, ultimo, informados = set(), {}, defaultdict(list)
    descartes = defaultdict(int)
    for r in le_csv(os.path.join(BRUTO, "gps.csv")):
        chave = (r["id_veiculo"], r["datetime"])
        if chave in vistos:
            descartes["repetido"] += 1; continue
        vistos.add(chave)
        t, m = ts(r["datetime"]), ts(r["minuto_utc"])
        if abs(m - t) > 600:
            descartes["relogio"] += 1; continue
        lat, lon = float(r["latitude"]), float(r["longitude"])
        if not (-23.1 < lat < -22.7 and -43.8 < lon < -43.1):
            descartes["fora_do_municipio"] += 1; continue
        # fica com o último registro de cada veículo em cada minuto de recebimento
        k = (r["id_veiculo"], m)
        if r["shape_id"]:                                  # o traçado que algum fornecedor informou neste minuto
            informados[k].append(r["shape_id"])
        if k not in ultimo or t > ultimo[k]["t"]:
            ultimo[k] = {"minuto": int(m), "t": int(t), "id_veiculo": r["id_veiculo"], "sentido": r["sentido"],
                         "shape_id": r["shape_id"], "lat": lat, "lon": lon, "velocidade": r["velocidade"]}

    posicoes = sorted(ultimo.values(), key=lambda p: (p["id_veiculo"], p["minuto"]))
    por_v = defaultdict(list)
    for p in posicoes:
        p["shapes_informados"] = informados.get((p["id_veiculo"], p["minuto"]), [])
        por_v[p["id_veiculo"]].append(p)
    for ps in por_v.values():
        atribuir(ps, tracados)
    origem = Counter(p["origem_tracado"] or "sem" for p in posicoes)
    # garagem: célula de ~200 m fora do traçado onde 3 ou mais veículos ficam parados
    parados = defaultdict(set)
    for p in posicoes:
        if p["origem_tracado"] in ("", "mantido_fora") and float(p["velocidade"] or 0) == 0:   # longe de todos os traçados
            parados[_celula(p)].add(p["id_veiculo"])
    garagens = {c for c, vs in parados.items() if len(vs) >= 3}
    garagens |= {(a + da, b + db) for a, b in garagens for da in (-1, 0, 1) for db in (-1, 0, 1)}
    for p in posicoes:
        p["em_garagem"] = int(_celula(p) in garagens)
    grava_csv(os.path.join(PRATA, "posicoes.csv"), posicoes,
              ["minuto", "t", "id_veiculo", "sentido", "shape_id", "lat", "lon", "velocidade", "dist_tracado_m", "progresso_m",
               "em_garagem", "origem_tracado", "shape_informado"])

    # headway: passagens consecutivas de veículos diferentes no mesmo ponto e sentido
    por_ponto = defaultdict(list)
    for c in le_csv(os.path.join(BRUTO, "chegadas.csv")):
        por_ponto[(c["direction_id"], c["stop_id"])].append(c)
    intervalos = []
    for (dir_, stop), cs in por_ponto.items():
        cs.sort(key=lambda c: c["chegada_observada"])
        for a, b in zip(cs, cs[1:]):
            if a["id_veiculo"] == b["id_veiculo"]:
                continue
            intervalos.append({
                "direction_id": dir_, "destino": b["destino"], "stop_id": stop, "stop_name": b["stop_name"],
                "stop_sequence": int(b["stop_sequence"]), "anterior": a["id_veiculo"], "atual": b["id_veiculo"],
                "t_anterior": int(ts(a["chegada_observada"])), "t_atual": int(ts(b["chegada_observada"])),
                "intervalo_s": int(ts(b["chegada_observada"]) - ts(a["chegada_observada"]))})
    grava_csv(os.path.join(PRATA, "intervalos.csv"), intervalos)

    print(f"  prata: {len(posicoes)} posições veículo-minuto, {len(intervalos)} intervalos; descartes {dict(descartes)}; "
          f"{sum(p['em_garagem'] for p in posicoes)} posições em garagem; traçado por {dict(origem)}")
