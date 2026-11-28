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
        "nome": "Assédio ou importunação", "categoria": "Segurança", "prioridade": "P1", "sla_min": 2, "horizonte": "tatico",
        "responsaveis": ["seguranca", "operadora", "cco"], "aviso_publico": "proibido", "dado_sensivel": True,
        "acoes": [
            ("acionar_seguranca", "Acionar Guarda Municipal ou PM com veículo, linha e posição em tempo real"),
            ("avisar_operadora", "Avisar a operadora para orientar o motorista (parar em local seguro, não abrir conflito)"),
            ("acompanhar_veiculo", "Acompanhar o veículo no mapa até a abordagem"),
            ("orientar_vitima", "Responder a quem relatou com orientação e canais (190, 180 Central da Mulher)"),
            ("preservar_evidencia", "Preservar GPS, validador e horário para investigação"),
        ],
        "nota": "Nunca vira aviso público. O relato e o contato de quem relatou não aparecem fora da equipe de segurança.",
    },
    "conducao": {
        "nome": "Condução perigosa", "categoria": "Segurança", "prioridade": "P2", "sla_min": 10, "horizonte": "tatico",
        "responsaveis": ["operadora", "fiscalizacao"], "aviso_publico": "nao",
        "acoes": [("avisar_operadora", "Avisar a operadora com veículo e horário"),
                  ("checar_velocidade", "Conferir a velocidade no GPS no horário do relato"),
                  ("abrir_fiscalizacao", "Abrir processo de fiscalização se houver reincidência")],
    },
    "buraco": {
        "nome": "Buraco de intervalo", "categoria": "Regularidade", "prioridade": "P2", "sla_min": 5, "horizonte": "tatico",
        "responsaveis": ["cco", "operadora"], "aviso_publico": "sim",
        "acoes": [("publicar_aviso", "Publicar aviso no painel do ponto, no app e para quem relatou"),
                  ("despachar_reserva", "Pedir à operadora carro reserva no sentido"),
                  ("regular_comboio", "Segurar o veículo do comboio à frente para recompor o intervalo")],
    },
    "comboio": {
        "nome": "Comboio", "categoria": "Regularidade", "prioridade": "P3", "sla_min": 10, "horizonte": "tatico",
        "responsaveis": ["cco", "operadora"], "aviso_publico": "nao",
        "acoes": [("regular_comboio", "Segurar o segundo veículo 3 a 5 min no próximo ponto de regulação"),
                  ("monitorar_buraco", "Monitorar o buraco que costuma abrir atrás do comboio")],
    },
    "desvio": {
        "nome": "Desvio de itinerário", "categoria": "Itinerário", "prioridade": "P2", "sla_min": 10, "horizonte": "tatico",
        "responsaveis": ["cco", "operadora", "fiscalizacao"], "aviso_publico": "sim",
        "acoes": [("confirmar_motivo", "Confirmar com a operadora o motivo (obra, interdição, decisão do motorista)"),
                  ("publicar_aviso", "Publicar aviso para os pontos não atendidos"),
                  ("abrir_fiscalizacao", "Abrir fiscalização se o desvio não for autorizado")],
    },
    "sem_tracado": {
        "nome": "Rodando sem traçado", "categoria": "Cadastro e dados", "prioridade": "P3", "sla_min": 30, "horizonte": "tatico",
        "responsaveis": ["operadora", "dados"], "aviso_publico": "nao",
        "acoes": [("pedir_cadastro", "Pedir à operadora que o veículo informe a viagem"),
                  ("marcar_km", "Marcar o trecho para revisão do km apurado")],
        "nota": "Sem traçado o ônibus some da previsão de chegada e o km não é apurado para o subsídio.",
    },
    "gps_mudo": {
        "nome": "GPS sem sinal", "categoria": "Cadastro e dados", "prioridade": "P3", "sla_min": 30, "horizonte": "tatico",
        "responsaveis": ["operadora", "dados"], "aviso_publico": "nao",
        "acoes": [("pedir_manutencao", "Pedir manutenção do rastreador"),
                  ("usar_validador", "Usar o GPS do validador do Jaé como posição reserva")],
    },
    "lotacao": {
        "nome": "Lotação", "categoria": "Demanda", "prioridade": "P3", "sla_min": 60, "horizonte": "estrategico",
        "responsaveis": ["planejamento", "operadora"], "aviso_publico": "nao",
        "acoes": [("cruzar_jae", "Cruzar com embarques do Jaé por viagem e horário"),
                  ("propor_reforco", "Propor reforço de frota no sentido e na faixa horária"),
                  ("rever_quadro", "Levar para revisão do quadro de horários")],
        "nota": "Tratamento estratégico: vale agrupar por linha, sentido e faixa horária antes de agir.",
    },
    "ar_condicionado": {
        "nome": "Ar-condicionado", "categoria": "Conforto", "prioridade": "P4", "sla_min": 60, "horizonte": "tatico",
        "responsaveis": ["operadora", "fiscalizacao"], "aviso_publico": "nao",
        "acoes": [("avisar_operadora", "Notificar a operadora para verificar o equipamento"),
                  ("checar_temperatura", "Conferir a temperatura do validador do Jaé"),
                  ("abrir_fiscalizacao", "Abrir fiscalização se repetir no mesmo veículo")],
    },
}

ORDEM_PRIORIDADE = {"P1": 1, "P2": 2, "P3": 3, "P4": 4}


def prioridade(e, relatos_confirmados=0):
    """Prioridade do evento: parte do padrão do tipo e sobe um nível com evidência forte."""
    base = CATALOGO[e["tipo"]]["prioridade"]
    n = ORDEM_PRIORIDADE[base]
    if n > 1 and (relatos_confirmados >= 2 or (e["tipo"] == "buraco" and e["metricas"].get("maior_intervalo_s", 0) >= 25 * 60)):
        n -= 1
    return f"P{n}"


def para_json():
    return {"responsaveis": RESPONSAVEIS, "estados": ESTADOS,
            "tipos": {k: {**{c: v for c, v in t.items() if c != "acoes"},
                          "acoes": [{"id": a, "rotulo": r} for a, r in t["acoes"]],
                          "responsaveis": [{"id": r, "nome": RESPONSAVEIS[r]} for r in t["responsaveis"]]}
                      for k, t in CATALOGO.items()}}
