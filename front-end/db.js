// Grava os relatos do MOBI na tabela public.feedbacks do Monitor Colaborativo.
// Só liga se DATABASE_URL estiver definida. Se o banco falhar, o bot segue funcionando.
//
// No Mac, o Postgres da VPS só escuta em 127.0.0.1, então abra um túnel antes:
//   npm run db-tunnel     (ssh -L 5434:127.0.0.1:5434 root@VPS)

const DATABASE_URL = process.env.DATABASE_URL || '';
let pool = null;

if (DATABASE_URL) {
  try {
    const { Pool } = require('pg');
    pool = new Pool({ connectionString: DATABASE_URL, max: 3, connectionTimeoutMillis: 5000 });
    pool.on('error', (e) => console.error('[db] erro na conexão:', e.message));
  } catch (e) {
    console.error('[db] pacote "pg" não instalado (rode npm install). Relatos ficam só na memória.');
  }
}

// id_origem precisa ser único por origem e sobreviver a reinícios do servidor.
// Usa o horário em ms + o id do relato na sessão.
const RUN_ID = Date.now();
const idOrigem = (r) => RUN_ID * 1000 + r.id;

const SQL = `
  INSERT INTO public.feedbacks
    (origem, id_origem, ts, ponto_id, ponto_nome, linha, onibus, destino, tipo,
     lotacao, seguranca, ar_condicionado, relato_livre, tags, localizacao_confirmada,
     confianca, qualificado, pontos, fonte, atraso_min, geom, payload)
  VALUES
    ($1, $2, $3, $4, $5, $6, $7, $8, $9,
     $10, $11, $12, $13, $14, $15,
     $16, $17, $18, $19, $20,
     (SELECT geom FROM public.pontos WHERE stop_id = $4), $21)
  ON CONFLICT (origem, id_origem) DO NOTHING
  RETURNING id`;

async function saveReport(r, { origem }) {
  if (!pool) return null;
  const v = [
    origem, idOrigem(r), r.ts, r.ponto && r.ponto.id, r.ponto && r.ponto.nome, r.linha, r.onibus, r.destino, r.tipo,
    r.lotacao ?? null, r.seguranca ?? null, r.ar_condicionado ?? null, r.relato_livre ?? null, r.tags || [],
    r.localizacao_confirmada ?? null, r.confianca ?? null, r.qualificado ?? null, r.pontos ?? null,
    r.fonte ?? null, r.atraso_min ?? null, JSON.stringify(r),
  ];
  const res = await pool.query(SQL, v);
  return res.rows[0] ? res.rows[0].id : null;
}

async function ping() {
  if (!pool) return { ok: false, motivo: DATABASE_URL ? 'pg não instalado' : 'DATABASE_URL vazia' };
  const r = await pool.query("SELECT current_user AS usuario, current_database() AS banco, (SELECT count(*) FROM public.feedbacks)::int AS feedbacks");
  return { ok: true, ...r.rows[0] };
}

module.exports = { saveReport, ping, enabled: () => !!pool };
