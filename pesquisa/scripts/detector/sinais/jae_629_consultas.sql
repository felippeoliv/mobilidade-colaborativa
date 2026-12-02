-- q1: embarques por sentido
SELECT sentido, COUNT(*) AS embarques, COUNT(DISTINCT id_veiculo) AS veiculos,
  COUNTIF(latitude IS NULL) AS sem_posicao,
  COUNTIF(EXTRACT(HOUR FROM datetime_transacao)=10) AS emb_10h,
  COUNTIF(EXTRACT(HOUR FROM datetime_transacao)=11) AS emb_11h_1130,
  MIN(datetime_transacao) AS primeiro, MAX(datetime_transacao) AS ultimo,
  APPROX_QUANTILES(TIMESTAMP_DIFF(TIMESTAMP(datetime_captura), TIMESTAMP(datetime_transacao), MINUTE), 4)[OFFSET(2)] AS atraso_captura_mediana_min, APPROX_QUANTILES(TIMESTAMP_DIFF(TIMESTAMP(datetime_processamento), TIMESTAMP(datetime_transacao), MINUTE), 4)[OFFSET(2)] AS atraso_proc_mediana_min
FROM `rj-smtr.bilhetagem.transacao`
WHERE data = '2026-11-21' AND servico_jae = '629'
  AND datetime_transacao >= '2026-11-21 10:00:00' AND datetime_transacao < '2026-11-21 11:30:00'
GROUP BY sentido

-- q2: viagens apuradas
SELECT id_viagem, id_veiculo, sentido, tipo_viagem, datetime_partida, datetime_chegada, quantidade_transacao, quantidade_transacao_riocard
FROM `rj-smtr.monitoramento.monitoramento_viagem_transacao`
WHERE data = '2026-11-21' AND servico = '629'
  AND datetime_partida >= '2026-11-21 09:00:00' AND datetime_partida < '2026-11-21 11:30:00'
ORDER BY datetime_partida

-- q3: embarques por veiculo e sentido
SELECT id_veiculo, sentido, MIN(datetime_transacao) AS ini, MAX(datetime_transacao) AS fim, COUNT(*) AS n,
  APPROX_QUANTILES(TIMESTAMP_DIFF(TIMESTAMP(datetime_ultima_atualizacao), TIMESTAMP(datetime_transacao), MINUTE), 2)[OFFSET(1)] AS atraso_lake_med_min
FROM `rj-smtr.bilhetagem.transacao`
WHERE data = '2026-11-21' AND servico_jae = '629'
  AND datetime_transacao >= '2026-11-21 10:00:00' AND datetime_transacao < '2026-11-21 11:30:00'
GROUP BY 1,2 ORDER BY 1,3
