"""Ontologia da operação de ônibus e a porta dos agentes.

A ontologia dá nome às coisas da operação (linha, viagem, alerta, decisão) e diz como elas se ligam, por processo.
Cada entidade é uma visão do schema `ontologia` do Postgres (esquema_ontologia.sql): quem consulta não precisa saber
em que tabela, fonte ou schema o dado mora. As colunas de cada entidade são lidas do banco, não repetidas aqui.

Três saídas:
  GET  /api/ontologia     a ontologia em JSON, para a tela (sessão do console)
  POST /mcp               servidor MCP (JSON-RPC sobre HTTP, sem estado) para agentes, com Authorization: Bearer <MCP_TOKEN>
                          ferramentas: ontologia (descreve entidades, relações e colunas) e consultar (SELECT só de leitura)
  python backend/ontologia.py preparar    cria uma vez o papel de leitura (precisa de DATABASE_ADMIN_URL)

Segurança da consulta: uma instrução SELECT por vez, em transação só de leitura, com o papel mobilidade_leitura (só
enxerga o schema ontologia), tempo máximo de 8 s e limite de linhas. Sem MCP_TOKEN no ambiente, /mcp responde 404.
"""
import hmac, json, os, re

PAPEL = "mobilidade_leitura"
LIMITE, LIMITE_MAX, TEMPO = 200, 1000, "8s"

PROCESSOS = {
    "planejamento": {"nome": "Planejamento", "descricao": "O serviço programado: linhas, traçados e pontos do GTFS."},
    "operacao": {"nome": "Operação", "descricao": "O serviço realizado: veículos, posições minuto a minuto e viagens."},
    "demanda": {"nome": "Demanda", "descricao": "Quem embarcou: transações do Jaé ligadas à viagem."},
    "escuta": {"nome": "Escuta", "descricao": "O que o cidadão contou pelo WhatsApp e o que o GPS confirmou."},
    "contexto": {"nome": "Contexto", "descricao": "O que acontece na cidade em volta da frota: chuva."},
    "alerta": {"nome": "Alerta", "descricao": "O que o Crivo detectou e como a triagem avaliou."},
    "resposta": {"nome": "Resposta", "descricao": "O que o operador decidiu, avisou e encaminhou."},
    "motor": {"nome": "Motor", "descricao": "O Crivo por dentro: camadas de dado, regras e saúde da coleta."},
}

# relações: (verbo, entidade de destino, colunas que ligam)
ENTIDADES = {
    "linha": {"nome": "Linha", "processo": "planejamento", "chave": "linha",
              "descricao": "Serviço de ônibus, pelo número que o passageiro conhece (629). route_id é a chave do GTFS.",
              "relacoes": [("tem", "tracado", "linha"), ("tem", "veiculo", "linha"), ("tem", "alerta", "linha")]},
    "tracado": {"nome": "Traçado", "processo": "planejamento", "chave": "shape_id",
                "descricao": "Caminho de um sentido da linha (ida, volta ou circular), com destino e comprimento.",
                "relacoes": [("pertence a", "linha", "linha"), ("passa por", "ponto_da_linha", "shape_id")]},
    "ponto": {"nome": "Ponto", "processo": "planejamento", "chave": "stop_id", "descricao": "Ponto de parada, com nome e posição.",
              "relacoes": [("está em", "ponto_da_linha", "stop_id")]},
    "ponto_da_linha": {"nome": "Ponto da linha", "processo": "planejamento", "chave": "linha, shape_id, ordem",
                       "descricao": "Ordem dos pontos em cada traçado e a posição de cada um no caminho (0 a 1).",
                       "relacoes": [("é um", "ponto", "stop_id"), ("pertence a", "tracado", "shape_id")]},
    "veiculo": {"nome": "Veículo", "processo": "operacao", "chave": "linha, id_veiculo",
                "descricao": "Ônibus visto na linha na janela atual (3 h), com tempo em cada estado, km e embarques.",
                "relacoes": [("opera", "linha", "linha"), ("faz", "viagem", "linha, id_veiculo"), ("tem", "posicao", "linha, id_veiculo")]},
    "posicao": {"nome": "Posição", "processo": "operacao", "chave": "linha, id_veiculo, minuto",
                "descricao": "Estado de cada ônibus em cada minuto da janela atual: em_viagem, sem_tracado, garagem ou sem_sinal.",
                "relacoes": [("é de", "veiculo", "linha, id_veiculo"), ("faz parte de", "viagem", "id_viagem")]},
    "posicao_historico": {"nome": "Posição (acumulado)", "processo": "operacao", "chave": "linha, id_veiculo, minuto",
                          "descricao": "Todas as posições desde o início da coleta ao vivo, 10 min depois de cada minuto.",
                          "relacoes": [("é de", "linha", "linha")]},
    "viagem": {"nome": "Viagem", "processo": "operacao", "chave": "id_viagem",
               "descricao": "Viagem realizada na janela atual: veículo, traçado, início, fim, km, velocidade e situação (completa, parcial, fragmento).",
               "relacoes": [("é de", "veiculo", "linha, id_veiculo"), ("segue", "tracado", "shape_id"), ("recebe", "embarque", "id_viagem")]},
    "viagem_historico": {"nome": "Viagem (acumulado)", "processo": "operacao", "chave": "linha, id_veiculo, inicio",
                         "descricao": "Todas as viagens realizadas desde o início da coleta ao vivo.",
                         "relacoes": [("é de", "linha", "linha"), ("segue", "tracado", "shape_id")]},
    "embarque": {"nome": "Embarque", "processo": "demanda", "chave": "linha, id_veiculo, momento",
                 "descricao": "Validação do Jaé (só entrada, sem saída), ligada à viagem. Chega com horas de atraso.",
                 "relacoes": [("acontece em", "viagem", "id_viagem"), ("é em", "veiculo", "linha, id_veiculo")]},
    "relato": {"nome": "Relato", "processo": "escuta", "chave": "id",
               "descricao": "Mensagem do cidadão já estruturada pelo bot: checkin a bordo, atraso, não parou ou desistência. Sem contato.",
               "relacoes": [("fala de", "linha", "linha"), ("fala de", "veiculo", "linha, id_veiculo"), ("é em", "ponto", "stop_id")]},
    "relato_conferido": {"nome": "Relato conferido", "processo": "escuta", "chave": "id_relato",
                         "descricao": "Relato que passou pelo Crivo: o que foi extraído, se o GPS confirmou e a que alerta se ligou.",
                         "relacoes": [("reforça", "alerta_historico", "id_alerta"), ("fala de", "linha", "linha")]},
    "leitura_chuva": {"nome": "Leitura de chuva", "processo": "contexto", "chave": "estacao, lido_em",
                      "descricao": "Chuva acumulada em cada pluviômetro do Alerta Rio a cada 5 min, com taxa em mm/h e nível.",
                      "relacoes": [("explica", "alerta", "contexto->'chuva'->>'estacao' = estacao")]},
    "tipo_alerta": {"nome": "Tipo de alerta", "processo": "alerta", "chave": "tipo",
                    "descricao": "Catálogo: categoria, prioridade padrão, prazo, se pode virar aviso público, ações e responsáveis.",
                    "relacoes": [("classifica", "alerta", "tipo")]},
    "alerta": {"nome": "Alerta", "processo": "alerta", "chave": "id_alerta",
               "descricao": "Alerta da janela atual, com detecção, contexto, triagem, situação do tratamento e decisão do operador.",
               "relacoes": [("é de", "linha", "linha"), ("é do tipo", "tipo_alerta", "tipo"), ("envolve", "veiculo", "linha, id_veiculo"),
                            ("ocorre em", "ponto", "stop_id"), ("foi gerado por", "regra", "regra_deteccao"),
                            ("recebe", "decisao", "id_alerta"), ("recebe", "tratamento", "id_alerta")]},
    "alerta_historico": {"nome": "Alerta (acumulado)", "processo": "alerta", "chave": "id_alerta",
                         "descricao": "Todos os alertas desde o início da coleta ao vivo; voltas conta em quantas cargas ele apareceu.",
                         "relacoes": [("é de", "linha", "linha"), ("é do tipo", "tipo_alerta", "tipo"), ("recebe", "decisao", "id_alerta")]},
    "decisao": {"nome": "Decisão", "processo": "resposta", "chave": "id_alerta",
                "descricao": "O operador aceitou, ajustou ou rejeitou a recomendação de aviso; texto publicado e nível de comunicação.",
                "relacoes": [("é sobre", "alerta", "id_alerta"), ("gera", "entrega_aviso", "id_alerta")]},
    "tratamento": {"nome": "Tratamento", "processo": "resposta", "chave": "id",
                   "descricao": "Cada passo do ciclo de vida do alerta: situação, responsável, ação, nota e quem registrou.",
                   "relacoes": [("é sobre", "alerta", "id_alerta"), ("é de", "responsavel", "responsavel = id")]},
    "responsavel": {"nome": "Responsável", "processo": "resposta", "chave": "id",
                    "descricao": "Quem pode receber um alerta: centro de controle, operadora, fiscalização, segurança.", "relacoes": []},
    "entrega_aviso": {"nome": "Entrega do aviso", "processo": "resposta", "chave": "id_alerta",
                      "descricao": "A quantas pessoas o aviso publicado chegou no WhatsApp.", "relacoes": [("é de", "decisao", "id_alerta")]},
    "camada": {"nome": "Camada de dado", "processo": "motor", "chave": "id",
               "descricao": "Fonte de dado que entra no Crivo: origem, cadência, latência e as entidades que alimenta.",
               "relacoes": [("alimenta", "regra", "id = ANY(regra.camadas)")]},
    "regra": {"nome": "Regra", "processo": "motor", "chave": "id",
              "descricao": "Regra do Crivo: etapa, natureza (deterministica ou nao_deterministica), método, camadas que lê e o que produz.",
              "relacoes": [("lê", "camada", "camadas"), ("produz", "tipo_alerta", "produz")]},
    "coleta": {"nome": "Coleta", "processo": "motor", "chave": "linha, minuto",
               "descricao": "O que a API de GPS devolveu em cada minuto de cada linha.", "relacoes": [("é de", "linha", "linha")]},
    "volta": {"nome": "Volta do coletor", "processo": "motor", "chave": "minuto",
              "descricao": "Uma execução do Crivo: duração e linhas com falha.", "relacoes": []},
    "resumo_dia": {"nome": "Resumo do dia", "processo": "motor", "chave": "dia, linha",
                   "descricao": "Por dia (hora do Rio) e linha: minutos coletados, veículos, viagens, km e alertas.",
                   "relacoes": [("é de", "linha", "linha")]},
}

NOTAS = [
    "Tempo em timestamptz (UTC). Hora do Rio: coluna AT TIME ZONE 'America/Sao_Paulo'.",
    "Entidades sem sufixo mostram a janela atual do ao vivo (últimas 3 h, trocada a cada minuto). As com sufixo _historico acumulam desde o início da coleta.",
    "id_veiculo é o número de ordem do ônibus (B27147). sentido é ida, volta ou circular.",
    "posicao.estado: em_viagem, sem_tracado (roda sem informar o traçado), garagem ou sem_sinal.",
    "alerta.contexto traz as camadas de contexto do lugar e da hora, por exemplo contexto->'chuva'->>'nivel'.",
    "alerta.regra_deteccao e alerta.regra_triagem apontam para regra.id (texto com + cita mais de uma regra).",
    "Não há dado pessoal: nenhum contato de cidadão, e texto de relato sensível vem vazio.",
]


def colunas(consulta):
    """Colunas de cada entidade, lidas do banco: {entidade: [{nome, tipo}]}."""
    out = {}
    for r in consulta("""SELECT table_name, column_name, data_type, udt_name FROM information_schema.columns
                         WHERE table_schema = 'ontologia' ORDER BY table_name, ordinal_position"""):
        tipo = r["udt_name"] if r["data_type"] in ("USER-DEFINED", "ARRAY") else r["data_type"]
        out.setdefault(r["table_name"], []).append({"nome": r["column_name"], "tipo": tipo.replace("timestamp with time zone", "timestamptz")})
    return out


def descrever(consulta):
    cols = colunas(consulta)
    return {"processos": [{"id": k, **p, "entidades": [e for e, x in ENTIDADES.items() if x["processo"] == k]} for k, p in PROCESSOS.items()],
            "entidades": {k: {**e, "relacoes": [{"verbo": v, "alvo": a, "via": c} for v, a, c in e["relacoes"]], "colunas": cols.get(k, [])}
                          for k, e in ENTIDADES.items()},
            "notas": NOTAS}


def texto(consulta):
    """A ontologia em texto corrido e compacto, do jeito que um agente lê melhor."""
    d = descrever(consulta)
    ls = ["Ontologia da operação de ônibus do Rio (Monitor Colaborativo). Cada entidade é uma visão do schema ontologia.", ""]
    ls += ["Notas:"] + ["- " + n for n in d["notas"]] + [""]
    for p in d["processos"]:
        ls.append(f"## {p['nome']}: {p['descricao']}")
        for k in p["entidades"]:
            e = d["entidades"][k]
            ls.append(f"ontologia.{k} ({e['nome']}; chave: {e['chave']}): {e['descricao']}")
            ls.append("  colunas: " + ", ".join(f"{c['nome']} {c['tipo']}" for c in e["colunas"]))
            if e["relacoes"]:
                ls.append("  relações: " + "; ".join(f"{r['verbo']} {r['alvo']} ({r['via']})" for r in e["relacoes"]))
        ls.append("")
    return "\n".join(ls)


class ErroConsulta(Exception):
    pass


def consultar(pool, sql, limite=LIMITE):
    """Roda um SELECT só de leitura sobre o schema ontologia. Devolve (colunas, linhas, cortado)."""
    s = (sql or "").strip().rstrip(";").strip()
    if not re.match(r"(?is)^(select|with)\b", s):
        raise ErroConsulta("só consultas SELECT (ou WITH ... SELECT)")
    if ";" in s:
        raise ErroConsulta("uma instrução por vez, sem ponto e vírgula")
    n = max(1, min(int(limite or LIMITE), LIMITE_MAX))
    import psycopg
    with pool.connection() as c:
        try:
            with c.transaction():
                c.execute(f"SET LOCAL ROLE {PAPEL}")
                c.execute("SET LOCAL transaction_read_only = on")
                c.execute(f"SET LOCAL statement_timeout = '{TEMPO}'")
                c.execute("SET LOCAL search_path = ontologia, public")
                cur = c.execute(f"SELECT * FROM ({s}) AS consulta LIMIT {n + 1}")
                nomes = [d.name for d in cur.description]
                linhas = cur.fetchall()
        except psycopg.Error as e:
            raise ErroConsulta(str(e).split("\n")[0][:300])
    return nomes, linhas[:n], len(linhas) > n


# ---------------------------------------------------------------- MCP (JSON-RPC sobre HTTP, sem estado)
VERSOES = ("2025-06-18", "2025-03-26", "2024-11-05")
FERRAMENTAS = [
    {"name": "ontologia",
     "description": "Descreve a ontologia da operação de ônibus do Rio: processos, entidades, colunas e relações. Chame antes de consultar.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "consultar",
     "description": "Roda um SELECT (PostgreSQL com PostGIS, só leitura) sobre as entidades do schema ontologia, por exemplo "
                    "SELECT tipo, count(*) FROM alerta GROUP BY 1. Uma instrução por vez. Devolve as linhas em JSON.",
     "inputSchema": {"type": "object", "required": ["sql"], "additionalProperties": False,
                     "properties": {"sql": {"type": "string", "description": "Consulta SELECT sobre as entidades da ontologia"},
                                    "limite": {"type": "integer", "description": f"Máximo de linhas (padrão {LIMITE}, teto {LIMITE_MAX})"}}}},
]


def montar(app, pool):
    from fastapi import Request
    from fastapi.responses import JSONResponse, Response

    def consulta(sql, params=None):
        with pool.connection() as c:
            return c.execute(sql, params or ()).fetchall()

    @app.get("/api/ontologia")
    def api_ontologia():
        return descrever(consulta)

    def chamar(nome, args):
        if nome == "ontologia":
            return texto(consulta)
        if nome == "consultar":
            nomes, linhas, cortado = consultar(pool, args.get("sql"), args.get("limite") or LIMITE)
            corpo = json.dumps([dict(r) for r in linhas], ensure_ascii=False, default=str)
            return corpo + (f"\n(cortado em {len(linhas)} linhas; use limite ou agregue)" if cortado else "")
        raise ErroConsulta(f"ferramenta desconhecida: {nome}")

    def responder(m):
        metodo, ident = m.get("method"), m.get("id")
        if ident is None:                                    # notificação: nada a responder
            return None
        ok = lambda r: {"jsonrpc": "2.0", "id": ident, "result": r}
        if metodo == "initialize":
            pedida = (m.get("params") or {}).get("protocolVersion")
            return ok({"protocolVersion": pedida if pedida in VERSOES else VERSOES[0], "capabilities": {"tools": {}},
                       "serverInfo": {"name": "monitor-colaborativo", "version": "1.0"},
                       "instructions": "Dados da operação de ônibus do Rio (SMTR). Chame ontologia para conhecer as entidades e consultar para ler."})
        if metodo == "ping":
            return ok({})
        if metodo == "tools/list":
            return ok({"tools": FERRAMENTAS})
        if metodo == "tools/call":
            p = m.get("params") or {}
            try:
                return ok({"content": [{"type": "text", "text": chamar(p.get("name"), p.get("arguments") or {})}], "isError": False})
            except ErroConsulta as e:
                return ok({"content": [{"type": "text", "text": f"Erro: {e}"}], "isError": True})
        return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": f"método desconhecido: {metodo}"}}

    @app.post("/mcp")
    async def mcp(request: Request):
        tok = os.environ.get("MCP_TOKEN", "")
        if not tok:
            return JSONResponse({"detail": "MCP desligado"}, status_code=404)
        if not hmac.compare_digest(request.headers.get("authorization", ""), "Bearer " + tok):
            return JSONResponse({"detail": "token inválido"}, status_code=401, headers={"WWW-Authenticate": "Bearer"})
        try:
            corpo = await request.json()
        except ValueError:
            return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "JSON inválido"}}, status_code=400)
        from starlette.concurrency import run_in_threadpool
        if isinstance(corpo, list):
            rs = [r for r in [await run_in_threadpool(responder, m) for m in corpo] if r]
            return JSONResponse(rs) if rs else Response(status_code=202)
        r = await run_in_threadpool(responder, corpo)
        return JSONResponse(r) if r else Response(status_code=202)

    @app.get("/mcp")
    def mcp_get():
        return Response(status_code=405, headers={"Allow": "POST"})

    return consulta


if __name__ == "__main__":
    import sys
    if sys.argv[1:] != ["preparar"]:
        sys.exit("uso: python backend/ontologia.py preparar")
    import psycopg
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    arq = os.path.join(raiz, ".env")
    if os.path.exists(arq):
        for l in open(arq, encoding="utf-8"):
            if "=" in l and not l.lstrip().startswith("#"):
                k, v = l.strip().split("=", 1)
                os.environ.setdefault(k, v)
    with psycopg.connect(os.environ["DATABASE_ADMIN_URL"], autocommit=True) as c:
        if not c.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (PAPEL,)).fetchone():
            c.execute(f"CREATE ROLE {PAPEL} NOLOGIN")
        c.execute(f"GRANT {PAPEL} TO mobilidade_app")
        if c.execute("SELECT 1 FROM pg_namespace WHERE nspname = 'ontologia'").fetchone():
            c.execute(f"GRANT USAGE ON SCHEMA ontologia TO {PAPEL}")
            c.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA ontologia TO {PAPEL}")
    print(f"papel {PAPEL} pronto (só leitura do schema ontologia)")
