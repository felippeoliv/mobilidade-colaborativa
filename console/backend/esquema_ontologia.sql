-- Ontologia da operação de ônibus: uma visão por entidade, com nomes do negócio, sobre as tabelas do ao vivo (schema
-- vivo), do acumulado (schema historico) e do comum (public). É a camada que agentes e analistas consultam.
-- A descrição de cada entidade, as relações e os processos ficam em backend/ontologia.py.
-- Sem dado pessoal: nenhum contato de cidadão; texto de relato sensível não aparece. Tempo em timestamptz (UTC);
-- hora do Rio: <coluna> AT TIME ZONE 'America/Sao_Paulo'.
-- Idempotente. Rodar depois dos outros esquemas. Visão que mudar de colunas: DROP VIEW antes.

CREATE SCHEMA IF NOT EXISTS ontologia;

-- ---------- planejamento ----------
CREATE OR REPLACE VIEW ontologia.linha AS
SELECT linha, nome, route_id, consorcio, operadoras, carregado_em AS atualizado_em FROM vivo.linhas;

CREATE OR REPLACE VIEW ontologia.tracado AS
SELECT shape_id, linha, sentido, destino, direction_id, trip_id, comprimento_m, geom FROM vivo.tracados;

CREATE OR REPLACE VIEW ontologia.ponto AS
SELECT stop_id, nome, ST_Y(geom) AS lat, ST_X(geom) AS lon, geom FROM vivo.pontos;

CREATE OR REPLACE VIEW ontologia.ponto_da_linha AS
SELECT linha, shape_id, seq AS ordem, stop_id, pct AS posicao_no_tracado FROM vivo.linha_pontos;

-- ---------- operação ----------
CREATE OR REPLACE VIEW ontologia.veiculo AS
SELECT linha, id_veiculo, consorcio, operadora, min_em_viagem, min_sem_tracado, min_garagem, min_sem_sinal, viagens_completas,
       km, embarques, sinal_pct, tracado_pct FROM vivo.veiculos;

CREATE OR REPLACE VIEW ontologia.posicao AS
SELECT linha, id_veiculo, minuto, estado, shape_id, sentido, pct AS posicao_no_tracado, lat, lon, velocidade AS velocidade_kmh,
       dist_m AS distancia_do_tracado_m, id_viagem
FROM vivo.estado_minuto WHERE estado <> 'fora';

CREATE OR REPLACE VIEW ontologia.posicao_historico AS
SELECT linha, id_veiculo, minuto, estado, shape_id, sentido, pct AS posicao_no_tracado, lat, lon, velocidade AS velocidade_kmh,
       dist_m AS distancia_do_tracado_m
FROM historico.posicoes;

CREATE OR REPLACE VIEW ontologia.viagem AS
SELECT id_viagem, linha, id_veiculo, shape_id, sentido, destino, inicio, fim, minutos, inicio_pct, fim_pct, situacao,
       pontos_atendidos, km, velocidade_kmh, embarques FROM vivo.viagens;

CREATE OR REPLACE VIEW ontologia.viagem_historico AS
SELECT linha, id_veiculo, inicio, fim, shape_id, sentido, destino, minutos, inicio_pct, fim_pct, situacao, pontos_atendidos, km,
       velocidade_kmh, embarques FROM historico.viagens;

-- ---------- demanda ----------
CREATE OR REPLACE VIEW ontologia.embarque AS
SELECT linha, t AS momento, id_veiculo, id_viagem, tipo_usuario, ST_Y(geom) AS lat, ST_X(geom) AS lon FROM vivo.embarques;

-- ---------- escuta ----------
CREATE OR REPLACE VIEW ontologia.relato AS
SELECT id, origem, ts AS momento, linha, onibus AS id_veiculo, ponto_id AS stop_id, ponto_nome, destino, tipo, lotacao, seguranca,
       ar_condicionado, atraso_min, tags, localizacao_confirmada, confianca, qualificado,
       CASE WHEN 'assedio' = ANY(tags) THEN NULL ELSE relato_livre END AS relato_livre,
       CASE WHEN 'assedio' = ANY(tags) THEN NULL ELSE interpretacao END AS interpretacao,
       ST_Y(geom) AS lat, ST_X(geom) AS lon
FROM public.feedbacks;

CREATE OR REPLACE VIEW ontologia.relato_conferido AS
SELECT id_relato, linha, recebido_em, canal, texto, extraido, conferencia, nota, id_evento AS id_alerta, dado_sensivel
FROM historico.relatos;

-- ---------- contexto ----------
CREATE OR REPLACE VIEW ontologia.leitura_chuva AS
SELECT estacao, lido_em, ST_Y(geom) AS lat, ST_X(geom) AS lon, m15 AS mm_15min, h01 AS mm_1h, h04 AS mm_4h, h24 AS mm_24h, h96 AS mm_96h,
       round(greatest(h01, 4 * m15)::numeric, 1) AS mm_h,
       CASE WHEN greatest(h01, 4 * m15) < 0.2 THEN 'sem_chuva' WHEN greatest(h01, 4 * m15) < 5 THEN 'fraca'
            WHEN greatest(h01, 4 * m15) <= 25 THEN 'moderada' WHEN greatest(h01, 4 * m15) <= 50 THEN 'forte' ELSE 'muito_forte' END AS nivel,
       geom
FROM public.contexto_chuva;

-- ---------- alerta ----------
CREATE OR REPLACE VIEW ontologia.tipo_alerta AS
SELECT tipo, nome, categoria, prioridade, sla_min AS prazo_min, horizonte, aviso_publico, dado_sensivel, nota, acoes, responsaveis
FROM public.alerta_tipos;

CREATE OR REPLACE VIEW ontologia.responsavel AS
SELECT id, nome FROM public.responsaveis;

CREATE OR REPLACE VIEW ontologia.alerta AS
SELECT e.id_evento AS id_alerta, e.linha, e.tipo, e.detectado_em, e.id_veiculo, e.veiculos, e.stop_id, e.sentido, e.destino,
       e.descricao, CASE WHEN e.dado_sensivel THEN NULL ELSE e.evidencia END AS evidencia,
       e.confianca AS confianca_deteccao, e.modelo_detector AS regra_deteccao, e.metricas, e.contexto, e.dado_sensivel,
       ST_Y(e.geom) AS lat, ST_X(e.geom) AS lon,
       t.prioridade, t.categoria, t.sla_min AS prazo_min, t.horizonte, t.confianca_triagem, t.recomendacao, t.nivel_comunicacao,
       t.texto_sugerido, t.justificativa, t.acao_operacional, t.modelo_triagem AS regra_triagem, t.parecer, t.relacionados,
       coalesce((SELECT g.estado FROM vivo.gestao_alertas g WHERE g.id_evento = e.id_evento ORDER BY g.id DESC LIMIT 1), 'novo') AS situacao,
       (SELECT d.decisao_humana FROM vivo.decisoes d WHERE d.id_evento = e.id_evento) AS decisao
FROM vivo.eventos e LEFT JOIN vivo.triagem t USING (id_evento);

CREATE OR REPLACE VIEW ontologia.alerta_historico AS
SELECT id_evento AS id_alerta, linha, tipo, detectado_em, id_veiculo, veiculos, stop_id, sentido, destino, descricao,
       CASE WHEN dado_sensivel THEN NULL ELSE evidencia END AS evidencia, confianca AS confianca_deteccao,
       modelo_detector AS regra_deteccao, metricas, contexto, dado_sensivel, ST_Y(geom) AS lat, ST_X(geom) AS lon,
       prioridade, categoria, recomendacao, nivel_comunicacao, modelo_triagem AS regra_triagem, primeira_volta, ultima_volta, voltas
FROM historico.eventos;

-- ---------- resposta ----------
CREATE OR REPLACE VIEW ontologia.decisao AS
SELECT id_evento AS id_alerta, decisao_humana AS decisao, nivel_comunicacao, operador, decidido_em, texto_final AS texto_do_aviso,
       gravado_em FROM vivo.decisoes;

CREATE OR REPLACE VIEW ontologia.tratamento AS
SELECT id, id_evento AS id_alerta, tipo, estado AS situacao, responsavel, acao, nota, operador, quando FROM vivo.gestao_alertas;

CREATE OR REPLACE VIEW ontologia.entrega_aviso AS
SELECT id_evento AS id_alerta, publicado_em, canal, enviados, entregue_em FROM vivo.entregas_aviso;

-- ---------- motor ----------
CREATE OR REPLACE VIEW ontologia.camada AS
SELECT id, nome, grupo, origem, cadencia, latencia, situacao, entidades FROM public.crivo_camadas ORDER BY ordem;

CREATE OR REPLACE VIEW ontologia.regra AS
SELECT id, nome, etapa, natureza, metodo, situacao, camadas, produz, descricao, atualizado_em FROM public.crivo_regras ORDER BY ordem;

CREATE OR REPLACE VIEW ontologia.coleta AS
SELECT linha, minuto, registros, veiculos FROM historico.coleta;

CREATE OR REPLACE VIEW ontologia.volta AS
SELECT minuto, duracao_s, linhas_ok, linhas_falha FROM historico.voltas;

CREATE OR REPLACE VIEW ontologia.resumo_dia AS
SELECT * FROM historico.resumo_dia;

-- leitura para agentes: o papel mobilidade_leitura só enxerga este schema (criado uma vez por backend/ontologia.py preparar)
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mobilidade_leitura') THEN
    GRANT USAGE ON SCHEMA ontologia TO mobilidade_leitura;
    GRANT SELECT ON ALL TABLES IN SCHEMA ontologia TO mobilidade_leitura;
  END IF;
END $$;
