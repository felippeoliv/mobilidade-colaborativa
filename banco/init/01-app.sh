#!/bin/sh
# Cria o usuário da aplicação na primeira subida de um banco novo (o Postgres só roda esta pasta com o volume vazio).
# Esta pasta substitui a init da imagem do PostGIS, então as extensões são criadas aqui (as mesmas da produção).
# O esquema das tabelas o console aplica sozinho ao subir.
set -eu
psql -v ON_ERROR_STOP=1 -v senha="$APP_PASSWORD" --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS postgis_topology;
CREATE EXTENSION IF NOT EXISTS fuzzystrmatch;
CREATE EXTENSION IF NOT EXISTS postgis_tiger_geocoder;
CREATE ROLE mobilidade_app LOGIN PASSWORD :'senha';
ALTER DATABASE mobilidade OWNER TO mobilidade_app;
ALTER SCHEMA public OWNER TO mobilidade_app;
SQL
