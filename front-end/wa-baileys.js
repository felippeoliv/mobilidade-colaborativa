// Transporte WhatsApp via Baileys (sem Docker, sem navegador).
// Recebe mensagens/votos do WhatsApp e entrega pro bot no mesmo formato de webhook da WAHA;
// envia texto e enquete de volta. Pareamento por código (WA_PAIR_NUMBER) ou QR (salvo em wa-qr.png).
const fs = require('fs');
const path = require('path');

const AUTH_DIR = process.env.WA_AUTH_DIR || path.join(__dirname, '.wa-auth');
// código de pareamento (8 letras) pro número do bot; o QR continua disponível também
const PAIR_NUMBER = (process.env.WA_PAIR_NUMBER || process.env.WA_NUMBER || '').replace(/\D/g, '');
const sentPolls = new Map(); // id da enquete → WAMessage (precisa do messageSecret pra decifrar votos)
const MAX_POLLS = 2000;

function createTransport() {
  let sock = null;
  let connected = false;
  let B = null; // módulo baileys
  let handler = () => {};
  let log = (...a) => console.log('[WA]', ...a);

  const remember = (msg) => {
    if (!msg || !msg.key || !msg.key.id) return;
    sentPolls.set(msg.key.id, msg);
    if (sentPolls.size > MAX_POLLS) sentPolls.delete(sentPolls.keys().next().value);
  };

  async function connect() {
    B = B || await import('@whiskeysockets/baileys');
    const makeWASocket = B.default || B.makeWASocket;
    const pino = (await import('pino')).default;
    const { state, saveCreds } = await B.useMultiFileAuthState(AUTH_DIR);
    const { version } = await B.fetchLatestBaileysVersion().catch(() => ({}));

    sock = makeWASocket({
      ...(version ? { version } : {}),
      auth: state,
      logger: pino({ level: 'warn' }),
      browser: B.Browsers.macOS('Desktop'),
      markOnlineOnConnect: false,
      syncFullHistory: false,
      getMessage: async (key) => (sentPolls.get(key.id) || {}).message,
    });
    sock.ev.on('creds.update', saveCreds);

    let pairingRequested = false;
    const PAIRED_FLAG = path.join(AUTH_DIR, '.paired');
    const isPaired = () => fs.existsSync(PAIRED_FLAG);
    const markPaired = () => { fs.mkdirSync(AUTH_DIR, { recursive: true }); fs.writeFileSync(PAIRED_FLAG, new Date().toISOString()); };
    const reconnect = (ms) => setTimeout(() => connect().catch((e) => log('erro ao reconectar:', e.message)), ms);

    sock.ev.on('connection.update', async ({ connection, lastDisconnect, qr, isNewLogin }) => {
      if (isNewLogin) { markPaired(); log('📱 celular pareado, finalizando conexão…'); }
      if (qr && !isPaired()) {
        if (PAIR_NUMBER && !pairingRequested) {
          pairingRequested = true;
          try {
            const code = await sock.requestPairingCode(PAIR_NUMBER);
            const pretty = code.match(/.{1,4}/g).join('-');
            fs.writeFileSync(path.join(__dirname, 'wa-pair-code.txt'), pretty + '\n');
            log(`CÓDIGO DE PAREAMENTO: ${pretty}`);
          } catch (e) { log('falha ao pedir código de pareamento:', e.message); }
        }
        try {
          const QR = await import('qrcode');
          await (QR.default || QR).toFile(path.join(__dirname, 'wa-qr.png'), qr, { width: 420 });
        } catch {}
      }
      if (connection === 'open') {
        connected = true;
        markPaired();
        log('✅ conectado como', sock.user && sock.user.id);
        for (const f of ['wa-qr.png', 'wa-pair-code.txt']) fs.rmSync(path.join(__dirname, f), { force: true });
      }
      if (connection === 'close') {
        connected = false;
        const code = lastDisconnect && lastDisconnect.error && lastDisconnect.error.output && lastDisconnect.error.output.statusCode;
        if (isPaired() && code !== B.DisconnectReason.loggedOut) {
          // inclui o 515 (restartRequired) que vem logo depois de parear: mantém a sessão
          log('reconectando (', code, ')…');
          return reconnect(1500);
        }
        // nunca pareou (código/QR expirou) ou foi desconectado no celular: recomeça e gera código novo
        log(code === B.DisconnectReason.loggedOut && isPaired() ? '❌ desconectado no celular, gerando novo pareamento…' : 'pareamento expirou, gerando código novo…');
        fs.rmSync(AUTH_DIR, { recursive: true, force: true });
        for (const f of ['wa-qr.png', 'wa-pair-code.txt']) fs.rmSync(path.join(__dirname, f), { force: true });
        return reconnect(1500);
      }
    });

    // mensagens novas
    sock.ev.on('messages.upsert', async ({ messages, type }) => {
      if (type !== 'notify') return;
      for (const m of messages) {
        try {
          if (!m.message || m.key.fromMe) continue;
          const jid = m.key.remoteJid;
          const msg = m.message.ephemeralMessage ? m.message.ephemeralMessage.message : m.message;
          const text = msg.conversation || (msg.extendedTextMessage && msg.extendedTextMessage.text) || '';
          const audio = msg.audioMessage;
          if (!text && !audio) continue; // votos chegam em messages.update; resto ignoramos
          let media = null;
          if (audio) {
            const buffer = await B.downloadMediaMessage(m, 'buffer', {}).catch(() => null);
            media = { mimetype: audio.mimetype || 'audio/ogg', buffer };
          }
          handler({
            event: 'message', engine: 'BAILEYS',
            payload: { id: m.key.id, from: jid, fromMe: false, body: text, hasMedia: !!audio, type: audio ? 'ptt' : 'chat', media },
          });
        } catch (e) { log('erro lendo mensagem:', e.message); }
      }
    });

    // votos em enquete (o Baileys decifra usando getMessage → enquete original)
    sock.ev.on('messages.update', (updates) => {
      for (const { key, update } of updates) {
        if (!update.pollUpdates) continue;
        const poll = sentPolls.get(key.id);
        if (!poll) continue;
        const agg = B.getAggregateVotesInPollMessage({ message: poll.message, pollUpdates: update.pollUpdates });
        const chosen = agg.find((o) => o.voters && o.voters.length);
        if (!chosen) continue;
        handler({ event: 'poll.vote', engine: 'BAILEYS', payload: { vote: { from: poll.key.remoteJid, selectedOptions: [chosen.name] } } });
      }
    });
  }

  return {
    status: () => ({ connected: !!(sock && sock.user && connected), user: sock && sock.user && sock.user.id }),
    async start(onEvent, logger) {
      handler = onEvent;
      if (logger) log = logger;
      await connect();
    },
    async typing(chatId, ms) {
      if (!sock) return;
      await sock.sendPresenceUpdate('composing', chatId).catch(() => {});
      await new Promise((r) => setTimeout(r, ms));
      await sock.sendPresenceUpdate('paused', chatId).catch(() => {});
    },
    async sendText(chatId, text) {
      if (!sock) throw new Error('WhatsApp não conectado');
      await sock.sendMessage(chatId, { text });
    },
    async sendPoll(chatId, name, options) {
      if (!sock) throw new Error('WhatsApp não conectado');
      const sent = await sock.sendMessage(chatId, { poll: { name, values: options, selectableCount: 1 } });
      remember(sent);
    },
  };
}

module.exports = { createTransport };
