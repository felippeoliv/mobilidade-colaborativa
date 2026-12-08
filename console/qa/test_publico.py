"""Testes da API pública do passageiro (backend/publico.py), sem banco: as funções puras e as rotas com uma conexão falsa
que devolve linhas prontas. O SQL em si não é executado aqui (precisa de Postgres/PostGIS).

  python3 -m pytest console/qa/test_publico.py
"""
import os, sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from backend import publico, sob_demanda  # noqa: E402

T0 = datetime(2026, 12, 5, 15, 0, tzinfo=timezone.utc)


def m(i):
    return T0 + timedelta(minutes=i)


# ---------------------------------------------------------------- validação de parâmetros
@pytest.mark.parametrize("v", ["565", "629", "SV629", "LECD34", "2336-A"])
def test_linha_valida(v):
    assert publico.validar_linha(v) == v.upper()


@pytest.mark.parametrize("v", ["", " ", "565;drop", "a" * 20, "../etc", "565 629", None])
def test_linha_invalida(v):
    with pytest.raises(ValueError):
        publico.validar_linha(v)


@pytest.mark.parametrize("v", ["2001O00012C0", "4128O00175C9", "ponto_1", "1234.5"])
def test_ponto_valido(v):
    assert publico.validar_ponto(v) == v


@pytest.mark.parametrize("v", ["", "x' or 1=1", "a" * 60, "ponto/1", None])
def test_ponto_invalido(v):
    with pytest.raises(ValueError):
        publico.validar_ponto(v)


def test_coordenadas():
    assert publico.validar_coord("-22.9", "-43.2") == (-22.9, -43.2)
    for lat, lon in [("abc", "-43"), ("-22", ""), ("nan", "-43"), ("inf", "-43"), ("-95", "-43"), ("-22", "190"), (None, "-43")]:
        with pytest.raises(ValueError):
            publico.validar_coord(lat, lon)


def test_raio_limitado():
    assert publico.validar_raio(None) == 600
    assert publico.validar_raio("50") == 100
    assert publico.validar_raio("5000") == 1500
    with pytest.raises(ValueError):
        publico.validar_raio("muito")


# ---------------------------------------------------------------- previsão (mesma regra de /api/bot/previsao)
ALVO = [{"shape_id": "S_IDA", "pct": 0.5, "comprimento_m": 10000.0, "destino": "Centro", "sentido": "ida"}]


def trilha(vid, pcts, shape="S_IDA", fim=0, estado="em_viagem"):
    n = len(pcts)
    return [{"id_veiculo": vid, "minuto": m(fim - n + 1 + i), "estado": estado, "shape_id": shape, "pct": p} for i, p in enumerate(pcts)]


def test_velocidade_limitada():
    assert publico.velocidade_efetiva(None) == 15.0
    assert publico.velocidade_efetiva(2) == 8.0
    assert publico.velocidade_efetiva(80) == 30.0
    assert publico.velocidade_efetiva(20) == 20.0


def test_previsao_basica():
    # 2 km antes do ponto a 15 km/h (250 m/min) = 8 min; dado com 1 min de idade = 7 min
    regs = trilha("A1", [0.26, 0.28, 0.30])
    r = publico.calcular_previsao(ALVO, regs, ult=m(0), vel_kmh=15, agora=m(1))
    assert r["idade_min"] == 1.0
    assert r["proximos"] == [{"id_veiculo": "A1", "dist_m": 2000, "destino": "Centro", "sentido": "ida", "eta_min": 7}]


def test_previsao_ignora_quem_passou_quem_recua_e_sem_sinal():
    regs = (trilha("PASSOU", [0.52, 0.54, 0.56])             # já passou do ponto
            + trilha("RECUA", [0.40, 0.38, 0.36])              # andando para trás no traçado: outro sentido
            + trilha("PERTO", [0.497, 0.498, 0.499])           # a menos de 40 m: chegando, não conta
            + trilha("VELHO", [0.30], fim=-5)                  # último registro com mais de 3 min
            + trilha("SINAL", [0.30], estado="sem_sinal")
            + trilha("OUTRA", [0.30], shape="S_VOLTA")        # traçado que não passa no ponto
            + trilha("OK", [0.10, 0.12]))
    r = publico.calcular_previsao(ALVO, regs, ult=m(0), vel_kmh=15, agora=m(0))
    assert [x["id_veiculo"] for x in r["proximos"]] == ["OK"]


def test_previsao_ordena_por_distancia_e_limita_a_tres():
    regs = sum([trilha(f"V{i}", [0.05 * i]) for i in range(1, 7)], [])
    r = publico.calcular_previsao(ALVO, regs, ult=m(0), vel_kmh=15, agora=m(0))
    assert [x["id_veiculo"] for x in r["proximos"]] == ["V6", "V5", "V4"]
    assert r["proximos"][0]["dist_m"] == 2000


def test_previsao_eta_nunca_negativa():
    regs = trilha("A1", [0.45])
    r = publico.calcular_previsao(ALVO, regs, ult=m(0), vel_kmh=15, agora=m(60))
    assert r["proximos"][0]["eta_min"] == 0
    assert r["atrasado"] is True


def test_previsao_sem_dado():
    r = publico.calcular_previsao(ALVO, [], ult=None, vel_kmh=15, agora=m(0))
    assert r == {"dado_de": None, "idade_min": None, "atrasado": True, "velocidade_kmh": None, "proximos": []}


# ---------------------------------------------------------------- avisos: só o que é público
def aviso(**k):
    base = {"id_evento": "565-abc", "linha": "565", "sentido": "ida", "destino": "Centro", "stop_id": "P1", "ponto": "Praça",
            "texto": "Ônibus com atraso de 15 min no sentido Centro.", "publicado_em": int(m(-30).timestamp()),
            "decisao_humana": "aceitou", "aviso_publico": "sim", "dado_sensivel": False,
            "contatos": ["5521999990000"], "contato": "5521999990000", "operador": "Fulana", "relato": "o motorista...",
            "token": "segredo", "telefone": "21 99999-0000", "usuario": "fulana"}
    base.update(k)
    return base


def test_aviso_so_campos_publicos():
    r = publico.filtrar_avisos([aviso()], agora=m(0))
    assert r == [{"id": "565-abc", "linha": "565", "sentido": "ida", "destino": "Centro", "stop_id": "P1", "ponto": "Praça",
                  "texto": "Ônibus com atraso de 15 min no sentido Centro.", "publicado_em": int(m(-30).timestamp())}]
    s = repr(r)
    for proibido in ("5521", "Fulana", "segredo", "motorista", "contato", "token", "usuario", "operador"):
        assert proibido not in s


def test_aviso_descarta_proibido_rejeitado_sem_texto_sensivel_e_velho():
    rows = [aviso(id_evento="ok"),
            aviso(id_evento="proibido", aviso_publico="proibido"),
            aviso(id_evento="rejeitou", decisao_humana="rejeitou"),
            aviso(id_evento="vazio", texto="  "),
            aviso(id_evento="sensivel", dado_sensivel=True),
            aviso(id_evento="velho", publicado_em=int(m(-121).timestamp())),
            aviso(id_evento="ajustou", decisao_humana="ajustou", publicado_em=int(m(-5).timestamp()))]
    r = publico.filtrar_avisos(rows, agora=m(0))
    assert [x["id"] for x in r] == ["ajustou", "ok"]        # mais novo primeiro


def test_aviso_texto_com_telefone_e_mascarado():
    r = publico.filtrar_avisos([aviso(texto="Ligue 21 99999-0000 ou (21) 3333-4444 ou +55 21 988887777.")], agora=m(0))
    assert "9999" not in r[0]["texto"] and "3333" not in r[0]["texto"] and "8888" not in r[0]["texto"]


# ---------------------------------------------------------------- outros agrupamentos
def test_onibus_atuais():
    regs = [
        {"id_veiculo": "A", "minuto": m(0), "estado": "em_viagem", "sentido": "ida", "destino": "Centro", "lat": -22.9, "lon": -43.2},
        {"id_veiculo": "B", "minuto": m(0), "estado": "garagem", "sentido": None, "destino": None, "lat": -22.9, "lon": -43.2},
        {"id_veiculo": "C", "minuto": m(-5), "estado": "em_viagem", "sentido": "ida", "destino": "Centro", "lat": -22.9, "lon": -43.2},
        {"id_veiculo": "D", "minuto": m(-1), "estado": "em_viagem", "sentido": "volta", "destino": "Barra", "lat": None, "lon": None},
        {"id_veiculo": "E", "minuto": m(-2), "estado": "em_viagem", "sentido": "volta", "destino": "Barra", "lat": -22.91234567, "lon": -43.2},
    ]
    r = publico.onibus_atuais(regs, ult=m(0), agora=m(1))
    assert [x["id"] for x in r["onibus"]] == ["A", "E"]
    assert r["onibus"][1] == {"id": "E", "lat": -22.91235, "lon": -43.2, "sentido": "volta", "destino": "Barra", "idade_min": 3.0}
    assert r["idade_min"] == 1.0


def test_pontos_por_sentido_sem_repetir():
    rows = [{"sentido": "ida", "shape_id": "S1", "seq": 1, "stop_id": "P1", "nome": "A", "lat": -22.9, "lon": -43.2},
            {"sentido": "ida", "shape_id": "S1", "seq": 2, "stop_id": "P2", "nome": "B", "lat": -22.91, "lon": -43.21},
            {"sentido": "ida", "shape_id": "S2", "seq": 1, "stop_id": "P1", "nome": "A", "lat": -22.9, "lon": -43.2},
            {"sentido": "volta", "shape_id": "S3", "seq": 1, "stop_id": "P2", "nome": "B", "lat": -22.91, "lon": -43.21}]
    r = publico.pontos_por_sentido(rows)
    assert [p["stop_id"] for p in r["ida"]] == ["P1", "P2"]
    assert [p["stop_id"] for p in r["volta"]] == ["P2"]


def test_distancia():
    assert abs(publico.distancia_m(-22.9, -43.2, -22.9, -43.2)) < 0.01
    assert 1100 < publico.distancia_m(-22.9, -43.2, -22.91, -43.2) < 1120


# ---------------------------------------------------------------- rotas com conexão falsa (fiação, status e cabeçalhos)
class Resultado:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class ConexaoFalsa:
    """Responde pela primeira palavra-chave do SQL encontrada em `respostas`."""
    def __init__(self, respostas):
        self.respostas, self.sqls = respostas, []

    def execute(self, sql, params=()):
        self.sqls.append((sql, params))
        for chave, rows in self.respostas.items():
            if chave in sql:
                return Resultado(rows(params) if callable(rows) else rows)
        return Resultado([])


def cliente(respostas):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    falsa = ConexaoFalsa(respostas)

    @contextmanager
    def conexao():
        yield falsa
    publico.demanda = sob_demanda.Demanda(gtfs="/nao/existe")      # sem catálogo: só as linhas do banco falso
    publico.configurar(conexao, carregar_catalogo=False)
    app = FastAPI()
    app.include_router(publico.router)
    return TestClient(app), falsa


def test_rota_linhas_e_cache():
    c, _ = cliente({"FROM linhas l": [{"linha": "565", "nome": "Coelho Neto x Castelo", "cor": "#d9480f",
                                       "sentidos": [{"sentido": "ida", "destino": "Castelo"}]}]})
    r = c.get("/api/publico/linhas")
    assert r.status_code == 200
    assert r.json()[0]["linha"] == "565"
    assert "max-age=30" in r.headers["cache-control"]


def test_rota_parametro_invalido_400_e_inexistente_404():
    c, falsa = cliente({})
    assert c.get("/api/publico/linha/565;drop").status_code == 400
    assert c.get("/api/publico/linha/999").status_code == 404
    assert c.get("/api/publico/pontos/perto", params={"lat": "x", "lon": "-43"}).status_code == 400
    assert c.get("/api/publico/previsao", params={"ponto": "x' or 1", "linha": "565"}).status_code == 400
    assert c.get("/api/publico/previsao", params={"ponto": "P1", "linha": "565"}).status_code == 404
    assert c.get("/api/publico/onibus/565").status_code == 404
    assert c.get("/api/publico/avisos", params={"linha": "56 5"}).status_code == 400
    # nenhum parâmetro do usuário vai concatenado no SQL
    for sql, _ in falsa.sqls:
        assert "565;drop" not in sql and "or 1" not in sql


def test_rota_avisos_sem_contato():
    c, _ = cliente({"FROM decisoes d": [aviso(publicado_em=int(datetime.now(timezone.utc).timestamp()) - 60)]})
    r = c.get("/api/publico/avisos", params={"linha": "565"})
    assert r.status_code == 200 and len(r.json()) == 1
    assert "5521" not in r.text and "contato" not in r.text and "Fulana" not in r.text


def test_rota_previsao():
    agora = datetime.now(timezone.utc)                     # dado "de agora": idade ~0, eta = 2000 m / 250 m/min = 8
    regs = [{"id_veiculo": "A1", "minuto": agora - timedelta(minutes=1), "estado": "em_viagem", "shape_id": "S_IDA", "pct": 0.30}]
    c, _ = cliente({"AS ok FROM linhas": [{"ok": 1}],
                    "FROM linha_pontos lp JOIN tracados": ALVO, "max(minuto)": [{"m": agora}], "avg(velocidade_kmh)": [{"v": 15}],
                    "FROM estado_minuto": regs, "FROM pontos": [{"nome": "Praça XV"}]})
    r = c.get("/api/publico/previsao", params={"ponto": "P1", "linha": "565"})
    assert r.status_code == 200
    j = r.json()
    assert j["ponto"] == {"stop_id": "P1", "nome": "Praça XV"}
    assert j["proximos"][0]["dist_m"] == 2000 and j["proximos"][0]["eta_min"] == 8
