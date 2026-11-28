// Ponto e linhas REAIS do GTFS, iguais aos do Monitor Colaborativo (tabelas pontos / linhas / linha_pontos).
// Assim os relatos gravados em feedbacks ganham localização no mapa e entram no painel por linha.

const SANTA_CLARA = {
  id: '2024O00015S0',                 // stop_id do GTFS
  name: 'BRS Santa Clara · Copacabana',
  lat: -22.97243,
  lng: -43.18779,
  lines: ['483', '557'],
};

const STOPS = {
  [SANTA_CLARA.id]: SANTA_CLARA,
  '04213': SANTA_CLARA, // apelido: o QR code antigo (/p/04213) continua funcionando
};

const LINES = {
  '483': { id: '483', desc: 'Penha ↔ General Osório' },
  '557': { id: '557', desc: 'Rio das Pedras ↔ Copacabana' },
};

// "Geocoding" de mentira: palavras-chave → endereço + linhas que vão pra lá saindo da Santa Clara.
// Neste ponto a 483 segue pra Penha (Botafogo, Aterro, Bonsucesso) e a 557 está no fim do trajeto em Copacabana.
const PLACES = [
  { keys: ['siqueira campos', 'metro siqueira', 'metrô siqueira'], address: 'Rua Siqueira Campos · Copacabana', short: 'Siqueira Campos', lines: ['557'] },
  { keys: ['figueiredo magalhaes', 'figueiredo magalhães'], address: 'Rua Figueiredo Magalhães · Copacabana', short: 'Figueiredo Magalhães', lines: ['557'] },
  { keys: ['copacabana', 'copa'], address: 'Av. N. Sra. de Copacabana · Copacabana', short: 'Copacabana', lines: ['557'] },
  { keys: ['botafogo praia shopping', 'praia shopping', 'botafogo'], address: 'Praia de Botafogo · Botafogo', short: 'Botafogo', lines: ['483'] },
  { keys: ['santos dumont', 'aeroporto'], address: 'Aeroporto Santos Dumont · Centro', short: 'Santos Dumont', lines: ['483'] },
  { keys: ['centro', 'aterro'], address: 'Aterro do Flamengo · Centro', short: 'Centro', lines: ['483'] },
  { keys: ['fiocruz', 'manguinhos'], address: 'Fiocruz · Manguinhos', short: 'Fiocruz', lines: ['483'] },
  { keys: ['bonsucesso'], address: 'Bonsucesso', short: 'Bonsucesso', lines: ['483'] },
  { keys: ['ramos'], address: 'Ramos', short: 'Ramos', lines: ['483'] },
  { keys: ['penha'], address: 'Estação Penha · Penha', short: 'Penha', lines: ['483'] },
];

const norm = (s) => (s || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').trim();

function findPlace(text) {
  // ignora espaços: a transcrição às vezes escreve "Bota Fogo", "Copa Cabana"
  const t = norm(text).replace(/\s+/g, '');
  return PLACES.find((p) => p.keys.some((k) => t.includes(norm(k).replace(/\s+/g, '')))) || null;
}

module.exports = { STOPS, LINES, PLACES, findPlace, norm };
