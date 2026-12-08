/* App do passageiro (Valeu): três abas — Ônibus (linha, ponto, mapa e previsão), Meu cartão (demonstração) e Avisos.
   Lê só a API pública /api/publico/* (GPS ao vivo, sem login). JS puro, sem build. */
"use strict";

const API = "/api/publico";
const VALEU_WA = "";            // número público do Valeu (só dígitos, com DDI). Vazio: o botão do WhatsApp some.
const ATUALIZA_MS = 30000;
const ESTILO = "https://tiles.openfreemap.org/styles/positron";
const ESTILO_LISO = { version: 8, sources: {}, layers: [{ id: "fundo", type: "background", paint: { "background-color": "#eceef1" } }] };
const CHAVE = "valeu_passageiro";
const CHAVE_CARTAO = "valeu_cartao_demo";
const CHAVE_RECENTES = "valeu_linhas_recentes";
const MAX_RESULTADOS = 40;

const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const brl = (v) => v.toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
const hora = (t) => new Date(t * 1000).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", timeZone: "America/Sao_Paulo" });
const km = (m) => (m >= 1000 ? (m / 1000).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + " km" : Math.round(m / 10) * 10 + " m");

/* ---------------------------------------------------------------- estado guardado */
const salvo = (() => { try { return JSON.parse(localStorage.getItem(CHAVE)) || {}; } catch { return {}; } })();
const est = { linhas: [], linha: salvo.linha || null, sentido: salvo.sentido || null, ponto: salvo.ponto || null, dados: null,
  aba: "onibus", avisosTodas: false, ultimoOk: null };
function guardar() { localStorage.setItem(CHAVE, JSON.stringify({ linha: est.linha, sentido: est.sentido, ponto: est.ponto })); }

/* ---------------------------------------------------------------- rede */
async function api(caminho) {
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), 12000);
  try {
    const r = await fetch(API + caminho, { signal: ctl.signal, headers: { Accept: "application/json" } });
    if (!r.ok) { const e = new Error("http " + r.status); e.status = r.status; throw e; }
    const j = await r.json();
    est.ultimoOk = Date.now();
    faixaRede();
    return j;
  } catch (e) {
    if (!e.status) faixaRede(true);
    throw e;
  } finally { clearTimeout(t); }
}

function faixaRede(falhou) {
  const el = $("#rede");
  if (!falhou && navigator.onLine) { el.hidden = true; return; }
  el.hidden = false;
  el.textContent = est.ultimoOk
    ? `Sem internet agora. Mostrando o que tínhamos às ${new Date(est.ultimoOk).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", timeZone: "America/Sao_Paulo" })}. Tentamos de novo sozinhos.`
    : "Sem internet agora. Assim que voltar, a gente atualiza.";
}
addEventListener("online", () => { faixaRede(); atualizar(); });
addEventListener("offline", () => faixaRede(true));

/* ---------------------------------------------------------------- cor do número da linha */
function corTexto(hex) {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex || "");
  if (!m) return "#fff";
  const n = parseInt(m[1], 16), c = [n >> 16, (n >> 8) & 255, n & 255].map((v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; });
  const L = .2126 * c[0] + .7152 * c[1] + .0722 * c[2];
  return (L + .05) / .05 > 1.05 / (L + .05) ? "#1B1511" : "#FFFFFF";     // o que der mais contraste
}
function numLinha(l, cor) {
  const c = cor || "#1B1511";
  return `<span class="num-linha" style="background:${esc(c)};color:${corTexto(c)};${corTexto(c) === "#1B1511" ? "text-shadow:none" : ""}">${esc(l)}</span>`;
}
const infoLinha = (l) => est.linhas.find((x) => x.linha === l);
const destinoDe = (sentido) => (infoLinha(est.linha)?.sentidos || []).find((s) => s.sentido === sentido)?.destino;

/* ---------------------------------------------------------------- abas */
function abrirAba(nome) {
  est.aba = nome;
  document.querySelectorAll(".abas [role=tab]").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.aba === nome)));
  document.querySelectorAll(".aba").forEach((s) => { s.hidden = s.id !== "aba-" + nome; });
  if (nome === "avisos") carregarAvisos();
  if (nome === "onibus" && mapa.map) setTimeout(() => mapa.map.resize(), 0);
  scrollTo(0, 0);
}
document.querySelectorAll(".abas [role=tab]").forEach((b) => b.addEventListener("click", () => abrirAba(b.dataset.aba)));
$(".abas").addEventListener("keydown", (e) => {
  const tabs = [...document.querySelectorAll(".abas [role=tab]")], i = tabs.indexOf(document.activeElement);
  if (i < 0 || !["ArrowLeft", "ArrowRight"].includes(e.key)) return;
  const j = (i + (e.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
  tabs[j].focus(); abrirAba(tabs[j].dataset.aba);
});

/* ---------------------------------------------------------------- aba Ônibus: escolher linha */
async function carregarLinhas() {
  const el = $("#lista-linhas");
  el.innerHTML = `<p class="ajuda">Carregando as linhas…</p>`;
  try {
    est.linhas = await api("/linhas");
  } catch {
    el.innerHTML = `<div class="vazio-box"><b>Não conseguimos carregar as linhas.</b>Confira a internet. Tentamos de novo em 30 segundos.</div>`;
    setTimeout(carregarLinhas, ATUALIZA_MS);
    return;
  }
  if (!est.linhas.length) { el.innerHTML = `<div class="vazio-box"><b>Nenhuma linha por aqui ainda.</b>Volte daqui a pouco.</div>`; return; }
  desenharLista();
  if (est.linha && infoLinha(est.linha)) escolherLinha(est.linha, { manter: true });
  else mostrarEscolha();
}

/* busca: número primeiro (474 acha 474, 4740, SP474...), depois nome e destinos, sem ligar para acento e maiúscula */
const sem = (s) => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
function buscarLinhas(q) {
  const t = sem(q).trim();
  if (!t) return [];
  const pontos = [];
  for (const l of est.linhas) {
    const n = sem(l.linha), nome = sem(l.nome + " " + (l.sentidos || []).map((s) => s.destino).join(" "));
    const p = n === t ? 0 : n.startsWith(t) ? 1 : n.replace(/^[a-z]+/, "") === t ? 2 : n.includes(t) ? 3
      : t.split(/\s+/).every((w) => nome.includes(w)) ? 4 : -1;
    if (p >= 0) pontos.push([p, l]);
  }
  return pontos.sort((a, b) => a[0] - b[0]).map((x) => x[1]);
}
const recentes = () => { try { return JSON.parse(localStorage.getItem(CHAVE_RECENTES)) || []; } catch { return []; } };
function lembrarLinha(l) { localStorage.setItem(CHAVE_RECENTES, JSON.stringify([l, ...recentes().filter((x) => x !== l)].slice(0, 5))); }

function botaoLinha(l) {
  return `<button class="linha-btn" type="button" role="listitem" data-linha="${esc(l.linha)}" aria-label="Linha ${esc(l.linha)}, ${esc(l.nome)}">
      ${numLinha(l.linha, l.cor)}
      <span class="txt"><b>${esc(l.nome)}</b><span>${[...new Set((l.sentidos || []).map((s) => s.destino).filter(Boolean))].map(esc).join(" ⇄ ")}</span></span>
    </button>`;
}
function desenharLista() {
  const el = $("#lista-linhas"), rot = $("#lista-rot"), q = $("#busca-linha").value;
  let html;
  if (q.trim()) {
    const achadas = buscarLinhas(q);
    rot.textContent = !achadas.length ? `Nenhuma linha com “${q.trim()}”. Confira o número no ônibus ou no ponto.`
      : achadas.length > MAX_RESULTADOS ? `${achadas.length} linhas. Mostrando as ${MAX_RESULTADOS} primeiras: digite mais para afunilar.`
        : `${achadas.length} ${achadas.length === 1 ? "linha" : "linhas"}.`;
    html = achadas.slice(0, MAX_RESULTADOS).map(botaoLinha).join("");
  } else {
    const minhas = recentes().map(infoLinha).filter(Boolean);
    const fixas = est.linhas.filter((l) => l.continua && !minhas.includes(l));
    rot.textContent = `Todas as ${est.linhas.length} linhas de ônibus do Rio. Digite o número para achar a sua.`;
    html = (minhas.length ? `<p class="lista-rot-sub">Suas últimas linhas</p>` + minhas.map(botaoLinha).join("") : "")
      + (fixas.length ? `<p class="lista-rot-sub">Linhas que acompanhamos o tempo todo</p>` + fixas.map(botaoLinha).join("") : "");
  }
  el.innerHTML = html;
  el.querySelectorAll(".linha-btn").forEach((b) => b.addEventListener("click", () => escolherLinha(b.dataset.linha)));
}
$("#busca-linha").addEventListener("input", desenharLista);
$("#busca-linha").addEventListener("keydown", (e) => {
  if (e.key !== "Enter") return;
  const [primeira] = buscarLinhas(e.target.value);
  if (primeira) { e.target.blur(); escolherLinha(primeira.linha); }
});

function mostrarEscolha() {
  $("#escolha-linha").hidden = false;
  $("#painel-linha").hidden = true;
}

async function escolherLinha(linha, { manter = false } = {}) {
  if (!manter) { est.sentido = null; est.ponto = null; }     // linha nova pela lista: escolhe sentido e ponto de novo
  est.linha = linha;
  guardar();
  lembrarLinha(linha);
  const l = infoLinha(linha);
  $("#escolha-linha").hidden = true;
  $("#painel-linha").hidden = false;
  $("#linha-num").outerHTML = numLinha(l.linha, l.cor).replace('class="num-linha"', 'id="linha-num" class="num-linha"');
  $("#linha-nome").textContent = l.nome;
  document.documentElement.style.setProperty("--cor-linha", l.cor || "#A93A16");
  $("#cartao-eta").className = "eta vazio";
  $("#cartao-eta").innerHTML = `<p class="eta-rot">Carregando a linha…</p>`;
  try {
    est.dados = await api("/linha/" + encodeURIComponent(linha));
  } catch (e) {
    est.dados = null;
    $("#cartao-eta").innerHTML = e.status === 404
      ? `<p class="eta-rot">Essa linha saiu do app.</p><p class="eta-rodape">Escolha outra em “Trocar”.</p>`
      : `<p class="eta-rot">Não conseguimos carregar a linha.</p><p class="eta-rodape">Confira a internet. Tentamos de novo em 30 segundos.</p>`;
    return;
  }
  const sentidos = Object.keys(est.dados.pontos || {});
  if (!sentidos.includes(est.sentido)) est.sentido = sentidos[0] || null;
  if (est.ponto && !(est.dados.pontos[est.sentido] || []).some((p) => p.stop_id === est.ponto)) {
    const outro = sentidos.find((s) => est.dados.pontos[s].some((p) => p.stop_id === est.ponto));
    if (outro) est.sentido = outro; else est.ponto = null;
  }
  guardar();
  desenharSentidos();
  desenharPontos();
  mapa.desenharLinha();
  atualizar();
}

function desenharSentidos() {
  const ss = Object.keys(est.dados?.pontos || {});
  $("#sentidos").innerHTML = ss.map((s) => {
    const dest = (est.dados.tracados.features.find((f) => f.properties.sentido === s) || {}).properties?.destino || s;
    return `<button type="button" data-sentido="${esc(s)}" aria-pressed="${s === est.sentido}">Para ${esc(dest)}<small>${est.dados.pontos[s].length} pontos</small></button>`;
  }).join("");
  $("#sentidos").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => {
    if (est.sentido === b.dataset.sentido) return;
    est.sentido = b.dataset.sentido;
    const mesmo = (est.dados.pontos[est.sentido] || []).find((p) => p.stop_id === est.ponto);
    if (!mesmo) est.ponto = null;
    guardar(); desenharSentidos(); desenharPontos(); mapa.desenharLinha(); atualizar();
  }));
}

function desenharPontos() {
  const ps = est.dados?.pontos?.[est.sentido] || [];
  const sel = $("#sel-ponto");
  sel.innerHTML = `<option value="">Escolha o ponto onde você vai esperar</option>` +
    ps.map((p, i) => `<option value="${esc(p.stop_id)}" ${p.stop_id === est.ponto ? "selected" : ""}>${i + 1}. ${esc(p.nome)}</option>`).join("");
}
$("#sel-ponto").addEventListener("change", (e) => { est.ponto = e.target.value || null; guardar(); mapa.marcarPonto(); atualizar(); });
$("#btn-trocar").addEventListener("click", () => { mostrarEscolha(); $("#perto").innerHTML = ""; $("#busca-linha").value = ""; desenharLista(); scrollTo(0, 0); });

/* ---------------------------------------------------------------- localização */
function ondeEstou() {
  return new Promise((ok, falha) => {
    if (!("geolocation" in navigator)) return falha(new Error("sem_gps"));
    navigator.geolocation.getCurrentPosition((p) => ok({ lat: p.coords.latitude, lon: p.coords.longitude }),
      (e) => falha(e), { enableHighAccuracy: true, timeout: 12000, maximumAge: 60000 });
  });
}
const msgLocal = (e) => e && e.code === 1
  ? "Você não deixou o app ver sua localização. Tudo bem: escolha a linha e o ponto na lista."
  : "Não deu para achar onde você está agora. Escolha a linha e o ponto na lista.";

function distM(a, b, c, d) {
  const R = 6371008.8, r = Math.PI / 180, x = (c - a) * r, y = (d - b) * r;
  const h = Math.sin(x / 2) ** 2 + Math.cos(a * r) * Math.cos(c * r) * Math.sin(y / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}

$("#btn-perto").addEventListener("click", async () => {
  const el = $("#perto");
  el.innerHTML = `<p class="ajuda">Procurando onde você está…</p>`;
  let pos;
  try { pos = await ondeEstou(); } catch (e) { el.innerHTML = `<div class="vazio-box">${esc(msgLocal(e))}</div>`; return; }
  try {
    const r = await api(`/pontos/perto?lat=${pos.lat.toFixed(5)}&lon=${pos.lon.toFixed(5)}`);
    if (!r.pontos.length) {
      el.innerHTML = `<div class="vazio-box"><b>Nenhum ponto de ônibus aqui perto.</b>Procuramos num raio de ${r.raio_m} m. Procure a linha pelo número, acima.</div>`;
      return;
    }
    el.innerHTML = `<h2 class="sub">Pontos perto de você</h2>` + r.pontos.slice(0, 6).map((p) => `
      <div class="perto-item">
        <h3>${esc(p.nome)}</h3><span class="dist">${p.dist_m < 30 ? "bem aqui" : `a ${km(p.dist_m)} de você`}</span>
        <div class="opcoes">${p.linhas.map((x) => `
          <button class="chip" type="button" data-ponto="${esc(p.stop_id)}" data-linha="${esc(x.linha)}" data-sentido="${esc(x.sentido)}"
            aria-label="Linha ${esc(x.linha)} para ${esc(x.destino)} neste ponto">${numLinha(x.linha, infoLinha(x.linha)?.cor)} para ${esc(x.destino)}</button>`).join("")}
        </div>
      </div>`).join("");
    el.querySelectorAll(".chip").forEach((b) => b.addEventListener("click", () => {
      est.ponto = b.dataset.ponto; est.sentido = b.dataset.sentido;
      escolherLinha(b.dataset.linha, { manter: true });
    }));
  } catch {
    el.innerHTML = `<div class="vazio-box"><b>Não conseguimos buscar os pontos.</b>Confira a internet e tente de novo.</div>`;
  }
});

$("#btn-ponto-perto").addEventListener("click", async () => {
  const ps = est.dados?.pontos?.[est.sentido] || [];
  $("#msg-local").textContent = "Procurando onde você está…";
  try {
    const pos = await ondeEstou();
    let melhor = null;
    for (const p of ps) { const d = distM(pos.lat, pos.lon, p.lat, p.lon); if (!melhor || d < melhor.d) melhor = { p, d }; }
    if (!melhor) { $("#msg-local").textContent = "Essa linha não tem pontos neste sentido."; return; }
    est.ponto = melhor.p.stop_id; guardar(); desenharPontos(); mapa.marcarPonto(); atualizar();
    $("#msg-local").textContent = melhor.d > 1500
      ? `O ponto mais perto é ${melhor.p.nome}, mas fica a ${km(melhor.d)} de você.`
      : `Escolhemos ${melhor.p.nome}, a ${km(melhor.d)} de você.`;
  } catch (e) { $("#msg-local").textContent = msgLocal(e); }
});

/* ---------------------------------------------------------------- previsão */
async function atualizarPrevisao() {
  const el = $("#cartao-eta");
  if (!est.linha || !est.dados) return;
  if (!est.ponto) {
    el.className = "eta vazio";
    el.innerHTML = `<p class="eta-rot">Escolha seu ponto acima</p><p class="eta-rodape">Assim a gente diz em quantos minutos o ônibus chega.</p>`;
    return;
  }
  const nomePonto = (est.dados.pontos[est.sentido] || []).find((p) => p.stop_id === est.ponto)?.nome || "seu ponto";
  let r;
  try {
    r = await api(`/previsao?ponto=${encodeURIComponent(est.ponto)}&linha=${encodeURIComponent(est.linha)}`);
  } catch (e) {
    if (e.status === 404) { el.className = "eta vazio"; el.innerHTML = `<p class="eta-rot">Esse ponto não é mais desta linha.</p><p class="eta-rodape">Escolha outro ponto na lista.</p>`; return; }
    if (!el.dataset.ok) { el.className = "eta vazio"; el.innerHTML = `<p class="eta-rot">Sem internet para buscar a previsão.</p><p class="eta-rodape">Tentamos de novo em 30 segundos.</p>`; }
    return;
  }
  el.dataset.ok = "1";
  const meus = r.proximos.filter((x) => x.sentido === est.sentido);
  const lista = meus.length ? meus : r.proximos;
  const atraso = r.atrasado && r.dado_de
    ? `<p class="atraso">⚠ O GPS está atrasado: a última posição é de ${Math.round(r.idade_min)} min atrás. A previsão pode errar.</p>` : "";
  if (!r.dado_de) {
    el.className = "eta vazio";
    el.innerHTML = `<p class="eta-rot">Ainda não chegou sinal dos ônibus desta linha.</p><p class="eta-rodape">Tentamos de novo a cada 30 segundos.</p>`;
    return;
  }
  if (!lista.length) {
    el.className = "eta vazio";
    el.innerHTML = `${atraso}<p class="eta-rot">Nenhum ônibus a caminho de ${esc(nomePonto)} agora.</p>
      <p class="eta-rodape">Pode ser intervalo entre viagens. Olhamos de novo a cada 30 segundos.</p>`;
    return;
  }
  const [p, ...resto] = lista;
  const atualizado = `Atualizado às ${new Date().toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", timeZone: "America/Sao_Paulo" })}.`;
  if (r.atrasado) {          // posição velha: não promete minuto, conta onde o ônibus estava
    el.className = "eta alerta";
    el.innerHTML = `${atraso}<p class="eta-rot">Sem posição recente dos ônibus</p>
      <p class="eta-det">Às ${hora(r.dado_de)}, o mais perto estava a ${km(p.dist_m)} de ${esc(nomePonto)}, indo para ${esc(p.destino)}.</p>
      <p class="eta-rodape">${atualizado} Assim que o GPS voltar, mostramos os minutos.</p>`;
    el.setAttribute("aria-label", "Sem posição recente dos ônibus");
    return;
  }
  el.className = "eta";
  const num = p.eta_min <= 1 ? `<b>${p.eta_min === 0 ? "Já" : "1"}</b><span>${p.eta_min === 0 ? "chegando" : "minuto"}</span>` : `<b>${p.eta_min}</b><span>minutos</span>`;
  el.innerHTML = `${atraso}<p class="eta-rot">Próximo ônibus em ${esc(nomePonto)}</p>
    <p class="eta-num">${num}</p>
    <p class="eta-det">Está a ${km(p.dist_m)}, indo para ${esc(p.destino)}.</p>
    ${resto.length ? `<p class="eta-depois">Depois: ${resto.map((x) => `${x.eta_min} min`).join(" · ")}</p>` : ""}
    <p class="eta-rodape">Pelo GPS dos ônibus (posição de ${r.idade_min < 1.5 ? "menos de 1 min" : Math.round(r.idade_min) + " min"} atrás). O trânsito pode mudar o tempo. ${atualizado}</p>`;
  el.setAttribute("aria-label", `Próximo ônibus em ${p.eta_min} minutos`);
}

/* ---------------------------------------------------------------- mapa */
const mapa = {
  map: null, pronto: false, liso: false, onibus: new Map(), anim: null,
  iniciar() {
    if (this.map || typeof maplibregl === "undefined") {
      if (typeof maplibregl === "undefined") $("#mapa-info").textContent = "O mapa não carregou (sem internet?). A previsão continua funcionando.";
      return;
    }
    const map = this.map = new maplibregl.Map({ container: "mapa", style: ESTILO, center: [-43.3, -22.9], zoom: 10.5,
      attributionControl: { compact: true }, dragRotate: false, pitchWithRotate: false, cooperativeGestures: false });
    map.touchZoomRotate.disableRotation();
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    const liso = () => { if (this.pronto || this.liso) return; this.liso = true; map.setStyle(ESTILO_LISO);
      $("#mapa-info").textContent = "Fundo do mapa indisponível; a linha e os ônibus continuam aparecendo."; };
    const t = setTimeout(liso, 10000);
    map.on("error", (e) => { if (/style|tiles|fetch|glyph/i.test(String(e?.error?.message))) { clearTimeout(t); liso(); } });
    const configurar = () => {
      if (map.getSource("tracados")) return;
      clearTimeout(t);
      map.addSource("tracados", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      map.addSource("pontos", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      map.addSource("onibus", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      map.addLayer({ id: "tracado-outro", type: "line", source: "tracados", filter: ["!=", ["get", "meu"], true],
        paint: { "line-color": "#8f959c", "line-width": 3, "line-opacity": .6 }, layout: { "line-cap": "round", "line-join": "round" } });
      map.addLayer({ id: "tracado-meu-borda", type: "line", source: "tracados", filter: ["==", ["get", "meu"], true],
        paint: { "line-color": "#1B1511", "line-width": 8 }, layout: { "line-cap": "round", "line-join": "round" } });
      map.addLayer({ id: "tracado-meu", type: "line", source: "tracados", filter: ["==", ["get", "meu"], true],
        paint: { "line-color": ["get", "cor"], "line-width": 5 }, layout: { "line-cap": "round", "line-join": "round" } });
      map.addLayer({ id: "pontos", type: "circle", source: "pontos", filter: ["!=", ["get", "meu"], true],
        paint: { "circle-radius": ["interpolate", ["linear"], ["zoom"], 11, 2, 15, 5], "circle-color": "#fff", "circle-stroke-color": "#1B1511", "circle-stroke-width": 1.5 } });
      map.addLayer({ id: "onibus", type: "circle", source: "onibus",
        paint: { "circle-radius": 10, "circle-color": ["case", ["get", "meu"], ["get", "cor"], "#9aa0a8"],
                 "circle-stroke-color": "#1B1511", "circle-stroke-width": 2.5 } });
      map.addLayer({ id: "onibus-miolo", type: "circle", source: "onibus", paint: { "circle-radius": 3, "circle-color": "#fff" } });
      map.addLayer({ id: "meu-ponto", type: "circle", source: "pontos", filter: ["==", ["get", "meu"], true],
        paint: { "circle-radius": 11, "circle-color": "#F4B400", "circle-stroke-color": "#1B1511", "circle-stroke-width": 3 } });
      const pop = new maplibregl.Popup({ closeButton: true, offset: 12 });
      map.on("click", "onibus", (e) => { const p = e.features[0].properties;
        pop.setLngLat(e.lngLat).setHTML(`<b>Ônibus ${esc(p.id)}</b><br>Indo para ${esc(p.destino || "—")}<br><small>posição de ${p.idade < 1.5 ? "agora há pouco" : Math.round(p.idade) + " min atrás"}</small>`).addTo(map); });
      map.on("click", "pontos", (e) => { const p = e.features[0].properties;
        pop.setLngLat(e.lngLat).setHTML(`<b>${esc(p.nome)}</b>`).addTo(map); });
      for (const l of ["onibus", "pontos"]) {
        map.on("mouseenter", l, () => { map.getCanvas().style.cursor = "pointer"; });
        map.on("mouseleave", l, () => { map.getCanvas().style.cursor = ""; });
      }
      this.pronto = true;
      this.desenharLinha();
      this.desenharOnibus(this.ultimos || [], false);
    };
    map.on("load", () => {                 // créditos do mapa recolhidos (botão ⓘ): não cobrem o ponto
      document.querySelector("#mapa .maplibregl-ctrl-attrib")?.classList.remove("maplibregl-compact-show");
      configurar();
    });
    map.on("style.load", () => { if (this.liso) configurar(); });
    new ResizeObserver(() => { map.resize(); this.enquadrar(); }).observe($("#mapa"));
    map.on("dragstart", () => { this.mexeu = true; });
    map.on("zoomstart", (e) => { if (e.originalEvent) this.mexeu = true; });
  },
  desenharLinha() {
    this.iniciar();
    if (!this.pronto || !est.dados) return;
    const cor = infoLinha(est.linha)?.cor || "#A93A16";
    const feats = est.dados.tracados.features.map((f) => ({ ...f, properties: { ...f.properties, meu: f.properties.sentido === est.sentido, cor } }));
    this.map.getSource("tracados").setData({ type: "FeatureCollection", features: feats });
    this.marcarPonto();
    const b = new maplibregl.LngLatBounds();
    feats.filter((f) => f.properties.meu).forEach((f) => (f.geometry.type === "LineString" ? f.geometry.coordinates : f.geometry.coordinates.flat()).forEach((c) => b.extend(c)));
    this.caixa = b.isEmpty() ? null : b;
    this.mexeu = false;
    this.enquadrar();
  },
  enquadrar() {       // a linha inteira (dá para ver todos os ônibus), até a pessoa mexer no mapa
    if (this.pronto && this.caixa && !this.mexeu && this.map.getContainer().offsetHeight) this.map.fitBounds(this.caixa, { padding: { top: 24, left: 24, right: 64, bottom: 40 }, duration: 0, maxZoom: 15 });
  },
  marcarPonto() {
    if (!this.pronto || !est.dados) return;
    const ps = est.dados.pontos[est.sentido] || [];
    this.map.getSource("pontos").setData({ type: "FeatureCollection", features: ps.map((p) => ({ type: "Feature",
      geometry: { type: "Point", coordinates: [p.lon, p.lat] }, properties: { nome: p.nome, meu: p.stop_id === est.ponto } })) });
  },
  desenharOnibus(lista, animar = true) {
    this.ultimos = lista;
    if (!this.pronto) return;
    const cor = infoLinha(est.linha)?.cor || "#A93A16";
    const de = new Map([...this.onibus].map(([k, v]) => [k, v.atual]));
    const alvo = new Map(lista.map((o) => [o.id, { lon: o.lon, lat: o.lat, props: { id: o.id, destino: o.destino, idade: o.idade_min, meu: o.sentido === est.sentido, cor } }]));
    this.onibus = new Map([...alvo].map(([k, v]) => [k, { ...v, de: de.get(k) || { lon: v.lon, lat: v.lat }, atual: de.get(k) || { lon: v.lon, lat: v.lat } }]));
    cancelAnimationFrame(this.anim);
    const reduz = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const t0 = performance.now(), dur = animar && !reduz ? 1500 : 0;
    const passo = (t) => {
      const k = dur ? Math.min(1, (t - t0) / dur) : 1, e = k < .5 ? 2 * k * k : 1 - (-2 * k + 2) ** 2 / 2;
      const feats = [];
      for (const v of this.onibus.values()) {
        v.atual = { lon: v.de.lon + (v.lon - v.de.lon) * e, lat: v.de.lat + (v.lat - v.de.lat) * e };
        feats.push({ type: "Feature", geometry: { type: "Point", coordinates: [v.atual.lon, v.atual.lat] }, properties: v.props });
      }
      feats.sort((a, b) => a.properties.meu - b.properties.meu);
      this.map.getSource("onibus").setData({ type: "FeatureCollection", features: feats });
      if (k < 1) this.anim = requestAnimationFrame(passo);
    };
    this.anim = requestAnimationFrame(passo);
  },
};

async function atualizarOnibus() {
  if (!est.linha || !est.dados) return;
  try {
    const r = await api("/onibus/" + encodeURIComponent(est.linha));
    mapa.desenharOnibus(r.onibus);
    const meus = r.onibus.filter((o) => o.sentido === est.sentido).length;
    $("#mapa-info").textContent = !r.dado_de ? "Ainda sem sinal dos ônibus desta linha."
      : r.onibus.length ? `${r.onibus.length} ônibus rodando agora, ${meus} ${meus === 1 ? "vem" : "vêm"} no seu sentido. Atualiza a cada 30 segundos.`
        : "Nenhum ônibus rodando nesta linha agora.";
    if (r.atrasado && r.dado_de) $("#mapa-info").textContent += ` Atenção: posições de ${Math.round(r.idade_min)} min atrás.`;
  } catch { /* a faixa de rede já avisa */ }
}

/* ---------------------------------------------------------------- avisos */
async function carregarAvisos() {
  const el = $("#lista-avisos");
  const linha = est.avisosTodas ? "" : est.linha || "";
  $("#avisos-titulo").textContent = linha ? `Avisos da linha ${linha}` : "Avisos de todas as linhas";
  $("#btn-avisos-todas").hidden = !est.linha;
  $("#btn-avisos-todas").textContent = est.avisosTodas ? `Só da linha ${est.linha}` : "Ver de todas as linhas";
  $("#btn-avisos-todas").setAttribute("aria-pressed", String(est.avisosTodas));
  if (!el.children.length) el.innerHTML = `<li class="ajuda">Carregando avisos…</li>`;
  let xs;
  try { xs = await api("/avisos" + (linha ? "?linha=" + encodeURIComponent(linha) : "")); } catch {
    el.innerHTML = `<li class="vazio-box"><b>Não conseguimos ver os avisos agora.</b>Confira a internet. Tentamos de novo sozinhos.</li>`;
    return;
  }
  const n = $("#avisos-n");
  const daMinha = est.linha ? xs.filter((a) => a.linha === est.linha).length : xs.length;
  n.hidden = !daMinha; n.textContent = daMinha; n.setAttribute("aria-label", `${daMinha} avisos`);
  if (!xs.length) {
    el.innerHTML = `<li class="vazio-box"><b>Nenhum aviso agora${linha ? ` para a linha ${esc(linha)}` : ""}.</b>Quando a central avisar de atraso ou mudança, aparece aqui.</li>`;
    return;
  }
  const agora = Date.now() / 1000;
  el.innerHTML = xs.map((a) => {
    const min = Math.max(0, Math.round((agora - a.publicado_em) / 60));
    const quando = min < 1 ? "agora" : min < 60 ? `há ${min} min` : `há ${Math.floor(min / 60)} h ${min % 60 ? (min % 60) + " min" : ""}`;
    const l = infoLinha(a.linha);
    return `<li class="aviso" style="border-left-color:${esc(l?.cor || "#A93A16")}">
      <div class="meta">${numLinha(a.linha, l?.cor)}<span>${esc(quando)} · ${hora(a.publicado_em)}</span>
        ${a.destino ? `<span>sentido ${esc(a.destino)}</span>` : ""}${a.ponto ? `<span>perto de ${esc(a.ponto)}</span>` : ""}</div>
      <p>${esc(a.texto)}</p></li>`;
  }).join("");
}
$("#btn-avisos-todas").addEventListener("click", () => { est.avisosTodas = !est.avisosTodas; $("#lista-avisos").innerHTML = ""; carregarAvisos(); });
if (VALEU_WA) {
  $("#zap").hidden = false;
  $("#btn-zap").href = `https://wa.me/${VALEU_WA}?text=${encodeURIComponent("Oi, Valeu! Quero saber do meu ônibus" + (est.linha ? " " + est.linha : ""))}`;
}

/* ---------------------------------------------------------------- Meu cartão (demonstração, nada é cobrado) */
const cartaoInicial = () => ({ saldo: 23.4, extrato: [
  { t: Date.now() - 3 * 3600e3, txt: "Embarque", det: "Linha 565", v: null },
  { t: Date.now() - 26 * 3600e3, txt: "Recarga Pix", det: "simulada", v: 20 },
  { t: Date.now() - 27 * 3600e3, txt: "Embarque", det: "Linha 629", v: null } ] });
let cartao = (() => { try { return JSON.parse(localStorage.getItem(CHAVE_CARTAO)) || cartaoInicial(); } catch { return cartaoInicial(); } })();
let valorPix = 20;
function desenharCartao() {
  $("#saldo").textContent = brl(cartao.saldo);
  $("#extrato").innerHTML = cartao.extrato.slice(0, 6).map((x) => `<li><span>${esc(x.txt)}<small>${esc(x.det)} · ${new Date(x.t).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", timeZone: "America/Sao_Paulo" })}</small></span>
    <span class="${x.v ? "mais" : ""}">${x.v ? "+ " + brl(x.v) : "—"}</span></li>`).join("");
  localStorage.setItem(CHAVE_CARTAO, JSON.stringify(cartao));
}
document.querySelectorAll(".valores button").forEach((b) => b.addEventListener("click", () => {
  valorPix = Number(b.dataset.valor);
  document.querySelectorAll(".valores button").forEach((x) => x.setAttribute("aria-checked", String(x === b)));
  $("#btn-pix").textContent = `Gerar Pix de ${brl(valorPix)} (simulado)`;
}));
function qrFalso() {        // desenho com cara de QR, sem conteúdo nenhum
  let s = "", seed = 7;
  const rnd = () => (seed = (seed * 9301 + 49297) % 233280) / 233280;
  const N = 25, olho = (x, y) => `<rect x="${x}" y="${y}" width="7" height="7" fill="#1B1511"/><rect x="${x + 1}" y="${y + 1}" width="5" height="5" fill="#fff"/><rect x="${x + 2}" y="${y + 2}" width="3" height="3" fill="#1B1511"/>`;
  for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) {
    if ((x < 8 && y < 8) || (x > N - 9 && y < 8) || (x < 8 && y > N - 9)) continue;
    if (rnd() > .52) s += `<rect x="${x}" y="${y}" width="1" height="1" fill="#1B1511"/>`;
  }
  return `<svg viewBox="0 0 ${N} ${N}" shape-rendering="crispEdges" aria-hidden="true">${s}${olho(0, 0)}${olho(N - 7, 0)}${olho(0, N - 7)}</svg>`;
}
$("#btn-pix").addEventListener("click", () => { $("#pix-valor").textContent = brl(valorPix); $("#pix-qr").innerHTML = qrFalso(); $("#dlg-pix").showModal(); });
$("#dlg-pix").addEventListener("close", () => {
  if ($("#dlg-pix").returnValue !== "ok") return;
  cartao.saldo = Math.round((cartao.saldo + valorPix) * 100) / 100;
  cartao.extrato.unshift({ t: Date.now(), txt: "Recarga Pix", det: "simulada", v: valorPix });
  desenharCartao();
  toast(`Recarga de ${brl(valorPix)} simulada. Nenhum dinheiro foi cobrado.`);
});
$("#btn-carteira").addEventListener("click", () => $("#dlg-carteira").showModal());
$("#btn-zerar").addEventListener("click", () => { cartao = cartaoInicial(); desenharCartao(); toast("Demonstração recomeçada."); });

function toast(txt) {
  const el = $("#toast");
  el.textContent = txt; el.hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => { el.hidden = true; }, 4500);
}

/* ---------------------------------------------------------------- ciclo */
async function atualizar() {
  if (document.visibilityState === "hidden") return;
  await Promise.all([atualizarPrevisao(), atualizarOnibus(), est.aba === "avisos" || est.linha ? carregarAvisos() : null]);
}
setInterval(atualizar, ATUALIZA_MS);
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") atualizar(); });

if ("serviceWorker" in navigator && location.protocol !== "file:") navigator.serviceWorker.register("sw.js").catch(() => {});

desenharCartao();
const inicial = new URLSearchParams(location.search).get("aba") || (location.hash || "").slice(1);
if (["onibus", "cartao", "avisos"].includes(inicial)) abrirAba(inicial);
carregarLinhas();
