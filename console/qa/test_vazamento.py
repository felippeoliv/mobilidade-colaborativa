"""Testes das regras puras de "Onde o dinheiro vaza" (backend/vazamento.py): viagem duplicada, classificação da
viagem (ruído x encurtada), viagem partida em duas, retorno, paradas no terminal, de madrugada e em local recorrente,
comboio repetido. Sem banco.

  pytest console/qa/test_vazamento.py
"""
import os, sys
from datetime import datetime
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from backend.vazamento import RIO, classificar_paradas, classificar_viagem, dedup_comboios, deduplicar, vizinhanca  # noqa: E402

T0 = int(datetime(2026, 12, 7, 10, 0, tzinfo=RIO).timestamp())


def vg(ini_min, fim_min, km=10.0, sid="ida", sit="parcial", p0=0, p1=40, veic="A", cob=1.0):
    return {"linha": "100", "id_veiculo": veic, "inicio": T0 + ini_min * 60, "fim": T0 + fim_min * 60, "km": km, "shape_id": sid,
            "situacao": sit, "inicio_pct": p0, "fim_pct": p1, "minutos": fim_min - ini_min, "cobertura": cob}


def test_duplicada_fica_a_de_maior_km():
    a, b, c = vg(0, 50, km=20), vg(1, 30, km=8), vg(70, 120, km=15)
    manter, dup = deduplicar([b, a, c])
    assert manter == [a, c] and dup == [b]


def test_classificar_viagem():
    assert classificar_viagem(vg(0, 5, sit="fragmento"), 30000) == "fragmento"
    assert classificar_viagem(vg(0, 50, p0=0, p1=268000), None) == "escala"          # progresso em metros x 100: bug
    assert classificar_viagem(vg(0, 60, sit="completa", p0=2, p1=98), 30000) == "completa"
    assert classificar_viagem(vg(0, 60, cob=0.5), 30000) == "gps_falho"
    assert classificar_viagem(vg(0, 60, p0=10, p1=40), 30000) == "encurtada"
    assert classificar_viagem(vg(0, 60, p0=5, p1=85), 30000) == "quase_completa"     # 80% do trajeto: borda de sinal
    assert classificar_viagem(vg(0, 15, p0=10, p1=40), 30000) == "quase_completa"    # curta demais para afirmar


def test_vizinhanca_partida_retorno_isolada():
    vs = [vg(0, 40, p0=0, p1=45), vg(45, 90, p0=50, p1=99),                          # mesma viagem cortada em duas
          vg(200, 240, p0=0, p1=40), vg(245, 290, sid="volta", p0=60, p1=100),        # virou no meio: retorno
          vg(400, 440, p0=0, p1=40)]                                                   # isolada
    for v in vs:
        v["classe"] = classificar_viagem(v, 30000)
    vizinhanca(vs)
    assert [v["classe"] for v in vs] == ["partida", "partida", "retorno", "retorno", "encurtada"]


def test_vizinhanca_isolada_sem_vizinha():
    v = vg(0, 40, p0=0, p1=40)
    v["classe"] = "encurtada"
    vizinhanca([v])
    assert v["classe"] == "encurtada"


def test_paradas_terminal_madrugada_recorrente_isolada():
    term = {"100": [(-22.9, -43.3)]}
    noite = int(datetime(2026, 12, 7, 2, 0, tzinfo=RIO).timestamp())
    base = dict(linha="100", minutos=12, fora_viagem=True)
    ps = [{**base, "id_veiculo": "A", "inicio": T0, "lat": -22.9, "lon": -43.3001},                 # no terminal
          {**base, "id_veiculo": "A", "inicio": noite, "lat": -22.95, "lon": -43.35},               # madrugada
          # mesmo local, 3 ônibus, 2 dias: provável pátio
          {**base, "id_veiculo": "B", "inicio": T0, "lat": -22.8, "lon": -43.2},
          {**base, "id_veiculo": "C", "inicio": T0 + 86400, "lat": -22.8001, "lon": -43.2001},
          {**base, "id_veiculo": "D", "inicio": T0 + 3600, "lat": -22.8, "lon": -43.2},
          {**base, "id_veiculo": "E", "inicio": T0, "lat": -22.7, "lon": -43.1}]                    # isolada
    classificar_paradas(ps, term)
    assert [p["classe"] for p in ps] == ["terminal", "madrugada", "recorrente", "recorrente", "recorrente", "isolada"]


def test_comboio_repetido_vira_um_episodio():
    e = lambda t, pts, vs=("X", "Y"): {"linha": "100", "id_veiculo": vs[0], "veiculos": list(vs), "t": T0 + t * 60, "pontos": pts}
    out = dedup_comboios([e(0, 5), e(10, 9, ("Y", "X")), e(50, 4), e(5, 3, ("X", "Z"))])
    assert sorted((o["veiculos"][0], o["t"] - T0, o["pontos"]) for o in out) == [("X", 0, 9), ("X", 300, 3), ("X", 3000, 4)]
