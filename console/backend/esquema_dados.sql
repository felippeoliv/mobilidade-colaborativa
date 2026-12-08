-- Tabelas de dados de uma fonte (replay ou ao vivo). Aplicado com search_path = <schema>, public:
-- as referências ao catálogo (alerta_tipos, responsaveis) caem no public. Rodar depois de esquema.sql.
-- As tabelas de dados são recarregadas por linha pelo pipeline (pipeline/p6_carregar.py);
-- decisoes e gestao_alertas são escritas pela API e nunca apagadas pela carga.

-- ---------- replay ----------
CREATE TABLE IF NOT EXISTS replay (
  id        int PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  inicio    timestamptz NOT NULL,
  fim       timestamptz NOT NULL,
  fonte     text NOT NULL
);

-- ---------- rede ----------
CREATE TABLE IF NOT EXISTS linhas (
  linha       text PRIMARY KEY,
  nome        text NOT NULL,
  cor         text NOT NULL,                -- cor da tela (uma por linha)
  cor_gtfs    text,                         -- cor publicada no GTFS (é do consórcio, repete entre linhas)
  consorcio   text,
  operadoras  text[],
  carregado_em timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS tracados (
  shape_id      text PRIMARY KEY,
  linha         text NOT NULL REFERENCES linhas ON DELETE CASCADE,
  direction_id  int,
  sentido       text NOT NULL CHECK (sentido IN ('ida','volta','circular')),
  destino       text,
  comprimento_m real NOT NULL,
  geom          geometry(LineString, 4326) NOT NULL
);
CREATE INDEX IF NOT EXISTS tracados_linha ON tracados (linha);
-- chaves do GTFS para o feed GTFS-Realtime
ALTER TABLE linhas ADD COLUMN IF NOT EXISTS route_id text;
ALTER TABLE tracados ADD COLUMN IF NOT EXISTS trip_id text;       -- viagem do GTFS que usa o traçado (linha por frequência)

CREATE TABLE IF NOT EXISTS pontos (
  stop_id  text PRIMARY KEY,
  nome     text NOT NULL,
  geom     geometry(Point, 4326) NOT NULL
);

CREATE TABLE IF NOT EXISTS linha_pontos (
  linha     text NOT NULL REFERENCES linhas ON DELETE CASCADE,
  shape_id  text NOT NULL,
  seq       int  NOT NULL,
  stop_id   text NOT NULL REFERENCES pontos,
  pct       real,                            -- posição do ponto no traçado (0 a 1)
  PRIMARY KEY (linha, shape_id, seq)
);

-- ---------- frota ----------
CREATE TABLE IF NOT EXISTS veiculos (
  linha              text NOT NULL REFERENCES linhas ON DELETE CASCADE,
  id_veiculo         text NOT NULL,
  consorcio          text,
  operadora          text,
  min_em_viagem      int, min_sem_tracado int, min_garagem int, min_sem_sinal int,
  viagens_completas  int,
  km                 real,
  embarques          int,
  sinal_pct          int,
  tracado_pct        int,
  perfil_usuario     jsonb,
  validadores        text[],
  PRIMARY KEY (linha, id_veiculo)
);
-- qualidade do dado do GPS: % dos minutos em que algum fornecedor informou o sentido (shape_id) e, destes, % em que o
-- informado bateu com o sentido pelo movimento (pipeline/tracado.py)
ALTER TABLE veiculos ADD COLUMN IF NOT EXISTS informado_pct int;
ALTER TABLE veiculos ADD COLUMN IF NOT EXISTS informado_certo_pct int;

-- estado de cada veículo em cada minuto da janela (denso: inclui os minutos sem sinal)
CREATE TABLE IF NOT EXISTS estado_minuto (
  linha       text NOT NULL,
  id_veiculo  text NOT NULL,
  minuto      timestamptz NOT NULL,
  estado      text NOT NULL CHECK (estado IN ('em_viagem','sem_tracado','garagem','sem_sinal','fora')),
  shape_id    text,
  sentido     text,                          -- ida | volta | circular (só em viagem)
  pct         real,                          -- progresso no traçado, 0 a 1
  lat         double precision,
  lon         double precision,
  velocidade  real,
  id_viagem   text,
  dist_m      real,                          -- distância ao traçado da viagem (m); em viagem e longe = fora do traçado
  PRIMARY KEY (linha, minuto, id_veiculo),
  FOREIGN KEY (linha, id_veiculo) REFERENCES veiculos ON DELETE CASCADE
);
ALTER TABLE estado_minuto ADD COLUMN IF NOT EXISTS dist_m real;
CREATE INDEX IF NOT EXISTS estado_minuto_veic ON estado_minuto (linha, id_veiculo, minuto);

CREATE TABLE IF NOT EXISTS viagens (
  id_viagem         text PRIMARY KEY,
  linha             text NOT NULL,
  id_veiculo        text NOT NULL,
  shape_id          text,
  sentido           text,
  destino           text,
  inicio            timestamptz NOT NULL,
  fim               timestamptz NOT NULL,
  minutos           int,
  inicio_pct        int,
  fim_pct           int,
  situacao          text CHECK (situacao IN ('completa','parcial','fragmento')),
  pontos_atendidos  int,
  km                real,
  velocidade_kmh    real,
  embarques         int,
  FOREIGN KEY (linha, id_veiculo) REFERENCES veiculos ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS viagens_linha ON viagens (linha, id_veiculo);

CREATE TABLE IF NOT EXISTS embarques (
  linha         text NOT NULL REFERENCES linhas ON DELETE CASCADE,
  t             timestamptz NOT NULL,
  id_veiculo    text NOT NULL,
  id_viagem     text,
  tipo_usuario  text,
  geom          geometry(Point, 4326)
);
CREATE INDEX IF NOT EXISTS embarques_linha ON embarques (linha, t);

-- ---------- alertas ----------
CREATE TABLE IF NOT EXISTS eventos (
  id_evento        text PRIMARY KEY,
  linha            text NOT NULL REFERENCES linhas ON DELETE CASCADE,
  tipo             text NOT NULL REFERENCES alerta_tipos,
  detectado_em     timestamptz NOT NULL,
  id_veiculo       text,
  stop_id          text,
  descricao        text NOT NULL,
  evidencia        text,
  confianca        real,
  modelo_detector  text,
  destino          text,                      -- sentido por destino, como o detector escreve
  sentido          text,                      -- ida | volta | circular
  geom             geometry(Point, 4326),
  veiculos         text[] NOT NULL DEFAULT '{}',
  metricas         jsonb NOT NULL DEFAULT '{}',
  dado_sensivel    boolean NOT NULL DEFAULT false
);
ALTER TABLE eventos ADD COLUMN IF NOT EXISTS contexto jsonb NOT NULL DEFAULT '{}';   -- camadas de contexto no lugar e na hora (chuva)
ALTER TABLE eventos ADD COLUMN IF NOT EXISTS reincidente_de text;   -- id do alerta anterior do mesmo episódio que já tinha sumido (a condição voltou)
CREATE INDEX IF NOT EXISTS eventos_linha ON eventos (linha, detectado_em);

-- identidade dos alertas ao vivo entre uma carga e outra (pipeline/episodios.py). Sem chave estrangeira: a carga apaga
-- e recria os eventos da linha, mas o episódio, e com ele a tratativa do operador, continua.
CREATE TABLE IF NOT EXISTS alerta_episodios (
  linha          text NOT NULL,
  id             text NOT NULL,                -- id do alerta sem o prefixo da linha
  chave          text NOT NULL,                -- linha, tipo, sentido e veículos: não muda com o minuto nem com o ponto
  detectado_em   timestamptz NOT NULL,         -- primeira detecção
  ultimo_visto   timestamptz NOT NULL,
  reincidente_de text,
  PRIMARY KEY (linha, id)
);
CREATE INDEX IF NOT EXISTS alerta_episodios_chave ON alerta_episodios (linha, chave);

CREATE TABLE IF NOT EXISTS triagem (
  id_evento             text PRIMARY KEY REFERENCES eventos ON DELETE CASCADE,
  avaliado_em           timestamptz,
  modelo_triagem        text,
  confianca_triagem     real,
  recomendacao          text,
  texto_sugerido        text,
  justificativa         text,
  acao_operacional      text,
  relacionados          text[] NOT NULL DEFAULT '{}',
  prioridade            text,
  categoria             text,
  sla_min               int,
  horizonte             text,
  aviso_publico         text,
  responsavel_sugerido  text,
  acoes_sugeridas       text[] NOT NULL DEFAULT '{}'
);

ALTER TABLE triagem ADD COLUMN IF NOT EXISTS nivel_comunicacao text;                  -- nenhuma | generica | ativa
ALTER TABLE triagem ADD COLUMN IF NOT EXISTS parecer jsonb NOT NULL DEFAULT '{}';    -- {retro, llm}: regras não determinísticas

CREATE TABLE IF NOT EXISTS relatos (
  id_relato     text PRIMARY KEY,
  linha         text NOT NULL REFERENCES linhas ON DELETE CASCADE,
  recebido_em   timestamptz NOT NULL,
  canal         text,
  contato       text,
  texto         text,
  extraido      jsonb,
  geom          geometry(Point, 4326),
  conferencia   text,
  nota          text,
  id_evento     text,
  resposta      text,
  dado_sensivel boolean NOT NULL DEFAULT false
);

-- ---------- escrito pelo operador (a carga nunca apaga) ----------
-- decisão de aviso ao público: o formato da trilha (modelo-decisoes.csv) sai de decisoes + triagem
CREATE TABLE IF NOT EXISTS decisoes (
  id_evento       text PRIMARY KEY,
  decisao_humana  text NOT NULL CHECK (decisao_humana IN ('aceitou','ajustou','rejeitou')),
  operador        text NOT NULL,
  decidido_em     timestamptz NOT NULL,
  texto_final     text,
  gravado_em      timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE decisoes ADD COLUMN IF NOT EXISTS nivel_comunicacao text;   -- nível aprovado: generica (feed público) | ativa (feed e WhatsApp)

-- entrega do aviso publicado a quem relatou ou espera a linha (gravada pelo bot de WhatsApp)
CREATE TABLE IF NOT EXISTS entregas_aviso (
  id_evento     text PRIMARY KEY,
  publicado_em  timestamptz NOT NULL,          -- decisoes.gravado_em do aviso entregue (aviso refeito = entrega nova)
  canal         text NOT NULL DEFAULT 'whatsapp',
  enviados      int NOT NULL,
  entregue_em   timestamptz NOT NULL DEFAULT now()
);

-- ciclo de vida do alerta (uma linha por mudança, inclusive em lote)
CREATE TABLE IF NOT EXISTS gestao_alertas (
  id           bigserial PRIMARY KEY,
  id_evento    text NOT NULL,
  tipo         text NOT NULL,
  estado       text NOT NULL CHECK (estado IN ('novo','em_analise','encaminhado','resolvido','descartado')),
  responsavel  text REFERENCES responsaveis,
  acao         text,
  nota         text,
  operador     text NOT NULL,
  quando       timestamptz NOT NULL,
  gravado_em   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS gestao_evento ON gestao_alertas (id_evento, quando);

