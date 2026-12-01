"""Feed GTFS-Realtime do Monitor Colaborativo, público, a partir do ao vivo (schema vivo).

Os três componentes da especificação, em Protocol Buffers (application/x-protobuf):
  GET /gtfs-rt/vehicle-positions   posição de cada ônibus com sinal nos últimos 3 min
  GET /gtfs-rt/trip-updates        previsão de chegada nos próximos pontos de cada ônibus em viagem
  GET /gtfs-rt/service-alerts      avisos ao público que o operador publicou no console (e só esses)
  GET /gtfs-rt                     índice dos feeds, em JSON
?formato=json devolve o mesmo conteúdo em JSON, para conferir no navegador.

Chaves do GTFS programado da SMTR: route_id (linhas.route_id), stop_id e stop_sequence (linha_pontos), shape e
direction_id (tracados). As linhas são programadas por frequência, então a viagem é identificada por trip_id (a viagem
do GTFS que usa o traçado, do tipo de dia), start_date e start_time (início da viagem realizada, que o Crivo calcula).

Previsão: distância pelo traçado até o ponto, dividida pela velocidade média das viagens da linha nos últimos 90 min
(entre 8 e 30 km/h). É o mesmo cálculo que o bot do WhatsApp usa.

Service Alerts: o aviso só entra depois da decisão do operador (aceitou ou ajustou, com texto) e sai quando o alerta é
resolvido, descartado ou deixa a janela. Tipo com aviso vedado (assédio) nunca chega aqui: a API recusa o texto.

Cadência: o GPS da SMTR fecha de minuto em minuto, então o conteúdo muda a cada minuto; o feed pode ser lido a
qualquer momento (resposta guardada por 10 s). Trip Modifications não é gerado.
"""
import time
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Response
from fastapi.responses import JSONResponse
from google.protobuf.json_format import MessageToDict
from google.transit import gtfs_realtime_pb2 as rt

RIO = timezone(timedelta(hours=-3))
JANELA_SINAL_S = 180            # ônibus sem registro há mais que isso sai do feed
VALIDADE_AVISO_S = 2 * 3600     # fim do período ativo de um aviso, contado da publicação
GUARDA_S = 10
VEL_PADRAO_KMH, VEL_MIN, VEL_MAX = 15.0, 8.0, 30.0
MARGEM_PONTO_M = 40             # mais perto que isso do ponto: já passou

EFEITO = {"buraco": rt.Alert.SIGNIFICANT_DELAYS, "chuva": rt.Alert.SIGNIFICANT_DELAYS, "desvio": rt.Alert.DETOUR,
          "comboio": rt.Alert.MODIFIED_SERVICE}
SEVERIDADE = {"P1": rt.Alert.SEVERE, "P2": rt.Alert.WARNING, "P3": rt.Alert.INFO, "P4": rt.Alert.INFO}
FEEDS = {"vehicle-positions": "Vehicle Positions", "trip-updates": "Trip Updates", "service-alerts": "Service Alerts"}


def montar(app, pool):
    """Registra as rotas do feed no app. `pool` é o pool de conexões do backend."""
    guarda = {}

    def consulta(sql, params=None):
        with pool.connection() as c:
            c.execute("SELECT set_config('search_path', 'vivo, public', false)")
            return c.execute(sql, params or ()).fetchall()

    def cabecalho(ult):
        msg = rt.FeedMessage()
        msg.header.gtfs_realtime_version = "2.0"
        msg.header.incrementality = rt.FeedHeader.FULL_DATASET
        msg.header.timestamp = int(ult.timestamp()) + 60 if ult else int(time.time())      # o minuto de dado já fechado
        return msg

    def frota():
        """Último estado de cada ônibus com sinal recente, com as chaves do GTFS e o início da viagem."""
        ult = consulta("SELECT max(minuto) AS m FROM estado_minuto WHERE estado IN ('em_viagem','sem_tracado','garagem')")[0]["m"]
        if not ult:
            return None, []
        return ult, consulta("""
            SELECT DISTINCT ON (e.linha, e.id_veiculo) e.linha, e.id_veiculo, e.minuto, e.estado, e.shape_id, e.pct, e.lat, e.lon,
                   e.velocidade, v.id_viagem, l.route_id, t.direction_id, t.trip_id, t.comprimento_m, v.inicio
            FROM estado_minuto e JOIN linhas l USING (linha) LEFT JOIN tracados t ON t.shape_id = e.shape_id
                 -- a viagem em curso no traçado (o estado do minuto pode vir sem ela quando o GPS falha 1 ou 2 min)
                 LEFT JOIN LATERAL (SELECT g.id_viagem, g.inicio FROM viagens g
                                    WHERE g.linha = e.linha AND g.id_veiculo = e.id_veiculo AND g.shape_id = e.shape_id
                                      AND g.fim > e.minuto - interval '5 min' ORDER BY g.inicio DESC LIMIT 1) v ON true
            WHERE e.minuto > %s - make_interval(secs => %s) AND e.estado IN ('em_viagem','sem_tracado') AND e.lat IS NOT NULL
            ORDER BY e.linha, e.id_veiculo, e.minuto DESC""", (ult, JANELA_SINAL_S))

    def descritor(trip, r):
        if r["route_id"]:
            trip.route_id = r["route_id"]
        if r["estado"] != "em_viagem" or not r["shape_id"]:
            return
        if r["direction_id"] is not None:
            trip.direction_id = r["direction_id"]
        if r["trip_id"] and r["inicio"]:
            ini = r["inicio"].astimezone(RIO)
            trip.trip_id, trip.start_date, trip.start_time = r["trip_id"], ini.strftime("%Y%m%d"), ini.strftime("%H:%M:%S")
            trip.schedule_relationship = rt.TripDescriptor.SCHEDULED

    def posicoes():
        ult, regs = frota()
        msg = cabecalho(ult)
        for r in regs:
            e = msg.entity.add()
            e.id = f"veh-{r['linha']}-{r['id_veiculo']}"
            v = e.vehicle
            descritor(v.trip, r)
            v.vehicle.id = v.vehicle.label = r["id_veiculo"]
            v.position.latitude, v.position.longitude = r["lat"], r["lon"]
            if r["velocidade"] is not None:
                v.position.speed = r["velocidade"] / 3.6                    # km/h -> m/s
            v.timestamp = int(r["minuto"].timestamp())
        return msg

    def previsoes():
        ult, regs = frota()
        msg = cabecalho(ult)
        em_viagem = [r for r in regs if r["estado"] == "em_viagem" and r["pct"] is not None and r["comprimento_m"] and r["trip_id"] and r["inicio"]]
        if not em_viagem:
            return msg
        linhas = sorted({r["linha"] for r in em_viagem})
        vel = {x["linha"]: float(x["v"]) for x in consulta(
            """SELECT linha, avg(velocidade_kmh) AS v FROM viagens
               WHERE linha = ANY(%s) AND velocidade_kmh BETWEEN 5 AND 45 AND fim > %s - interval '90 min' GROUP BY linha""", (linhas, ult))}
        pontos = {}
        for p in consulta("""SELECT shape_id, seq, stop_id, pct FROM linha_pontos
                             WHERE linha = ANY(%s) AND pct IS NOT NULL ORDER BY shape_id, seq""", (linhas,)):
            pontos.setdefault(p["shape_id"], []).append(p)
        piso = msg.header.timestamp
        for r in em_viagem:
            v_ms = min(VEL_MAX, max(VEL_MIN, vel.get(r["linha"], VEL_PADRAO_KMH))) / 3.6
            t0, adiante = r["minuto"].timestamp(), []
            for p in pontos.get(r["shape_id"], []):
                falta = (p["pct"] - r["pct"]) * r["comprimento_m"]
                if falta > MARGEM_PONTO_M:
                    adiante.append((p, falta))
            if not adiante:
                continue
            e = msg.entity.add()
            e.id = f"tu-{r['id_viagem'] or r['linha'] + '-' + r['id_veiculo']}"
            tu = e.trip_update
            descritor(tu.trip, r)
            tu.vehicle.id = tu.vehicle.label = r["id_veiculo"]
            tu.timestamp = int(t0)
            for p, falta in adiante:
                s = tu.stop_time_update.add()
                s.stop_sequence, s.stop_id = p["seq"], p["stop_id"]
                viagem_s = falta / v_ms
                s.arrival.time = max(piso, int(t0 + viagem_s))
                s.arrival.uncertainty = int(60 + 0.2 * viagem_s)              # o erro cresce com a distância
        return msg

    def avisos():
        ult = consulta("SELECT max(minuto) AS m FROM estado_minuto")[0]["m"]
        msg = cabecalho(ult)
        regs = consulta("""
            SELECT e.id_evento, e.linha, e.tipo, e.sentido, e.stop_id, e.contexto, d.texto_final, d.gravado_em, tr.prioridade,
                   at.nome AS tipo_nome, l.route_id,
                   (SELECT min(t.direction_id) FROM tracados t WHERE t.linha = e.linha AND t.sentido = e.sentido) AS direction_id
            FROM decisoes d JOIN eventos e USING (id_evento) JOIN triagem tr USING (id_evento) JOIN alerta_tipos at USING (tipo)
                 JOIN linhas l USING (linha)
            WHERE d.texto_final IS NOT NULL AND d.decisao_humana IN ('aceitou','ajustou') AND at.aviso_publico = 'sim'
              AND d.gravado_em > now() - make_interval(secs => %s)
              AND coalesce((SELECT g.estado FROM gestao_alertas g WHERE g.id_evento = e.id_evento ORDER BY g.id DESC LIMIT 1), 'novo')
                  NOT IN ('resolvido','descartado')
            ORDER BY d.gravado_em""", (VALIDADE_AVISO_S,))
        for r in regs:
            e = msg.entity.add()
            e.id = r["id_evento"]
            a = e.alert
            per = a.active_period.add()
            per.start, per.end = int(r["gravado_em"].timestamp()), int(r["gravado_em"].timestamp()) + VALIDADE_AVISO_S
            ent = a.informed_entity.add()
            if r["route_id"]:
                ent.route_id = r["route_id"]
            if r["direction_id"] is not None:
                ent.direction_id = r["direction_id"]
            chuva = ((r["contexto"] or {}).get("chuva") or {}).get("nivel") in ("forte", "muito_forte")
            a.cause = rt.Alert.WEATHER if r["tipo"] == "chuva" or chuva else rt.Alert.UNKNOWN_CAUSE
            a.effect = EFEITO.get(r["tipo"], rt.Alert.OTHER_EFFECT)
            a.severity_level = SEVERIDADE.get(r["prioridade"], rt.Alert.INFO)
            for campo, texto in ((a.header_text, f"Linha {r['linha']}: {r['tipo_nome'].lower()}"), (a.description_text, r["texto_final"])):
                t = campo.translation.add()
                t.text, t.language = texto, "pt-BR"
        return msg

    GERA = {"vehicle-positions": posicoes, "trip-updates": previsoes, "service-alerts": avisos}

    @app.get("/gtfs-rt")
    def indice():
        return {"especificacao": "GTFS-Realtime 2.0", "formato": "application/x-protobuf (ou ?formato=json)", "acesso": "público",
                "atualizacao": "a cada minuto, quando o GPS da SMTR fecha o minuto",
                "feeds": {k: {"nome": n, "url": f"/gtfs-rt/{k}"} for k, n in FEEDS.items()}}

    @app.get("/gtfs-rt/{feed}")
    def feed_rt(feed: str, formato: str = ""):
        if feed not in GERA:
            raise HTTPException(404, "feed desconhecido")
        agora = time.time()
        g = guarda.get(feed)
        if not g or agora - g[0] > GUARDA_S:
            g = guarda[feed] = (agora, GERA[feed]())
        cab = {"Cache-Control": f"public, max-age={GUARDA_S}", "Access-Control-Allow-Origin": "*"}
        if formato == "json":
            return JSONResponse(MessageToDict(g[1], preserving_proto_field_name=True), headers=cab)
        return Response(g[1].SerializeToString(), media_type="application/x-protobuf", headers=cab)

    def resumo():
        """Números dos feeds para a tela do Crivo."""
        out = {}
        for k, f in GERA.items():
            m = f()
            out[k] = {"nome": FEEDS[k], "url": f"/gtfs-rt/{k}", "entidades": len(m.entity), "dado_de": m.header.timestamp,
                      "bytes": m.ByteSize()}
        return out

    return resumo
