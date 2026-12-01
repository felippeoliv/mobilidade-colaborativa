"""Catálogo de tipos de alerta: como cada tipo é tratado na operação.

Cada tipo tem categoria, prioridade padrão (P1 crítica a P4 baixa), prazo da primeira ação (SLA), horizonte
(tático: resolver agora; estratégico: alimentar planejamento), responsáveis, se pode virar aviso ao público
e o roteiro de ações (playbook). A triagem ajusta a prioridade de cada evento a partir deste padrão.

Proposta do time para o protótipo. Prazos e responsáveis precisam ser validados com a SMTR.
"""

RESPONSAVEIS = {
    "cco": "Centro de controle (SMTR)",
    "operadora": "Operadora da linha",
    "fiscalizacao": "Fiscalização SMTR",
    "seguranca": "Guarda Municipal / PM (190)",
    "planejamento": "Planejamento de transporte (SMTR)",
    "dados": "Equipe de dados (SMTR)",
    "atendimento": "Atendimento ao cidadão (1746)",
}

ESTADOS = ["novo", "em_analise", "encaminhado", "resolvido", "descartado"]

CATALOGO = {
    "assedio": {
        "nome": "Assédio", "categoria": "Segurança", "prioridade": "P1", "sla_min": 2, "horizonte": "tatico",
        "responsaveis": ["seguranca", "operadora", "cco"], "aviso_publico": "proibido", "dado_sensivel": True,
        "acoes": [
            ("acionar_seguranca", "Acionamento da Guarda Municipal ou PM · veículo e posição ao vivo"),
            ("avisar_operadora", "Notificação à operadora · orientação ao motorista"),
            ("acompanhar_veiculo", "Acompanhamento do veículo até a abordagem"),
            ("orientar_vitima", "Resposta a quem relatou · 190 e 180"),
            ("preservar_evidencia", "Preservação de GPS, validador e horário"),
        ],
        "nota": "Sem aviso público · relato e contato restritos à segurança.",
    },
    "conducao": {
        "nome": "Direção perigosa", "categoria": "Segurança", "prioridade": "P2", "sla_min": 10, "horizonte": "tatico",
        "responsaveis": ["operadora", "fiscalizacao"], "aviso_publico": "nao",
        "acoes": [("avisar_operadora", "Notificação à operadora · veículo e horário"),
                  ("checar_velocidade", "Conferência da velocidade no GPS"),
                  ("abrir_fiscalizacao", "Fiscalização em caso de reincidência")],
    },
    "buraco": {
        "nome": "Intervalo longo", "categoria": "Intervalo", "prioridade": "P2", "sla_min": 5, "horizonte": "tatico",
        "responsaveis": ["cco", "operadora"], "aviso_publico": "sim",
        "acoes": [("publicar_aviso", "Aviso no painel, no app e no WhatsApp"),
                  ("despachar_reserva", "Carro reserva no sentido"),
                  ("regular_comboio", "Retenção do ônibus colado à frente")],
    },
    "comboio": {
        "nome": "Ônibus colados", "categoria": "Intervalo", "prioridade": "P3", "sla_min": 10, "horizonte": "tatico",
        "responsaveis": ["cco", "operadora"], "aviso_publico": "nao",
        "acoes": [("regular_comboio", "Retenção do segundo ônibus · 3 a 5 min"),
                  ("monitorar_buraco", "Monitoramento do intervalo longo atrás")],
    },
    "desvio": {
        "nome": "Fora do traçado", "categoria": "Rota", "prioridade": "P2", "sla_min": 10, "horizonte": "tatico",
        "responsaveis": ["cco", "operadora", "fiscalizacao"], "aviso_publico": "sim",
        "acoes": [("confirmar_motivo", "Confirmação do motivo com a operadora"),
                  ("publicar_aviso", "Aviso aos pontos não atendidos"),
                  ("abrir_fiscalizacao", "Fiscalização de desvio não autorizado")],
    },
    "nao_parou": {
        "nome": "Não parou no ponto", "categoria": "Rota", "prioridade": "P3", "sla_min": 30, "horizonte": "tatico",
        "responsaveis": ["operadora", "fiscalizacao"], "aviso_publico": "nao",
        "acoes": [("avisar_operadora", "Notificação à operadora · veículo, ponto e horário"),
                  ("checar_passagem", "Conferência da passagem no GPS"),
                  ("abrir_fiscalizacao", "Fiscalização em caso de reincidência")],
        "nota": "Relato de quem estava no ponto · passagem do veículo confirmada no GPS.",
    },
    "sem_tracado": {
        "nome": "Sem traçado", "categoria": "Dados do GPS", "prioridade": "P3", "sla_min": 30, "horizonte": "tatico",
        "responsaveis": ["operadora", "dados"], "aviso_publico": "nao",
        "acoes": [("pedir_cadastro", "Registro da viagem pela operadora"),
                  ("marcar_km", "Revisão do km apurado")],
        "nota": "Fora da previsão de chegada e do km do subsídio.",
    },
    "gps_mudo": {
        "nome": "Sem sinal", "categoria": "Dados do GPS", "prioridade": "P3", "sla_min": 30, "horizonte": "tatico",
        "responsaveis": ["operadora", "dados"], "aviso_publico": "nao",
        "acoes": [("pedir_manutencao", "Manutenção do rastreador"),
                  ("usar_validador", "GPS do validador Jaé como reserva")],
    },
    "chuva": {
        "nome": "Chuva forte", "categoria": "Clima", "prioridade": "P3", "sla_min": 15, "horizonte": "tatico",
        "responsaveis": ["cco", "operadora"], "aviso_publico": "sim",
        "acoes": [("publicar_aviso", "Aviso de lentidão na linha"),
                  ("monitorar_intervalo", "Monitoramento dos intervalos e da velocidade"),
                  ("checar_alagamento", "Conferência de alagamento no traçado com o COR")],
        "nota": "Camada de contexto · explica atrasos e desvios na área.",
    },
    "lotacao": {
        "nome": "Lotação", "categoria": "Lotação", "prioridade": "P3", "sla_min": 60, "horizonte": "estrategico",
        "responsaveis": ["planejamento", "operadora"], "aviso_publico": "nao",
        "acoes": [("conferir_jae", "Conferência com os embarques do Jaé"),
                  ("propor_reforco", "Reforço de frota no sentido e na faixa horária"),
                  ("rever_quadro", "Revisão do quadro de horários")],
        "nota": "Tratamento estratégico · agrupamento por linha, sentido e faixa horária.",
    },
    "ar_condicionado": {
        "nome": "Ar-condicionado", "categoria": "Conforto", "prioridade": "P4", "sla_min": 60, "horizonte": "tatico",
        "responsaveis": ["operadora", "fiscalizacao"], "aviso_publico": "nao",
        "acoes": [("avisar_operadora", "Verificação do equipamento pela operadora"),
                  ("checar_temperatura", "Temperatura do validador Jaé"),
                  ("abrir_fiscalizacao", "Fiscalização em caso de reincidência")],
    },
}

ORDEM_PRIORIDADE = {"P1": 1, "P2": 2, "P3": 3, "P4": 4}


def prioridade(e, relatos_confirmados=0):
    """Prioridade do evento: parte do padrão do tipo e sobe um nível com evidência forte."""
    base = CATALOGO[e["tipo"]]["prioridade"]
    n = ORDEM_PRIORIDADE[base]
    if n > 1 and (relatos_confirmados >= 2 or (e["tipo"] == "buraco" and e["metricas"].get("maior_intervalo_s", 0) >= 25 * 60)
                  or (e["tipo"] == "chuva" and e["metricas"].get("nivel") == "muito_forte")):
        n -= 1
    return f"P{n}"


def para_json():
    return {"responsaveis": RESPONSAVEIS, "estados": ESTADOS,
            "tipos": {k: {**{c: v for c, v in t.items() if c != "acoes"},
                          "acoes": [{"id": a, "rotulo": r} for a, r in t["acoes"]],
                          "responsaveis": [{"id": r, "nome": RESPONSAVEIS[r]} for r in t["responsaveis"]]}
                      for k, t in CATALOGO.items()}}
