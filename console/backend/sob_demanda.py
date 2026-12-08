"""Qualquer linha do Rio no app do passageiro: GPS da SMTR consultado sob demanda, com cache por minuto.

O coletor (pipeline/ao_vivo.py) acompanha o tempo todo só as linhas de MC_LINHAS. Para as outras ~490 linhas do GTFS,
este módulo consulta a API its.mobilidade.rio na hora em que alguém abre a linha no app:

  * cada minuto de cada linha é pedido à SMTR uma vez e serve todo mundo que olhar a linha depois. Minuto com mais de
    FINAL_S de idade já fechou (a SMTR leva ~2 min para completar um minuto) e fica guardado; os mais novos são pedidos
    de novo no máximo a cada RECONSULTA_S. Ninguém olhando a linha: nenhuma consulta.
  * o que foi baixado vai para o lake (MC_LAKE_DEMANDA/<linha>/<dia UTC>.jsonl, mesmo formato do coletor) e cada
    pedido de linha/ponto entra em demanda.jsonl (sem IP, sem identificação de quem pediu). É a base para decidir,
    depois, quais linhas sobem para o coletor contínuo.
  * o sentido de cada ônibus vem do movimento (pipeline/tracado.py), não do shape_id informado, como no coletor.

O catálogo (linhas, sentidos, pontos com a posição no traçado) sai do GTFS completo (MC_GTFS ou
MC_DADOS_ORG/referencias/gtfs_schedule.zip) numa leitura só, em segundo plano; o desenho dos traçados é lido por linha,
quando pedida, e fica num cache pequeno.

As funções puras (montar_catalogo, trilhas, estado_da_linha, velocidade_da_linha) são testadas em qa/test_sob_demanda.py
sem rede e sem banco; a rede fica isolada em `Demanda.baixar`.
"""
import csv, io, json, math, os, sys, threading, time, urllib.parse, urllib.request, zipfile
from collections import OrderedDict, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from statistics import median

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))          # console/
sys.path.insert(0, os.path.join(RAIZ, "pipeline"))
from comum import Tracado  # noqa: E402
import tracado as tracado_mov  # noqa: E402

URL = "https://its.mobilidade.rio/v1/geolocalizacao/veiculos"
JANELA_MIN = 8            # minutos de GPS olhados por pedido (o sentido pelo movimento precisa de alguns)
FINAL_S = 210             # minuto com mais de 3,5 min já fechou na SMTR: guardado de vez
RECONSULTA_S = 30         # minuto ainda aberto: pedido de novo no máximo a cada 30 s
MINIMO_S = 60             # o minuto corrente (menos de 1 min) nunca é pedido: vem quase vazio
LINHAS_EM_CACHE = 48      # traçados desenhados guardados na memória (o resto relê do GTFS)


def _gtfs_padrao():
    org = os.environ.get("MC_DADOS_ORG") or os.path.join(os.path.dirname(RAIZ), "evento", "mobilidade")
    return os.environ.get("MC_GTFS") or os.path.join(org, "referencias", "gtfs_schedule.zip")


def _ler(z, nome):
    return csv.DictReader(io.TextIOWrapper(z.open(nome), "utf-8-sig"))


def _sentido(direction_id, n_shapes):
    if n_shapes == 1:
        return "circular"
    return "volta" if str(direction_id) == "1" else "ida"


# ---------------------------------------------------------------- catálogo (pura: recebe o zip aberto)
def montar_catalogo(z):
    """Linhas, sentidos e pontos de todas as linhas do GTFS, sem o desenho dos traçados.
    {"linhas": {linha: {linha, nome, cor, tracados: {shape_id: {sentido, destino, direction_id}}}},
     "pontos": {stop_id: (nome, lat, lon)},
     "seq": {shape_id: [(stop_id, dist_m)]}   pontos do traçado em ordem, com a distância desde o início (do GTFS)}"""
    rotas = {r["route_id"]: r for r in _ler(z, "routes.txt")}
    por_shape, linhas = {}, {}
    for t in _ler(z, "trips.txt"):
        ln, sid = (t.get("trip_short_name") or "").strip().upper(), t.get("shape_id")
        if not ln or not sid:
            continue
        r = rotas.get(t["route_id"], {})
        l = linhas.setdefault(ln, {"linha": ln, "nome": (r.get("route_long_name") or "").strip() or ln,
                                   "cor": "#" + r["route_color"] if r.get("route_color") else None, "tracados": {}})
        if sid not in l["tracados"]:
            l["tracados"][sid] = {"direction_id": t.get("direction_id"), "destino": (t.get("trip_headsign") or "").strip()}
            por_shape[t["trip_id"]] = sid                     # uma viagem de amostra por traçado dá a ordem dos pontos
    for l in linhas.values():
        n = len(l["tracados"])
        for tr in l["tracados"].values():
            tr["sentido"] = _sentido(tr["direction_id"], n)
    seq = defaultdict(list)
    for r in _ler(z, "stop_times.txt"):
        sid = por_shape.get(r["trip_id"])
        if sid:
            try:
                d = float(r.get("shape_dist_traveled") or "nan")
            except ValueError:
                d = float("nan")
            seq[sid].append((int(r["stop_sequence"]), r["stop_id"], d))
    seq = {sid: [(stop, d) for _, stop, d in sorted(xs)] for sid, xs in seq.items()}
    usados = {stop for xs in seq.values() for stop, _ in xs}
    pontos = {}
    for s in _ler(z, "stops.txt"):
        if s["stop_id"] in usados:
            pontos[s["stop_id"]] = (s.get("stop_name") or "").strip(), float(s["stop_lat"]), float(s["stop_lon"])
    return {"linhas": linhas, "pontos": pontos, "seq": seq}


def ler_tracados(z, shape_ids):
    """Pontos (lat, lon) em ordem de cada shape pedido."""
    pts = defaultdict(list)
    for s in _ler(z, "shapes.txt"):
        if s["shape_id"] in shape_ids:
            pts[s["shape_id"]].append((int(s["shape_pt_sequence"]), float(s["shape_pt_lat"]), float(s["shape_pt_lon"])))
    return {sid: [(a, b) for _, a, b in sorted(v)] for sid, v in pts.items() if len(v) >= 2}


def pct_dos_pontos(seq, tracado):
    """Posição (0 a 1) de cada ponto no traçado. Usa a distância do GTFS (shape_dist_traveled); sem ela, projeta o
    ponto no traçado andando sempre para a frente (traçado que passa duas vezes perto do mesmo ponto não confunde)."""
    comp = tracado.comprimento or 1.0
    ds = [d for _, d in seq]
    if ds and all(not math.isnan(d) for d in ds) and ds[-1] > 0:
        escala = comp / ds[-1] if abs(ds[-1] - comp) > 0.15 * comp else 1.0   # GTFS em km ou com outra base
        return [min(1.0, max(0.0, d * escala / comp)) for d in ds]
    return [None] * len(seq)


# ---------------------------------------------------------------- GPS em trilhas e estado (puras)
def trilhas(minutos):
    """{epoch_minuto: [registros da API]} -> {id_veiculo: [posição por minuto, em ordem]}. Cada ônibus vem de mais de um
    fornecedor no mesmo minuto: fica a posição mais recente e os shape_id informados de todos."""
    por = defaultdict(dict)
    for m, regs in minutos.items():
        for r in regs or ():
            vid, lat, lon = r.get("id_veiculo"), r.get("latitude"), r.get("longitude")
            if not vid or lat is None or lon is None:
                continue
            p = por[vid].get(m)
            if p is None:
                p = por[vid][m] = {"minuto": m, "lat": lat, "lon": lon, "dt": r.get("datetime") or "", "shapes_informados": []}
            elif (r.get("datetime") or "") > p["dt"]:
                p.update(lat=lat, lon=lon, dt=r.get("datetime") or "")
            if r.get("shape_id"):
                p["shapes_informados"].append(r["shape_id"])
    return {vid: [d[m] for m in sorted(d)] for vid, d in por.items()}


def estado_da_linha(tr, tracados, info):
    """Atribui o traçado pelo movimento e devolve registros no formato de estado_minuto que publico.calcular_previsao e
    publico.onibus_atuais já entendem: {id_veiculo, minuto (datetime), estado, shape_id, pct, lat, lon, sentido, destino}.
    info: {shape_id: {sentido, destino}}."""
    out = []
    for vid, ps in tr.items():
        ps = [dict(p) for p in ps]
        tracado_mov.atribuir(ps, tracados)
        for p in ps:
            sid = p.get("shape_id") or ""
            t = tracados.get(sid)
            pct = round(p["progresso_m"] / t.comprimento, 4) if sid and t and t.comprimento else None
            out.append({"id_veiculo": vid, "minuto": datetime.fromtimestamp(p["minuto"], timezone.utc),
                        "estado": "em_viagem" if sid else "fora_de_viagem", "shape_id": sid or None, "pct": pct,
                        "lat": p["lat"], "lon": p["lon"], "sentido": info.get(sid, {}).get("sentido"),
                        "destino": info.get(sid, {}).get("destino")})
    return out


def velocidade_da_linha(regs, tracados):
    """km/h típico dos ônibus andando agora: mediana do avanço no traçado entre o primeiro e o último minuto de cada
    um (no mesmo traçado, avançando). Sem ônibus andando: None (publico usa o padrão)."""
    por = defaultdict(list)
    for r in regs:
        if r["estado"] == "em_viagem" and r["pct"] is not None:
            por[r["id_veiculo"]].append(r)
    vs = []
    for xs in por.values():
        xs.sort(key=lambda r: r["minuto"])
        a, b = xs[0], xs[-1]
        dt = (b["minuto"] - a["minuto"]).total_seconds()
        if a["shape_id"] != b["shape_id"] or dt < 180:
            continue
        m = (b["pct"] - a["pct"]) * tracados[a["shape_id"]].comprimento
        if m > 100:
            vs.append(m / dt * 3.6)
    return round(median(vs), 1) if vs else None


# ---------------------------------------------------------------- serviço (rede, cache, lake)
class Demanda:
    """Catálogo + cache de minutos por linha. Uma instância por processo (publico.py cria)."""

    def __init__(self, gtfs=None, lake=None, baixar=None, relogio=time.time):
        self.gtfs = gtfs or _gtfs_padrao()
        self.lake = lake if lake is not None else os.environ.get("MC_LAKE_DEMANDA", "")
        self._baixar = baixar or self.baixar
        self.relogio = relogio
        self.cat = None
        self.erro = None
        self._lock_cat = threading.Lock()
        self._desenhos = OrderedDict()                     # linha -> {shape_id: Tracado}
        self._lock_des = threading.Lock()
        self.minutos = defaultdict(dict)                   # linha -> {epoch: {"regs", "pedido_em", "final"}}
        self._locks = defaultdict(threading.Lock)
        self._lock_arq = threading.Lock()
        self.consultas = 0                                 # quantas vezes a SMTR foi chamada (medida da economia)

    # -------- catálogo
    def carregar(self):
        with self._lock_cat:
            if self.cat is None and self.erro is None:
                try:
                    with zipfile.ZipFile(self.gtfs) as z:
                        self.cat = montar_catalogo(z)
                except Exception as e:                     # sem GTFS: o app segue só com as linhas do coletor
                    self.erro = f"{type(e).__name__}: {e}"
        return self.cat

    def carregar_em_segundo_plano(self):
        threading.Thread(target=self.carregar, daemon=True, name="catalogo-gtfs").start()

    def linha(self, ln):
        cat = self.carregar()
        return cat["linhas"].get(ln) if cat else None

    def desenhos(self, ln):
        with self._lock_des:
            if ln in self._desenhos:
                self._desenhos.move_to_end(ln)
                return self._desenhos[ln]
        l = self.linha(ln)
        if not l:
            return {}
        with zipfile.ZipFile(self.gtfs) as z:
            pts = ler_tracados(z, set(l["tracados"]))
        d = {sid: Tracado(p) for sid, p in pts.items()}
        with self._lock_des:
            self._desenhos[ln] = d
            while len(self._desenhos) > LINHAS_EM_CACHE:
                self._desenhos.popitem(last=False)
        return d

    def pontos_da_linha(self, ln):
        """[{shape_id, sentido, destino, seq, stop_id, nome, lat, lon, pct}] da linha, na ordem de cada traçado."""
        l, cat = self.linha(ln), self.cat
        if not l:
            return []
        des = self.desenhos(ln)
        out = []
        for sid, tr in l["tracados"].items():
            seq = cat["seq"].get(sid, [])
            pcts = pct_dos_pontos(seq, des[sid]) if sid in des else [None] * len(seq)
            for i, ((stop, _), pct) in enumerate(zip(seq, pcts)):
                if stop in cat["pontos"]:
                    nome, lat, lon = cat["pontos"][stop]
                    out.append({"shape_id": sid, "sentido": tr["sentido"], "destino": tr["destino"], "seq": i,
                                "stop_id": stop, "nome": nome, "lat": lat, "lon": lon, "pct": pct})
        return out

    # -------- GPS
    def baixar(self, ln, minuto):
        regs, cursor = [], None
        for _ in range(5):
            p = {"minuto_utc": datetime.fromtimestamp(minuto, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 "limit": 5000, "servico": ln}
            if cursor:
                p["cursor"] = cursor
            req = urllib.request.Request(URL + "?" + urllib.parse.urlencode(p), headers={"User-Agent": "monitor-colaborativo/1.0"})
            with urllib.request.urlopen(req, timeout=8) as r:
                j = json.loads(r.read().decode("utf-8"))
            regs += j.get("data", [])
            cursor = j.get("next_cursor")
            if not cursor:
                break
        campos = ("id_veiculo", "servico", "sentido", "latitude", "longitude", "velocidade", "shape_id", "trip_id", "datetime")
        return [{k: r.get(k) for k in campos} for r in regs]

    def _a_pedir(self, ln, agora):
        """Minutos da janela que precisam ir à SMTR agora: nunca pedidos, ou ainda abertos e pedidos há mais de RECONSULTA_S."""
        fim = int((agora - MINIMO_S) // 60 * 60)
        janela = [fim - 60 * k for k in range(JANELA_MIN)]
        cache = self.minutos[ln]
        return janela, [m for m in janela if m not in cache
                        or (not cache[m]["final"] and agora - cache[m]["pedido_em"] >= RECONSULTA_S)]

    def gps(self, ln):
        """{epoch: registros} da janela da linha, pedindo à SMTR só o que falta. Falha de rede num minuto: usa o que tinha."""
        with self._locks[ln]:                              # dois pedidos juntos da mesma linha: o segundo espera e reaproveita
            agora = self.relogio()
            janela, pedir = self._a_pedir(ln, agora)
            if pedir:
                with ThreadPoolExecutor(max_workers=min(8, len(pedir))) as ex:
                    res = list(ex.map(lambda m: self._tenta(ln, m), pedir))
                for m, regs in zip(pedir, res):
                    if regs is None:
                        continue
                    final = agora - m >= FINAL_S
                    self.minutos[ln][m] = {"regs": regs, "pedido_em": agora, "final": final}
                    if final:
                        self._gravar_lake(ln, m, regs)
            cache = self.minutos[ln]
            for m in [m for m in cache if m < janela[-1]]:
                del cache[m]
            return {m: cache[m]["regs"] for m in janela if m in cache}

    def _tenta(self, ln, m):
        self.consultas += 1
        try:
            return self._baixar(ln, m)
        except Exception:
            return None

    def _gravar_lake(self, ln, m, regs):
        if not self.lake:
            return
        try:
            pasta = os.path.join(self.lake, ln)
            os.makedirs(pasta, exist_ok=True)
            dia = datetime.fromtimestamp(m, timezone.utc).strftime("%Y-%m-%d")
            linha = json.dumps({"minuto_utc": datetime.fromtimestamp(m, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                "registros": regs}, ensure_ascii=False, separators=(",", ":"))
            with self._lock_arq, open(os.path.join(pasta, dia + ".jsonl"), "a", encoding="utf-8") as f:
                f.write(linha + "\n")
        except OSError:
            pass                                           # lake fora do ar não derruba a previsão

    def registrar(self, tipo, ln, ponto=None):
        """Um pedido do app (linha aberta, previsão num ponto). Sem IP e sem nada de quem pediu."""
        if not self.lake:
            return
        try:
            os.makedirs(self.lake, exist_ok=True)
            x = json.dumps({"t": int(self.relogio()), "tipo": tipo, "linha": ln, "ponto": ponto}, separators=(",", ":"))
            with self._lock_arq, open(os.path.join(self.lake, "demanda.jsonl"), "a", encoding="utf-8") as f:
                f.write(x + "\n")
        except OSError:
            pass

    def estado(self, ln):
        """(registros no formato estado_minuto, último minuto com dado ou None, velocidade km/h ou None)."""
        des = self.desenhos(ln)
        info = {sid: {"sentido": t["sentido"], "destino": t["destino"]} for sid, t in self.linha(ln)["tracados"].items()}
        mins = self.gps(ln)
        com_dado = [m for m, regs in mins.items() if regs]
        if not com_dado or not des:
            return [], None, None
        regs = estado_da_linha(trilhas(mins), des, info)
        return regs, datetime.fromtimestamp(max(com_dado), timezone.utc), velocidade_da_linha(regs, des)
