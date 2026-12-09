"""API do Monitor Colaborativo. Lê e escreve no Postgres (banco "mobilidade") e serve o front de web/.

  .venv/bin/uvicorn backend.app:app --port 8765        # a partir de console/

Leitura (todas aceitam ?linhas=629,483; vazio = todas):
  GET  /api/meta                      janela do replay, linhas (com traçados), catálogo de alertas, transparência
  GET  /api/rede                      traçados (GeoJSON) e pontos de cada traçado com a posição no trajeto
  GET  /api/frota/movimento           estado de cada veículo em cada minuto (arrays alinhados à janela)
  GET  /api/frota/veiculos            tabela da frota: totais da janela por veículo
  GET  /api/frota/veiculo/{linha}/{id}  detalhe: viagens, embarques, alertas
  GET  /api/alertas                   alertas com triagem, estado de gestão e decisão
  GET  /api/alertas/{id}              detalhe: relatos, histórico, relacionados

Escrita (o operador):
  POST /api/alertas/lote              {ids, estado, responsavel, acao, nota, quando}
  POST /api/decisoes                  {id_evento, decisao_humana, decidido_em, texto_final}; decisao_humana null desfaz
  POST /api/limpar                    apaga decisões e gestão (recomeçar a demo)

Feedback do cidadão:
  GET  /api/feedbacks                 relatos do WhatsApp (checkin, atraso, nao_parou, abandono)
  POST /api/feedbacks                 entrada do bot: objeto ou lista; Authorization: Bearer <CONSOLE_TOKEN>
  GET  /api/bot/previsao              bot: próximos ônibus da linha no ponto pelo GPS ao vivo (mesmo token)
  GET  /api/bot/avisos                bot: avisos publicados pelo operador, para entrega no WhatsApp
  POST /api/bot/avisos/entrega        bot: quantas pessoas receberam o aviso

Acesso: tudo exige sessão (cookie mc_sessao), menos /login e /api/login. O operador das decisões e da gestão
é o usuário logado. Usuários: backend/usuarios.py.

Exportação no formato da trilha: GET /api/export/eventos.csv, /api/export/decisoes.csv, /api/export/gestao.csv

Crivo (o motor: camadas de dado e regras, registro em pipeline/crivo.py):
  GET  /api/crivo                     camadas com a última leitura, regras com a natureza, feeds e chuva agora
  GET  /api/ontologia                 entidades, relações e colunas (backend/ontologia.py)
  POST /mcp                           porta dos agentes (MCP), com Authorization: Bearer <MCP_TOKEN>

Público, sem login (backend/gtfs_rt.py): GET /gtfs-rt, /gtfs-rt/vehicle-positions, /gtfs-rt/trip-updates,
/gtfs-rt/service-alerts (GTFS-Realtime em Protocol Buffers; ?formato=json para conferir)

Fonte dos dados (backend/fontes.py): header X-Fonte ou ?fonte= com vivo (GPS ao vivo, schema vivo) ou replay
(21/11, schema public). Sem nada, replay. Usuários, sessões, catálogo e feedbacks são os mesmos nas duas.
"""
import contextvars, csv, io, json, os
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel

from backend.seguranca import conferir, hash_token, novo_token
from backend.fontes import FONTES, PADRAO, aplicar_esquema, search_path
from backend import feedbacks as fb
from backend import gtfs_rt, ontologia
from backend import publico, fiscalizacao, vazamento
import hmac, importlib.util

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(RAIZ, "web")


def _env():
    arq = os.path.join(RAIZ, ".env")
    if os.path.exists(arq):
        for l in open(arq, encoding="utf-8"):
            if "=" in l and not l.lstrip().startswith("#"):
                k, v = l.strip().split("=", 1)
                os.environ.setdefault(k, v)
    return os.environ["DATABASE_URL"]


pool = ConnectionPool(_env(), min_size=1, max_size=6, kwargs={"row_factory": dict_row}, open=True)
app = FastAPI(title="Monitor Colaborativo", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(GZipMiddleware, minimum_size=2000)

with pool.connection() as _c:
    aplicar_esquema(_c)                           # idempotente; o catálogo e os dados vêm do pipeline

FONTE = contextvars.ContextVar("fonte", default=PADRAO)


@contextmanager
def conexao():
    """Conexão do pool já no schema da fonte da requisição."""
    with pool.connection() as c:
        c.execute("SELECT set_config('search_path', %s, false)", (search_path(FONTE.get()),))
        yield c

COOKIE = "mc_sessao"
SESSAO_HORAS = 12
LIVRES = {"/login", "/login.html", "/api/login", "/api/saude", "/app.css", "/gtfs-rt", "/mcp", "/passageiro"}   # /mcp confere o próprio token
PREFIXOS_LIVRES = ("/fontes/", "/marca/", "/gtfs-rt/", "/passageiro/", "/api/publico/")   # app do passageiro: público, só leitura


def usuario_da_sessao(request: Request):
    tok = request.cookies.get(COOKIE)
    if not tok:
        return None
    r = q("""SELECT u.login, u.nome FROM sessoes s JOIN usuarios u USING (login)
             WHERE s.token_hash = %s AND s.expira_em > now() AND u.ativo""", (hash_token(tok),))
    return r[0] if r else None


@app.middleware("http")
async def exige_login(request: Request, call_next):
    path = request.url.path
    f = request.headers.get("x-fonte") or request.query_params.get("fonte")
    FONTE.set(f if f in FONTES else PADRAO)
    if path.startswith("/api/publico/"):
        FONTE.set("vivo")                                               # app do passageiro: sempre o ao vivo
    if path in LIVRES or path.startswith(PREFIXOS_LIVRES):
        resp = await call_next(request)
        if path.endswith((".js", ".css", ".html")) or path == "/login":
            resp.headers["Cache-Control"] = "no-cache"
        return resp
    u = usuario_da_sessao(request)
    tok = os.environ.get("CONSOLE_TOKEN") or os.environ.get("FEEDBACK_TOKEN", "")   # FEEDBACK_TOKEN: nome antigo
    do_bot = path.startswith("/api/bot/")
    if do_bot:
        u = None                                                        # rotas do bot: só com o token, sempre no ao vivo
        FONTE.set("vivo")
    if not u and (do_bot or (path == "/api/feedbacks" and request.method == "POST")) and tok and \
            hmac.compare_digest(request.headers.get("authorization", ""), "Bearer " + tok):
        u = {"login": "bot", "nome": "Bot WhatsApp"}                    # entrada do bot, sem sessão
    if not u:
        if path.startswith("/api/"):
            return JSONResponse({"detail": "sessão inválida"}, status_code=401)
        return RedirectResponse("/login", status_code=303)
    request.state.usuario = u
    resp = await call_next(request)
    if path.endswith((".js", ".css", ".html")):
        resp.headers["Cache-Control"] = "no-cache"          # revalida a cada carga: deploy novo aparece na hora
    return resp


class Login(BaseModel):
    login: str
    senha: str


@app.post("/api/login")
def entrar(d: Login):
    r = q("SELECT login, nome, senha_hash FROM usuarios WHERE login = %s AND ativo", (d.login.strip().lower(),))
    if not r or not conferir(d.senha, r[0]["senha_hash"]):
        raise HTTPException(401, "credenciais inválidas")
    tok = novo_token()
    with conexao() as c:
        c.execute("DELETE FROM sessoes WHERE expira_em < now()")
        c.execute("INSERT INTO sessoes (token_hash, login, expira_em) VALUES (%s, %s, now() + make_interval(hours => %s))",
                  (hash_token(tok), r[0]["login"], SESSAO_HORAS))
    resp = JSONResponse({"ok": True, "nome": r[0]["nome"]})
    resp.set_cookie(COOKIE, tok, max_age=SESSAO_HORAS * 3600, httponly=True, samesite="lax",
                    secure=os.environ.get("COOKIE_SEGURO", "1") == "1")
    return resp


@app.post("/api/sair")
def sair(request: Request):
    tok = request.cookies.get(COOKIE)
    if tok:
        with conexao() as c:
            c.execute("DELETE FROM sessoes WHERE token_hash = %s", (hash_token(tok),))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE)
    return resp


@app.get("/api/eu")
def eu(request: Request):
    return request.state.usuario

ESTADOS_GESTAO = ["novo", "em_analise", "encaminhado", "resolvido", "descartado"]
TRANSPARENCIA = {
    "replay": [
        {"rotulo": "Replay", "texto": "21/11/2026 · 10h a 11h30"},
        {"rotulo": "GPS", "texto": "SMTR · real"},
        {"rotulo": "Embarques", "texto": "Jaé · real"},
        {"rotulo": "Relatos", "texto": "simulados · só 629"},
        {"rotulo": "Detecção e triagem", "texto": "regras · limiares do histórico e GTFS"},
    ],
    "vivo": [
        {"rotulo": "GPS", "texto": "SMTR · ao vivo · a cada minuto"},
        {"rotulo": "Embarques", "texto": "Jaé · carga no lake · horas de atraso"},
        {"rotulo": "Relatos", "texto": "bot de WhatsApp · conferência no GPS"},
        {"rotulo": "Chuva", "texto": "Alerta Rio · 33 estações · a cada 5 min"},
        {"rotulo": "Detecção e triagem", "texto": "Crivo · regras e limiares do histórico e GTFS"},
    ],
}


def q(sql, params=None):
    with conexao() as c:
        return c.execute(sql, params or ()).fetchall()


def linhas_param(linhas: str):
    xs = [x.strip() for x in (linhas or "").split(",") if x.strip()]
    return xs or [r["linha"] for r in q("SELECT linha FROM linhas")]


def epoch(d):
    return int(d.timestamp()) if d else None


# ---------------------------------------------------------------- leitura
@app.get("/api/meta")
def meta():
    rp = q("SELECT inicio, fim, fonte FROM replay")
    linhas = q("""SELECT l.linha, l.nome, l.cor, l.cor_gtfs, l.consorcio, l.operadoras,
                         (SELECT count(*) FROM veiculos v WHERE v.linha = l.linha) AS veiculos,
                         (SELECT count(*) FROM eventos e WHERE e.linha = l.linha) AS alertas,
                         (SELECT count(*) FROM embarques b WHERE b.linha = l.linha) AS embarques,
                         (SELECT json_agg(json_build_object('shape_id', t.shape_id, 'sentido', t.sentido, 'destino', t.destino,
                                 'comprimento_m', t.comprimento_m) ORDER BY t.sentido) FROM tracados t WHERE t.linha = l.linha) AS tracados
                  FROM linhas l ORDER BY l.linha""")
    tipos = {r["tipo"]: {**r, "responsaveis": [{"id": x, "nome": None} for x in r["responsaveis"]]} for r in q("SELECT * FROM alerta_tipos")}
    resp = {r["id"]: r["nome"] for r in q("SELECT id, nome FROM responsaveis")}
    for t in tipos.values():
        for x in t["responsaveis"]:
            x["nome"] = resp.get(x["id"])
    fontes = {}
    for k, x in FONTES.items():
        r = q(f"SELECT inicio, fim, fonte FROM {x['schema']}.replay")
        fontes[k] = {"rotulo": x["rotulo"], "inicio": epoch(r[0]["inicio"]), "fim": epoch(r[0]["fim"]), "texto": r[0]["fonte"]} if r else None
    return {"replay": {"inicio": epoch(rp[0]["inicio"]), "fim": epoch(rp[0]["fim"]), "fonte": rp[0]["fonte"]} if rp else None,
            "fonte": FONTE.get(), "fontes": fontes,
            "linhas": linhas, "catalogo": {"tipos": tipos, "responsaveis": resp, "estados": ESTADOS_GESTAO},
            "transparencia": TRANSPARENCIA[FONTE.get()]}


@app.get("/api/rede")
def rede(linhas: str = ""):
    ls = linhas_param(linhas)
    feats = q("""SELECT t.linha, t.shape_id, t.sentido, t.destino, t.comprimento_m, l.cor, ST_AsGeoJSON(t.geom, 5)::json AS geom
                 FROM tracados t JOIN linhas l USING (linha) WHERE t.linha = ANY(%s)""", (ls,))
    pontos = q("""SELECT lp.linha, lp.shape_id, lp.seq, lp.stop_id, lp.pct, p.nome, ST_Y(p.geom) AS lat, ST_X(p.geom) AS lon
                  FROM linha_pontos lp JOIN pontos p USING (stop_id) WHERE lp.linha = ANY(%s) ORDER BY lp.linha, lp.shape_id, lp.seq""", (ls,))
    return {"tracados": {"type": "FeatureCollection", "features": [
                {"type": "Feature", "geometry": f.pop("geom"), "properties": f} for f in feats]},
            "pontos": pontos}


@app.get("/api/frota/movimento")
def movimento(linhas: str = ""):
    """Um registro por veículo com arrays alinhados aos minutos da janela. O front anima o replay sem ir ao banco a cada passo."""
    ls = linhas_param(linhas)
    rp = q("SELECT inicio, fim FROM replay")
    if not rp:
        return {"minutos": [], "codigos": {}, "veiculos": [], "viagens": {}, "fora_tracado_m": 300}
    rp = rp[0]
    minutos = list(range(epoch(rp["inicio"]), epoch(rp["fim"]), 60))
    idx = {m: i for i, m in enumerate(minutos)}
    rows = q("""SELECT linha, id_veiculo, extract(epoch FROM minuto)::bigint AS m, estado, sentido, pct, lat, lon, velocidade, id_viagem, shape_id, dist_m
                FROM estado_minuto WHERE linha = ANY(%s) ORDER BY linha, id_veiculo, minuto""", (ls,))
    COD = {"em_viagem": "v", "sem_tracado": "t", "garagem": "g", "sem_sinal": "s", "fora": "f"}
    veics = {}
    n = len(minutos)
    for r in rows:
        k = (r["linha"], r["id_veiculo"])
        v = veics.get(k)
        if v is None:
            v = veics[k] = {"linha": r["linha"], "id": r["id_veiculo"], "estado": ["f"] * n, "sentido": [None] * n, "pct": [None] * n,
                            "lat": [None] * n, "lon": [None] * n, "vel": [None] * n, "viagem": [None] * n, "dist": [None] * n}
        i = idx.get(r["m"])
        if i is None:
            continue
        v["estado"][i] = COD[r["estado"]]
        v["sentido"][i] = r["sentido"]
        v["pct"][i] = round(r["pct"], 4) if r["pct"] is not None else None
        v["lat"][i] = round(r["lat"], 5) if r["lat"] is not None else None
        v["lon"][i] = round(r["lon"], 5) if r["lon"] is not None else None
        v["vel"][i] = r["velocidade"]
        v["viagem"][i] = r["id_viagem"]
        v["dist"][i] = r["dist_m"]
    for v in veics.values():
        v["estado"] = "".join(v["estado"])
    viagens = {r["id_viagem"]: {"embarques": r["embarques"], "inicio": r["inicio"], "minutos": r["minutos"], "situacao": r["situacao"]}
               for r in q("""SELECT id_viagem, embarques, extract(epoch FROM inicio)::bigint AS inicio, minutos, situacao
                             FROM viagens WHERE linha = ANY(%s)""", (ls,))}
    return {"minutos": minutos, "codigos": {v: k for k, v in COD.items()}, "veiculos": list(veics.values()), "viagens": viagens,
            "fora_tracado_m": 300}


@app.get("/api/frota/veiculos")
def frota_veiculos(linhas: str = ""):
    ls = linhas_param(linhas)
    return q("""SELECT v.*, (SELECT count(*) FROM viagens g WHERE g.linha = v.linha AND g.id_veiculo = v.id_veiculo AND g.situacao <> 'fragmento') AS viagens,
                       (SELECT coalesce(json_agg(json_build_object('id', e.id_evento, 't', extract(epoch FROM e.detectado_em)::bigint, 'tipo', e.tipo)
                                 ORDER BY e.detectado_em), '[]')
                          FROM eventos e WHERE e.linha = v.linha AND v.id_veiculo = ANY(e.veiculos)) AS alertas
                FROM veiculos v WHERE v.linha = ANY(%s) ORDER BY v.linha, v.id_veiculo""", (ls,))


@app.get("/api/frota/veiculo/{linha}/{id_veiculo}")
def frota_veiculo(linha: str, id_veiculo: str):
    v = q("SELECT * FROM veiculos WHERE linha = %s AND id_veiculo = %s", (linha, id_veiculo))
    if not v:
        raise HTTPException(404, "veículo não encontrado")
    viagens = q("""SELECT id_viagem, shape_id, sentido, destino, extract(epoch FROM inicio)::bigint AS inicio, extract(epoch FROM fim)::bigint AS fim,
                          minutos, inicio_pct, fim_pct, situacao, pontos_atendidos, km, velocidade_kmh, embarques
                   FROM viagens WHERE linha = %s AND id_veiculo = %s ORDER BY inicio""", (linha, id_veiculo))
    emb = q("""SELECT extract(epoch FROM t)::bigint AS t, id_viagem, tipo_usuario FROM embarques
               WHERE linha = %s AND id_veiculo = %s ORDER BY t""", (linha, id_veiculo))
    alertas = q("""SELECT e.id_evento, e.tipo, extract(epoch FROM e.detectado_em)::bigint AS detectado_em, e.descricao, tr.prioridade
                   FROM eventos e JOIN triagem tr USING (id_evento) WHERE e.linha = %s AND %s = ANY(e.veiculos) ORDER BY e.detectado_em""",
                (linha, id_veiculo))
    return {"veiculo": v[0], "viagens": viagens, "embarques": emb, "alertas": alertas}


SQL_ALERTAS = """
SELECT e.id_evento, e.linha, e.tipo, extract(epoch FROM e.detectado_em)::bigint AS detectado_em, e.id_veiculo, e.stop_id,
       p.nome AS ponto, e.descricao, e.evidencia, e.confianca, e.modelo_detector, e.destino, e.sentido,
       ST_Y(e.geom) AS lat, ST_X(e.geom) AS lon, e.veiculos, e.metricas, e.dado_sensivel, e.contexto,
       to_jsonb(tr) - 'id_evento' AS triagem, e.reincidente_de,
       CASE WHEN e.reincidente_de IS NULL THEN NULL ELSE (SELECT to_jsonb(a) FROM (
         SELECT (SELECT extract(epoch FROM x.detectado_em)::bigint FROM alerta_episodios x
                 WHERE x.linha = e.linha AND x.id = substr(e.reincidente_de, length(e.linha) + 2)) AS detectado_em,
                g.estado, g.operador, extract(epoch FROM g.quando)::bigint AS quando
         FROM (SELECT 1) u LEFT JOIN LATERAL (SELECT estado, operador, quando FROM gestao_alertas g
                 WHERE g.id_evento = e.reincidente_de ORDER BY g.id DESC LIMIT 1) g ON true) a) END AS anterior,
       (SELECT count(*) FROM relatos r WHERE r.id_evento = e.id_evento) AS n_relatos,
       (SELECT to_jsonb(g) FROM (SELECT estado, responsavel, acao, nota, operador, extract(epoch FROM quando)::bigint AS quando
                                 FROM gestao_alertas g WHERE g.id_evento = e.id_evento ORDER BY g.id DESC LIMIT 1) g) AS gestao,
       (SELECT extract(epoch FROM min(quando))::bigint FROM gestao_alertas g WHERE g.id_evento = e.id_evento) AS primeira_acao,
       (SELECT to_jsonb(d) FROM (SELECT decisao_humana, operador, extract(epoch FROM decidido_em)::bigint AS decidido_em, texto_final,
                                        nivel_comunicacao
                                 FROM decisoes d WHERE d.id_evento = e.id_evento) d) AS decisao,
       (SELECT to_jsonb(x) FROM (SELECT x.canal, x.enviados, extract(epoch FROM x.entregue_em)::bigint AS entregue_em
                                 FROM entregas_aviso x JOIN decisoes d USING (id_evento)
                                 WHERE x.id_evento = e.id_evento AND x.publicado_em = d.gravado_em) x) AS entrega
FROM eventos e JOIN triagem tr USING (id_evento) LEFT JOIN pontos p ON p.stop_id = e.stop_id
"""


@app.get("/api/alertas")
def alertas(linhas: str = ""):
    ls = linhas_param(linhas)
    return q(SQL_ALERTAS + " WHERE e.linha = ANY(%s) ORDER BY e.detectado_em", (ls,))


@app.get("/api/alertas/{id_evento}")
def alerta(id_evento: str):
    a = q(SQL_ALERTAS + " WHERE e.id_evento = %s", (id_evento,))
    if not a:
        raise HTTPException(404, "alerta não encontrado")
    a = a[0]
    a["relatos"] = q("""SELECT id_relato, extract(epoch FROM recebido_em)::bigint AS recebido_em, canal, contato, texto, extraido,
                               conferencia, nota, resposta, dado_sensivel, ST_Y(geom) AS lat, ST_X(geom) AS lon
                        FROM relatos WHERE id_evento = %s ORDER BY recebido_em""", (id_evento,))
    a["historico"] = q("""SELECT estado, responsavel, acao, nota, operador, extract(epoch FROM quando)::bigint AS quando
                          FROM gestao_alertas WHERE id_evento = %s ORDER BY id""", (id_evento,))
    rel = a["triagem"].get("relacionados") or []
    a["relacionados"] = q("""SELECT e.id_evento, e.tipo, e.descricao, extract(epoch FROM e.detectado_em)::bigint AS detectado_em, tr.prioridade
                             FROM eventos e JOIN triagem tr USING (id_evento) WHERE e.id_evento = ANY(%s)""", (rel,)) if rel else []
    if a["tipo"] == "lotacao":
        a["embarques_contexto"] = q("""SELECT (extract(epoch FROM date_trunc('minute', b.t))::bigint / 900) * 900 AS faixa, g.sentido, count(*) AS n
                                       FROM embarques b LEFT JOIN viagens g ON g.id_viagem = b.id_viagem
                                       WHERE b.linha = %s GROUP BY 1, 2 ORDER BY 1, 2""", (a["linha"],))
    return a


# ---------------------------------------------------------------- feedback do cidadão
@app.get("/api/feedbacks")
def feedbacks(linhas: str = ""):
    ls = [x.strip() for x in linhas.split(",") if x.strip()]
    return q("""SELECT id, origem, extract(epoch FROM ts)::bigint AS ts, ponto_id, ponto_nome, linha, onibus, destino, tipo, lotacao,
                       seguranca, ar_condicionado, relato_livre, tags, localizacao_confirmada, confianca, qualificado, pontos,
                       fonte, atraso_min, contato, ST_Y(geom) AS lat, ST_X(geom) AS lon, interpretacao
                FROM feedbacks WHERE (%s::text[] = '{}' OR linha = ANY(%s)) ORDER BY ts""", (ls, ls))


@app.post("/api/feedbacks")
async def receber_feedbacks(request: Request):
    """Entrada do bot de WhatsApp: um registro ou uma lista, no formato combinado. Header Authorization: Bearer <CONSOLE_TOKEN>."""
    corpo = await request.json()
    regs = corpo if isinstance(corpo, list) else [corpo]
    for i, d in enumerate(regs):
        erro = fb.validar(d)
        if erro:
            raise HTTPException(400, f"registro {i}: {erro}")
    with conexao() as c, c.transaction(), c.cursor() as cur:
        for d in regs:
            fb.gravar(cur, d, "whatsapp")
    return {"ok": True, "gravados": len(regs)}


# ---------------------------------------------------------------- bot de WhatsApp (Valeu): previsão e avisos, sempre ao vivo
VEL_PADRAO_KMH = 15.0


@app.get("/api/bot/previsao")
def bot_previsao(ponto: str, linha: str, veiculo: str = ""):
    """Próximos ônibus da linha a caminho do ponto, pelo GPS ao vivo. Com `veiculo`, diz também o estado dele:
    a_caminho, passou (cruzou o ponto), saiu (deixou o traçado ou inverteu o sentido antes do ponto) ou sem_sinal.
    Previsão = distância pelo traçado / velocidade média das viagens recentes da linha, descontada a idade do dado."""
    with conexao() as c:
        alvo = c.execute("""SELECT lp.shape_id, min(lp.pct) AS pct, t.comprimento_m, t.destino, t.sentido
                            FROM linha_pontos lp JOIN tracados t USING (shape_id)
                            WHERE lp.linha = %s AND lp.stop_id = %s AND lp.pct IS NOT NULL
                            GROUP BY lp.shape_id, t.comprimento_m, t.destino, t.sentido""", (linha, ponto)).fetchall()
        if not alvo:
            raise HTTPException(404, "ponto fora da linha")
        # idade do dado = último minuto carregado da linha (madrugada sem ônibus continua sendo dado em dia)
        ult = c.execute("SELECT max(minuto) AS m FROM estado_minuto WHERE linha = %s", (linha,)).fetchone()["m"]
        if not ult:
            return {"dado_de": None, "proximos": [], "veiculo": None}
        vel = c.execute("""SELECT avg(velocidade_kmh) AS v FROM viagens
                           WHERE linha = %s AND velocidade_kmh BETWEEN 5 AND 45 AND fim > %s - interval '90 min'""",
                        (linha, ult)).fetchone()["v"] or VEL_PADRAO_KMH
        vel = min(30.0, max(8.0, float(vel)))
        regs = c.execute("""SELECT id_veiculo, minuto, estado, shape_id, pct FROM estado_minuto
                            WHERE linha = %s AND minuto > %s - interval '15 min' ORDER BY id_veiculo, minuto""", (linha, ult)).fetchall()
    idade_min = max(0.0, (datetime.now(timezone.utc) - ult).total_seconds() / 60)
    por_shape = {a["shape_id"]: a for a in alvo}
    trilhas = {}
    for r in regs:
        trilhas.setdefault(r["id_veiculo"], []).append(r)
    proximos, do_veiculo = [], None
    for vid, tr in trilhas.items():
        u = tr[-1]
        recente = (ult - u["minuto"]).total_seconds() <= 180 and u["estado"] != "sem_sinal"
        a = por_shape.get(u["shape_id"]) if recente and u["estado"] == "em_viagem" and u["pct"] is not None else None
        item = None
        if a:
            falta = (a["pct"] - u["pct"]) * a["comprimento_m"]
            # mesmos minutos no mesmo traçado: quem anda para trás no traçado está no sentido contrário (não vem para o ponto)
            antes = [x for x in tr[-5:-1] if x["shape_id"] == u["shape_id"] and x["pct"] is not None]
            recuando = bool(antes) and (u["pct"] - antes[0]["pct"]) * a["comprimento_m"] < -60
            if falta > 40 and not recuando:
                item = {"id_veiculo": vid, "dist_m": round(falta), "destino": a["destino"], "sentido": a["sentido"],
                        "eta_min": max(0, round(falta / (vel * 1000 / 60) - idade_min))}
                proximos.append(item)
        if veiculo and vid == veiculo:
            if item:
                do_veiculo = {"id_veiculo": vid, "estado": "a_caminho", "dist_m": item["dist_m"], "eta_min": item["eta_min"]}
                continue
            # passou = cruzou o ponto para a frente em algum traçado que atende o ponto (antes abaixo, depois acima)
            cruzou = False
            for sh, al in por_shape.items():
                xs = [x for x in tr if x["shape_id"] == sh and x["estado"] == "em_viagem" and x["pct"] is not None]
                abaixo = [x["minuto"] for x in xs if (al["pct"] - x["pct"]) * al["comprimento_m"] > 40]
                acima = [x["minuto"] for x in xs if (al["pct"] - x["pct"]) * al["comprimento_m"] <= 40]
                cruzou = cruzou or bool(abaixo and acima and min(abaixo) < max(acima))
            do_veiculo = {"id_veiculo": vid, "estado": "passou" if cruzou else ("sem_sinal" if not recente else "saiu")}
    if veiculo and not do_veiculo:
        do_veiculo = {"id_veiculo": veiculo, "estado": "sem_sinal"}
    proximos.sort(key=lambda x: x["dist_m"])
    return {"dado_de": epoch(ult), "idade_min": round(idade_min, 1), "velocidade_kmh": round(vel, 1),
            "proximos": proximos[:3], "veiculo": do_veiculo}


@app.get("/api/bot/avisos")
def bot_avisos(desde: int = 0):
    """Avisos ao público publicados pelo operador desde `desde` (epoch), com quem relatou e os pontos do sentido
    afetado (vazio = linha inteira): o bot entrega no WhatsApp a quem relatou e a quem espera num desses pontos."""
    return q("""SELECT d.id_evento, e.linha, e.tipo, e.sentido, e.destino, e.stop_id, p.nome AS ponto, d.texto_final AS texto,
                       extract(epoch FROM d.gravado_em)::bigint AS publicado_em,
                       COALESCE((SELECT array_agg(DISTINCT r.contato) FROM relatos r
                                 WHERE r.id_evento = e.id_evento AND r.contato <> ''), '{}') AS contatos,
                       COALESCE((SELECT array_agg(DISTINCT lp.stop_id) FROM linha_pontos lp JOIN tracados t USING (shape_id)
                                 WHERE lp.linha = e.linha AND t.sentido = e.sentido), '{}') AS pontos
                FROM decisoes d JOIN eventos e USING (id_evento) LEFT JOIN pontos p ON p.stop_id = e.stop_id
                WHERE d.texto_final IS NOT NULL AND d.decisao_humana IN ('aceitou', 'ajustou')
                  AND coalesce(d.nivel_comunicacao, 'ativa') = 'ativa'        -- genérica fica só no feed público (GTFS-Realtime)
                  AND d.gravado_em > to_timestamp(%s) AND d.gravado_em > now() - interval '30 min'
                  AND NOT EXISTS (SELECT 1 FROM entregas_aviso x WHERE x.id_evento = d.id_evento AND x.publicado_em = d.gravado_em)
                ORDER BY d.gravado_em""", (desde,))


class Entrega(BaseModel):
    id_evento: str
    enviados: int
    canal: Optional[str] = "whatsapp"


@app.post("/api/bot/avisos/entrega")
def bot_entrega(x: Entrega):
    """O bot confirma a quantas pessoas o aviso chegou. Aparece no detalhe do alerta."""
    with conexao() as c:
        d = c.execute("SELECT gravado_em FROM decisoes WHERE id_evento = %s", (x.id_evento,)).fetchone()
        if not d:
            raise HTTPException(404, "aviso não encontrado")
        c.execute("""INSERT INTO entregas_aviso (id_evento, publicado_em, canal, enviados) VALUES (%s, %s, %s, %s)
                     ON CONFLICT (id_evento) DO UPDATE SET publicado_em = EXCLUDED.publicado_em, canal = EXCLUDED.canal,
                       enviados = EXCLUDED.enviados, entregue_em = now()""", (x.id_evento, d["gravado_em"], x.canal, max(0, x.enviados)))
    return {"ok": True}


# ---------------------------------------------------------------- escrita
class Lote(BaseModel):
    ids: list[str]
    estado: str
    responsavel: Optional[str] = ""
    acao: Optional[str] = ""
    nota: Optional[str] = ""
    quando: Optional[int] = None          # epoch do relógio do replay


@app.post("/api/alertas/lote")
def alertas_lote(d: Lote, request: Request):
    operador = request.state.usuario["nome"]
    if not d.ids:
        raise HTTPException(400, "nenhum alerta")
    if d.estado not in ESTADOS_GESTAO:
        raise HTTPException(400, f"estado deve ser um de {ESTADOS_GESTAO}")
    with conexao() as c:
        tipos = {r["id_evento"]: r for r in c.execute(
            "SELECT e.id_evento, e.tipo, t.acoes FROM eventos e JOIN alerta_tipos t USING (tipo) WHERE e.id_evento = ANY(%s)", (d.ids,)).fetchall()}
        if len(tipos) != len(set(d.ids)):
            raise HTTPException(400, "alerta desconhecido")
        if d.responsavel and not c.execute("SELECT 1 FROM responsaveis WHERE id = %s", (d.responsavel,)).fetchone():
            raise HTTPException(400, "responsável desconhecido")
        for i in d.ids:
            if d.acao and d.acao not in {a["id"] for a in tipos[i]["acoes"]}:
                raise HTTPException(400, f"a ação {d.acao} não existe para o tipo {tipos[i]['tipo']}")
        quando = datetime.fromtimestamp(d.quando, timezone.utc) if d.quando else datetime.now(timezone.utc)
        with c.transaction():
            for i in d.ids:
                c.execute("""INSERT INTO gestao_alertas (id_evento, tipo, estado, responsavel, acao, nota, operador, quando)
                             VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                          (i, tipos[i]["tipo"], d.estado, d.responsavel or None, d.acao or None, d.nota or None, operador, quando))
    return {"ok": True, "gravados": len(d.ids)}


class Decisao(BaseModel):
    id_evento: str
    decisao_humana: Optional[str] = None
    decidido_em: Optional[int] = None
    texto_final: Optional[str] = ""
    nivel_comunicacao: Optional[str] = None     # generica (feed público) | ativa (feed e WhatsApp); vazio = o nível sugerido


@app.post("/api/decisoes")
def decisoes(d: Decisao, request: Request):
    operador = request.state.usuario["nome"]
    with conexao() as c:
        r = c.execute("""SELECT t.aviso_publico, tr.nivel_comunicacao FROM eventos e JOIN alerta_tipos t USING (tipo)
                         JOIN triagem tr USING (id_evento) WHERE e.id_evento = %s""", (d.id_evento,)).fetchone()
        if not r:
            raise HTTPException(400, "alerta sem triagem")
        if d.decisao_humana is None:
            c.execute("DELETE FROM decisoes WHERE id_evento = %s", (d.id_evento,))
            return {"ok": True, "desfeito": True}
        if d.decisao_humana not in ("aceitou", "ajustou", "rejeitou"):
            raise HTTPException(400, "decisao_humana deve ser aceitou, ajustou ou rejeitou")
        if d.texto_final and r["aviso_publico"] == "proibido":
            raise HTTPException(400, "aviso público vedado para o tipo")
        if d.nivel_comunicacao not in (None, "", "generica", "ativa"):
            raise HTTPException(400, "nivel_comunicacao deve ser generica ou ativa")
        # nível aprovado: o escolhido pelo operador; sem escolha, o sugerido (ativa quando a triagem não sugeriu aviso)
        nivel = None
        if d.texto_final and d.decisao_humana != "rejeitou":
            nivel = d.nivel_comunicacao or (r["nivel_comunicacao"] if r["nivel_comunicacao"] in ("generica", "ativa") else "ativa")
        quando = datetime.fromtimestamp(d.decidido_em, timezone.utc) if d.decidido_em else datetime.now(timezone.utc)
        c.execute("""INSERT INTO decisoes (id_evento, decisao_humana, operador, decidido_em, texto_final, nivel_comunicacao)
                     VALUES (%s,%s,%s,%s,%s,%s)
                     ON CONFLICT (id_evento) DO UPDATE SET decisao_humana = EXCLUDED.decisao_humana, operador = EXCLUDED.operador,
                       decidido_em = EXCLUDED.decidido_em, texto_final = EXCLUDED.texto_final,
                       nivel_comunicacao = EXCLUDED.nivel_comunicacao, gravado_em = now()""",
                  (d.id_evento, d.decisao_humana, operador, quando, d.texto_final or None, nivel))
    return {"ok": True}


@app.post("/api/limpar")
def limpar():
    with conexao() as c:
        c.execute("DELETE FROM decisoes")
        c.execute("DELETE FROM gestao_alertas")
    return {"ok": True}


# ---------------------------------------------------------------- exportação (formato da trilha)
def _csv(rows, colunas, nome):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=colunas, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    return Response(buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{nome}"'})


ISO = "YYYY-MM-DD\"T\"HH24:MI:SS\"Z\""


@app.get("/api/export/eventos.csv")
def export_eventos():
    rows = q(f"""SELECT id_evento, to_char(detectado_em AT TIME ZONE 'UTC', '{ISO}') AS detectado_em, tipo, linha AS servico,
                        id_veiculo, stop_id, descricao, evidencia, confianca, modelo_detector FROM eventos ORDER BY detectado_em""")
    return _csv(rows, ["id_evento", "detectado_em", "tipo", "servico", "id_veiculo", "stop_id", "descricao", "evidencia",
                       "confianca", "modelo_detector"], "eventos.csv")


@app.get("/api/export/decisoes.csv")
def export_decisoes():
    rows = q(f"""SELECT d.id_evento, to_char(t.avaliado_em AT TIME ZONE 'UTC', '{ISO}') AS avaliado_em, t.modelo_triagem, t.confianca_triagem,
                        t.recomendacao, t.texto_sugerido, t.justificativa, d.decisao_humana, d.operador,
                        to_char(d.decidido_em AT TIME ZONE 'UTC', '{ISO}') AS decidido_em, d.texto_final,
                        t.nivel_comunicacao AS nivel_sugerido, d.nivel_comunicacao AS nivel_aprovado
                 FROM decisoes d JOIN triagem t USING (id_evento) ORDER BY d.id_evento""")
    return _csv(rows, ["id_evento", "avaliado_em", "modelo_triagem", "confianca_triagem", "recomendacao", "texto_sugerido",
                       "justificativa", "decisao_humana", "operador", "decidido_em", "texto_final", "nivel_sugerido",
                       "nivel_aprovado"], "decisoes.csv")


@app.get("/api/export/gestao.csv")
def export_gestao():
    rows = q(f"""SELECT id_evento, tipo, estado, responsavel, acao, nota, operador,
                        to_char(quando AT TIME ZONE 'UTC', '{ISO}') AS quando FROM gestao_alertas ORDER BY id""")
    return _csv(rows, ["id_evento", "tipo", "estado", "responsavel", "acao", "nota", "operador", "quando"], "gestao_alertas.csv")


@app.get("/api/saude")
def saude():
    return {"ok": True, "banco": q("SELECT now() AS agora")[0]["agora"].isoformat()}


# ---------------------------------------------------------------- Crivo, ontologia e GTFS-Realtime
def _registro_crivo():
    spec = importlib.util.spec_from_file_location("crivo", os.path.join(RAIZ, "pipeline", "crivo.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


CRIVO = _registro_crivo()
resumo_feeds = gtfs_rt.montar(app, pool)
ontologia.montar(app, pool)


@app.get("/api/crivo")
def api_crivo():
    """O motor por dentro: camadas com a última leitura, regras com a natureza e quantos alertas da fonte cada uma gerou,
    feeds GTFS-Realtime e a chuva agora."""
    ult = q("""SELECT (SELECT extract(epoch FROM max(minuto))::bigint FROM vivo.estado_minuto WHERE estado IN ('em_viagem','sem_tracado','garagem')) AS gps,
                      (SELECT extract(epoch FROM max(carregado_em))::bigint FROM vivo.linhas) AS gtfs,
                      (SELECT extract(epoch FROM max(t))::bigint FROM vivo.embarques) AS jae,
                      (SELECT extract(epoch FROM max(ts))::bigint FROM feedbacks WHERE origem = 'whatsapp') AS relatos,
                      (SELECT extract(epoch FROM max(lido_em))::bigint FROM contexto_chuva) AS chuva,
                      (SELECT extract(epoch FROM max(gravado_em))::bigint FROM vivo.decisoes) AS decisoes""")[0]
    camadas = [{**c, "grupo_nome": CRIVO.GRUPOS.get(c["grupo"], c["grupo"]), "ultima": ult.get(c["id"])}
               for c in q("SELECT * FROM crivo_camadas ORDER BY ordem")]
    usos = {}
    for r in q("SELECT modelo_detector AS m, count(*) AS n FROM eventos GROUP BY 1 UNION ALL SELECT modelo_triagem, count(*) FROM triagem GROUP BY 1"):
        for k in CRIVO.regras_do_modelo(r["m"]):
            usos[k] = usos.get(k, 0) + r["n"]
    for chave, regra in (("retro", "retro-decisoes-v1"), ("llm", "parecer-llm-v1")):
        usos[regra] = q("SELECT count(*) AS n FROM triagem WHERE parecer ? %s", (chave,))[0]["n"]
    usos["comunicacao-v1"] = q("SELECT count(*) AS n FROM triagem WHERE nivel_comunicacao IN ('generica','ativa')")[0]["n"]
    usos["contexto-chuva-v1"] = q("""SELECT count(*) AS n FROM eventos
                                     WHERE tipo = 'chuva' OR contexto->'chuva'->>'nivel' IN ('moderada','forte','muito_forte')""")[0]["n"]
    regras = [{**r, "etapa_nome": CRIVO.ETAPAS.get(r["etapa"], r["etapa"]), "alertas": usos.get(r["id"])}
              for r in q("SELECT * FROM crivo_regras ORDER BY ordem")]
    chuva = q("""SELECT estacao, extract(epoch FROM lido_em)::bigint AS lido_em, ST_Y(geom) AS lat, ST_X(geom) AS lon, m15, h01, h24,
                        round(greatest(h01, 4 * m15)::numeric, 1)::float AS mm_h
                 FROM contexto_chuva WHERE lido_em = (SELECT max(lido_em) FROM contexto_chuva) ORDER BY greatest(h01, 4 * m15) DESC, h24 DESC""")
    dec = q("SELECT count(*) AS n, count(*) FILTER (WHERE decisao_humana = 'aceitou') AS mantidas FROM decisoes")[0]
    return {"nome": CRIVO.NOME, "lema": CRIVO.LEMA, "camadas": camadas, "regras": regras, "feeds": resumo_feeds(), "chuva": chuva,
            "decisoes": dec, "agentes": {"mcp": bool(os.environ.get("MCP_TOKEN")), "url": "/mcp", "entidades": len(ontologia.ENTIDADES)}}


publico.configurar(conexao)
fiscalizacao.configurar(conexao)
vazamento.configurar(conexao)
app.include_router(publico.router)
app.include_router(fiscalizacao.router)
app.include_router(vazamento.router)


# ---------------------------------------------------------------- front
@app.get("/login")
def pagina_login():
    return FileResponse(os.path.join(WEB, "login.html"), headers={"Cache-Control": "no-cache"})


@app.get("/passageiro")
def passageiro_sem_barra():
    return RedirectResponse("/passageiro/", status_code=308)


@app.get("/passageiro/")
def passageiro():
    return FileResponse(os.path.join(WEB, "passageiro", "index.html"), headers={"Cache-Control": "no-cache"})


@app.get("/")
def index():
    return FileResponse(os.path.join(WEB, "index.html"), headers={"Cache-Control": "no-cache"})


app.mount("/", StaticFiles(directory=WEB), name="web")
