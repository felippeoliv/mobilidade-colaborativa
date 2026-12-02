// Apaga do banco do Monitor só o que veio do bot do WhatsApp:
//   - origem = 'whatsapp'                          (conversas reais)
//   - origem = 'simulado' e id_origem >= 1e12      (celular simulado do MOBI; o db.js gera esses ids)
// Os insights desses relatos (coluna interpretacao) ficam na própria linha e vão junto.
// NÃO mexe nos simulados do pipeline do Monitor (id_origem pequeno) nem nos 'exemplo'.
//
//   npm run reset:whatsapp            → mostra o que seria apagado
//   npm run reset:whatsapp -- --apagar
const { Pool } = require('pg');
const pool = new Pool({ connectionString: process.env.DATABASE_URL, connectionTimeoutMillis: 8000 });
const FILTRO = `origem = 'whatsapp' OR (origem = 'simulado' AND id_origem >= 1000000000000)`;

(async () => {
  const c = await pool.connect();
  try {
    await c.query('BEGIN');
    const alvo = (await c.query(`SELECT origem, tipo, count(*)::int n FROM public.feedbacks WHERE ${FILTRO} GROUP BY 1, 2 ORDER BY 1, 2`)).rows;
    const total = alvo.reduce((s, r) => s + r.n, 0);
    console.log(total ? `Relatos do bot do WhatsApp: ${total}` : 'Nada do bot do WhatsApp no banco.');
    for (const r of alvo) console.log(`  ${r.origem.padEnd(9)} ${r.tipo.padEnd(10)} ${r.n}`);
    if (process.argv.includes('--apagar') && total) {
      const del = await c.query(`DELETE FROM public.feedbacks WHERE ${FILTRO}`);
      await c.query('COMMIT');
      console.log(`🗑  apagados: ${del.rowCount}`);
    } else {
      await c.query('ROLLBACK');
      if (total) console.log('(nada apagado; rode com --apagar)');
    }
    const resto = (await c.query(`SELECT origem, count(*)::int n FROM public.feedbacks GROUP BY 1 ORDER BY 1`)).rows;
    console.log('Ficam no banco:', resto.map((r) => `${r.origem}=${r.n}`).join(', '));
  } finally {
    c.release();
    await pool.end();
  }
})().catch((e) => { console.error('ERRO', e.message); process.exit(1); });
