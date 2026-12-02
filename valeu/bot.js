// Bot MOBI — máquina de estados do roteiro (roteiro-perguntas.md).
// Entrada: webhooks no formato da WAHA (event "message" / "poll.vote").
// Saída: chamadas no formato da API da WAHA (POST /api/sendText, /api/sendPoll).
// Na demo, essas chamadas viram eventos para o celular simulado.

const { STOPS, LINES, PLACES, findPlace, limpaFala, norm } = require('./data');
const db = require('./db');
const AI = require('./ai');
const monitor = require('./monitor');

// ---------- config (variáveis de ambiente, ver .env.exemplo) ----------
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
  if (c) { c.pendingOptions = options; c.lastPoll = { name, options }; }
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
// Vocabulário pro Whisper: linhas do ponto + paradas da linha escolhida + termos do assunto.
function sttHint(chatId) {
  const c = chats.get(chatId);
  const linhas = Object.values(LINES).map((l) => `${l.id} ${l.desc.replace(' ↔ ', ' ')}`);
  const lugares = PLACES.filter((p) => !c || !c.lineKey || p.lines.includes(c.lineKey)).map((p) => p.short).slice(0, 40);
  return `Ônibus no Rio de Janeiro. Linhas ${linhas.join(', ')}. Paradas: ${lugares.join(', ')}. Lotado, em pé, ar-condicionado, motorista, atrasado, ponto.`;
}

async function transcribe(media, hint = '') {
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
    const r = await fetch(WHISPER_URL, { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Prompt': encodeURIComponent(hint) }, body: Buffer.from(bytes) });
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
        try { text = await transcribe(p.media, sttHint(chatId)); } catch (e) { console.error('[STT]', e.message); }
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
  // uma mensagem por vez em cada conversa: a etapa consulta a IA e o GPS, e a resposta seguinte não pode passar na frente
  const prev = inQueues.get(chatId) || Promise.resolve();
  const next = prev.then(() => step(chatId, input)).catch((e) => console.error('[bot]', e));
  inQueues.set(chatId, next);
  next.then(() => { if (inQueues.get(chatId) === next) inQueues.delete(chatId); });
  await next;
}
const inQueues = new Map(); // chatId → Promise

// ---------- IA: entende a mensagem no contexto da etapa ----------
const ETAPAS = {
  ASK_LINE: 'escolher qual linha de ônibus vai pegar',
  ASK_DEST: 'dizer onde vai descer',
  CONFIRM_DEST: 'confirmar o destino entendido (ou trocar por outro)',
  MONITORING: 'esperando o ônibus no ponto (o bot avisa quando ele passar)',
  LATE_ASK: 'o ônibus atrasou: dizer se ainda está esperando ou desistiu',
  ASK_BOARDED: 'o ônibus passou no ponto: dizer se conseguiu pegar',
  B1: 'dizer como está a lotação dentro do ônibus',
  B2: 'dizer se se sente seguro(a) na viagem',
  B3: 'dizer se o ar-condicionado está funcionando',
  B4: 'contar livremente mais alguma coisa da viagem (opcional)',
  B5: 'confirmar a localização pelo link (opcional)',
  REWARD: 'confirmar o cartão para receber o crédito',
};
function aiContext(c) {
  if (!ETAPAS[c.state]) return null;
  const ctx = { etapa: ETAPAS[c.state], linha: c.line ? `${c.line.id} · ${c.line.desc}` : '', ponto: c.stop && c.stop.name };
  if (c.lastPoll && c.state !== 'ASK_DEST' && c.state !== 'MONITORING') { ctx.pergunta = c.lastPoll.name; ctx.opcoes = c.lastPoll.options; }
  if (['ASK_DEST', 'CONFIRM_DEST'].includes(c.state) && c.lineKey) ctx.destinos_da_linha = PLACES.filter((p) => p.lines.includes(c.lineKey)).map((p) => p.short);
  if (c.state === 'CONFIRM_DEST' && c.dest) ctx.destino_entendido = c.dest.short;
  if (c.dest) ctx.destino = c.dest.short;
  // dados que a IA pode usar pra responder perguntas ("quanto tempo falta?")
  if (c.eta && ['MONITORING', 'LATE_ASK', 'CONFIRM_DEST'].includes(c.state)) {
    const min = Math.round((c.eta - Date.now()) / 60000);
    ctx.previsao_do_onibus = min > 0 ? `chega em ~${min} min (ônibus ${c.bus})` : `atrasado ~${-min} min em relação à previsão`;
  }
  return ctx;
}
function repeatQuestion(c) {
  if (c.state === 'ASK_DEST') return sendText(c.chatId, '*Onde você vai descer?* Pode escrever ou mandar um 🎤 áudio.');
  if (c.state === 'MONITORING') return;
  if (c.lastPoll) sendPoll(c.chatId, c.lastPoll.name, c.lastPoll.options);
}
// Devolve um input normalizado, 'handled' (já respondeu) ou null (segue com as regras).
async function understand(c, input) {
  const ctx = aiContext(c);
  if (!AI.ON || !ctx) return null;
  let r;
  try { r = await AI.interpret(ctx, input.text); }
  catch (e) { console.error('[IA]', e.message); ai('IA · erro (seguindo com regras)', { erro: e.message }); return null; }
  ai('IA · interpretação', { etapa: c.state, mensagem: input.text, ...r });
  if (r.relato) (c.relatosIA = c.relatosIA || []).push(r.relato);
  const kind = input.kind === 'audio' ? 'audio' : 'vote';
  // disse que já embarcou antes do GPS avisar: vai direto pro check-in
  if (r.embarcou && ['MONITORING', 'LATE_ASK', 'ASK_BOARDED'].includes(c.state)) {
    c.state = 'ASK_BOARDED'; c.selfBoarded = true;
    onBoarded(c, { kind, text: '✅ Peguei!' });
    return 'handled';
  }
  // entendeu a resposta E a pessoa disse algo que pede reação ("tá um sufoco"): reage antes da próxima pergunta
  const reage = () => { if (r.resposta) sendText(c.chatId, r.resposta); };
  if (r.opcao) { reage(); return { kind, text: r.opcao, raw: input.text }; }
  if (r.destino && ['ASK_DEST', 'CONFIRM_DEST'].includes(c.state)) { reage(); return { kind: input.kind, text: r.destino, raw: input.text }; }
  if (r.pular && ['B4', 'B5'].includes(c.state)) return { kind, text: 'Pular', raw: input.text };
  if (c.state === 'B4' && (r.relato || !r.resposta)) return { kind: input.kind, text: r.relato || input.text, raw: input.text };
  if (r.destino_fora_da_lista && c.state === 'ASK_DEST') return { kind: input.kind, text: r.destino_fora_da_lista, raw: input.text };
  if (r.resposta) {
    sendText(c.chatId, r.resposta);
    repeatQuestion(c);
    return 'handled';
  }
  return null;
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

async function step(chatId, input) {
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
  if (input.kind !== 'vote' && input.text.trim()) {
    (c.falas = c.falas || []).push(input.text.trim());
    const r = await understand(c, input);
    if (r === 'handled') { pushState(c); return; }
    if (r) input = r;
  }
  const handlers = {
    ASK_LINE: onLine, ASK_DEST: onDest, CONFIRM_DEST: onConfirmDest, MONITORING: onMonitoring,
    LATE_ASK: onLateAsk, ASK_BOARDED: onBoarded, B1: onB1, B2: onB2, B3: onB3, B4: onB4, B5: onB5, REWARD: onReward,
  };
  await (handlers[c.state] || (() => {}))(c, input);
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

// Sem o Monitor ligado (modo demonstração): ônibus e previsão simulados.
function scheduleBus(c, min) {
  const etaMin = min ?? rand(4, 8);
  c.bus = newBus();
  c.eta = c.promised = Date.now() + etaMin * 60000;
  c.real = false; c.lateCount = 0; c.semSinal = 0;
  return etaMin;
}

// Próximo ônibus de verdade: o primeiro da linha a caminho do ponto no GPS ao vivo (Monitor Colaborativo).
// Devolve { etaMin, km } · { vazio: true } se o GPS está em dia e não há ônibus vindo · null se o Monitor não respondeu.
async function realBus(c, skip) {
  let pv = null;
  try { pv = await monitor.previsao(c.stop.id, c.line.id); } catch (e) { console.error('[monitor]', e.message); }
  if (!pv) return null;
  const prox = pv.proximos.find((x) => x.id_veiculo !== skip);
  c.real = true; c.lateCount = 0; c.semSinal = 0;
  if (!prox) { c.bus = null; c.eta = c.promised = null; return { vazio: true }; }
  const etaMin = Math.max(1, prox.eta_min);
  c.bus = prox.id_veiculo;
  c.eta = c.promised = Date.now() + etaMin * 60000;
  ai('Monitor · previsão pelo GPS ao vivo', { ponto: c.stop.id, linha: c.line.id, ...prox, dado_de_min_atras: pv.idade_min });
  return { etaMin, km: (prox.dist_m / 1000).toFixed(1).replace('.', ',') };
}
// Escolhe o próximo ônibus (real se der, simulado se não) e devolve a frase da previsão.
async function nextBus(c, { skip, simMin } = {}) {
  const r = await realBus(c, skip);
  if (r && r.vazio) return `🕐 Agora não tem nenhum ${c.line.id} a caminho deste ponto no GPS. Fico de olho e te chamo quando aparecer um 👀`;
  if (r) return `🕐 O próximo ${c.line.id} chega em *~${r.etaMin} min* (está a ${r.km} km daqui).`;
  const etaMin = scheduleBus(c, simMin);
  return `🕐 O próximo ${c.line.id} chega em *~${etaMin} min* (está a ${(etaMin * 0.3).toFixed(1).replace('.', ',')} km daqui).`;
}
const monitorNote = (c) => sysNote(c.chatId, c.bus ? `⏱ monitorando · ETA ${hhmm(c.eta)} · ônibus ${c.bus}${c.real ? ' · GPS ao vivo' : ''}` : '⏱ monitorando · sem ônibus a caminho no GPS');

async function onLine(c, input) {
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
  const prev = await nextBus(c);
  sendText(c.chatId,
    `Anotado: *${c.line.id}* ✅\n${prev}\n\n` +
    '*Onde você vai descer?*\nPode escrever ou mandar um 🎤 áudio.');
  c.state = 'ASK_DEST';
}

// Etapa 2
// Exemplos de destino da linha: os terminais (estão no nome da linha) primeiro, depois outras paradas do caminho.
function destExamples(c, n = 3) {
  const daLinha = PLACES.filter((p) => p.lines.includes(c.lineKey));
  const terminais = daLinha.filter((p) => norm(c.line.desc).includes(norm(p.short)));
  const outros = daLinha.filter((p) => !terminais.includes(p));
  return [...terminais, ...outros].slice(0, n).map((p) => `*${p.short}*`);
}

function onDest(c, input) {
  if (input.kind === 'audio') c.usedAudio = true;
  if (!input.text.trim()) return sendText(c.chatId, 'Não consegui entender 😅 Me fala de novo onde você vai descer?');
  const place = findPlace(input.text, c.lineKey);
  const ex = destExamples(c).join(', ');
  if (place && !place.lines.includes(c.lineKey)) {
    sendText(c.chatId, `Hmm, *${place.short}* não fica no trajeto do ${c.line.id} 🤔\nOnde você vai descer? Ex.: ${ex}`);
    return;
  }
  if (!place && !c.destMiss) {
    // 1ª vez sem achar: pede de novo com exemplos reais do trajeto. Na 2ª, aceita o texto livre (geocoding no backend).
    c.destMiss = 1;
    sendText(c.chatId, `Não achei *${limpaFala(input.text)}* no trajeto do ${c.line.id} 🤔\nMe fala o nome de um ponto ou bairro do caminho, por exemplo: ${ex}.`);
    return;
  }
  c.dest = place
    ? { address: place.address, short: place.short, geocoded: true }
    : { address: limpaFala(input.text).replace(/^./, (x) => x.toUpperCase()), short: limpaFala(input.text), geocoded: false };
  ai('Geocoding do destino', { entrada: input.text, resultado: c.dest });
  sendPoll(c.chatId, `📍 Entendi: *${c.dest.address}*, certo?`, ['✅ Isso', '✏️ Corrigir']);
  c.state = 'CONFIRM_DEST';
}

function onConfirmDest(c, input) {
  const t = norm(input.text);
  if (t.includes('corrig') || t === 'nao' || t.startsWith('nao,') || t.startsWith('nao ')) {
    // "não, vou descer em X" já traz o destino novo
    const resto = input.text.replace(/^\s*n[ãa]o[,!.]?\s*/i, '');
    if (resto.trim() && findPlace(resto, c.lineKey)) { c.state = 'ASK_DEST'; c.destMiss = 0; return onDest(c, { ...input, text: resto }); }
    sendText(c.chatId, 'Beleza! Me fala de novo onde você vai descer 🙂');
    c.state = 'ASK_DEST';
    c.destMiss = 0;
    return;
  }
  if (t.includes('isso') || t.includes('certo') || /^(sim|s|ok|okay|beleza|blz|pode|exato|correto|confirm|perfeito|uhum|aham|👍)/.test(t.replace(/^[^a-z0-9👍]+/, ''))) {
    // Etapa 3
    sendText(c.chatId, `Valeu! 🙌 Tudo certo: *${c.line.id} → ${c.dest.short}*.\n\nQuando você embarcar a gente te chama rapidinho 😉`);
    monitorNote(c);
    c.state = 'MONITORING';
    return;
  }
  // a pessoa escreveu/falou outro destino em vez de confirmar
  if (findPlace(input.text, c.lineKey) || input.kind === 'audio' || input.text.trim().length > 3) {
    c.state = 'ASK_DEST';
    c.destMiss = 0;
    return onDest(c, input);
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
    busLate(c, { lateMin: Math.max(2, Math.round((Date.now() - c.eta) / 60000) + 2), novaMin: rand(3, 6), distM: 900 });
  } else if (kind === 'bus-passed') {
    if (!['MONITORING', 'LATE_ASK'].includes(c.state)) return { ok: false, error: 'só funciona enquanto monitora o ônibus' };
    busPassed(c);
  } else return { ok: false, error: 'simulação desconhecida' };
  pushState(c);
  return { ok: true };
}

// O ônibus não chegou na previsão: registra o atraso e pergunta se a pessoa segue no ponto.
function busLate(c, { lateMin, novaMin, distM }) {
  sysNote(c.chatId, `ETA + 2 min · ${c.line.id} ${c.bus} ainda a ${distM} m do ponto`);
  addReport(c, { tipo: 'atraso', atraso_min: lateMin, fonte: 'gps_frota', qualificado: true, confianca: 0.95, pontos: 0 });
  c.eta = c.promised = Date.now() + novaMin * 60000;
  c.lateCount = (c.lateCount || 0) + 1;
  sendText(c.chatId,
    `😔 A gente notou que o seu *${c.line.id}* ainda não chegou. Desculpa pela espera.\n\n` +
    `Já registramos esse atraso pra prefeitura. 🕐 Nova previsão: *~${novaMin} min*.`);
  sendPoll(c.chatId, 'Você ainda tá no ponto?', ['⏳ Sigo esperando', '😩 Desisti']);
  c.state = 'LATE_ASK';
}
// O ônibus passou no ponto: pergunta se a pessoa embarcou.
function busPassed(c) {
  sysNote(c.chatId, `${c.line.id} ${c.bus} passou no ponto e seguiu`);
  c.passedAt = Date.now();
  sendPoll(c.chatId, `🚌 O seu *${c.line.id}* acabou de passar no ponto. *Conseguiu pegar?*`,
    ['✅ Peguei!', '❌ Não peguei', '🚫 Passou e não parou']);
  c.state = 'ASK_BOARDED';
}

// ---------- Etapa 3.1 de verdade: o GPS ao vivo do Monitor dispara os gatilhos ----------
const WATCH_MS = 30000;
async function watchBus(c) {
  let pv;
  try { pv = await monitor.previsao(c.stop.id, c.line.id, c.bus || undefined); } catch (e) { return console.error('[monitor]', e.message); }
  if (!pv || !['MONITORING', 'LATE_ASK'].includes(c.state)) return;
  const troca = (prox, motivo) => {
    const etaMin = Math.max(1, prox.eta_min);
    c.bus = prox.id_veiculo; c.eta = c.promised = Date.now() + etaMin * 60000; c.lateCount = 0; c.semSinal = 0;
    sendText(c.chatId, `${motivo} 🚌 Tem um *${c.line.id}* a caminho: chega em *~${etaMin} min*. Te chamo quando ele passar 😉`);
    monitorNote(c);
  };
  if (!c.bus) { if (pv.proximos[0]) troca(pv.proximos[0], 'Opa!'); return; }
  const v = pv.veiculo;
  if (v.estado === 'passou') return busPassed(c);
  if (v.estado === 'saiu') {
    // saiu do trajeto antes de chegar (recolheu, mudou de sentido): acompanha o próximo, ou espera aparecer um
    const era = c.bus;
    if (pv.proximos[0]) return troca(pv.proximos[0], `O ${era} saiu do trajeto antes de chegar aqui.`);
    c.bus = null; c.eta = c.promised = null;
    sendText(c.chatId, `O ${era} saiu do trajeto antes de chegar aqui 😕 Agora não tem outro ${c.line.id} a caminho no GPS. Te chamo quando aparecer um 👀`);
    return monitorNote(c);
  }
  if (v.estado === 'sem_sinal') {
    // o ônibus acompanhado sumiu do GPS: depois de 3 leituras, passa a acompanhar o próximo
    if (++c.semSinal >= 3 && pv.proximos[0]) troca(pv.proximos[0], `O ${c.bus} ficou sem sinal de GPS.`);
    return;
  }
  c.semSinal = 0;
  c.eta = Date.now() + v.eta_min * 60000;
  if (c.state === 'MONITORING' && Date.now() > c.promised + 2 * 60000 && (c.lateCount || 0) < 2) {
    busLate(c, { lateMin: Math.max(2, Math.round((Date.now() - c.promised) / 60000)), novaMin: Math.max(1, v.eta_min), distM: v.dist_m });
  }
}

// ---------- Volta pro cidadão: aviso publicado pelo operador no Monitor chega no WhatsApp ----------
const contatoDe = (chatId) => 'wa-' + require('crypto').createHash('sha256').update(String(chatId).replace(/\D/g, '')).digest('hex').slice(0, 12);
async function deliverNotices() {
  let lista;
  try { lista = await monitor.avisos(); } catch (e) { return console.error('[monitor]', e.message); }
  for (const a of lista) {
    let n = 0;
    for (const c of chats.values()) {
      const relatou = a.contatos.includes(contatoDe(c.chatId));
      // quem espera a linha num ponto do sentido afetado (aviso sem sentido vale pra linha inteira)
      const esperando = c.line && c.line.id === a.linha && ['MONITORING', 'LATE_ASK'].includes(c.state) &&
        (!(a.pontos || []).length || a.pontos.includes(c.stop.id));
      if (!relatou && !esperando) continue;
      sendText(c.chatId, `📢 *Aviso da SMTR · linha ${a.linha}*\n\n${a.texto}` +
        (relatou ? '\n\nSeu relato ajudou a operação a agir. Valeu! 💙' : ''));
      n++;
    }
    ai('Monitor · aviso do operador entregue', { alerta: a.id_evento, linha: a.linha, texto: a.texto, pessoas: n });
    try { await monitor.entrega(a.id_evento, n); } catch (e) { console.error('[monitor]', e.message); }
  }
}

let ticking = false;
async function tick() {
  if (ticking) return;
  ticking = true;
  try {
    for (const c of [...chats.values()]) {
      if (c.real && ['MONITORING', 'LATE_ASK'].includes(c.state)) { await watchBus(c).catch((e) => console.error('[watch]', e)); pushState(c); }
    }
    await deliverNotices();
  } finally { ticking = false; }
}
if (monitor.ON) setInterval(tick, WATCH_MS).unref();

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
async function onBoarded(c, input) {
  const t = norm(input.text);
  if (t.includes('nao parou') || t.includes('passou')) {
    const pts = 10;
    user(c.chatId).points += pts;
    addReport(c, { tipo: 'nao_parou', qualificado: true, confianca: 0.85, pontos: pts });
    const prev = await nextBus(c, { skip: c.bus, simMin: rand(7, 11) });
    sendText(c.chatId,
      `Poxa, desculpa 😔 Registramos que o *${c.line.id}* não parou aqui. Isso vai direto pra prefeitura.\n\n` +
      `⭐ *+${pts} pts* por avisar.\n\n${prev}`);
    monitorNote(c);
    c.state = 'MONITORING';
    return;
  }
  if (t.includes('nao peguei') || t.startsWith('nao')) {
    const prev = await nextBus(c, { skip: c.bus, simMin: rand(6, 10) });
    sendText(c.chatId, `Sem problema! ${prev}`);
    monitorNote(c);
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
    relato_livre: [c.relato, ...(c.relatosIA || [])].filter(Boolean).filter((v, i, a) => a.indexOf(v) === i).join(' · ') || null,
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

  setTimeout(async () => {
    // IA: lê o relato inteiro (botões + tudo que a pessoa escreveu/falou) e escreve a interpretação pro operador
    let interpretacao = null;
    try {
      interpretacao = await AI.analyze({ linha: c.line.id, ponto: c.stop.name, destino: c.dest && c.dest.short, ...estruturado, embarque_informado_pela_pessoa: !!c.selfBoarded }, c.falas || []);
      if (interpretacao) ai('IA · interpretação do relato', interpretacao);
    } catch (e) { console.error('[IA] análise', e.message); }
    if (interpretacao) estruturado.tags = [...new Set([...estruturado.tags, ...interpretacao.categorias])];
    let pts = 0; const extras = [];
    if (qualificado) {
      pts = 15;
      if (c.audioBonus) { pts += 5; extras.push('+5 áudio'); }
      if (c.locConfirmed) { pts += 5; extras.push('+5 localização'); }
    }
    const u = user(c.chatId);
    u.points += pts;
    addReport(c, { tipo: 'checkin', ...estruturado, localizacao_confirmada: c.locConfirmed, confianca: conf, qualificado, pontos: pts, interpretacao });

    if (!qualificado) {
      sendText(c.chatId, 'Obrigado pelo relato! 💙 Dessa vez não conseguimos confirmar sua viagem, então ele entrou sem pontos.');
    } else {
      const base = extras.length ? `⭐ *+${pts} pontos* (${extras.join(', ')})` : `⭐ *+${pts} pontos*`;
      const falta = GOAL - u.points;
      const fim = falta > 0 ? `faltam ${falta} pra *${REWARD}* no seu cartão 🎉` : `você chegou na meta! 🎉`;
      sendText(c.chatId, `Obrigado! 💙 Relato *validado*.\n\n${base}\n${progressBar(u.points)}\n*${u.points} / ${GOAL} pts*, ${fim}`);
      const lotados = reports.filter((r) => r.tipo === 'checkin' && r.linha === c.line.id && r.lotacao === 'lotado').length;
      if (estruturado.lotacao === 'lotado' && lotados > 1) {
        sendText(c.chatId, `📊 Seu relato vai pro painel da prefeitura. Com o seu, *${lotados} pessoas* já disseram que o ${c.line.id} tá lotado.`);
      } else {
        sendText(c.chatId, `📊 Seu relato vai pro painel da prefeitura, junto com o GPS do ${c.line.id}${c.real ? ` ${c.bus}` : ''}.`);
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
    // pseudônimo do número (hash), igual ao "cid-…" do Monitor: permite apagar/contar por pessoa sem guardar o telefone
    contato: contatoDe(c.chatId),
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
