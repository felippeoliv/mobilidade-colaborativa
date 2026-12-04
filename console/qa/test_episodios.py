"""Testes da identidade estável dos alertas ao vivo (pipeline/episodios.py).

  python console/qa/test_episodios.py        (ou pytest console/qa)

Causa do bug: o id do alerta era um hash do minuto de detecção e do ponto. A cada ciclo a janela anda, o minuto
e o ponto do mesmo comboio ou buraco se deslocam, o id muda e a tratativa (ligada ao id) fica órfã.
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pipeline"))
from episodios import chave, reconciliar  # noqa: E402

MIN = 60


def ev(tipo="comboio", t=1000 * MIN, veiculos=("A1", "B2"), sentido="Centro", stop="P1", i="ev-aaaa"):
    return {"id_evento": i, "tipo": tipo, "detectado_em": t, "veiculos": list(veiculos), "id_veiculo": veiculos[-1],
            "stop_id": stop, "sentido": sentido}


def test_chave_ignora_minuto_e_ponto():
    assert chave(ev(t=1000 * MIN, stop="P1"), "880") == chave(ev(t=1004 * MIN, stop="P9"), "880")
    assert chave(ev(veiculos=("B2", "A1")), "880") == chave(ev(veiculos=("A1", "B2")), "880")
    assert chave(ev(sentido="Centro"), "880") != chave(ev(sentido="Bairro"), "880")
    assert chave(ev(), "880") != chave(ev(), "565")


def test_primeiro_ciclo_cria_episodio_com_id_proprio():
    novos, linhas = reconciliar("880", [ev()], [], agora=1010 * MIN)
    assert novos["ev-aaaa"]["id"] and novos["ev-aaaa"]["reincidente_de"] is None
    assert len(linhas) == 1


def test_mesmo_alerta_com_outro_minuto_mantem_o_id():
    m1, l1 = reconciliar("880", [ev(t=1000 * MIN, i="ev-aaaa")], [], agora=1010 * MIN)
    guardado = [{**l1[0]}]
    # ciclo seguinte: a janela andou, o minuto e o ponto do mesmo comboio mudaram, o id bruto também
    m2, l2 = reconciliar("880", [ev(t=1003 * MIN, stop="P7", i="ev-bbbb")], guardado, agora=1011 * MIN)
    assert m2["ev-bbbb"]["id"] == m1["ev-aaaa"]["id"]
    assert m2["ev-bbbb"]["reincidente_de"] is None
    assert m2["ev-bbbb"]["detectado_em"] == 1000 * MIN          # a hora da primeira detecção não anda


def test_volta_depois_de_um_tempo_vira_reincidente_do_anterior():
    m1, l1 = reconciliar("880", [ev(t=1000 * MIN, i="ev-aaaa")], [], agora=1010 * MIN)
    guardado = [{**l1[0]}]
    # sumiu por mais que o intervalo (45 min) e voltou
    m2, l2 = reconciliar("880", [ev(t=1100 * MIN, i="ev-cccc")], guardado, agora=1105 * MIN)
    assert m2["ev-cccc"]["id"] != m1["ev-aaaa"]["id"]
    assert m2["ev-cccc"]["reincidente_de"] == m1["ev-aaaa"]["id"]


def test_dois_alertas_do_mesmo_tipo_no_mesmo_ciclo_nao_se_misturam():
    a = ev(t=1000 * MIN, i="ev-aaaa", veiculos=("A1", "B2"))
    b = ev(t=1000 * MIN, i="ev-bbbb", veiculos=("C3", "D4"))
    m, l = reconciliar("880", [a, b], [], agora=1010 * MIN)
    assert m["ev-aaaa"]["id"] != m["ev-bbbb"]["id"]


def test_mesma_chave_duas_vezes_no_ciclo_casa_um_a_um_pelo_horario():
    a = ev(t=1000 * MIN, i="ev-aaaa", tipo="desvio", veiculos=("A1",))
    b = ev(t=1030 * MIN, i="ev-bbbb", tipo="desvio", veiculos=("A1",))
    m1, l1 = reconciliar("880", [a, b], [], agora=1040 * MIN)
    assert m1["ev-aaaa"]["id"] != m1["ev-bbbb"]["id"]
    # próximo ciclo: ids brutos trocados, horários levemente deslocados
    a2 = ev(t=1001 * MIN, i="ev-x1", tipo="desvio", veiculos=("A1",))
    b2 = ev(t=1031 * MIN, i="ev-x2", tipo="desvio", veiculos=("A1",))
    m2, _ = reconciliar("880", [b2, a2], [{**x} for x in l1], agora=1041 * MIN)
    assert m2["ev-x1"]["id"] == m1["ev-aaaa"]["id"] and m2["ev-x2"]["id"] == m1["ev-bbbb"]["id"]


def test_id_novo_nao_colide_com_episodio_existente():
    m1, l1 = reconciliar("880", [ev(i="ev-aaaa")], [], agora=1010 * MIN)
    # outro alerta (outro par) cujo id bruto coincide com o id canônico já usado
    m2, _ = reconciliar("880", [ev(i=m1["ev-aaaa"]["id"], veiculos=("Z9", "Y8"))], [{**l1[0]}], agora=1011 * MIN)
    assert m2[m1["ev-aaaa"]["id"]]["id"] != m1["ev-aaaa"]["id"]


if __name__ == "__main__":
    n = 0
    for k, f in sorted(globals().items()):
        if k.startswith("test_") and callable(f):
            f(); n += 1; print("ok", k)
    print(n, "testes passaram")
