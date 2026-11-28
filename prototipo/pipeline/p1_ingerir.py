"""Etapa 1, camada bruta: copia para o nosso lake o que vem de fora, sem interpretar.

Fontes neste protótipo:
  GPS da frota      exemplos/linha-<n>/gps.jsonl.gz da organização (replay de 21/11/2026)
  Chegadas          exemplos/linha-<n>/chegadas-observadas.csv (passagem por ponto calculada do GPS)
  GTFS planejado    traçados e pontos da linha, recortados do gtfs_schedule.zip
  Relatos           dados-simulados/relatos-whatsapp.csv (SIMULADO: o canal real ainda não existe)

Fontes que entram depois, com o mesmo formato de saída: API ao vivo its.mobilidade.rio,
Jaé (rj-smtr.bilhetagem) e GPS do validador (rj-smtr.monitoramento.gps_validador).
"""
import json, os
from comum import BRUTO, DADOS_PROJ, ORG, SIMULADOS, abre, grava_csv, grava_json, gtfs_linhas, le_csv, pasta

CAMPOS_GPS = ["minuto_utc", "datetime", "id_veiculo", "servico", "sentido", "latitude", "longitude",
              "velocidade", "shape_id", "trip_id"]


def rodar(linha):
    pasta(BRUTO)
    ex = os.path.join(ORG, "exemplos", f"linha-{linha}")

    gps = []
    with abre(os.path.join(ex, "gps.jsonl.gz")) as f:
        for l in f:
            bloco = json.loads(l)
            for r in bloco["registros"]:
                gps.append({"minuto_utc": bloco["minuto_utc"], **{k: r.get(k) for k in CAMPOS_GPS[1:]}})
    grava_csv(os.path.join(BRUTO, "gps.csv"), gps, CAMPOS_GPS)

    chegadas = le_csv(os.path.join(ex, "chegadas-observadas.csv"))
    grava_csv(os.path.join(BRUTO, "chegadas.csv"), chegadas)

    # GTFS: traçados que a linha usa (pelo GPS e pelo planejado) e coordenadas dos pontos
    shapes_gps = {r["shape_id"] for r in gps if r["shape_id"]}
    trips = [t for t in gtfs_linhas("trips.txt") if t["trip_short_name"] == linha]
    shapes = shapes_gps | {t["shape_id"] for t in trips}
    dir_shape = {t["shape_id"]: t["direction_id"] for t in trips}
    destino = {t["shape_id"]: t["trip_headsign"] for t in trips}
    pts = {}
    for s in gtfs_linhas("shapes.txt"):
        if s["shape_id"] in shapes:
            pts.setdefault(s["shape_id"], []).append((int(s["shape_pt_sequence"]), float(s["shape_pt_lat"]), float(s["shape_pt_lon"])))
    ids_pontos = {c["stop_id"] for c in chegadas}
    pontos = {s["stop_id"]: {"nome": s["stop_name"], "lat": float(s["stop_lat"]), "lon": float(s["stop_lon"])}
              for s in gtfs_linhas("stops.txt") if s["stop_id"] in ids_pontos}
    grava_json(os.path.join(BRUTO, "gtfs.json"), {
        "linha": linha,
        "tracados": {k: {"direction_id": dir_shape.get(k), "destino": destino.get(k),
                         "pontos": [(a, b) for _, a, b in sorted(v)]} for k, v in pts.items()},
        "pontos": pontos,
    })

    # Jaé: transações reais da linha na janela, baixadas do BigQuery rj-smtr.bilhetagem.transacao (sem colunas protegidas)
    jae_arq = os.path.join(DADOS_PROJ, "jae", f"transacoes-{linha}-2026-11-21.csv")
    jae = le_csv(jae_arq) if os.path.exists(jae_arq) else []
    if jae:
        grava_csv(os.path.join(BRUTO, "jae.csv"), jae)

    # relatos simulados por linha; linha sem arquivo fica sem relatos (o canal real ainda não existe)
    rel_arq = os.path.join(SIMULADOS, f"relatos-whatsapp-{linha}.csv")
    relatos = le_csv(rel_arq) if os.path.exists(rel_arq) else []
    grava_csv(os.path.join(BRUTO, "relatos.csv"), relatos, ["id_relato", "recebido_em", "canal", "contato", "texto"])

    print(f"  bruto: {len(gps)} registros de GPS, {len(chegadas)} chegadas, {len(pts)} traçados, "
          f"{len(pontos)} pontos, {len(jae)} embarques do Jaé, {len(relatos)} relatos simulados")
