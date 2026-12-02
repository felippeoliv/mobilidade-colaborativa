"""Etapa 5, camada ouro: alertas que nascem das camadas de contexto (regra contexto-chuva-v1).

Chuva forte no traçado: estação do Alerta Rio a até 2 km de um ponto da linha, com 25 mm/h ou mais. Um alerta por
estação e episódio (leituras seguidas em nível forte); ele nasce na primeira leitura forte da janela e fica no ponto
da linha mais próximo da estação.

Entram no mesmo ouro/eventos_detectores.json da etapa de detecção, no mesmo formato. Sem bruto/contexto.json (replay,
fonte fora do ar), a etapa não faz nada. A anotação de contexto dos demais alertas é feita na triagem (p5_triar).
"""
import os
from collections import defaultdict
import contexto
from comum import BRUTO, OURO, dist_m, grava_json, hora_rio, le_json

MODELO = "contexto-chuva-v1"
RAIO_TRACADO_M = 2000
EPISODIO_S = 20 * 60            # leituras fortes a mais de 20 min uma da outra: episódios diferentes


def chuva_forte(ctx, gtfs, linha):
    pontos = gtfs.get("pontos") or {}
    por_estacao = defaultdict(list)
    for x in ctx.get("chuva") or []:
        por_estacao[x["estacao"]].append(x)
    out = []
    for est, xs in por_estacao.items():
        perto = [(dist_m(xs[0]["lat"], xs[0]["lon"], p["lat"], p["lon"]), sid, p) for sid, p in pontos.items()]
        if not perto:
            continue
        d, stop_id, ponto = min(perto, key=lambda z: z[0])
        if d > RAIO_TRACADO_M:
            continue
        na_area = sum(1 for z in perto if z[0] <= RAIO_TRACADO_M)
        episodio = []
        for x in sorted(xs, key=lambda x: x["lido_em"]) + [None]:
            mm = contexto.taxa_mm_h(x["m15"], x["h01"]) if x else 0
            if x and contexto.forte(contexto.nivel(mm)) and (not episodio or x["lido_em"] - episodio[-1]["lido_em"] <= EPISODIO_S):
                episodio.append({**x, "mm_h": mm})
                continue
            if episodio:
                ini, pico = episodio[0], max(episodio, key=lambda z: z["mm_h"])
                n = contexto.nivel(pico["mm_h"])
                out.append({
                    "detectado_em": ini["lido_em"], "tipo": "chuva", "id_veiculo": "", "stop_id": stop_id,
                    "descricao": f"{contexto.ROTULO[n].capitalize()} · estação {est} · {pico['mm_h']:.0f} mm/h · {na_area} pontos da linha na área",
                    "evidencia": f"Alerta Rio: estação {est}, a {d / 1000:.1f} km de {ponto['nome']}; {pico['m15']:.1f} mm em 15 min e "
                                 f"{pico['h01']:.1f} mm em 1 h às {hora_rio(pico['lido_em'])}; chuva forte desde {hora_rio(ini['lido_em'])}"
                                 .replace(".", ","),
                    "confianca": 0.9, "modelo_detector": MODELO, "sentido": "", "lat": ponto["lat"], "lon": ponto["lon"], "veiculos": [],
                    "metricas": {"estacao": est, "mm_h": pico["mm_h"], "mm_15min": pico["m15"], "mm_1h": pico["h01"], "mm_24h": pico["h24"],
                                 "nivel": n, "dist_estacao_m": round(d), "pontos_na_area": na_area, "leituras": len(episodio),
                                 "ultima_leitura": episodio[-1]["lido_em"]},
                    "servico": linha, "relatos": []})
            episodio = [{**x, "mm_h": mm}] if x and contexto.forte(contexto.nivel(mm)) else []
    return out


def rodar(linha):
    ctx = contexto.carregar()
    if not ctx:
        print("  contexto: sem camadas de contexto na janela")
        return
    arq = os.path.join(OURO, "eventos_detectores.json")
    eventos = [e for e in le_json(arq) if e.get("modelo_detector") != MODELO]      # reprocessar não duplica
    novos = chuva_forte(ctx, le_json(os.path.join(BRUTO, "gtfs.json")), linha)
    grava_json(arq, sorted(eventos + novos, key=lambda e: e["detectado_em"]))
    estacoes = len({x["estacao"] for x in ctx.get("chuva") or []})
    print(f"  contexto: chuva de {estacoes} estações, {len(novos)} alertas de chuva forte")
