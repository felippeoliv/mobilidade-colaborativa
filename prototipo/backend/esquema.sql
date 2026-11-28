-- Esquema do Monitor Colaborativo (Postgres 17 + PostGIS), banco "mobilidade" na VPS.
-- Idempotente: pode rodar de novo. As tabelas de dados são recarregadas por linha pelo pipeline
-- (pipeline/p6_carregar.py); decisoes e gestao_alertas são escritas pela API e nunca apagadas pela carga.
-- Tempo sempre em timestamptz (UTC no banco, hora do Rio na tela). Geometria em SRID 4326.

CREATE EXTENSION IF NOT EXISTS postgis;

-- ---------- replay ----------
CREATE TABLE IF NOT EXISTS replay (
  id        int PRIMARY KEY DEFAULT 1 CHECK (id = 1),
  inicio    timestamptz NOT NULL,
  fim       timestamptz NOT NULL,
  fonte     text NOT NULL
);

-- ---------- catálogo de alertas ----------
CREATE TABLE IF NOT EXISTS responsaveis (
  id    text PRIMARY KEY,
  nome  text NOT NULL
);

CREATE TABLE IF NOT EXISTS alerta_tipos (
  tipo           text PRIMARY KEY,
  nome           text NOT NULL,
  categoria      text NOT NULL,
  prioridade     text NOT NULL CHECK (prioridade IN ('P1','P2','P3','P4')),
  sla_min        int  NOT NULL,
  horizonte      text NOT NULL CHECK (horizonte IN ('tatico','estrategico')),
  aviso_publico  text NOT NULL CHECK (aviso_publico IN ('sim','nao','proibido')),
  dado_sensivel  boolean NOT NULL DEFAULT false,
  nota           text,
  acoes          jsonb NOT NULL,            -- [{id, rotulo}]
  responsaveis   text[] NOT NULL            -- ids, o primeiro é o sugerido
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
CREATE INDEX IF NOT EXISTS eventos_linha ON eventos (linha, detectado_em);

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

-- ---------- acesso ----------
-- senha em scrypt (hashlib do Python): "scrypt$<n>$<r>$<p>$<sal hex>$<hash hex>". Usuários criados por backend/usuarios.py.
CREATE TABLE IF NOT EXISTS usuarios (
  login       text PRIMARY KEY,
  nome        text NOT NULL,
  senha_hash  text NOT NULL,
  ativo       boolean NOT NULL DEFAULT true,
  criado_em   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sessoes (
  token_hash  text PRIMARY KEY,               -- sha256 do token do cookie; o token em si não fica no banco
  login       text NOT NULL REFERENCES usuarios ON DELETE CASCADE,
  criada_em   timestamptz NOT NULL DEFAULT now(),
  expira_em   timestamptz NOT NULL
);

-- ---------- feedback do cidadão (WhatsApp) ----------
-- Um registro por mensagem já estruturada pelo bot: checkin (a bordo, com perguntas), atraso (gerado pelo GPS),
-- nao_parou e abandono (no ponto). payload guarda o JSON recebido; interpretacao fica para a camada de LLM.
CREATE TABLE IF NOT EXISTS feedbacks (
  id                      bigserial PRIMARY KEY,
  origem                  text NOT NULL DEFAULT 'whatsapp',    -- whatsapp | simulado | exemplo
  id_origem               bigint,
  ts                      timestamptz NOT NULL,
  ponto_id                text,
  ponto_nome              text,
  linha                   text,
  onibus                  text,
  destino                 text,
  tipo                    text NOT NULL CHECK (tipo IN ('checkin','atraso','nao_parou','abandono')),
  lotacao                 text,                                -- vazio | tranquilo | cheio | lotado
  seguranca               text,                                -- alto | medio | baixo (sensação de segurança)
  ar_condicionado         text,                                -- funcionando | fraco | quebrado | sem
  relato_livre            text,
  tags                    text[] NOT NULL DEFAULT '{}',
  localizacao_confirmada  boolean,
  confianca               real,
  qualificado             boolean,
  pontos                  int,
  fonte                   text,
  atraso_min              real,
  contato                 text,                                -- id pseudônimo de quem enviou (opcional no payload)
  geom                    geometry(Point, 4326),
  payload                 jsonb NOT NULL,
  interpretacao           jsonb,
  recebido_em             timestamptz NOT NULL DEFAULT now(),
  UNIQUE (origem, id_origem)
);
CREATE INDEX IF NOT EXISTS feedbacks_linha ON feedbacks (linha, ts);
