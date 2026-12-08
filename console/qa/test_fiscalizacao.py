"""Testes das regras puras da Fiscalização (backend/fiscalizacao.py): parada longa, terminal, sem sinal, linha do
tempo, retenção e agregação por operadora e linha. Sem banco.

  pytest console/qa/test_fiscalizacao.py
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from backend.fiscalizacao import (  # noqa: E402
    PARADA_MIN, TERMINAL_M, agregar, classificar, detectar_paradas, dist_m, linha_do_tempo, marcar_retencao,
    resumo_veiculo)

LAT, LON = -22.9, -43.3
KX = 102470.0           # m por grau de longitude nessa latitude (aprox.)
T0 = 1_800_000_000      # epoch múltiplo de 60


def lon_m(m):
    return LON + m / KX


TERMINAIS = [(LAT, lon_m(0)), (LAT, lon_m(10000))]     # 10 km entre os terminais


def mins(posicoes, estado="em_viagem", t0=T0, vel=None):
    """posicoes: lista de x em metros a leste (None = minuto sem sinal). Velocidade: 0 se não andou, senão 20 km/h."""
    out, ant = [], None
    for i, x in enumerate(posicoes):
        if x is None:
            out.append({"minuto": t0 + 60 * i, "estado": "sem_sinal", "lat": None, "lon": None, "velocidade": None, "dist_m": None})
            continue
        v = vel if vel is not None else (0.0 if ant is not None and abs(x - ant) < 1 else 20.0)
        out.append({"minuto": t0 + 60 * i, "estado": estado, "lat": LAT, "lon": lon_m(x), "velocidade": v, "dist_m": 12.0})
        ant = x
    return out


def test_dist_m():
    assert abs(dist_m(LAT, lon_m(0), LAT, lon_m(1000)) - 1000) < 15


def test_parada_longa_fora_do_terminal():
    seq = mins([2000, 2400, 2800, 3000, 3000, 3000, 3000, 3000, 3000, 3400, 3800])
    ps = detectar_paradas(seq, TERMINAIS)
    assert len(ps) == 1
    p = ps[0]
    # minuto 3 chega em 3000 andando; parado de fato do minuto 4 ao 8 (o 3 tem velocidade 20)
    assert p["minutos"] == 5
    assert p["inicio"] == T0 + 4 * 60 and p["fim"] == T0 + 9 * 60
    assert abs(p["lon"] - lon_m(3000)) < 1e-6
    assert p["dist_tracado_m"] == 12.0


def test_parada_curta_nao_conta():
    seq = mins([2000, 3000] + [3000] * (PARADA_MIN - 1) + [3500])
    assert detectar_paradas(seq, TERMINAIS) == []


def test_parada_no_terminal_nao_conta():
    perto = TERMINAL_M - 50
    seq = mins([perto + 500, perto] + [perto] * 10 + [perto + 500])
    assert detectar_paradas(seq, TERMINAIS) == []
    longe = TERMINAL_M + 100
    seq = mins([longe + 500, longe] + [longe] * 10 + [longe + 500])
    assert len(detectar_paradas(seq, TERMINAIS)) == 1


def test_minuto_sem_sinal_nao_conta_como_parado():
    # 3 parado + 2 sem sinal + 3 parado: nenhum trecho tem 5 minutos parados COM registro
    seq = mins([3000, 3000, 3000, 3000, None, None, 3000, 3000, 3000, 3500])
    assert detectar_paradas(seq, TERMINAIS) == []
    # 5 parados e depois 4 sem sinal: a parada tem 5 minutos, não 9
    seq = mins([3000] + [3000] * 5 + [None] * 4)
    ps = detectar_paradas(seq, TERMINAIS)
    assert [p["minutos"] for p in ps] == [5]


def test_minuto_ausente_da_sequencia_quebra_a_parada():
    seq = mins([3000] * 8)
    del seq[4]                                  # buraco: o minuto 4 nem existe
    assert all(p["minutos"] < 5 for p in detectar_paradas(seq, TERMINAIS, minimo=1))
    assert detectar_paradas(seq, TERMINAIS) == []


def test_fora_de_viagem_e_garagem_nao_sao_parada_em_viagem():
    assert detectar_paradas(mins([3000] * 10, estado="garagem"), TERMINAIS) == []
    assert detectar_paradas(mins([3000] * 10, estado="sem_tracado"), TERMINAIS) == []


def test_velocidade_do_gps_e_deslocamento():
    # velocidade zero informada, mas andou 400 m por minuto: não está parado (fornecedor que manda velocidade 0)
    seq = mins(list(range(1000, 5000, 400)), vel=0.0)
    assert detectar_paradas(seq, TERMINAIS) == []
    # sem velocidade informada: decide pelo deslocamento
    seq = mins([3000] * 8)
    for m in seq:
        m["velocidade"] = None
    ps = detectar_paradas(seq, TERMINAIS)
    assert len(ps) == 1 and ps[0]["minutos"] == 7          # o primeiro minuto não tem com o que comparar


def test_classificar():
    seq = mins([3000, 3000, 3400, None])
    seq.append({"minuto": T0 + 240, "estado": "garagem", "lat": LAT, "lon": lon_m(9000), "velocidade": 0, "dist_m": None})
    seq.append({"minuto": T0 + 300, "estado": "fora", "lat": None, "lon": None, "velocidade": None, "dist_m": None})
    seq.append({"minuto": T0 + 360, "estado": "em_viagem", "lat": LAT, "lon": lon_m(50), "velocidade": 0, "dist_m": 5})
    cs = classificar(seq, TERMINAIS)
    assert cs == ["andando", "parado", "andando", "sem_sinal", "garagem", "fora", "terminal"]


def test_linha_do_tempo_junta_minutos_iguais_e_marca_parada_longa():
    seq = mins([1000, 1400, 1800] + [2000] * 6 + [None, None, 2400])
    tl = linha_do_tempo(seq, TERMINAIS)
    assert [(s["categoria"], s["minutos"]) for s in tl] == [
        ("andando", 4), ("parado_longo", 5), ("sem_sinal", 2), ("andando", 1)]
    assert tl[0]["inicio"] == T0 and tl[1]["inicio"] == T0 + 4 * 60 and tl[-1]["fim"] == T0 + 12 * 60


def test_linha_do_tempo_parada_curta_fica_parado():
    seq = mins([1000, 2000, 2000, 2000, 2500])
    assert [s["categoria"] for s in linha_do_tempo(seq, TERMINAIS)] == ["andando", "parado", "andando"]


def test_resumo_veiculo_sem_sinal_so_entre_primeiro_e_ultimo_registro():
    seq = [{"minuto": T0 - 120, "estado": "fora", "lat": None, "lon": None, "velocidade": None, "dist_m": None},
           {"minuto": T0 - 60, "estado": "sem_sinal", "lat": None, "lon": None, "velocidade": None, "dist_m": None}]
    seq += mins([1000, 1400, None, None, 2200] + [2400] * 6, t0=T0)
    seq += [{"minuto": T0 + 660 + 60 * i, "estado": "sem_sinal", "lat": None, "lon": None, "velocidade": None, "dist_m": None}
            for i in range(5)]
    r = resumo_veiculo(seq, TERMINAIS)
    assert r["min_observados"] == 11            # do primeiro ao último minuto com registro
    assert r["min_sem_sinal"] == 2
    assert r["paradas_longas"] == 1 and r["min_parado_viagem"] == 5


def test_resumo_veiculo_sem_registro():
    seq = [{"minuto": T0, "estado": "sem_sinal", "lat": None, "lon": None, "velocidade": None, "dist_m": None}]
    r = resumo_veiculo(seq, TERMINAIS)
    assert r == {"min_observados": 0, "min_sem_sinal": 0, "min_parado_viagem": 0, "paradas_longas": 0, "paradas": []}


def test_retencao_com_outros_onibus_parados_perto():
    base = {"inicio": T0, "fim": T0 + 600, "minutos": 10, "lat": LAT, "lon": lon_m(3000)}
    ps = [{**base, "linha": "1", "id_veiculo": "A"}, {**base, "linha": "1", "id_veiculo": "B", "lon": lon_m(3100)},
          {**base, "linha": "2", "id_veiculo": "C", "lon": lon_m(3150), "inicio": T0 + 300, "fim": T0 + 900},
          {**base, "linha": "1", "id_veiculo": "D", "lon": lon_m(6000)},                  # longe
          {**base, "linha": "1", "id_veiculo": "E", "inicio": T0 + 3600, "fim": T0 + 4200}]  # mesmo lugar, outra hora
    marcar_retencao(ps)
    r = {p["id_veiculo"]: (p["outros_parados_perto"], p["possivel_retencao"]) for p in ps}
    assert r == {"A": (2, True), "B": (2, True), "C": (2, True), "D": (0, False), "E": (0, False)}


def test_agregar_por_operadora_e_linha():
    veics = [
        {"linha": "100", "id_veiculo": "A1", "operadora": "Viação A", "consorcio": "Intersul",
         "min_observados": 100, "min_sem_sinal": 10, "min_parado_viagem": 12, "paradas_longas": 2},
        {"linha": "100", "id_veiculo": "A2", "operadora": "Viação A", "consorcio": "Intersul",
         "min_observados": 50, "min_sem_sinal": 0, "min_parado_viagem": 0, "paradas_longas": 0},
        {"linha": "200", "id_veiculo": "B1", "operadora": None, "consorcio": "Santa Cruz",
         "min_observados": 50, "min_sem_sinal": 30, "min_parado_viagem": 6, "paradas_longas": 1},
    ]
    viagens = [{"linha": "100", "id_veiculo": "A1", "situacao": "completa", "km": 20.0},
               {"linha": "100", "id_veiculo": "A2", "situacao": "parcial", "km": 5.5},
               {"linha": "100", "id_veiculo": "A2", "situacao": "fragmento", "km": 1.0},     # fragmento fica de fora
               {"linha": "200", "id_veiculo": "B1", "situacao": "completa", "km": 15.0}]
    eventos = [{"linha": "100", "id_veiculo": "A1", "tipo": "comboio"}, {"linha": "100", "id_veiculo": "A2", "tipo": "buraco"},
               {"linha": "200", "id_veiculo": "B1", "tipo": "desvio"}]                      # desvio não é intervalo
    relatos = [{"linha": "100", "onibus": "A1", "tipo": "checkin", "ar_condicionado": "quebrado", "origem": "simulado"},
               {"linha": "100", "onibus": "A1", "tipo": "atraso", "ar_condicionado": "funcionando", "origem": "whatsapp"},
               {"linha": "200", "onibus": "ZZ", "tipo": "checkin", "ar_condicionado": "fraco", "origem": "whatsapp"}]
    r = agregar(veics, viagens, eventos, relatos)
    g = {(x["operadora"], x["linha"]): x for x in r["grupos"]}
    a = g[("Viação A", "100")]
    assert a["veiculos"] == 2 and a["viagens_completas"] == 1 and a["viagens_parciais"] == 1
    assert a["km_realizado"] == 25.5 and a["km_completas"] == 20.0
    assert a["min_parado_viagem"] == 12 and a["paradas_longas"] == 2
    assert a["sem_sinal_pct"] == round(100 * 10 / 150, 1)
    assert a["eventos_intervalo"] == 2
    assert a["relatos_ar"] == 1 and a["relatos_atraso"] == 1 and a["relatos"] == 2 and a["relatos_simulados"] == 1
    b = g[(None, "200")]
    assert b["sem_sinal_pct"] == 60.0 and b["eventos_intervalo"] == 0
    assert b["relatos_ar"] == 1                 # ônibus não identificado: fica na linha, sem operadora
    t = r["total"]
    assert t["veiculos"] == 3 and t["km_realizado"] == 40.5 and t["viagens_completas"] == 2
    assert t["sem_sinal_pct"] == 20.0          # soma dos minutos, não média das porcentagens
    ops = {x["operadora"]: x for x in r["operadoras"]}
    assert ops["Viação A"]["linhas"] == ["100"] and ops[None]["paradas_longas"] == 1
    # ranking: quem mais ficou parado em viagem primeiro
    assert [v["id_veiculo"] for v in r["veiculos"]] == ["A1", "B1", "A2"]
