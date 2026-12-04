"""Identidade estável dos alertas ao vivo: um episódio, um id, mesmo quando o detector o recalcula a cada ciclo.

O detector recomeça do zero a cada carga (a janela de 180 min anda) e o minuto e o ponto de um mesmo comboio ou
buraco se deslocam um pouco. O id bruto (hash do minuto) muda, a tratativa do operador, ligada ao id, fica órfã e
o alerta volta como novo. Aqui cada evento ganha uma chave que não depende do minuto nem do ponto (tipo, linha,
sentido, veículos) e é casado com o episódio já conhecido:

  - episódio visto há menos de GAP_MIN min: é o mesmo alerta, mantém o id e a hora da primeira detecção;
  - episódio sumiu por mais de GAP_MIN min e a condição voltou: alerta novo, marcado como reincidente do anterior.
"""
import hashlib, os

GAP_MIN = int(os.environ.get("MC_EPISODIO_GAP_MIN", "45"))


def chave(e, linha):
    alvo = sorted(x for x in (e.get("veiculos") or []) if x) or [e.get("id_veiculo") or "", e.get("stop_id") or ""]
    return "|".join([linha, e["tipo"], e.get("sentido") or ""] + [str(x) for x in alvo])


def _id_novo(k, t, usados):
    i = "ev-" + hashlib.sha1(f"{k}|{int(t) // 60}".encode()).hexdigest()[:8]
    while i in usados:
        i += "x"
    usados.add(i)
    return i


def reconciliar(linha, eventos, guardados, agora, gap_min=None):
    """eventos: lista do detector (id_evento bruto, tipo, detectado_em em epoch s, veiculos...).
    guardados: episódios já conhecidos desta linha [{chave, id, detectado_em, ultimo_visto, reincidente_de}].
    Retorna ({id_bruto: {id, reincidente_de, detectado_em}}, linhas a gravar na tabela de episódios)."""
    gap = (GAP_MIN if gap_min is None else gap_min) * 60
    usados = {g["id"] for g in guardados}
    por_chave = {}
    for g in guardados:
        por_chave.setdefault(g["chave"], []).append(g)
    novos, grav, tomados = {}, [], set()
    eventos = sorted(eventos, key=lambda e: (e["detectado_em"], e["id_evento"]))
    cand_eventos = {}
    for e in eventos:
        cand_eventos.setdefault(chave(e, linha), []).append(e)
    for k, es in cand_eventos.items():
        ativos = [g for g in por_chave.get(k, []) if agora - g["ultimo_visto"] <= gap]
        pares = sorted(((abs(e["detectado_em"] - g["detectado_em"]), n, m) for n, e in enumerate(es) for m, g in enumerate(ativos)))
        casado, usado_g = {}, set()
        for _, n, m in pares:                                   # casa um a um, do mais próximo no horário
            if n not in casado and m not in usado_g:
                casado[n] = ativos[m]; usado_g.add(m)
        antigos = sorted(por_chave.get(k, []), key=lambda g: g["ultimo_visto"])
        for n, e in enumerate(es):
            if n in casado:
                g = casado[n]
                r = {"id": g["id"], "reincidente_de": g.get("reincidente_de"), "detectado_em": min(g["detectado_em"], e["detectado_em"])}
                grav.append({"chave": k, "id": g["id"], "detectado_em": r["detectado_em"], "ultimo_visto": agora, "reincidente_de": r["reincidente_de"]})
            else:
                anterior = next((g["id"] for g in reversed(antigos) if g not in casado.values() and g["id"] not in tomados), None)
                if anterior:
                    tomados.add(anterior)
                novo = _id_novo(k, e["detectado_em"], usados)
                r = {"id": novo, "reincidente_de": anterior, "detectado_em": e["detectado_em"]}
                grav.append({"chave": k, "id": novo, "detectado_em": e["detectado_em"], "ultimo_visto": agora, "reincidente_de": anterior})
            novos[e["id_evento"]] = r
    return novos, grav
