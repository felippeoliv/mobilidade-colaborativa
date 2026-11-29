"""Etapa 5: agente de triagem. Avalia cada evento, dá confiança e sugere se vale avisar o público.

A trilha pede que a triagem não seja o mesmo modelo que detectou. Aqui os detectores são regras e a
triagem do protótipo também é por regras (triagem-regras-v1), seguindo o catálogo de alertas e as faixas calibradas.
No produto, triar() é trocada por uma chamada a um LLM que recebe o mesmo pacote (evento, eventos
relacionados, relatos e números da linha) e devolve os mesmos campos. O operador decide na tela.

Saída: ouro/triagem.json, com as colunas de decisoes.csv até justificativa, mais acao_operacional
e relacionados (eventos que provavelmente têm a mesma causa).
"""
import os
from catalogo_alertas import CATALOGO, prioridade
from comum import OURO, grava_json, hora_rio, iso, le_json

MODELO = "triagem-regras-v1"


def relacionados(e, eventos):
    """Correlação: comboio à frente costuma abrir buraco atrás. Liga eventos que dividem veículo e sentido."""
    vs = set(e["veiculos"])
    return [o["id_evento"] for o in eventos if o is not e and vs & set(o["veiculos"]) and o.get("sentido") == e.get("sentido")
            and abs(o["detectado_em"] - e["detectado_em"]) <= 45 * 60 and {e["tipo"], o["tipo"]} <= {"comboio", "buraco"}]


def triar(e, eventos, relatos):
    m, n_rel = e["metricas"], len(e["relatos"])
    rel = relacionados(e, eventos)
    base = e["confianca"]
    reforco = (f" · {n_rel} relato confirmado" if n_rel == 1 else f" · {n_rel} relatos confirmados") if n_rel else ""
    if e["tipo"] == "buraco":
        espera = max(1, round((m["proximo_chega_em"] - e["detectado_em"]) / 60))
        razao = m["maior_intervalo_s"] / m["referencia_s"]
        conf = min(0.95, base + 0.1 * n_rel + (0.05 if rel else 0))
        avisar = razao >= 3 or n_rel > 0
        comboios = [r for r in rel if next(o for o in eventos if o["id_evento"] == r)["tipo"] == "comboio"]
        causa = " · causa provável: ônibus colados à frente" if comboios else ""
        rel = comboios
        return conf, "avisar" if avisar else "nao_avisar", (
            f"Linha {e['servico']} sentido {e['sentido']}: ônibus com atraso. Próximo em cerca de {espera} min."
            if avisar else ""), (
            f"Espera {razao:.1f}x maior que o normal{reforco}{causa}".replace(".", ",", 1)), \
            "Carro reserva ou retenção do ônibus colado à frente"
    if e["tipo"] == "comboio":
        conf = min(0.95, base + 0.05 * n_rel)
        buraco_atras = any(next(o for o in eventos if o["id_evento"] == r)["tipo"] == "buraco" for r in rel)
        return conf, "nao_avisar", "", (
            f"Ônibus colados · sem efeito para quem já espera{reforco}"
            + (" · aviso no intervalo longo ligado" if buraco_atras else "")), \
            f"Retenção de {e['veiculos'][1]} · 3 a 5 min para separar os ônibus"
    if e["tipo"] == "desvio":
        if n_rel:
            return min(0.9, base + 0.15), "avisar", \
                f"Linha {e['servico']}" + (f" sentido {e['sentido']}" if e.get("sentido") else "") + ": ônibus fora do trajeto normal. Alguns pontos podem não ser atendidos.", \
                f"Fora do traçado · {m['minutos']} min · relato de ponto não atendido", \
                "Confirmação do motivo com a operadora"
        if m.get("concordantes", 0) >= 2:                 # 3 veículos ou mais no mesmo caminho: desvio da linha
            return min(0.9, base + 0.1), "avisar", \
                f"Linha {e['servico']}" + (f" sentido {e['sentido']}" if e.get("sentido") else "") + ": ônibus fora do trajeto normal. Alguns pontos podem não ser atendidos.", \
                f"Fora do traçado · {m['concordantes'] + 1} veículos no mesmo caminho · desvio da linha", \
                "Confirmação do motivo com a operadora"
        if m.get("concordantes"):
            return base, "nao_avisar", "", "Fora do traçado · 2 veículos no mesmo caminho · desvio provável", "Confirmação do motivo com a operadora"
        return max(0.2, base - 0.2), "nao_avisar", "", "Veículo único · sem relato · possível erro de GPS", "Monitoramento"
    if e["tipo"] == "sem_tracado":
        return 0.6, "nao_avisar", "", "Viagem sem traçado informado · sem impacto direto ao passageiro", \
            f"Registro da viagem de {e['id_veiculo']} pela operadora"
    if e["tipo"] == "lotacao":
        return min(0.85, base), "nao_avisar", "", (
            f"{m['relatos']} relatos independentes · mesmo sentido · confirmação via Jaé (com atraso)"), "Reforço de frota no sentido e horário · cruzamento com Jaé"
    if e["tipo"] == "assedio":
        loc = "veículo identificado e posição no GPS" if e["veiculos"] and e["lat"] is not None else "veículo não identificado"
        return (0.85 if e["veiculos"] else 0.6, "nao_avisar", "",
                f"Assédio · {loc} · protocolo de segurança · sem publicação",
                f"Acionamento da Guarda Municipal ou PM · {e['id_veiculo'] or 'linha'} · notificação à operadora")
    if e["tipo"] == "ar_condicionado":
        return (0.6, "nao_avisar", "",
                "Relato único · veículo confirmado no GPS · temperatura do validador Jaé como prova",
                f"Verificação do ar-condicionado de {e['id_veiculo']} pela operadora")
    if e["tipo"] == "nao_parou":
        return (min(0.9, base), "nao_avisar", "",
                f"Passagem no ponto confirmada no GPS{reforco or ' · 1 relato'}",
                f"Notificação à operadora · {e['id_veiculo']} · {hora_rio(e['detectado_em'])}")
    if e["tipo"] == "conducao":
        return 0.5, "nao_avisar", "", "Segurança · sem aviso público", \
            f"Fiscalização · {e['id_veiculo']} · {hora_rio(e['detectado_em'])}"
    return 0.3, "nao_avisar", "", "Tipo sem regra de triagem", ""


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
