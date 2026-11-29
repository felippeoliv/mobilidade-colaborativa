// Sorteia um ponto real do GTFS no banco do Monitor e grava ponto-atual.json.
// Linhas oferecidas = todas as linhas que passam nesse ponto (linha_pontos).
// Destinos = paradas que vêm DEPOIS do ponto no trajeto de cada linha, mais os terminais do nome da linha.
//
//   npm run sortear-ponto              → ponto aleatório
//   npm run sortear-ponto -- <stop_id> → ponto específico
const fs = require('fs');
const path = require('path');
const { Pool } = require('pg');

const pool = new Pool({ connectionString: process.env.DATABASE_URL, connectionTimeoutMillis: 8000 });
const q = (sql, p) => pool.query(sql, p).then((r) => r.rows);

// "BRS 1,3,I: Siqueira Campos" → "Siqueira Campos"; "Estação Penha :: Norte" → "Estação Penha"
const limpa = (nome) => nome.replace(/^BRS[^:]*:\s*/i, '').replace(/\s*::.*$/, '').trim();

(async () => {
  const escolhido = process.argv[2];
  const [ponto] = escolhido
    ? await q(`SELECT p.stop_id, p.nome, ST_Y(ST_Transform(p.geom,4326)) lat, ST_X(ST_Transform(p.geom,4326)) lng
               FROM pontos p WHERE p.stop_id = $1`, [escolhido])
    : await q(`SELECT p.stop_id, p.nome, ST_Y(ST_Transform(p.geom,4326)) lat, ST_X(ST_Transform(p.geom,4326)) lng
               FROM pontos p WHERE EXISTS (SELECT 1 FROM linha_pontos lp WHERE lp.stop_id = p.stop_id)
               ORDER BY random() LIMIT 1`);
  if (!ponto) throw new Error('ponto não encontrado: ' + escolhido);

  const linhas = await q(`SELECT DISTINCT l.linha, l.nome FROM linha_pontos lp JOIN linhas l USING (linha)
                          WHERE lp.stop_id = $1 ORDER BY l.linha`, [ponto.stop_id]);

  const places = new Map(); // chave normalizada → { address, short, lines:Set }
  const add = (nome, linha, endereco) => {
    const short = limpa(nome);
    if (!short || short.length < 3) return;
    const k = short.toLowerCase();
    if (!places.has(k)) places.set(k, { keys: [short], address: endereco || short, short, lines: new Set() });
    places.get(k).lines.add(linha);
  };

  for (const l of linhas) {
    // paradas depois deste ponto, em cada trajeto (shape) da linha que passa por ele
    const depois = await q(`SELECT DISTINCT ON (p.nome) p.nome, lp.seq
                            FROM linha_pontos lp JOIN pontos p USING (stop_id)
                            JOIN linha_pontos aqui ON aqui.linha = lp.linha AND aqui.shape_id = lp.shape_id AND aqui.stop_id = $2
                            WHERE lp.linha = $1 AND lp.seq > aqui.seq
                            ORDER BY p.nome, lp.seq`, [l.linha, ponto.stop_id]);
    for (const d of depois) add(d.nome, l.linha);
    // terminais do nome da linha ("Rio das Pedras - Copacabana") também valem como destino
    for (const t of l.nome.split(/\s+-\s+/)) add(t, l.linha, t);
  }

  const out = {
    sorteado_em: new Date().toISOString(),
    stop: { id: ponto.stop_id, name: limpa(ponto.nome), lat: +ponto.lat, lng: +ponto.lng, lines: linhas.map((l) => l.linha) },
    lines: Object.fromEntries(linhas.map((l) => [l.linha, { id: l.linha, desc: l.nome.replace(/\s+-\s+/, ' ↔ ') }])),
    places: [...places.values()].map((p) => ({ ...p, lines: [...p.lines] })),
  };
  fs.writeFileSync(path.join(__dirname, '..', 'ponto-atual.json'), JSON.stringify(out, null, 2) + '\n');
  console.log(`📍 ${out.stop.name} (${out.stop.id}) · ${out.stop.lat.toFixed(5)}, ${out.stop.lng.toFixed(5)}`);
  for (const l of linhas) console.log(`   🚌 ${l.linha} · ${l.nome}  →  ${out.places.filter((p) => p.lines.includes(l.linha)).length} destinos`);
  await pool.end();
})().catch((e) => { console.error('ERRO', e.message); process.exit(1); });
