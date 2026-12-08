"""Testes do traçado por movimento (pipeline/tracado.py) e das viagens (pipeline/p2b_frota.py).

  python console/qa/test_tracado.py        (ou pytest console/qa)
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pipeline"))
from comum import KX, Tracado  # noqa: E402
from tracado import atribuir  # noqa: E402

LAT = -22.9
LON0 = -43.3


def lon_m(m):
    """longitude a m metros a leste de LON0"""
    return LON0 + m / KX


# ida de oeste para leste, volta de leste para oeste, na mesma rua (20 m entre as faixas), 10 km
IDA = Tracado([(LAT, lon_m(x)) for x in range(0, 10001, 250)])
VOLTA = Tracado([(LAT + 20 / 110540, lon_m(x)) for x in range(10000, -1, -250)])
TR = {"ida": IDA, "volta": VOLTA}


def posicoes(xs, informado="", lat=LAT, t0=0):
    return [{"minuto": t0 + 60 * i, "lat": lat, "lon": lon_m(x), "shapes_informados": [informado] if informado else []}
            for i, x in enumerate(xs)]


def test_sentido_pelo_movimento_ignora_informado_errado():
    ps = atribuir(posicoes(range(1000, 6000, 400), informado="volta"), TR)
    assert {p["shape_id"] for p in ps} == {"ida"}, [p["shape_id"] for p in ps]
    assert all(p["shape_informado"] == "volta" for p in ps)
    assert sum(p["origem_tracado"] == "movimento" for p in ps) >= len(ps) - 1


def test_volta_reconhecida():
    ps = atribuir(posicoes(range(8000, 3000, -400)), TR)
    assert {p["shape_id"] for p in ps} == {"volta"}


def test_parado_mantem_o_anterior():
    xs = list(range(2000, 4000, 400)) + [4000] * 8
    ps = atribuir(posicoes(xs), TR)
    assert {p["shape_id"] for p in ps} == {"ida"}
    assert ps[-1]["origem_tracado"] == "mantido"


def test_longe_de_tudo_mantem_por_pouco_tempo_e_depois_solta():
    xs = list(range(2000, 4000, 400))
    ps = posicoes(xs) + [{"minuto": 60 * (len(xs) + i), "lat": LAT + 0.02, "lon": lon_m(4000), "shapes_informados": []}
                         for i in range(30)]
    atribuir(ps, TR)
    fora = ps[len(xs):]
    assert fora[5]["shape_id"] == "ida" and fora[5]["origem_tracado"] == "mantido_fora"
    assert fora[5]["dist_tracado_m"] > 2000
    assert fora[-1]["shape_id"] == "" and fora[-1]["origem_tracado"] == ""


def test_projeta_perto_igual_a_projeta():
    for x in (0, 1234, 5000, 9999):
        for dlat in (0, 100 / 110540, 250 / 110540):
            d1, p1 = IDA.projeta(LAT + dlat, lon_m(x))
            d2, p2 = IDA.projeta_perto(LAT + dlat, lon_m(x))
            assert abs(d1 - d2) < 1e-6 and abs(p1 - p2) < 1e-6
    assert IDA.projeta_perto(LAT + 0.01, lon_m(100)) == (float("inf"), None)


if __name__ == "__main__":
    n = 0
    for nome, f in list(globals().items()):
        if nome.startswith("test_"):
            f(); n += 1; print("ok", nome)
    print(f"{n} testes ok")
