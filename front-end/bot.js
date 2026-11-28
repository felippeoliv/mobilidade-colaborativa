// Bot MOBI — máquina de estados do roteiro (roteiro-perguntas.md).
// Entrada: webhooks no formato da WAHA (event "message" / "poll.vote").
// Saída: chamadas no formato da API da WAHA (POST /api/sendText, /api/sendPoll).
// Na demo, essas chamadas viram eventos para o celular simulado.

const { STOPS, LINES, findPlace, norm } = require('./data');
const db = require('./db');

// ---------- config (variáveis de ambiente, ver .env.example) ----------
const WAHA_URL = (process.env.WAHA_URL || '').replace(/\/$/, ''); // vazio = só simulador
const WAHA_API_KEY = process.env.WAHA_API_KEY || '';
const WAHA_SESSION = process.env.WAHA_SESSION || 'default';
const PUBLIC_URL = (process.env.PUBLIC_URL || 'https://valeu.rio').replace(/\/$/, '');
// Transcrição: Whisper open source local (whisper/server.py) em WHISPER_URL.
// Alternativa opcional: API compatível com OpenAI (STT_URL + STT_KEY).
const WHISPER_URL = process.env.WHISPER_URL || '';
const STT_URL = process.env.STT_URL || 'https://api.openai.com/v1/audio/transcriptions';
const STT_KEY = process.env.STT_KEY || '';
const STT_MODEL = process.env.STT_MODEL || 'whisper-1';
const STT_ON = !!(WHISPER_URL || STT_KEY);
// Transporte: 'baileys' (WA_TRANSPORT=baileys), 'waha' (WAHA_URL definido) ou só simulador.
const TRANSPORT = process.env.WA_TRANSPORT || (WAHA_URL ? 'waha' : 'sim');
const LIVE = TRANSPORT !== 'sim';
const linkHost = PUBLIC_URL.replace(/^https?:\/\//, '');
const DEMO_START_POINTS = 310; // saldo inicial só pra demo mostrar a barra de progresso
const GOAL = 500;
const REWARD = 'R$50';

let emit = () => {};
const siteSessions = new Map(); // token → { stopId, lat, lng, at }
const chats = new Map();        // chatId → estado da conversa
const users = new Map();        // chatId → { points }
const reports = [];             // "dataset MOBI"
let lastChatId = null;

let transport = null; // { typing, sendText, sendPoll } — Baileys; se nulo, usa WAHA via HTTP
function init(opts) { emit = opts.emit; transport = opts.transport || null; }

// ---------- helpers de envio (formato WAHA) ----------
// Conversas reais (não-simulador) vão de verdade pra WAHA, em fila por chat pra manter a ordem.
const isSimChat = (chatId) => !LIVE || simChats.has(chatId);
const simChats = new Set();
const outQueues = new Map(); // chatId → Promise
const wahaHeaders = () => ({ 'Content-Type': 'application/json', ...(WAHA_API_KEY ? { 'X-Api-Key': WAHA_API_KEY } : {}) });
const sleepMs = (ms) => new Promise((r) => setTimeout(r, ms));

async function wahaPost(endpoint, body) {
  const r = await fetch(WAHA_URL + endpoint, { method: 'POST', headers: wahaHeaders(), body: JSON.stringify(body) });
  if (!r.ok) throw new Error(`${endpoint} → HTTP ${r.status} ${await r.text()}`);
  return r.json().catch(() => ({}));
}
const wahaTransport = {
  async typing(chatId, ms) {
    await wahaPost('/api/startTyping', { session: WAHA_SESSION, chatId }).catch(() => {});
    await sleepMs(ms);
    await wahaPost('/api/stopTyping', { session: WAHA_SESSION, chatId }).catch(() => {});
  },
  sendText: (chatId, text) => wahaPost('/api/sendText', { session: WAHA_SESSION, chatId, text }),
  sendPoll: (chatId, name, options) => wahaPost('/api/sendPoll', { session: WAHA_SESSION, chatId, poll: { name, options, multipleAnswers: false } }),
};

function deliver(chatId, kind, args, chars) {
  if (isSimChat(chatId)) return;
  const t = transport || wahaTransport;
  const prev = outQueues.get(chatId) || Promise.resolve();
  const next = prev.then(async () => {
    // "digitando…" curto pra parecer gente e não disparar mensagens coladas
    await t.typing(chatId, Math.min(1500, 400 + chars * 6)).catch(() => {});
    await t[kind](chatId, ...args);
  }).catch((e) => {
    console.error('[WhatsApp]', e.message);
    emit({ type: 'log', dir: 'ai', endpoint: 'ERRO no envio WhatsApp', payload: { error: e.message } });
  });
  outQueues.set(chatId, next);
}

function sendText(chatId, text) {
  emit({ type: 'log', dir: 'out', endpoint: 'POST /api/sendText', payload: { session: WAHA_SESSION, chatId, text } });
  emit({ type: 'msg', chatId, msg: { kind: 'text', text } });
  deliver(chatId, 'sendText', [text], text.length);
}
// Opções de resposta. No WhatsApp real vira um menu numerado (responde "1", "2"…), que funciona
// em qualquer celular; enquete nativa só com WA_CHOICES=poll. O simulador continua com botões.
const CHOICES = process.env.WA_CHOICES || 'menu';
const KEYCAPS = ['1️⃣', '2️⃣', '3️⃣', '4️⃣', '5️⃣', '6️⃣', '7️⃣', '8️⃣', '9️⃣'];
function sendPoll(chatId, name, options) {
  const c = chats.get(chatId);
  if (c) c.pendingOptions = options;
  if (isSimChat(chatId) || CHOICES === 'poll') {
    emit({ type: 'log', dir: 'out', endpoint: 'POST /api/sendPoll', payload: { session: WAHA_SESSION, chatId, poll: { name, options, multipleAnswers: false } } });
    emit({ type: 'msg', chatId, msg: { kind: 'poll', name, options } });
    // No WhatsApp a enquete não mostra *negrito* no título: tira os asteriscos.
    deliver(chatId, 'sendPoll', [name.replace(/\*/g, ''), options], name.length);
    return;
  }
  const menu = options.map((o, i) => `${KEYCAPS[i] || i + 1 + '.'} ${o}`).join('\n');
  const hint = options.length === 1 ? `_Responde *1* pra ${options[0].toLowerCase()}_` : '_Responde com o número_ 👆';
  sendText(chatId, `${name}\n\n${menu}\n\n${hint}`);
}

// "1", "2)", "1️⃣", "opção 2" → texto da opção do último menu enviado
function resolveChoice(text, options) {
  if (!options) return null;
  const t = text.replace(/[️⃣]/g, '').trim().toLowerCase().replace(/^(op[cç][aã]o|n[uú]mero)\s*/, '');
  const m = t.match(/^(\d)\s*[.)-]?$/);
  if (!m) return null;
  return options[Number(m[1]) - 1] || null;
}

// ---------- áudio: baixa e transcreve (Whisper local; ou API, se configurada) ----------
async function transcribe(media) {
  if (!STT_ON || !media || !(media.buffer || media.url)) return '';
  let bytes = media.buffer; // Baileys já entrega o áudio baixado
  if (!bytes) {
    // A WAHA devolve a URL com o host de dentro do container; troca pelo WAHA_URL.
    const u = new URL(media.url);
    const audio = await fetch(WAHA_URL + u.pathname + u.search, { headers: wahaHeaders() });
    if (!audio.ok) throw new Error(`download do áudio → HTTP ${audio.status}`);
    bytes = await audio.arrayBuffer();
  }
  if (WHISPER_URL) {
    const r = await fetch(WHISPER_URL, { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: Buffer.from(bytes) });
    if (!r.ok) throw new Error(`whisper local → HTTP ${r.status} ${await r.text()}`);
    return ((await r.json()).text || '').trim();
  }
  const form = new FormData();
  form.append('file', new Blob([bytes], { type: (media.mimetype || 'audio/ogg').split(';')[0] }), 'audio.ogg');
  form.append('model', STT_MODEL);
  form.append('language', 'pt');
  const r = await fetch(STT_URL, { method: 'POST', headers: { Authorization: `Bearer ${STT_KEY}` }, body: form });
  if (!r.ok) throw new Error(`transcrição → HTTP ${r.status} ${await r.text()}`);
  return ((await r.json()).text || '').trim();
}
// Evento interno do backend: aparece só na demo, não no WhatsApp real.
function sysNote(chatId, text) { emit({ type: 'msg', chatId, msg: { kind: 'sys', text } }); }
function ai(label, payload) { emit({ type: 'log', dir: 'ai', endpoint: label, payload }); }

function pushState(c) {
  if (!c) return;
  const u = user(c.chatId);
  emit({
    type: 'state',
    state: {
      chatId: c.chatId, state: c.state, stop: c.stop && c.stop.name,
      line: c.line && c.line.id, bus: c.bus, eta: c.eta, dest: c.dest && c.dest.address, points: u.points,
    },
  });
}

const user = (chatId) => {
  if (!users.has(chatId)) users.set(chatId, { points: DEMO_START_POINTS });
  return users.get(chatId);
};
const rand = (a, b) => a + Math.floor(Math.random() * (b - a + 1));
const newBus = () => 'B' + rand(31000, 31999);
const hhmm = (ts) => new Date(ts).toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit', timeZone: 'America/Sao_Paulo' });
const progressBar = (p) => { const n = Math.max(0, Math.min(10, Math.round((p / GOAL) * 10))); return '▓'.repeat(n) + '░'.repeat(10 - n); };

// ---------- Etapa 0: site do QR ----------
function createSiteSession({ stopId, lat, lng, source }) {
  const stop = STOPS[stopId];
  if (!stop) throw new Error('ponto não encontrado');
  const token = Math.random().toString(36).slice(2, 7).toUpperCase();
  const s = { stopId, lat: lat ?? stop.lat, lng: lng ?? stop.lng, locationSource: source || 'ponto', at: Date.now() };
  siteSessions.set(token, s);
  emit({ type: 'log', dir: 'in', endpoint: 'POST /site/session (site do QR code)', payload: { token, ...s } });
  return { token, stop };
}

// ---------- webhook ----------
const seenIds = new Set(); // a WAHA pode reenviar o mesmo evento
const isPersonalChat = (id) => id && !/@g\.us$|@newsletter$|^status@broadcast$/.test(id);

async function handleWebhook(body) {
  emit({ type: 'log', dir: 'in', endpoint: `POST /webhook · ${body.event}`, payload: body });
  const p = body.payload || {};
  const sim = body.engine === 'SIMULADOR';
  let chatId, input;
  if (body.event === 'message') {
    if (p.fromMe) return;
    if (p.id) { if (seenIds.has(p.id)) return; seenIds.add(p.id); }
    chatId = p.from;
    const mime = (p.media && p.media.mimetype) || '';
    const isAudio = p.type === 'ptt' || (p._data && p._data.type === 'ptt') || (p.hasMedia && mime.startsWith('audio'));
    if (isAudio) {
      let text = p._transcript || '';
      if (!sim) {
        try { text = await transcribe(p.media); } catch (e) { console.error('[STT]', e.message); }
        if (!text) {
          sendText(chatId, STT_ON
            ? 'Não consegui ouvir direito seu áudio 😅 Pode mandar de novo ou escrever?'
            : 'Ainda não consigo ouvir áudio por aqui 😅 Pode escrever ou tocar numa opção?');
          return;
        }
      }
      input = { kind: 'audio', text };
      ai('AI Receptora · transcrição de áudio', { media: p.media, transcricao: text });
    } else {
      input = { kind: 'text', text: p.body || '' };
    }
  } else if (body.event === 'poll.vote') {
    const v = p.vote || {};
    if (v.fromMe) return;
    chatId = v.from;
    if (!(v.selectedOptions || []).length) return; // usuário desmarcou o voto
    input = { kind: 'vote', text: v.selectedOptions[0] };
  } else return;
  if (!isPersonalChat(chatId)) return;
  if (sim) simChats.add(chatId);
  lastChatId = chatId;
  step(chatId, input);
}

// ---------- máquina de estados ----------
// Só quem veio pelo QR inicia o fluxo: o token nasce no site do ponto, vale 30 min e é de uso único
// (uma mensagem "#TOKEN" encaminhada ou digitada à mão não dispara nada).
const TOKEN_TTL_MS = 30 * 60 * 1000;
function claimToken(text) {
  const m = text.match(/#([A-Z0-9]{5})\b/i);
  if (!m) return null;
  const token = m[1].toUpperCase();
  const s = siteSessions.get(token);
  if (!s || s.usedBy || Date.now() - s.at > TOKEN_TTL_MS) return null;
  return token;
}

function step(chatId, input) {
  const token = input.kind === 'text' && claimToken(input.text);
  if (token) { siteSessions.get(token).usedBy = chatId; return start(chatId, token); }

  const c = chats.get(chatId);
  if (!c || c.state === 'DONE') {
    // No WhatsApp real (número pessoal), o bot fica em silêncio com quem não veio pelo QR:
    // amigos e família continuam falando com você normalmente.
    if (isSimChat(chatId)) sendText(chatId, 'Oi! 👋 Pra começar, escaneia o QR code de um ponto de ônibus 🚏');
    return;
  }
  // Resposta numérica a um menu vale como se tivesse tocado na opção.
  const opts = c.pendingOptions;
  c.pendingOptions = null;
  const choice = input.kind !== 'vote' && resolveChoice(input.text, opts);
  if (choice) input = { kind: 'vote', text: choice };
  const handlers = {
    ASK_LINE: onLine, ASK_DEST: onDest, CONFIRM_DEST: onConfirmDest, MONITORING: onMonitoring,
    LATE_ASK: onLateAsk, ASK_BOARDED: onBoarded, B1: onB1, B2: onB2, B3: onB3, B4: onB4, B5: onB5, REWARD: onReward,
  };
  (handlers[c.state] || (() => {}))(c, input);
  pushState(c);
}

// Etapa 1
function start(chatId, token) {
  const site = siteSessions.get(token);
  const stop = STOPS[site.stopId];
  const c = {
    chatId, token, state: 'ASK_LINE', stop, site, line: null, dest: null, bus: null, eta: null,
    answers: {}, audio: [], usedAudio: false, locConfirmed: false, startedAt: Date.now(),
  };
  chats.set(chatId, c);
  user(chatId);
  sendText(chatId,
    '👋 Oi! Obrigado por participar do *Valeu* 💛 Seus relatos ajudam a prefeitura a colocar mais ônibus onde falta, e *cada relato vale pontos* pra ganhar *R$50 na passagem*.\n\n' +
    '*Qual ônibus você vai pegar?*\nToca na lista ou manda um 🎤 áudio.');
  sendPoll(chatId, 'Linhas deste ponto', stop.lines.map((id) => `${LINES[id].id} · ${LINES[id].desc}`));
  pushState(c);
}

function scheduleBus(c, min) {
  const etaMin = min ?? rand(4, 8);
  c.bus = newBus();
  c.eta = Date.now() + etaMin * 60000;
  return etaMin;
}

function onLine(c, input) {
  if (input.kind === 'audio') c.usedAudio = true;
  const t = norm(input.text).replace(/\s+/g, '');
  const lineId = c.stop.lines.find((id) => t.includes(norm(id))) ||
    c.stop.lines.find((id) => t.includes(norm(id).replace(/\D/g, '')));
  if (!lineId) {
    sendText(c.chatId, 'Não entendi qual linha 🤔 Escolhe uma da lista ou fala o número do ônibus.');
    return;
  }
  c.line = LINES[lineId];
  c.lineKey = lineId;
  const etaMin = scheduleBus(c);
  const km = (etaMin * 0.3).toFixed(1).replace('.', ',');
  sendText(c.chatId,
    `Anotado: *${c.line.id}* ✅\n🕐 O próximo ${c.line.id} chega em *~${etaMin} min* (está a ${km} km daqui).\n\n` +
    '*Onde você vai descer?*\nPode escrever ou mandar um 🎤 áudio.');
  c.state = 'ASK_DEST';
}

// Etapa 2
function onDest(c, input) {
  if (input.kind === 'audio') c.usedAudio = true;
  if (!input.text.trim()) return sendText(c.chatId, 'Não consegui entender 😅 Me fala de novo onde você vai descer?');
  const place = findPlace(input.text);
  if (place && !place.lines.includes(c.lineKey)) {
    sendText(c.chatId, `Hmm, *${place.short}* não fica no trajeto do ${c.line.id} 🤔\nOnde você vai descer?`);
    return;
  }
  c.dest = place
    ? { address: place.address, short: place.short, geocoded: true }
    : { address: input.text.trim().replace(/^./, (x) => x.toUpperCase()), short: input.text.trim(), geocoded: false };
  ai('Geocoding do destino', { entrada: input.text, resultado: c.dest });
  sendPoll(c.chatId, `📍 Entendi: *${c.dest.address}*, certo?`, ['✅ Isso', '✏️ Corrigir']);
  c.state = 'CONFIRM_DEST';
}

function onConfirmDest(c, input) {
  const t = norm(input.text);
  if (t.includes('corrig') || t.startsWith('nao')) {
    sendText(c.chatId, 'Beleza! Me fala de novo onde você vai descer 🙂');
    c.state = 'ASK_DEST';
    return;
  }
  if (t.includes('isso') || t.startsWith('sim') || t.includes('certo')) {
    // Etapa 3
    sendText(c.chatId, `Valeu! 🙌 Tudo certo: *${c.line.id} → ${c.dest.short}*.\n\nQuando você embarcar a gente te chama rapidinho 😉`);
    sysNote(c.chatId, `⏱ monitorando · ETA ${hhmm(c.eta)} · ônibus ${c.bus}`);
    c.state = 'MONITORING';
    return;
  }
  sendPoll(c.chatId, `📍 É *${c.dest.address}* mesmo?`, ['✅ Isso', '✏️ Corrigir']);
}

function onMonitoring(c) {
  sendText(c.chatId, `Tô de olho no seu *${c.line.id}* 👀 Assim que ele passar no ponto eu te chamo.`);
}

// ---------- Etapa 3.1: gatilhos do GPS do ônibus (simulados pelo painel) ----------
function simulate(kind, body) {
  // Os botões do painel agem sobre a conversa que falou por último (celular real ou simulador).
  const chatId = (lastChatId && chats.has(lastChatId)) ? lastChatId : ((body && body.chatId) || lastChatId);
  const c = chats.get(chatId);
  if (kind === 'reset') {
    if (chatId) { chats.delete(chatId); users.delete(chatId); }
    emit({ type: 'state', state: null });
    return { ok: true };
  }
  if (kind === 'bonus-points') {
    if (!chatId) return { ok: false, error: 'nenhuma conversa ativa' };
    const u = user(chatId);
    u.points += 200;
    emit({ type: 'log', dir: 'ai', endpoint: 'Demo · +200 pts', payload: { chatId, points: u.points } });
    if (c && c.state === 'DONE') maybeReward(c);
    pushState(c || { chatId });
    return { ok: true };
  }
  if (!c) return { ok: false, error: 'nenhuma conversa ativa' };

  if (kind === 'bus-late') {
    if (!['MONITORING', 'LATE_ASK'].includes(c.state)) return { ok: false, error: 'só funciona enquanto monitora o ônibus' };
    const lateMin = Math.max(2, Math.round((Date.now() - c.eta) / 60000) + 2);
    sysNote(c.chatId, `ETA + 2 min · ${c.line.id} ${c.bus} ainda a 900 m do ponto`);
    addReport(c, { tipo: 'atraso', atraso_min: lateMin, fonte: 'gps_frota', qualificado: true, confianca: 0.95, pontos: 0 });
    const nova = rand(3, 6);
    c.eta = Date.now() + nova * 60000;
    sendText(c.chatId,
      `😔 A gente notou que o seu *${c.line.id}* ainda não chegou. Desculpa pela espera.\n\n` +
      `Já registramos esse atraso pra prefeitura. 🕐 Nova previsão: *~${nova} min*.`);
    sendPoll(c.chatId, 'Você ainda tá no ponto?', ['⏳ Sigo esperando', '😩 Desisti']);
    c.state = 'LATE_ASK';
  } else if (kind === 'bus-passed') {
    if (!['MONITORING', 'LATE_ASK'].includes(c.state)) return { ok: false, error: 'só funciona enquanto monitora o ônibus' };
    sysNote(c.chatId, `${c.line.id} ${c.bus} passou no ponto e seguiu`);
    c.passedAt = Date.now();
    sendPoll(c.chatId, `🚌 O seu *${c.line.id}* acabou de passar no ponto. *Conseguiu pegar?*`,
      ['✅ Peguei!', '❌ Não peguei', '🚫 Passou e não parou']);
    c.state = 'ASK_BOARDED';
  } else return { ok: false, error: 'simulação desconhecida' };
  pushState(c);
  return { ok: true };
}

// Caminho A
function onLateAsk(c, input) {
  const t = norm(input.text);
  if (t.includes('desist')) {
    const pts = 5;
    user(c.chatId).points += pts;
    addReport(c, { tipo: 'abandono', qualificado: true, confianca: 0.8, pontos: pts });
    sendText(c.chatId,
      `Poxa, entendemos 😔 Registramos que você desistiu de esperar o *${c.line.id}*. Isso mostra pra prefeitura onde falta ônibus.\n\n` +
      `⭐ *+${pts} pts* por avisar.\n${progressBar(user(c.chatId).points)} *${user(c.chatId).points} / ${GOAL} pts*`);
    c.state = 'DONE';
    maybeReward(c);
    return;
  }
  if (t.includes('esper') || t.includes('sigo') || t.startsWith('sim')) {
    sendText(c.chatId, `Beleza! Tô de olho no seu *${c.line.id}* 👀 Te chamo quando ele passar.`);
    c.state = 'MONITORING';
    return;
  }
  sendPoll(c.chatId, 'Você ainda tá no ponto?', ['⏳ Sigo esperando', '😩 Desisti']);
}

// Caminho B
function onBoarded(c, input) {
  const t = norm(input.text);
  if (t.includes('nao parou') || t.includes('passou')) {
    const pts = 10;
    user(c.chatId).points += pts;
    addReport(c, { tipo: 'nao_parou', qualificado: true, confianca: 0.85, pontos: pts });
    const nova = scheduleBus(c, rand(7, 11));
    sendText(c.chatId,
      `Poxa, desculpa 😔 Registramos que o *${c.line.id}* não parou aqui. Isso vai direto pra prefeitura.\n\n` +
      `⭐ *+${pts} pts* por avisar.\n\n🕐 O próximo ${c.line.id} chega em *~${nova} min*, te chamo de novo 😉`);
    sysNote(c.chatId, `⏱ monitorando · ETA ${hhmm(c.eta)} · ônibus ${c.bus}`);
    c.state = 'MONITORING';
    return;
  }
  if (t.includes('nao peguei') || t.startsWith('nao')) {
    const nova = scheduleBus(c, rand(6, 10));
    sendText(c.chatId, `Sem problema! 🕐 O próximo ${c.line.id} chega em *~${nova} min*, te chamo de novo 😉`);
    sysNote(c.chatId, `⏱ monitorando · ETA ${hhmm(c.eta)} · ônibus ${c.bus}`);
    c.state = 'MONITORING';
    return;
  }
  if (t.includes('peguei') || t.startsWith('sim') || t.includes('embarq')) {
    sendPoll(c.chatId, `🚌 Boa viagem no *${c.line.id}*! 3 toques rápidos e você ganha *+15 pts*.\n\n*Como está a lotação?*`,
      ['🟢 Tem lugar sentado', '🟡 Em pé, tranquilo', '🔴 Lotado / apertado']);
    c.state = 'B1';
    return;
  }
  sendPoll(c.chatId, `Conseguiu pegar o *${c.line.id}*?`, ['✅ Peguei!', '❌ Não peguei', '🚫 Passou e não parou']);
}

function classify(field, text) {
  const t = norm(text);
  const rules = {
    lotacao: [['sentad', 'com_lugar'], ['vazio', 'com_lugar'], ['em pe', 'em_pe'], ['lotad', 'lotado'], ['cheio', 'lotado'], ['apertad', 'lotado']],
    seguranca: [['mais ou menos', 'medio'], ['nao', 'inseguro'], ['inseguro', 'inseguro'], ['medo', 'inseguro'], ['sim', 'seguro'], ['seguro', 'seguro'], ['tranquil', 'seguro']],
    ar: [['sem ar', 'sem_ar'], ['nao', 'quebrado'], ['quebrad', 'quebrado'], ['calor', 'quebrado'], ['quente', 'quebrado'], ['gelad', 'funcionando'], ['sim', 'funcionando'], ['funcionando', 'funcionando']],
  };
  const hit = rules[field].find(([k]) => t.includes(k));
  return hit ? hit[1] : 'nao_identificado';
}

function recordAnswer(c, field, input) {
  if (input.kind === 'audio') { c.usedAudio = true; c.audio.push(input.text); }
  c.answers[field] = { valor: classify(field, input.text), resposta: input.text, via: input.kind };
}

function onB1(c, input) {
  recordAnswer(c, 'lotacao', input);
  sendPoll(c.chatId, '*Você se sente seguro(a) nessa viagem?*', ['👍 Sim', '😐 Mais ou menos', '👎 Não']);
  c.state = 'B2';
}
function onB2(c, input) {
  recordAnswer(c, 'seguranca', input);
  sendPoll(c.chatId, '*E o ar-condicionado, tá funcionando?*', ['❄️ Sim, geladinho', '🥵 Não tá funcionando', '🚫 Ônibus sem ar']);
  c.state = 'B3';
}
function onB3(c, input) {
  recordAnswer(c, 'ar', input);
  sendPoll(c.chatId, 'Quer contar mais alguma coisa? Manda um 🎤 áudio e ganha *+5 pts bônus*.', ['Pular']);
  c.state = 'B4';
}
function onB4(c, input) {
  const skipped = norm(input.text) === 'pular' || !input.text.trim();
  if (!skipped) {
    c.relato = input.text;
    if (input.kind === 'audio') { c.audioBonus = true; c.usedAudio = true; }
  }
  const head = skipped ? 'Beleza! 🙌' : 'Recebido! 🙌';
  sendText(c.chatId, `${head} Última, vale *+5 pts*:\n📍 Confirma que você tá no ônibus?\n${linkHost}/c/${c.token}`);
  sendPoll(c.chatId, 'Ou se preferir:', ['Pular']);
  c.state = 'B5';
}
function onB5(c, input) {
  if (norm(input.text) === 'pular') return finish(c);
  sendText(c.chatId, `É só tocar no link 👉 ${linkHost}/c/${c.token} (ou "Pular")`);
}

// B5 — o link abre o site, que faz 1 leitura de localização e manda pra cá
function confirmLocation({ chatId, token, lat, lng }) {
  const byToken = token && [...chats.values()].find((x) => x.token === String(token).toUpperCase());
  const c = byToken || (!token && chats.get(chatId || lastChatId));
  if (!c || c.state !== 'B5') return { ok: false, error: 'nada pra confirmar agora' };
  c.locConfirmed = true;
  emit({ type: 'log', dir: 'in', endpoint: 'POST /confirm-location (link B5)', payload: { chatId: c.chatId, lat, lng, onibus: c.bus, distancia_do_onibus_m: rand(5, 40) } });
  sysNote(c.chatId, `📍 localização confirmada · bate com o ${c.line.id} ${c.bus}`);
  finish(c);
  pushState(c);
  return { ok: true };
}

// ---------- backend: AI receptora + avaliadora + pontos ----------
function finish(c) {
  sendText(c.chatId, 'Estou enviando seu relato ⏳');
  c.state = 'PROCESSING';
  pushState(c);

  const texto = [c.relato, ...c.audio].filter(Boolean).join(' · ');
  const tagRules = [
    [/lotad|cheio|apertad|em pe na porta/, 'superlotacao'], [/corr(e|en)do|acelerand|imprudent|freada/, 'direcao_perigosa'],
    [/assalt|roub|brig|medo|insegur|arma|estranh|suspeit/, 'seguranca'], [/\bar\b|calor|quente/, 'ar_condicionado'],
    [/quebrad|sujo|banco rasgado|goteira/, 'manutencao'], [/atras|demor/, 'atraso'],
  ];
  const tags = tagRules.filter(([re]) => re.test(norm(texto))).map(([, tag]) => tag);
  const estruturado = {
    lotacao: c.answers.lotacao && c.answers.lotacao.valor,
    seguranca: c.answers.seguranca && c.answers.seguranca.valor,
    ar_condicionado: c.answers.ar && c.answers.ar.valor,
    relato_livre: c.relato || null,
    tags,
  };
  setTimeout(() => ai('AI Receptora · estrutura o dado bruto', estruturado), 300);

  let conf = 0.55; // GPS confirma que o ônibus passou no ponto quando o usuário disse "Peguei"
  const motivos = ['gps_frota: ônibus passou no ponto (+0.55)'];
  if (c.site.locationSource !== 'ponto') { conf += 0.1; motivos.push('localização de entrada no ponto (+0.10)'); }
  if (c.locConfirmed) { conf += 0.25; motivos.push('localização B5 bate com o GPS do ônibus (+0.25)'); }
  if (c.audioBonus || c.usedAudio) { conf += 0.1; motivos.push('relato em áudio (+0.10)'); }
  if (['lotacao', 'seguranca', 'ar'].every((f) => c.answers[f])) { conf += 0.05; motivos.push('check-in completo (+0.05)'); }
  conf = Math.min(1, +conf.toFixed(2));
  const qualificado = conf >= 0.6;
  setTimeout(() => ai('AI Avaliadora · qualifica o relato', { confianca: conf, qualificado, motivos }), 700);

  setTimeout(() => {
    let pts = 0; const extras = [];
    if (qualificado) {
      pts = 15;
      if (c.audioBonus) { pts += 5; extras.push('+5 áudio'); }
      if (c.locConfirmed) { pts += 5; extras.push('+5 localização'); }
    }
    const u = user(c.chatId);
    u.points += pts;
    addReport(c, { tipo: 'checkin', ...estruturado, localizacao_confirmada: c.locConfirmed, confianca: conf, qualificado, pontos: pts });

    if (!qualificado) {
      sendText(c.chatId, 'Obrigado pelo relato! 💙 Dessa vez não conseguimos confirmar sua viagem, então ele entrou sem pontos.');
    } else {
      const base = extras.length ? `⭐ *+${pts} pontos* (${extras.join(', ')})` : `⭐ *+${pts} pontos*`;
      const falta = GOAL - u.points;
      const fim = falta > 0 ? `faltam ${falta} pra *${REWARD}* no seu cartão 🎉` : `você chegou na meta! 🎉`;
      sendText(c.chatId, `Obrigado! 💙 Relato *validado*.\n\n${base}\n${progressBar(u.points)}\n*${u.points} / ${GOAL} pts*, ${fim}`);
      const lotados = reports.filter((r) => r.tipo === 'checkin' && r.linha === c.line.id && r.lotacao === 'lotado').length;
      if (estruturado.lotacao === 'lotado') {
        sendText(c.chatId, `📊 Seu relato vai pro painel da prefeitura. Hoje *${22 + lotados} pessoas* disseram que o ${c.line.id} tá lotado nesse horário.`);
      } else {
        sendText(c.chatId, `📊 Seu relato vai pro painel da prefeitura. Hoje chegaram *${40 + reports.length} relatos* sobre o ${c.line.id}.`);
      }
    }
    c.state = 'DONE';
    maybeReward(c);
    pushState(c);
  }, 1600);
}

function maybeReward(c) {
  const u = user(c.chatId);
  if (u.points < GOAL) return;
  sendPoll(c.chatId, `🎉 *Você chegou a ${u.points} pontos!*\n\nLiberamos *${REWARD} de crédito* na sua passagem.\nConfirma o cartão final *•••• 4821*?`,
    ['✅ Confirmar', 'Usar outro cartão']);
  c.state = 'REWARD';
  pushState(c);
}

function onReward(c, input) {
  const t = norm(input.text);
  if (t.includes('confirm') || t.startsWith('sim')) {
    user(c.chatId).points -= GOAL;
    emit({ type: 'log', dir: 'ai', endpoint: 'Crédito · Jaé/RioCard (simulado)', payload: { cartao: '•••• 4821', valor: 50, chatId: c.chatId } });
    sendText(c.chatId, 'Pronto! O crédito aparece em até 24h. Valeu por melhorar o transporte do Rio 🚌💙');
    c.state = 'DONE';
  } else {
    sendText(c.chatId, 'Sem problema! Me manda os 4 últimos dígitos do cartão que você quer usar 💳');
  }
}

function addReport(c, data) {
  const r = {
    id: reports.length + 1,
    ts: new Date().toISOString(),
    ponto: { id: c.stop.id, nome: c.stop.name },
    linha: c.line && c.line.id,
    onibus: c.bus,
    destino: c.dest && c.dest.address,
    ...data,
  };
  reports.push(r);
  emit({ type: 'report', report: r });

  // Grava no Monitor Colaborativo (public.feedbacks). origem diferencia WhatsApp real do celular simulado.
  const origem = isSimChat(c.chatId) ? 'simulado' : 'whatsapp';
  db.saveReport(r, { origem })
    .then((id) => { if (id) emit({ type: 'log', dir: 'ai', endpoint: 'Banco · INSERT public.feedbacks', payload: { id, origem, tipo: r.tipo } }); })
    .catch((e) => {
      console.error('[db] não gravou o relato', r.id, e.message);
      emit({ type: 'log', dir: 'ai', endpoint: 'Banco · ERRO ao gravar', payload: { relato: r.id, erro: e.message } });
    });
}

module.exports = { init, createSiteSession, handleWebhook, simulate, confirmLocation, reports, LIVE, linkHost };
