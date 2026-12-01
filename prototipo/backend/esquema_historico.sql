-- Histórico do ao vivo (schema "historico"). O schema vivo guarda só a janela móvel e é trocado a cada minuto;
-- aqui fica o que já aconteceu, acumulado dia após dia. Quem escreve é o coletor (pipeline/ao_vivo.py) e a
-- etapa de carga (pipeline/p6_carregar.py, função consolidar), na mesma transação da troca da janela.
-- Tudo é idempotente: reprocessar a mesma janela não duplica nada. Tempo em timestamptz (UTC).
-- Aplicado com search_path = historico, public (PostGIS e catálogo ficam no public).

-- até que minuto as posições de cada linha já foram consolidadas
CREATE TABLE IF NOT EXISTS consolidado (
  linha          text PRIMARY KEY,
  ate            timestamptz NOT NULL,           -- último minuto consolidado
  atualizado_em  timestamptz NOT NULL DEFAULT now()
);

-- uma linha por veículo por minuto com sinal (minuto sem sinal não é gravado: é a ausência da linha)
CREATE TABLE IF NOT EXISTS posicoes (
  linha       text NOT NULL,
  id_veiculo  text NOT NULL,
  minuto      timestamptz NOT NULL,
  estado      text NOT NULL CHECK (estado IN ('em_viagem','sem_tracado','garagem')),
  shape_id    text,
  sentido     text,
  pct         real,                              -- progresso no traçado, 0 a 1
  lat         double precision,
  lon         double precision,
  velocidade  real,
  dist_m      real,                              -- distância ao traçado da viagem (m)
  PRIMARY KEY (linha, minuto, id_veiculo)
);

-- viagem identificada pelo veículo e pelo minuto em que começou (o id da janela muda a cada carga)
CREATE TABLE IF NOT EXISTS viagens (
  linha             text NOT NULL,
  id_veiculo        text NOT NULL,
  inicio            timestamptz NOT NULL,
  fim               timestamptz NOT NULL,
  shape_id          text,
  sentido           text,
  destino           text,
  minutos           int,
  inicio_pct        int,
  fim_pct           int,
  situacao          text,
  pontos_atendidos  int,
  km                real,
  velocidade_kmh    real,
  embarques         int,
  atualizado_em     timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (linha, id_veiculo, inicio)
);
CREATE INDEX IF NOT EXISTS viagens_inicio ON viagens (linha, inicio);

-- alerta com a triagem da última volta em que apareceu; voltas = em quantas cargas ele foi visto
CREATE TABLE IF NOT EXISTS eventos (
  id_evento        text PRIMARY KEY,
  linha            text NOT NULL,
  tipo             text NOT NULL,
  detectado_em     timestamptz NOT NULL,
  id_veiculo       text,
  stop_id          text,
  descricao        text NOT NULL,
  evidencia        text,
  confianca        real,
  modelo_detector  text,
  destino          text,
  sentido          text,
  geom             geometry(Point, 4326),
  veiculos         text[] NOT NULL DEFAULT '{}',
  metricas         jsonb NOT NULL DEFAULT '{}',
  dado_sensivel    boolean NOT NULL DEFAULT false,
  prioridade       text,
  categoria        text,
  recomendacao     text,
  modelo_triagem   text,
  primeira_volta   timestamptz NOT NULL DEFAULT now(),
  ultima_volta     timestamptz NOT NULL DEFAULT now(),
  voltas           int NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS eventos_dia ON eventos (linha, detectado_em);

-- relato do cidadão já conferido no GPS. Sem contato (fica só em public.feedbacks) e sem texto quando é dado sensível.
ALTER TABLE eventos ADD COLUMN IF NOT EXISTS contexto jsonb NOT NULL DEFAULT '{}';
ALTER TABLE eventos ADD COLUMN IF NOT EXISTS nivel_comunicacao text;

CREATE TABLE IF NOT EXISTS relatos (
  id_relato      text PRIMARY KEY,
  linha          text NOT NULL,
  recebido_em    timestamptz NOT NULL,
  canal          text,
  texto          text,
  extraido       jsonb,
  conferencia    text,
  nota           text,
  id_evento      text,
  dado_sensivel  boolean NOT NULL DEFAULT false,
  atualizado_em  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS relatos_dia ON relatos (linha, recebido_em);

-- cobertura da coleta: o que a API da SMTR devolveu em cada minuto de cada linha
CREATE TABLE IF NOT EXISTS coleta (
  linha       text NOT NULL,
  minuto      timestamptz NOT NULL,
  registros   int NOT NULL,
  veiculos    int NOT NULL,
  gravado_em  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (linha, minuto)
);

-- uma linha por volta do coletor: saúde do pipeline
CREATE TABLE IF NOT EXISTS voltas (
  minuto         timestamptz PRIMARY KEY,        -- último minuto fechado da janela
  duracao_s      real NOT NULL,
  linhas_ok      text[] NOT NULL DEFAULT '{}',
  linhas_falha   text[] NOT NULL DEFAULT '{}',
  gravado_em     timestamptz NOT NULL DEFAULT now()
);

-- resumo por dia (hora do Rio) e linha
CREATE OR REPLACE VIEW resumo_dia AS
WITH p AS (
  SELECT (minuto AT TIME ZONE 'America/Sao_Paulo')::date AS dia, linha, count(*) AS posicoes,
         count(DISTINCT id_veiculo) AS veiculos, count(DISTINCT minuto) AS minutos_com_sinal
  FROM posicoes GROUP BY 1, 2),
v AS (
  SELECT (inicio AT TIME ZONE 'America/Sao_Paulo')::date AS dia, linha, count(*) FILTER (WHERE situacao <> 'fragmento') AS viagens,
         count(*) FILTER (WHERE situacao = 'completa') AS viagens_completas, round(sum(km)::numeric, 1) AS km
  FROM viagens GROUP BY 1, 2),
e AS (
  SELECT (detectado_em AT TIME ZONE 'America/Sao_Paulo')::date AS dia, linha, count(*) AS alertas
  FROM eventos GROUP BY 1, 2),
c AS (
  SELECT (minuto AT TIME ZONE 'America/Sao_Paulo')::date AS dia, linha, count(*) AS minutos_coletados
  FROM coleta GROUP BY 1, 2)
SELECT dia, linha, coalesce(c.minutos_coletados, 0) AS minutos_coletados, coalesce(p.minutos_com_sinal, 0) AS minutos_com_sinal,
       coalesce(p.veiculos, 0) AS veiculos, coalesce(p.posicoes, 0) AS posicoes, coalesce(v.viagens, 0) AS viagens,
       coalesce(v.viagens_completas, 0) AS viagens_completas, coalesce(v.km, 0) AS km, coalesce(e.alertas, 0) AS alertas
FROM c FULL JOIN p USING (dia, linha) FULL JOIN v USING (dia, linha) FULL JOIN e USING (dia, linha);
