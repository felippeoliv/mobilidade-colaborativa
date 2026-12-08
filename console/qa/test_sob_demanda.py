"""Testes das linhas sob demanda (backend/sob_demanda.py e as rotas de publico.py que caem nele), sem rede e sem banco:
um GTFS sintético num zip temporário e uma SMTR falsa que conta as consultas.

  python3 -m pytest console/qa/test_sob_demanda.py
"""
import json, os, sys, zipfile
from contextlib import contextmanager
from datetime import datetime, timezone

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from backend import publico, sob_demanda  # noqa: E402

LAT, LON0 = -22.90, -43.20
M_LON = 1 / (111320 * 0.9205)          # graus de longitude por metro nessa latitude (aprox.)


def lon(m):
    return LON0 + m * M_LON


def gtfs(tmp_path):
    """Linha 474 (ida para leste, volta para oeste, 3 km, pontos a cada 1 km), circular 100, e 565 (no coletor)."""
    def csv_(cab, linhas):
        return "\n".join([",".join(cab)] + [",".join(map(str, l)) for l in linhas]) + "\n"
    shapes, stops, st, trips = [], [], [], []
    for i in range(31):                                    # pontos do traçado a cada 100 m
        shapes.append(("S474I", LAT, lon(i * 100), i))
        shapes.append(("S474V", LAT, lon(3000 - i * 100), i))
        shapes.append(("S100", LAT + 0.01, lon(i * 100), i))
        shapes.append(("S565", LAT - 0.01, lon(i * 100), i))
    for k in range(4):
        stops.append((f"P{k}", f"Ponto {k}", LAT, lon(k * 1000)))
        stops.append((f"C{k}", f"Circular {k}", LAT + 0.01, lon(k * 1000)))
        st.append(("T474I", k, f"P{k}", k * 1000.0))
        st.append(("T474V", k, f"P{3 - k}", k * 1000.0))
        st.append(("T100", k, f"C{k}", k * 1000.0))
        st.append(("T565", k, f"C{k}", k * 1000.0))
    trips = [("R474", "T474I", "Leste", "474", 0, "S474I"), ("R474", "T474V", "Oeste", "474", 1, "S474V"),
             ("R100", "T100", "Volta da Praça", "100", 0, "S100"), ("R565", "T565", "Castelo", "565", 0, "S565")]
    z = tmp_path / "gtfs.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("routes.txt", csv_(["route_id", "route_short_name", "route_long_name", "route_color"],
                                      [("R474", "474", "Jacaré x Copacabana", "D9480F"), ("R100", "100", "Circular", ""),
                                       ("R565", "565", "Coelho Neto x Castelo", "123456")]))
        f.writestr("trips.txt", csv_(["route_id", "trip_id", "trip_headsign", "trip_short_name", "direction_id", "shape_id"], trips))
        f.writestr("shapes.txt", csv_(["shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence"], shapes))
        f.writestr("stops.txt", csv_(["stop_id", "stop_name", "stop_lat", "stop_lon"], stops))
        f.writestr("stop_times.txt", csv_(["trip_id", "stop_sequence", "stop_id", "shape_dist_traveled"], st))
    return str(z)


class Relogio:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


class SMTR:
    """Ônibus A anda 250 m/min para leste na 474 (no minuto m está em inicio + 250 * (m - m0)); B anda para oeste."""
    def __init__(self, m0, falhar=()):
        self.m0, self.pedidos, self.falhar = m0, [], set(falhar)

    def __call__(self, ln, minuto):
        self.pedidos.append((ln, minuto))
        if minuto in self.falhar:
            raise OSError("rede")
        if ln != "474":
            return []
        k = (minuto - self.m0) // 60
        dt = datetime.fromtimestamp(minuto + 30, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return [{"id_veiculo": "A", "latitude": LAT, "longitude": lon(100 + 150 * k), "datetime": dt, "shape_id": "S474V"},
                {"id_veiculo": "A", "latitude": LAT, "longitude": lon(100 + 150 * k), "datetime": dt},   # 2º fornecedor
                {"id_veiculo": "B", "latitude": LAT, "longitude": lon(2900 - 150 * k), "datetime": dt}]


T0 = 1_796_000_000 // 60 * 60           # um minuto redondo qualquer


def demanda(tmp_path, agora=T0 + 20, **kw):
    smtr = SMTR(T0 - 60 * sob_demanda.JANELA_MIN, **kw)
    d = sob_demanda.Demanda(gtfs=gtfs(tmp_path), lake=str(tmp_path / "lake"), baixar=smtr, relogio=Relogio(agora))
    return d, smtr


# ---------------------------------------------------------------- catálogo
def test_catalogo_linhas_sentidos_e_pontos(tmp_path):
    with zipfile.ZipFile(gtfs(tmp_path)) as z:
        cat = sob_demanda.montar_catalogo(z)
    assert set(cat["linhas"]) == {"474", "100", "565"}
    l = cat["linhas"]["474"]
    assert l["nome"] == "Jacaré x Copacabana" and l["cor"] == "#D9480F"
    assert {s: t["sentido"] for s, t in l["tracados"].items()} == {"S474I": "ida", "S474V": "volta"}
    assert cat["linhas"]["100"]["tracados"]["S100"]["sentido"] == "circular"
    assert cat["linhas"]["100"]["cor"] is None
    assert [s for s, _ in cat["seq"]["S474V"]] == ["P3", "P2", "P1", "P0"]


def test_pontos_da_linha_com_posicao_no_tracado(tmp_path):
    d, _ = demanda(tmp_path)
    ps = [p for p in d.pontos_da_linha("474") if p["sentido"] == "ida"]
    assert [p["stop_id"] for p in ps] == ["P0", "P1", "P2", "P3"]
    assert [round(p["pct"], 2) for p in ps] == [0.0, 0.33, 0.67, 1.0]


def test_pct_corrige_gtfs_em_km():
    tr = sob_demanda.Tracado([(LAT, lon(0)), (LAT, lon(3000))])
    pcts = sob_demanda.pct_dos_pontos([("a", 0.0), ("b", 1.5), ("c", 3.0)], tr)    # distâncias em km
    assert [round(x, 2) for x in pcts] == [0.0, 0.5, 1.0]


# ---------------------------------------------------------------- cache: cada minuto vai à SMTR uma vez
def test_primeiro_pedido_busca_a_janela_e_o_segundo_nao_consulta(tmp_path):
    d, smtr = demanda(tmp_path)
    mins = d.gps("474")
    assert len(smtr.pedidos) == sob_demanda.JANELA_MIN and len(mins) == sob_demanda.JANELA_MIN
    assert max(mins) == T0 - 60                    # o minuto corrente (T0, com 20 s) não é pedido
    d.gps("474")
    d.gps("474")
    assert len(smtr.pedidos) == sob_demanda.JANELA_MIN       # mesmos minutos: tudo do cache


def test_so_minutos_abertos_sao_repedidos_e_so_depois_de_30s(tmp_path):
    d, smtr = demanda(tmp_path)
    d.gps("474")
    smtr.pedidos.clear()
    d.relogio.t += 20
    d.gps("474")
    assert smtr.pedidos == []                      # menos de 30 s: nada
    d.relogio.t += 15                              # 35 s depois: só os minutos com menos de 3,5 min (ainda abertos)
    d.gps("474")
    pedidos = {m for _, m in smtr.pedidos}
    assert pedidos and all(T0 + 20 - m < sob_demanda.FINAL_S for m in pedidos)
    assert T0 - 60 * sob_demanda.JANELA_MIN not in pedidos


def test_minuto_novo_custa_uma_consulta(tmp_path):
    d, smtr = demanda(tmp_path)
    d.gps("474")
    d.relogio.t += 60
    smtr.pedidos.clear()
    d.gps("474")
    assert (("474", T0)) in smtr.pedidos           # o minuto que entrou na janela
    assert len(smtr.pedidos) <= 4                  # e os poucos ainda abertos; os fechados ficam no cache
    assert min(d.minutos["474"]) >= T0 + 60 - 60 * sob_demanda.JANELA_MIN - 60   # janela anda, cache não cresce


def test_falha_de_rede_nao_guarda_e_tenta_de_novo(tmp_path):
    alvo = T0 - 60 * 5
    d, smtr = demanda(tmp_path, falhar=[alvo])
    assert alvo not in d.gps("474")
    smtr.falhar.clear()
    smtr.pedidos.clear()
    assert alvo in d.gps("474")                    # tentado de novo no pedido seguinte
    assert ("474", alvo) in smtr.pedidos


def test_lake_guarda_minuto_fechado_uma_vez_e_demanda_sem_ip(tmp_path):
    d, _ = demanda(tmp_path)
    d.gps("474")
    d.relogio.t += 35
    d.gps("474")
    dia = datetime.fromtimestamp(T0, timezone.utc).strftime("%Y-%m-%d")
    linhas = [json.loads(x) for x in open(tmp_path / "lake" / "474" / f"{dia}.jsonl")]
    minutos = [x["minuto_utc"] for x in linhas]
    assert len(minutos) == len(set(minutos))       # cada minuto fechado gravado uma vez
    assert all(x["registros"] for x in linhas)
    d.registrar("previsao", "474", "P2")
    x = json.loads(open(tmp_path / "lake" / "demanda.jsonl").read().splitlines()[-1])
    assert set(x) == {"t", "tipo", "linha", "ponto"} and x["linha"] == "474"


# ---------------------------------------------------------------- estado pelo movimento e previsão
def test_sentido_pelo_movimento_e_nao_pelo_informado(tmp_path):
    d, _ = demanda(tmp_path)
    regs, ult, vel = d.estado("474")
    ult_a = max((r for r in regs if r["id_veiculo"] == "A"), key=lambda r: r["minuto"])
    ult_b = max((r for r in regs if r["id_veiculo"] == "B"), key=lambda r: r["minuto"])
    assert ult_a["sentido"] == "ida" and ult_a["destino"] == "Leste"      # informou S474V, mas anda para leste
    assert ult_b["sentido"] == "volta"
    assert ult == datetime.fromtimestamp(T0 - 60, timezone.utc)
    assert 7 <= vel <= 11                                                  # 150 m/min = 9 km/h


# ---------------------------------------------------------------- rotas
class Vazia:
    def execute(self, sql, params=()):
        class R:
            def fetchall(self):
                return [{"linha": "565", "nome": "Coelho Neto x Castelo", "cor": "#123456", "continua": True,
                         "sentidos": [{"sentido": "circular", "destino": "Castelo"}]}] if "FROM linhas l" in sql else []

            def fetchone(self):
                return None
        return R()


def cliente(tmp_path, agora_ts=T0 + 20):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    d, smtr = demanda(tmp_path, agora=agora_ts)
    d.carregar()
    publico.demanda = d

    @contextmanager
    def conexao():
        yield Vazia()
    publico.configurar(conexao, carregar_catalogo=False)
    app = FastAPI()
    app.include_router(publico.router)
    return TestClient(app), d, smtr


def test_rota_linhas_junta_coletor_e_catalogo(tmp_path):
    c, _, smtr = cliente(tmp_path)
    j = c.get("/api/publico/linhas").json()
    assert [x["linha"] for x in j] == ["100", "474", "565"]                # sem repetir a 565 do coletor
    assert {x["linha"]: x["continua"] for x in j} == {"100": False, "474": False, "565": True}
    assert smtr.pedidos == []                                             # a lista não consulta a SMTR


def test_rota_linha_sob_demanda(tmp_path):
    c, d, _ = cliente(tmp_path)
    r = c.get("/api/publico/linha/474")
    assert r.status_code == 200
    j = r.json()
    assert j["continua"] is False and j["nome"] == "Jacaré x Copacabana"
    assert {f["properties"]["sentido"] for f in j["tracados"]["features"]} == {"ida", "volta"}
    assert [p["stop_id"] for p in j["pontos"]["ida"]] == ["P0", "P1", "P2", "P3"]
    assert c.get("/api/publico/linha/999").status_code == 404


def test_rota_previsao_sob_demanda(tmp_path, monkeypatch):
    c, _, smtr = cliente(tmp_path)
    monkeypatch.setattr(publico, "_agora", lambda: datetime.fromtimestamp(T0 + 20, timezone.utc))
    r = c.get("/api/publico/previsao", params={"ponto": "P2", "linha": "474"})
    assert r.status_code == 200
    j = r.json()
    assert j["ponto"]["nome"] == "Ponto 2" and j["continua"] is False
    # A está em 100 + 150*7 = 1150 m na ida, P2 fica em 2000 m: 850 m; B vai para oeste e já passou de P2 na ida
    assert [x["id_veiculo"] for x in j["proximos"] if x["sentido"] == "ida"] == ["A"]
    a = j["proximos"][0]
    assert a["dist_m"] == pytest.approx(850, abs=30) and a["destino"] == "Leste"
    n = len(smtr.pedidos)
    assert c.get("/api/publico/onibus/474").json()["onibus"]                # mesma janela: sem consulta nova
    assert len(smtr.pedidos) == n
    assert c.get("/api/publico/previsao", params={"ponto": "XX", "linha": "474"}).status_code == 404


def test_rota_pontos_perto_inclui_linhas_sob_demanda(tmp_path):
    c, _, _ = cliente(tmp_path)
    j = c.get("/api/publico/pontos/perto", params={"lat": LAT, "lon": lon(1000), "raio": 200}).json()
    assert j["pontos"][0]["stop_id"] == "P1"
    assert {(x["linha"], x["sentido"]) for x in j["pontos"][0]["linhas"]} == {("474", "ida"), ("474", "volta")}
