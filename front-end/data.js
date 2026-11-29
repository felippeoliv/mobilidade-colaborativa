// Ponto, linhas e destinos. Vêm de ponto-atual.json (gerado por `npm run sortear-ponto` a partir do GTFS
// no banco do Monitor). Sem o arquivo, cai no ponto fixo abaixo.
const fs = require('fs');
const path = require('path');

const FALLBACK = {
  stop: { id: '2024O00015S0', name: 'Santa Clara · Copacabana', lat: -22.97243, lng: -43.18779, lines: ['483', '557'] },
  lines: {
    '483': { id: '483', desc: 'Penha ↔ General Osório' },
    '557': { id: '557', desc: 'Rio das Pedras ↔ Copacabana' },
  },
  places: [
    { keys: ['Siqueira Campos'], address: 'Siqueira Campos', short: 'Siqueira Campos', lines: ['557'] },
    { keys: ['Copacabana'], address: 'Copacabana', short: 'Copacabana', lines: ['557'] },
    { keys: ['Botafogo'], address: 'Botafogo', short: 'Botafogo', lines: ['483'] },
    { keys: ['Penha'], address: 'Penha', short: 'Penha', lines: ['483'] },
  ],
};

const ARQ = process.env.PONTO_ARQ || path.join(__dirname, 'ponto-atual.json'); // PONTO_ARQ: outro ponto sem trocar o arquivo
const atual = fs.existsSync(ARQ) ? JSON.parse(fs.readFileSync(ARQ, 'utf8')) : FALLBACK;

const STOP = atual.stop;
// O QR antigo (/p/04213) continua levando pro ponto atual.
const STOPS = { [STOP.id]: STOP, '04213': STOP };
const LINES = atual.lines;
const PLACES = atual.places;

const norm = (s) => (s || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').trim();
const squash = (s) => norm(s).replace(/[^a-z0-9]/g, ''); // a transcrição escreve "Bota Fogo", "Copa Cabana"

// Palavras genéricas que não identificam um lugar sozinhas.
const GENERICAS = new Set(('hospital municipal estadual estacao terminal escola clinica familia rua avenida av estrada praca largo ' +
  'igreja ponto posto condominio shopping centro de da do das dos e em na no nas nos para pra perto frente ali la').split(' '));
const palavras = (s) => norm(s).replace(/[^a-z0-9 ]/g, ' ').split(/\s+/).filter((w) => w.length >= 3);
const importantes = (s) => palavras(s).filter((w) => !GENERICAS.has(w));

// Procura o destino no texto. Um lugar casa se o nome inteiro aparece (ignorando espaços: "Bota Fogo")
// ou se todas as palavras importantes dele aparecem ("rocha faria" → "Hospital Municipal Rocha Faria").
// Prefere lugares da linha escolhida e, entre eles, o casamento mais forte.
function findPlace(text, lineKey) {
  const t = squash(text);
  const ws = new Set(palavras(text));
  let best = null, bestScore = 0;
  for (const p of PLACES) {
    for (const k of p.keys) {
      const imp = importantes(k);
      const inteiro = squash(k).length >= 3 && t.includes(squash(k));
      const todas = imp.length > 0 && imp.every((w) => ws.has(w));
      if (!inteiro && !todas) continue;
      const score = (lineKey && p.lines.includes(lineKey) ? 1000 : 0) + (inteiro ? 100 : 0) + imp.length * 10 + squash(k).length / 100;
      if (score > bestScore) { best = p; bestScore = score; }
    }
  }
  return best;
}

// "vou descer no hospital rocha faria" → "hospital rocha faria"
const limpaFala = (s) => s.trim()
  .replace(/^(acho que |eu )?(vou |vo |quero )?(descer|saltar|soltar|ficar|parar)( n[oa]s?| em| perto d[oa]s?| ali n[oa]| l[aá] n[oa]| na altura d[oa])?\s+/i, '')
  .replace(/^(no|na|em|perto do|perto da)\s+/i, '')
  .replace(/[.!]+$/, '');

module.exports = { STOPS, LINES, PLACES, findPlace, limpaFala, norm, STOP };
