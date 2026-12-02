// Ligação com o Monitor Colaborativo (console da operação): previsão do ônibus pelo GPS ao vivo,
// avisos publicados pelo operador e confirmação de entrega.
// Sem CONSOLE_URL e CONSOLE_TOKEN fica desligado e o bot segue com previsão simulada (modo demonstração).
const URL_BASE = (process.env.CONSOLE_URL || process.env.MONITOR_URL || '').replace(/\/$/, ''); // MONITOR_*: nomes antigos
const TOKEN = process.env.CONSOLE_TOKEN || process.env.MONITOR_TOKEN || '';
const ON = !!(URL_BASE && TOKEN);
const DADO_VELHO_MIN = 8; // GPS mais velho que isso não serve pra prometer previsão

async function chamar(caminho, opts = {}) {
  const res = await fetch(URL_BASE + caminho, {
    ...opts,
    headers: { Authorization: 'Bearer ' + TOKEN, 'Content-Type': 'application/json', ...(opts.headers || {}) },
    signal: AbortSignal.timeout(8000),
  });
  if (!res.ok) throw new Error(`Monitor ${res.status} em ${caminho.split('?')[0]}`);
  return res.json();
}

// Próximos ônibus da linha a caminho do ponto. Com `veiculo`, diz se ele ainda vem, já passou ou sumiu do GPS.
// Devolve null se o Monitor estiver desligado, fora do ar ou com dado velho.
async function previsao(ponto, linha, veiculo) {
  if (!ON) return null;
  const q = new URLSearchParams({ ponto, linha, ...(veiculo ? { veiculo } : {}) });
  const r = await chamar('/api/bot/previsao?' + q);
  if (r.dado_de == null || r.idade_min > DADO_VELHO_MIN) return null;
  return r;
}

const avisos = () => (ON ? chamar('/api/bot/avisos') : Promise.resolve([]));
const entrega = (id_evento, enviados) => chamar('/api/bot/avisos/entrega', { method: 'POST', body: JSON.stringify({ id_evento, enviados }) });

module.exports = { ON, previsao, avisos, entrega };
