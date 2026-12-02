"""Segunda leitura do alerta por um modelo de linguagem (regra parecer-llm-v1 do Crivo).

O modelo recebe o alerta, a evidência, o contexto e a triagem das regras, e devolve se concorda com a recomendação.
Não decide nada: o parecer aparece para o operador ao lado da triagem. Alerta com dado sensível nunca é enviado, e
texto de relato também não (só o tipo e o resultado da conferência no GPS).

Sem fornecedor fixo. Variáveis:
  MC_LLM_URL     endereço completo do serviço (ex.: http://ollama:11434/v1/chat/completions)
  MC_LLM_MODELO  nome do modelo
  MC_LLM_CHAVE   chave, quando o serviço pede
  MC_LLM_API     openai (padrão: qualquer serviço compatível com chat/completions) ou anthropic (messages)
  MC_LLM_MAX     pareceres novos por volta e por linha (3): o ciclo é de um minuto
Sem MC_LLM_URL e MC_LLM_MODELO a regra fica desligada e a triagem segue só com as regras.
"""
import hashlib, json, os, urllib.request

URL, MODELO, CHAVE = os.environ.get("MC_LLM_URL", ""), os.environ.get("MC_LLM_MODELO", ""), os.environ.get("MC_LLM_CHAVE", "")
API = os.environ.get("MC_LLM_API", "openai")
MAX_POR_VOLTA = int(os.environ.get("MC_LLM_MAX", "3"))
LIGADO = bool(URL and MODELO)
REGRA = "parecer-llm-v1"

SISTEMA = """Você revisa alertas da operação de ônibus do Rio de Janeiro para o centro de controle da SMTR.
Outro sistema, por regras, já detectou o alerta e recomendou avisar ou não o público. Você é a segunda leitura, independente.
Julgue só com o que está no pacote. Devolva apenas um objeto JSON, sem texto em volta, com os campos:
- "recomendacao": "avisar" ou "nao_avisar" (aviso ao público só quando o passageiro é afetado e o alerta é confiável)
- "nivel_comunicacao": "nenhuma", "generica" (aviso geral da linha) ou "ativa" (mensagem a quem foi afetado)
- "confianca": número de 0 a 1 de que o alerta é real
- "justificativa": uma frase curta, em português, sem dados pessoais"""


def _chamar(usuario, timeout=20):
    if API == "anthropic":
        corpo = {"model": MODELO, "max_tokens": 400, "system": SISTEMA, "messages": [{"role": "user", "content": usuario}]}
        cab = {"x-api-key": CHAVE, "anthropic-version": "2023-06-01"}
    else:
        corpo = {"model": MODELO, "messages": [{"role": "system", "content": SISTEMA}, {"role": "user", "content": usuario}]}
        cab = {"Authorization": "Bearer " + CHAVE} if CHAVE else {}
    req = urllib.request.Request(URL, data=json.dumps(corpo).encode(), headers={"Content-Type": "application/json", **cab})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        j = json.loads(r.read().decode("utf-8"))
    if API == "anthropic":
        return "".join(b.get("text", "") for b in j.get("content", []) if b.get("type") == "text")
    return j["choices"][0]["message"]["content"]


def _json(texto):
    a, b = texto.find("{"), texto.rfind("}")
    return json.loads(texto[a:b + 1])


def pacote(e, triagem, relatos):
    return {"alerta": {"tipo": e["tipo"], "linha": e.get("servico"), "sentido": e.get("sentido"), "descricao": e["descricao"],
                       "evidencia": e.get("evidencia"), "confianca_detector": e.get("confianca"), "metricas": e.get("metricas"),
                       "contexto": e.get("contexto") or {}},
            "relatos": [{"tipo": r["extraido"]["tipo_relato"], "conferencia_gps": r["conferencia"]} for r in relatos],
            "triagem_das_regras": {k: triagem[k] for k in ("recomendacao", "nivel_comunicacao", "confianca_triagem", "justificativa")}}


def parecer(e, triagem, relatos, cache, usados):
    """Parecer do modelo para um alerta, do cache quando o pacote não mudou. None: desligado, fora do limite ou falha."""
    if not LIGADO or e.get("dado_sensivel"):
        return None
    p = pacote(e, triagem, relatos)
    chave = hashlib.sha1((MODELO + json.dumps(p, sort_keys=True, ensure_ascii=False)).encode()).hexdigest()[:16]
    c = cache.get(e["id_evento"])
    if c and c["chave"] == chave:
        return c["parecer"]
    if usados[0] >= MAX_POR_VOLTA:
        return c["parecer"] if c else None                       # pacote mudou e o limite da volta acabou: fica o anterior
    usados[0] += 1
    try:
        r = _json(_chamar(json.dumps(p, ensure_ascii=False)))
        rec = r.get("recomendacao") if r.get("recomendacao") in ("avisar", "nao_avisar") else triagem["recomendacao"]
        out = {"regra": REGRA, "modelo": MODELO, "recomendacao": rec,
               "nivel_comunicacao": r.get("nivel_comunicacao") if r.get("nivel_comunicacao") in ("nenhuma", "generica", "ativa") else None,
               "confianca": max(0.0, min(1.0, float(r.get("confianca", 0)))), "justificativa": str(r.get("justificativa") or "")[:300],
               "concorda": rec == triagem["recomendacao"]}
    except Exception as x:
        print(f"    parecer: falha no modelo ({str(x)[:100]})")
        return c["parecer"] if c else None
    cache[e["id_evento"]] = {"chave": chave, "parecer": out}
    return out
