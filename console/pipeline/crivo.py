"""Crivo: o motor do Monitor. Toda camada de dado passa pelas regras antes de virar alerta.

Este arquivo é o registro do motor, sem lógica: diz quais camadas de dado entram (CAMADAS) e quais regras decidem
(REGRAS). As regras em si moram nas etapas do pipeline; aqui cada uma ganha nome, versão, natureza e as camadas que lê.
A carga grava o registro no banco (crivo_camadas e crivo_regras), de onde a tela, a ontologia e os agentes leem.

Natureza da regra:
  deterministica      mesma entrada, mesma saída: limiar, geometria, contagem (método "regra")
  nao_deterministica  a saída depende de um modelo ou do histórico: LLM (método "llm") ou ajuste aprendido nas
                      decisões do operador (método "aprendizado")

O campo "versao" é o mesmo texto gravado em eventos.modelo_detector e triagem.modelo_triagem: é por ele que um alerta
aponta para a regra que o gerou. Camada ou regra nova entra aqui e na etapa que a executa.

Só biblioteca padrão: o backend também importa este arquivo.
"""
import os

NOME = "Crivo"
LEMA = "Toda camada de dado passa pelas regras antes de virar alerta"

GRUPOS = {"planejamento": "Planejamento", "operacao": "Operação", "demanda": "Demanda", "cidadao": "Cidadão",
          "contexto": "Contexto da cidade", "operador": "Operador"}

# situacao: ativa (chega sozinha), carga (entra por carga manual), prevista (declarada, sem coleta ainda)
CAMADAS = {
    "gtfs": {"nome": "GTFS programado", "grupo": "planejamento", "origem": "SMTR · gtfs_schedule", "cadencia": "a cada publicação",
             "latencia": "dias", "situacao": "ativa", "entidades": ["linha", "tracado", "ponto", "intervalo_programado"]},
    "gps": {"nome": "GPS da frota", "grupo": "operacao", "origem": "SMTR · its.mobilidade.rio", "cadencia": "1 min",
            "latencia": "1 min", "situacao": "ativa", "entidades": ["veiculo", "posicao", "viagem", "passagem"]},
    "jae": {"nome": "Embarques do Jaé", "grupo": "demanda", "origem": "Lakehouse · rj-smtr.bilhetagem", "cadencia": "carga",
            "latencia": "horas", "situacao": "carga", "entidades": ["embarque"]},
    "relatos": {"nome": "Relatos do cidadão", "grupo": "cidadao", "origem": "Valeu · WhatsApp", "cadencia": "a cada mensagem",
                "latencia": "1 min", "situacao": "ativa", "entidades": ["relato"]},
    "chuva": {"nome": "Chuva", "grupo": "contexto", "origem": "Alerta Rio · 33 pluviômetros", "cadencia": "5 min",
              "latencia": "5 a 10 min", "situacao": "ativa", "entidades": ["leitura_chuva"]},
    "estagio": {"nome": "Estágio da cidade", "grupo": "contexto", "origem": "COR", "cadencia": "a cada mudança",
                "latencia": "minutos", "situacao": "prevista", "entidades": []},
    "ocorrencias": {"nome": "Ocorrências na via", "grupo": "contexto", "origem": "COR", "cadencia": "a cada ocorrência",
                    "latencia": "minutos", "situacao": "prevista", "entidades": []},
    "decisoes": {"nome": "Decisões do operador", "grupo": "operador", "origem": "Console", "cadencia": "a cada decisão",
                 "latencia": "imediata", "situacao": "ativa", "entidades": ["decisao", "tratamento"]},
}

ETAPAS = {"preparo": "Preparo", "deteccao": "Detecção", "escuta": "Escuta", "conferencia": "Conferência",
          "contexto": "Contexto", "triagem": "Triagem"}

_LLM = bool(os.environ.get("MC_LLM_URL") and os.environ.get("MC_LLM_MODELO"))

REGRAS = {
    # ---------- preparo ----------
    "limpeza-gps-v1": {"nome": "Limpeza do GPS", "etapa": "preparo", "metodo": "regra", "camadas": ["gps"], "produz": ["posicao"],
                       "descricao": "Descarta registro repetido, relógio a mais de 10 min do recebimento e posição fora do município."},
    "passagem-ponto-v1": {"nome": "Passagem por ponto", "etapa": "preparo", "metodo": "regra", "camadas": ["gps", "gtfs"],
                          "produz": ["passagem"], "descricao": "Chegada observada em cada ponto, pelo método de referência da SMTR."},
    "garagem-v1": {"nome": "Garagem", "etapa": "preparo", "metodo": "regra", "camadas": ["gps", "gtfs"], "produz": ["posicao"],
                   "descricao": "Célula de 200 m fora do traçado com 3 ou mais veículos parados."},
    "viagem-v1": {"nome": "Viagem realizada", "etapa": "preparo", "metodo": "regra", "camadas": ["gps", "gtfs"], "produz": ["viagem"],
                  "descricao": "Minutos seguidos no mesmo traçado; nova viagem com troca de traçado, 10 min sem sinal ou recuo de 2 km."},
    "embarque-viagem-v1": {"nome": "Embarque na viagem", "etapa": "preparo", "metodo": "regra", "camadas": ["jae", "gps"],
                           "produz": ["embarque"], "descricao": "Transação do Jaé ligada à viagem do veículo pelo horário."},
    # ---------- detecção ----------
    "regra-headway-v1": {"nome": "Intervalo entre ônibus", "etapa": "deteccao", "metodo": "regra", "camadas": ["gps", "gtfs"],
                         "produz": ["buraco", "comboio"],
                         "descricao": "Intervalo longo: acima de 2,5x a mediana, 2x o programado e 15 min, em 5 pontos. Colados: menos de 90 s em 5 pontos."},
    "regra-desvio-v1": {"nome": "Fora do traçado", "etapa": "deteccao", "metodo": "regra", "camadas": ["gps", "gtfs"], "produz": ["desvio"],
                        "descricao": "Mais de 300 m de qualquer traçado da linha por 4 min, em movimento; recolhimento à garagem descartado."},
    "regra-sem-tracado-v0": {"nome": "Sem traçado", "etapa": "deteccao", "metodo": "regra", "camadas": ["gps"], "produz": ["sem_tracado"],
                             "descricao": "15 min e 2 km rodando sem traçado informado."},
    "regra-gps-mudo-v0": {"nome": "Sem sinal", "etapa": "deteccao", "metodo": "regra", "camadas": ["gps"], "produz": ["gps_mudo"],
                          "descricao": "8 min sem registro em viagem, com retorno a mais de 1 km."},
    # ---------- contexto ----------
    "contexto-chuva-v1": {"nome": "Chuva no traçado", "etapa": "contexto", "metodo": "regra", "camadas": ["chuva", "gtfs"],
                          "produz": ["chuva"],
                          "descricao": "Estação a até 2 km do traçado com chuva forte (25 mm/h ou mais) vira alerta; todo alerta ganha a chuva da estação mais próxima."},
    # ---------- escuta ----------
    "bot-valeu": {"nome": "Escuta do relato", "etapa": "escuta", "metodo": "llm", "camadas": ["relatos"], "produz": ["relato"],
                  "descricao": "O bot entende texto e áudio do cidadão e estrutura o relato (linha, veículo, ponto, tipo)."},
    "extrator-regras-mock": {"nome": "Extração por palavras", "etapa": "escuta", "metodo": "regra", "camadas": ["relatos"],
                             "produz": ["relato"], "descricao": "Extração por palavras-chave, usada nos relatos simulados do replay."},
    # ---------- conferência ----------
    "conferencia-gps-v1": {"nome": "Conferência no GPS", "etapa": "conferencia", "metodo": "regra", "camadas": ["relatos", "gps", "gtfs"],
                           "produz": ["relato"],
                           "descricao": "O relato bate com o GPS? Última passagem no ponto, veículo em operação, ônibus juntos."},
    "relato-cidadao": {"nome": "Alerta de relato", "etapa": "conferencia", "metodo": "regra", "camadas": ["relatos", "gps"],
                       "produz": ["lotacao", "nao_parou", "ar_condicionado", "conducao", "assedio"],
                       "descricao": "O que o GPS não vê: lotação (2 relatos no sentido), não parou (passagem confirmada), ar, direção, assédio."},
    # ---------- triagem ----------
    "triagem-regras-v1": {"nome": "Triagem", "etapa": "triagem", "metodo": "regra", "camadas": ["gps", "gtfs", "relatos", "chuva"],
                          "produz": ["triagem"],
                          "descricao": "Confiança, prioridade, prazo, recomendação de aviso e texto, pelo catálogo de alertas."},
    "comunicacao-v1": {"nome": "Nível de comunicação", "etapa": "triagem", "metodo": "regra", "camadas": ["relatos"], "produz": ["triagem"],
                       "descricao": "Genérica (aviso no feed público) ou ativa (mensagem a quem relatou e a quem espera no sentido)."},
    "retro-decisoes-v1": {"nome": "Ajuste pelas decisões", "etapa": "triagem", "metodo": "aprendizado", "camadas": ["decisoes"],
                          "produz": ["triagem"],
                          "descricao": "A confiança de cada tipo sobe ou desce conforme o operador manteve as recomendações anteriores (a partir de 5 decisões)."},
    "parecer-llm-v1": {"nome": "Segunda leitura", "etapa": "triagem", "metodo": "llm", "camadas": ["gps", "relatos", "chuva"],
                       "produz": ["triagem"], "situacao": "ativa" if _LLM else "desligada",
                       "descricao": "Um modelo de linguagem, diferente do detector, relê o alerta e diz se concorda com a recomendação. Não decide: informa o operador."},
}

NATUREZA = {"regra": "deterministica", "llm": "nao_deterministica", "aprendizado": "nao_deterministica"}
for _id, _r in REGRAS.items():
    _r.setdefault("situacao", "ativa")
    _r["versao"] = _id
    _r["natureza"] = NATUREZA[_r["metodo"]]


def regras_do_modelo(modelo):
    """Regras citadas num texto de modelo ("relato-cidadao+bot-valeu" cita duas)."""
    return [p for p in (modelo or "").split("+") if p in REGRAS]


def gravar(con):
    """Registro do motor no banco (schema public). Idempotente; some o que saiu do registro."""
    for i, (k, c) in enumerate(CAMADAS.items()):
        con.execute("""INSERT INTO crivo_camadas (id, ordem, nome, grupo, origem, cadencia, latencia, situacao, entidades)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (id) DO UPDATE SET ordem=EXCLUDED.ordem, nome=EXCLUDED.nome, grupo=EXCLUDED.grupo, origem=EXCLUDED.origem,
                         cadencia=EXCLUDED.cadencia, latencia=EXCLUDED.latencia, situacao=EXCLUDED.situacao, entidades=EXCLUDED.entidades""",
                    (k, i, c["nome"], c["grupo"], c["origem"], c["cadencia"], c["latencia"], c["situacao"], c["entidades"]))
    for i, (k, r) in enumerate(REGRAS.items()):
        con.execute("""INSERT INTO crivo_regras (id, ordem, nome, etapa, natureza, metodo, situacao, camadas, produz, descricao)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (id) DO UPDATE SET ordem=EXCLUDED.ordem, nome=EXCLUDED.nome, etapa=EXCLUDED.etapa, natureza=EXCLUDED.natureza,
                         metodo=EXCLUDED.metodo, situacao=EXCLUDED.situacao, camadas=EXCLUDED.camadas, produz=EXCLUDED.produz,
                         descricao=EXCLUDED.descricao, atualizado_em=now()
                       WHERE (crivo_regras.nome, crivo_regras.situacao, crivo_regras.descricao, crivo_regras.camadas, crivo_regras.produz)
                             IS DISTINCT FROM (EXCLUDED.nome, EXCLUDED.situacao, EXCLUDED.descricao, EXCLUDED.camadas, EXCLUDED.produz)""",
                    (k, i, r["nome"], r["etapa"], r["natureza"], r["metodo"], r["situacao"], r["camadas"], r["produz"], r["descricao"]))
    con.execute("DELETE FROM crivo_camadas WHERE NOT (id = ANY(%s))", (list(CAMADAS),))
    con.execute("DELETE FROM crivo_regras WHERE NOT (id = ANY(%s))", (list(REGRAS),))
