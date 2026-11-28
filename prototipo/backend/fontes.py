"""Fontes de dados do app. Cada fonte é um schema do Postgres com as mesmas tabelas (esquema_dados.sql);
o comum (catálogo, acesso, feedbacks) fica no public. Sem dependências: o pipeline também importa.

  replay  schema public   GPS real da SMTR de sábado 21/11/2026, relatos simulados (a demo da trilha)
  vivo    schema vivo     GPS ao vivo da SMTR, janela móvel recalculada a cada minuto (pipeline/ao_vivo.py)
"""
import os

AQUI = os.path.dirname(os.path.abspath(__file__))
FONTES = {
    "vivo": {"schema": "vivo", "rotulo": "Ao vivo"},
    "replay": {"schema": "public", "rotulo": "Replay 21/11"},
}
PADRAO = "replay"          # quem não diz a fonte (bot, links antigos) continua no replay


def schema(fonte):
    return FONTES.get(fonte, FONTES[PADRAO])["schema"]


def search_path(fonte_ou_schema):
    s = FONTES[fonte_ou_schema]["schema"] if fonte_ou_schema in FONTES else fonte_ou_schema
    return "public" if s == "public" else f"{s}, public"


def aplicar_esquema(con):
    """Comum no public e tabelas de dados em cada schema. Idempotente."""
    with open(os.path.join(AQUI, "esquema.sql"), encoding="utf-8") as f:
        comum = f.read()
    with open(os.path.join(AQUI, "esquema_dados.sql"), encoding="utf-8") as f:
        dados = f.read()
    con.execute("SET search_path TO public")
    con.execute(comum)
    for x in FONTES.values():
        if x["schema"] != "public":
            con.execute(f"CREATE SCHEMA IF NOT EXISTS {x['schema']}")
        con.execute(f"SET search_path TO {search_path(x['schema'])}")
        con.execute(dados)
    con.execute("SET search_path TO public")
