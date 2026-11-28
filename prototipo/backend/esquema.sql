-- Esquema comum do Monitor Colaborativo (Postgres 17 + PostGIS), banco "mobilidade" na VPS, sempre no schema public:
-- catálogo de alertas, acesso e feedback do cidadão. As tabelas de dados de cada fonte ficam em esquema_dados.sql,
-- aplicado uma vez por schema (public = replay de 21/11, vivo = GPS ao vivo).
-- Idempotente: pode rodar de novo. Tempo sempre em timestamptz (UTC no banco, hora do Rio na tela). Geometria em SRID 4326.

CREATE EXTENSION IF NOT EXISTS postgis;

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
