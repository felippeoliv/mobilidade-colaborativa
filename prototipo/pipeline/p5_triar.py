"""Etapa 5: agente de triagem. Avalia cada evento, dá confiança e sugere se vale avisar o público.

A trilha pede que a triagem não seja o mesmo modelo que detectou. Aqui os detectores são regras e a
triagem do protótipo também é por regras (triagem-regras-mock), só para fechar o fluxo e a tela.
No produto, triar() é trocada por uma chamada a um LLM que recebe o mesmo pacote (evento, eventos
relacionados, relatos e números da linha) e devolve os mesmos campos. O operador decide na tela.

Saída: ouro/triagem.json, com as colunas de decisoes.csv até justificativa, mais acao_operacional
e relacionados (eventos que provavelmente têm a mesma causa).
"""
import os
from catalogo_alertas import CATALOGO, prioridade
from comum import OURO, grava_json, hora_rio, iso, le_json

MODELO = "triagem-regras-mock"


def relacionados(e, eventos):
    """Correlação: comboio à frente costuma abrir buraco atrás. Liga eventos que dividem veículo e sentido."""
    vs = set(e["veiculos"])
    return [o["id_evento"] for o in eventos if o is not e and vs & set(o["veiculos"]) and o.get("sentido") == e.get("sentido")
            and abs(o["detectado_em"] - e["detectado_em"]) <= 45 * 60 and {e["tipo"], o["tipo"]} <= {"comboio", "buraco"}]


def triar(e, eventos, relatos):
    m, n_rel = e["metricas"], len(e["relatos"])
    rel = relacionados(e, eventos)
    base = e["confianca"]
    reforco = f" {n_rel} relato(s) de cidadão confirmam." if n_rel else ""
    if e["tipo"] == "buraco":
        espera = max(1, round((m["proximo_chega_em"] - e["detectado_em"]) / 60))
        razao = m["maior_intervalo_s"] / m["referencia_s"]
        conf = min(0.95, base + 0.1 * n_rel + (0.05 if rel else 0))
        avisar = razao >= 3 or n_rel > 0
        comboios = [r for r in rel if next(o for o in eventos if o["id_evento"] == r)["tipo"] == "comboio"]
        causa = f" Provável efeito do comboio {', '.join(comboios)} à frente." if comboios else ""
        rel = comboios
        return conf, "avisar" if avisar else "nao_avisar", (
            f"Linha {e['servico']} sentido {e['sentido']} com intervalo acima do normal. Próximo ônibus em cerca de {espera} min."
            if avisar else ""), (
            f"Intervalo {razao:.1f}x a referência em {m['pontos']} pontos.{reforco}{causa}"), \
            "Despachar carro reserva ou segurar o veículo do comboio à frente para recompor o intervalo."
    if e["tipo"] == "comboio":
        conf = min(0.95, base + 0.05 * n_rel)
        buraco_atras = any(next(o for o in eventos if o["id_evento"] == r)["tipo"] == "buraco" for r in rel)
        return conf, "nao_avisar", "", (
            f"Comboio em {m['pontos']} pontos não muda a espera de quem já está no ponto.{reforco}"
            + (" Há buraco ligado a ele, que é onde vale o aviso." if buraco_atras else "")), \
            f"Segurar {e['veiculos'][1]} por 3 a 5 min no próximo ponto de regulação."
    if e["tipo"] == "desvio":
        if n_rel:
            return min(0.9, base + 0.15), "avisar", \
                f"Linha {e['servico']} com desvio de itinerário" + (f" sentido {e['sentido']}" if e.get("sentido") else "") + ". Alguns pontos podem não ser atendidos.", \
                f"Veículo fora do traçado por {m['minutos']} min e passageiro relata que o ônibus não passou no ponto.", \
                "Confirmar com a operadora o motivo do desvio (obra, interdição ou decisão do motorista)."
        return max(0.2, base - 0.2), "nao_avisar", "", "Um veículo só e sem relato. Pode ser erro de GPS.", "Acompanhar."
    if e["tipo"] == "sem_tracado":
        return 0.6, "nao_avisar", "", "Problema de cadastro da viagem, não de serviço ao passageiro.", \
            f"Pedir à operadora que {e['id_veiculo']} informe a viagem. Sem traçado ele fica fora da previsão de chegada e do km apurado."
    if e["tipo"] == "lotacao":
        return min(0.85, base), "nao_avisar", "", (
            f"{m['relatos']} relatos independentes no mesmo sentido. O Jaé (embarques por viagem) confirmaria a demanda, "
            "com cerca de 3 h de atraso."), "Avaliar reforço de frota no sentido e horário, cruzando com o Jaé."
    if e["tipo"] == "assedio":
        loc = "com veículo identificado e posição no GPS" if e["veiculos"] and e["lat"] is not None else "sem veículo identificado"
        return (0.85 if e["veiculos"] else 0.6, "nao_avisar", "",
                f"Relato de importunação {loc}. Protocolo de segurança: acionar agora, nunca publicar.",
                f"Acionar Guarda Municipal ou PM com {e['id_veiculo'] or 'a linha'} e a posição em tempo real; avisar a operadora.")
    if e["tipo"] == "ar_condicionado":
        return (0.6, "nao_avisar", "",
                "Relato de um passageiro com veículo confirmado no GPS. A temperatura medida pelo validador do Jaé confirmaria.",
                f"Notificar a operadora para verificar o ar-condicionado do {e['id_veiculo']}.")
    if e["tipo"] == "conducao":
        return 0.5, "nao_avisar", "", "Relato de segurança, não é aviso ao público.", \
            f"Encaminhar à fiscalização com veículo {e['id_veiculo']} e horário {hora_rio(e['detectado_em'])}."
    return 0.3, "nao_avisar", "", "Tipo sem regra de triagem.", ""


def rodar(linha):
    eventos = le_json(os.path.join(OURO, "eventos_detalhe.json"))
    relatos = le_json(os.path.join(OURO, "relatos.json"))
    conf_rel = {r["id_relato"]: r["conferencia"] == "confirmado" for r in relatos}
    triagem = []
    for e in eventos:
        conf, rec, texto, just, acao = triar(e, eventos, relatos)
        cat = CATALOGO[e["tipo"]]
        if cat["aviso_publico"] in ("nao", "proibido") and rec == "avisar":
            rec, texto = "nao_avisar", ""                     # o catálogo manda mais que a regra do tipo
        triagem.append({"id_evento": e["id_evento"], "avaliado_em": iso(e["detectado_em"] + 15), "modelo_triagem": MODELO,
                        "confianca_triagem": round(conf, 2), "recomendacao": rec, "texto_sugerido": texto,
                        "justificativa": just, "acao_operacional": acao, "relacionados": relacionados(e, eventos),
                        "prioridade": prioridade(e, sum(conf_rel.get(r, False) for r in e["relatos"])),
                        "categoria": cat["categoria"], "sla_min": cat["sla_min"], "horizonte": cat["horizonte"],
                        "aviso_publico": cat["aviso_publico"], "responsavel_sugerido": cat["responsaveis"][0],
                        "acoes_sugeridas": [a for a, _ in cat["acoes"]]})
    grava_json(os.path.join(OURO, "triagem.json"), triagem)
    print(f"  triagem: {len(triagem)} avaliados, {sum(t['recomendacao'] == 'avisar' for t in triagem)} com recomendação de avisar")
