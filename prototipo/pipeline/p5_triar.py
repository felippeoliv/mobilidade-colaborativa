"""Etapa 7: triagem. Avalia cada alerta, dá confiança, sugere se vale avisar o público e em que nível.

Quatro regras do Crivo (pipeline/crivo.py), nesta ordem:
  triagem-regras-v1   determinística: confiança, recomendação, texto e ação por tipo, com o contexto do alerta (chuva)
  comunicacao-v1      determinística: nível de comunicação (nenhuma, genérica ou ativa)
  retro-decisoes-v1   aprendida: a confiança do tipo é ajustada pelo quanto o operador manteve as recomendações
                      anteriores (bruto/retro.json, gravado pelo coletor; a partir de 5 decisões do tipo)
  parecer-llm-v1      modelo de linguagem, diferente do detector: segunda leitura da recomendação (pipeline/llm.py;
                      desligada sem MC_LLM_URL). Informa o operador, não muda a recomendação.

A trilha pede que a triagem não seja o mesmo modelo que detectou: os detectores são regras de GPS; a triagem é outro
conjunto de regras e, quando ligado, um modelo de linguagem. O operador decide na tela.

Saídas: ouro/triagem.json (colunas de decisoes.csv até justificativa, mais ação, relacionados, nível de comunicação e
parecer) e ouro/eventos_detalhe.json regravado com o contexto de cada alerta.
"""
import os
import contexto, llm
from catalogo_alertas import CATALOGO, prioridade
from comum import BRUTO, OURO, grava_json, hora_rio, iso, le_json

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
            f"{m['relatos']} relatos independentes · mesmo sentido · confirmação via Jaé (com atraso)"), "Reforço de frota no sentido e horário · conferência com o Jaé"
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
    if e["tipo"] == "chuva":
        local = f"{contexto.ROTULO[m['nivel']]} na região de {m['estacao']}"
        if m.get("encerrada"):
            return 0.9, "nao_avisar", "", f"Chuva encerrada · última leitura forte às {hora_rio(m['ultima_leitura'])}", "Monitoramento"
        return (0.9, "avisar", f"Linha {e['servico']}: {local}. As viagens podem atrasar.",
                f"{m['mm_h']:.0f} mm/h na estação {m['estacao']} · {m['pontos_na_area']} pontos da linha na área",
                "Monitoramento dos intervalos e da velocidade da linha")
    return 0.3, "nao_avisar", "", "Tipo sem regra de triagem", ""


def com_contexto(e, conf, rec, texto, just, acao):
    """O contexto entra na leitura do alerta: chuva moderada ou mais aparece na justificativa; chuva forte muda a causa."""
    ch = (e.get("contexto") or {}).get("chuva")
    if not ch or e["tipo"] == "chuva" or ch["nivel"] in ("sem_chuva", "fraca"):
        return conf, rec, texto, just, acao
    if contexto.forte(ch["nivel"]):
        if e["tipo"] == "buraco" and texto:
            texto = texto.replace("ônibus com atraso.", "ônibus com atraso por causa da chuva.")
        if e["tipo"] == "desvio" and just.startswith("Veículo único"):          # sozinho e com chuva forte: alagamento é mais provável que erro
            conf, just, acao = e["confianca"], "Veículo único · sem relato · desvio por alagamento possível", "Confirmação do motivo com a operadora"
    return conf, rec, texto, just + " · " + contexto.frase_chuva(ch), acao


def nivel_comunicacao(e, rec, n_rel):
    """Genérica: aviso da linha no feed público. Ativa: mensagem a quem relatou e a quem espera no sentido afetado."""
    if rec != "avisar":
        return "nenhuma"
    m = e["metricas"]
    if e["tipo"] != "chuva" and (n_rel or (e["tipo"] == "buraco" and m.get("maior_intervalo_s", 0) >= 25 * 60)
                                 or (e["tipo"] == "desvio" and m.get("concordantes", 0) >= 2)):
        return "ativa"
    return "generica"


RETRO_MIN, RETRO_META, RETRO_PESO = 5, 0.85, 8


def retro(tipo, historico):
    """Fator de confiança do tipo pelas decisões do operador: taxa de recomendações mantidas, puxada para a meta de 85%
    enquanto há poucas decisões. Entre 0,7 e 1,1; None com menos de 5 decisões."""
    h = historico.get(tipo)
    if not h or h["decisoes"] < RETRO_MIN:
        return None
    taxa = (h["mantidas"] + RETRO_META * RETRO_PESO) / (h["decisoes"] + RETRO_PESO)
    return {"regra": "retro-decisoes-v1", "decisoes": h["decisoes"], "mantidas": h["mantidas"],
            "fator": round(max(0.7, min(1.1, taxa / RETRO_META)), 2)}


def rodar(linha):
    arq_eventos = os.path.join(OURO, "eventos_detalhe.json")
    eventos = le_json(arq_eventos)
    relatos = le_json(os.path.join(OURO, "relatos.json"))
    conf_rel = {r["id_relato"]: r["conferencia"] == "confirmado" for r in relatos}
    por_id = {r["id_relato"]: r for r in relatos}
    ctx = contexto.carregar()
    arq_retro, arq_cache = os.path.join(BRUTO, "retro.json"), os.path.join(OURO, "pareceres.json")
    historico = le_json(arq_retro) if os.path.exists(arq_retro) else {}
    cache = le_json(arq_cache) if os.path.exists(arq_cache) else {}
    ultima_chuva = max((x["lido_em"] for x in ctx.get("chuva") or []), default=0)
    for e in eventos:
        e["contexto"] = contexto.anotar(e, ctx) if ctx else {}
        if e["tipo"] == "chuva":                              # episódio sem leitura forte nas duas últimas leituras: acabou
            e["metricas"]["encerrada"] = ultima_chuva - e["metricas"]["ultima_leitura"] > 12 * 60
    triagem, usados = [], [0]
    for e in eventos:
        conf, rec, texto, just, acao = com_contexto(e, *triar(e, eventos, relatos))
        cat = CATALOGO[e["tipo"]]
        if cat["aviso_publico"] in ("nao", "proibido") and rec == "avisar":
            rec, texto = "nao_avisar", ""                     # o catálogo manda mais que a regra do tipo
        n_conf = sum(conf_rel.get(r, False) for r in e["relatos"])
        r = retro(e["tipo"], historico)
        if r:
            conf = min(0.95, conf * r["fator"])
        t = {"id_evento": e["id_evento"], "avaliado_em": iso(e["detectado_em"] + 15), "modelo_triagem": MODELO,
             "confianca_triagem": round(conf, 2), "recomendacao": rec, "texto_sugerido": texto,
             "justificativa": just, "acao_operacional": acao, "relacionados": relacionados(e, eventos),
             "prioridade": prioridade(e, n_conf), "nivel_comunicacao": nivel_comunicacao(e, rec, len(e["relatos"])),
             "categoria": cat["categoria"], "sla_min": cat["sla_min"], "horizonte": cat["horizonte"],
             "aviso_publico": cat["aviso_publico"], "responsavel_sugerido": cat["responsaveis"][0],
             "acoes_sugeridas": [a for a, _ in cat["acoes"]]}
        p = {}
        if r:
            p["retro"] = r
        # segunda leitura só onde ela pesa: aviso recomendado ou prioridade alta e média
        if llm.LIGADO and (rec == "avisar" or t["prioridade"] in ("P1", "P2")):
            x = llm.parecer(e, t, [por_id[i] for i in e["relatos"] if i in por_id], cache, usados)
            if x:
                p["llm"] = x
        t["parecer"] = p
        triagem.append(t)
    grava_json(os.path.join(OURO, "triagem.json"), triagem)
    grava_json(arq_eventos, eventos)
    if llm.LIGADO:
        vivos = {e["id_evento"] for e in eventos}
        grava_json(arq_cache, {k: v for k, v in cache.items() if k in vivos})
    print(f"  triagem: {len(triagem)} avaliados, {sum(t['recomendacao'] == 'avisar' for t in triagem)} com recomendação de avisar"
          + (f", {sum(1 for e in eventos if e['contexto'])} com contexto" if ctx else "")
          + (f", {usados[0]} pareceres novos do modelo" if llm.LIGADO else ""))
