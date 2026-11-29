// Servidor MOBI — Node puro, sem dependências.
//   npm start          →  só simulador, http://localhost:3000
//   npm run live       →  lê o .env e liga na WAHA (WhatsApp real)
const http = require('http');
const fs = require('fs');
const path = require('path');
const bot = require('./bot');
const { STOPS, LINES } = require('./data');

const PORT = process.env.PORT || 3000;
const WA_NUMBER = (process.env.WA_NUMBER || '').replace(/\D/g, '');
const WEBHOOK_SECRET = process.env.WEBHOOK_SECRET || '';
const PUBLIC = path.join(__dirname, 'public');
const clients = new Set();

function broadcast(evt) {
  const data = `data: ${JSON.stringify(evt)}\n\n`;
  for (const res of clients) res.write(data);
}
const HOST = process.env.HOST || '0.0.0.0';
let transport = null;
if (process.env.WA_TRANSPORT === 'baileys') transport = require('./wa-baileys').createTransport();
bot.init({ emit: broadcast, transport });
if (transport) transport.start((evt) => bot.handleWebhook(evt).catch((e) => console.error('[bot]', e))).catch((e) => console.error('[WA] falhou ao iniciar:', e));

const readBody = (req) => new Promise((resolve, reject) => {
  let b = '';
  req.on('data', (c) => { b += c; if (b.length > 1e6) req.destroy(); });
  req.on('end', () => { try { resolve(b ? JSON.parse(b) : {}); } catch (e) { reject(e); } });
});
const json = (res, code, obj) => { res.writeHead(code, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(obj)); };
const TYPES = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.svg': 'image/svg+xml', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp', '.woff2': 'font/woff2' };
const sendFile = (res, file) => fs.readFile(path.join(PUBLIC, file), (err, data) => {
  if (err) { res.writeHead(404); return res.end('not found'); }
  res.writeHead(200, { 'Content-Type': TYPES[path.extname(file)] || 'application/octet-stream' });
  res.end(data);
});

// Quem chega pelo túnel (celular do usuário) só vê as páginas públicas.
// Painel, simulador, webhook e /sim ficam só no localhost (e pra WAHA, no Docker).
const ADMIN_TOKEN = process.env.ADMIN_TOKEN || '';
const isAdmin = (req) => !!ADMIN_TOKEN && (req.headers.cookie || '').split(/;\s*/).includes(`valeu_admin=${ADMIN_TOKEN}`);
const viaTunnel = (req) => !!(req.headers['x-forwarded-for'] || req.headers['cf-connecting-ip']);
const PUBLIC_ROUTES = [/^\/p\/[\w-]+$/, /^\/c\/[A-Z0-9]{5}$/i, /^\/api\/stop\/[\w-]+$/, /^\/api\/config$/, /^\/site\/session$/, /^\/confirm-location$/, /^\/favicon\.ico$/, /^\/(img|brand)\/[\w.-]+$/];

http.createServer(async (req, res) => {
  const url = new URL(req.url, `http://${req.headers.host}`);
  const p = url.pathname;
  try {
    // Operador: abre https://…/?k=ADMIN_TOKEN uma vez; vira cookie e libera painel, simulação e pareamento.
    if (ADMIN_TOKEN && url.searchParams.get('k') === ADMIN_TOKEN) {
      url.searchParams.delete('k');
      res.writeHead(302, {
        'Set-Cookie': `valeu_admin=${ADMIN_TOKEN}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=604800`,
        Location: url.pathname + (url.search || ''),
      });
      return res.end();
    }
    if (viaTunnel(req) && !isAdmin(req) && !PUBLIC_ROUTES.some((re) => re.test(p))) return json(res, 404, { error: 'not found' });

    if (req.method === 'GET' && p === '/events') {
      res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache', Connection: 'keep-alive' });
      res.write(': ok\n\n');
      clients.add(res);
      req.on('close', () => clients.delete(res));
      return;
    }
    // páginas reais do QR code (abertas no celular)
    if (req.method === 'GET' && /^\/p\/[\w-]+$/.test(p)) return sendFile(res, 'site.html');
    if (req.method === 'GET' && /^\/c\/[A-Z0-9]{5}$/i.test(p)) return sendFile(res, 'confirm.html');
    if (req.method === 'GET' && p === '/api/config') return json(res, 200, { waNumber: WA_NUMBER, live: bot.LIVE, linkHost: bot.linkHost, waConnected: transport ? transport.status().connected : null });

    if (req.method === 'GET' && p.startsWith('/api/stop/')) {
      const stop = STOPS[p.split('/').pop()];
      if (!stop) return json(res, 404, { error: 'ponto não encontrado' });
      return json(res, 200, { ...stop, lines: stop.lines.map((id) => LINES[id]) });
    }
    if (req.method === 'GET' && p === '/api/reports') return json(res, 200, bot.reports);
    // pareamento do WhatsApp (só localhost / túnel SSH)
    if (req.method === 'GET' && p === '/api/wa-status') {
      const f = (n) => path.join(__dirname, n);
      const code = fs.existsSync(f('wa-pair-code.txt')) ? fs.readFileSync(f('wa-pair-code.txt'), 'utf8').trim() : null;
      return json(res, 200, { connected: !!(transport && transport.status().connected), user: transport && transport.status().user, qr: fs.existsSync(f('wa-qr.png')), code });
    }
    if (req.method === 'GET' && p === '/wa-qr.png') {
      return fs.readFile(path.join(__dirname, 'wa-qr.png'), (err, data) => {
        if (err) { res.writeHead(404); return res.end(); }
        res.writeHead(200, { 'Content-Type': 'image/png', 'Cache-Control': 'no-store' }); res.end(data);
      });
    }
    if (req.method === 'POST' && p === '/site/session') return json(res, 200, bot.createSiteSession(await readBody(req)));
    if (req.method === 'POST' && p === '/webhook') {
      const body = await readBody(req);
      const fromSim = body.engine === 'SIMULADOR';
      if (WEBHOOK_SECRET && !fromSim && req.headers['x-mobi-secret'] !== WEBHOOK_SECRET) return json(res, 401, { error: 'unauthorized' });
      json(res, 200, { ok: true }); // responde logo pra WAHA não reenviar
      bot.handleWebhook(body).catch((e) => console.error('[webhook]', e));
      return;
    }
    if (req.method === 'POST' && p === '/confirm-location') return json(res, 200, bot.confirmLocation(await readBody(req)));
    if (req.method === 'POST' && p.startsWith('/sim/')) return json(res, 200, bot.simulate(p.slice(5), await readBody(req)));

    if (req.method !== 'GET') return json(res, 404, { error: 'not found' });
    const fp = path.join(PUBLIC, path.normalize(p === '/' ? '/index.html' : p));
    if (!fp.startsWith(PUBLIC)) { res.writeHead(403); return res.end(); }
    sendFile(res, path.relative(PUBLIC, fp));
  } catch (e) {
    console.error(e);
    json(res, 500, { error: e.message });
  }
}).listen(PORT, HOST, () => {
  console.log(`Valeu rodando em http://${HOST}:${PORT}`);
  console.log(bot.LIVE ? `WhatsApp REAL via ${transport ? 'Baileys' : 'WAHA'} · número do bot: ${WA_NUMBER || '(defina WA_NUMBER no .env)'}` : 'Modo simulador (sem WAHA_URL no .env)');
  console.log(`QR code do ponto: http://localhost:${PORT}/qr.html`);
});
