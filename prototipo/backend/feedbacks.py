"""Gravação dos feedbacks do cidadão (formato do bot de WhatsApp). Usado pela API e pelo simulador."""
import json

TIPOS = {"checkin", "atraso", "nao_parou", "abandono"}
CAMPOS = ["lotacao", "seguranca", "ar_condicionado", "relato_livre", "localizacao_confirmada", "confianca",
          "qualificado", "pontos", "fonte", "atraso_min", "contato"]


def validar(d):
    if not isinstance(d, dict):
        return "registro deve ser objeto"
    if d.get("tipo") not in TIPOS:
        return f"tipo deve ser um de {sorted(TIPOS)}"
    if not d.get("ts"):
        return "ts obrigatório"
    return None


def gravar(cur, d, origem="whatsapp"):
    """Insere ou atualiza (mesma origem e id). A posição vem do ponto, se ele existir na base, ou de lat/lon do payload."""
    ponto = d.get("ponto") or {}
    cur.execute(
        f"""INSERT INTO feedbacks (origem, id_origem, ts, ponto_id, ponto_nome, linha, onibus, destino, tipo, tags, {", ".join(CAMPOS)}, geom, payload)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,{", ".join(["%s"] * len(CAMPOS))},
                    COALESCE((SELECT geom FROM pontos WHERE stop_id = %s),
                             CASE WHEN %s::float8 IS NOT NULL THEN ST_SetSRID(ST_MakePoint(%s::float8, %s::float8), 4326) END),
                    %s)
            ON CONFLICT (origem, id_origem) DO UPDATE SET ts = EXCLUDED.ts, payload = EXCLUDED.payload, tipo = EXCLUDED.tipo,
              tags = EXCLUDED.tags, qualificado = EXCLUDED.qualificado, confianca = EXCLUDED.confianca""",
        (origem, d.get("id"), d["ts"], ponto.get("id"), ponto.get("nome"), d.get("linha"), d.get("onibus"), d.get("destino"),
         d["tipo"], list(d.get("tags") or []), *[d.get(c) for c in CAMPOS],
         ponto.get("id"), ponto.get("lon"), ponto.get("lon"), ponto.get("lat"), json.dumps(d, ensure_ascii=False)))
