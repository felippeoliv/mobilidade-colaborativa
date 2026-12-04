/* Núcleo: estado global, API, seleção de linhas (lista suspensa), rotas e componentes comuns.
   Telas: Visão geral (visao.js), Frota (frota.js), Alertas (alertas.js). Dados do Postgres via API (backend/app.py),
   carregados só para as linhas selecionadas. */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtHora = (t) => new Date(t * 1000).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", timeZone: "America/Sao_Paulo" });
const fmtData = (t) => new Date(t * 1000).toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit", year: "numeric", timeZone: "America/Sao_Paulo" });
const fmtNum = (n, d = 0) => (n ?? 0).toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d });
const fmtMin = (s) => { const m = Math.round(s / 60); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}`; };
const pct = (x) => `${Math.round((x ?? 0) * 100)}%`;

const ESTADOS_VEIC = {
  em_viagem: { rotulo: "Em viagem", cor: "var(--st-viagem)", hex: "#257de0",
    ajuda: "No trajeto de ida ou de volta da linha. O sentido vem do movimento do ônibus ao longo do trajeto." },
  fora_tracado: { rotulo: "Fora do traçado", cor: "var(--serio)", hex: "#f18a59",
    ajuda: "Estava em viagem e agora está a mais de 300 m do trajeto: possível desvio." },
  sem_tracado: { rotulo: "Fora de viagem", cor: "var(--st-tracado)", hex: "#fbb315",
    ajuda: "Longe de todos os trajetos da linha há mais de 20 min e fora da garagem: deslocamento sem passageiros, recolhimento ou outra linha." },
  sem_sinal: { rotulo: "Sem sinal", cor: "var(--st-sinal)", hex: "#9aa1ab", ajuda: "O GPS não manda posição há mais de 2 min." },
  garagem: { rotulo: "Garagem", cor: "var(--st-garagem)", hex: "#c9cdd3", ajuda: "Parado num ponto fora do trajeto onde outros ônibus da linha também param." },
  fora: { rotulo: "Fora de operação", cor: "var(--st-fora)", hex: "#eef0f2", ajuda: "Ainda não apareceu no GPS nesta janela." },
};
const SENTIDO_ROT = { ida: "Ida", volta: "Volta", circular: "Circular" };
// prioridade exibida em três níveis; a triagem guarda P1 a P4 (formato do catálogo)
const NIVEIS = { alta: { rotulo: "Alta", cor: "var(--p1)", hex: "#dc3c3d" }, media: { rotulo: "Média", cor: "var(--p2)", hex: "#f18a59" },
  baixa: { rotulo: "Baixa", cor: "var(--p3)", hex: "#fbb315" } };
const NIVEL = { P1: "alta", P2: "media", P3: "baixa", P4: "baixa" };
const nivelDe = (p) => NIVEL[p] || "baixa";
const PRIO_COR = Object.fromEntries(Object.keys(NIVEL).map((p) => [p, NIVEIS[NIVEL[p]].cor]));
const PRIO_HEX = Object.fromEntries(Object.keys(NIVEL).map((p) => [p, NIVEIS[NIVEL[p]].hex]));
const ESTADO_GESTAO = { novo: "Novo", em_analise: "Em análise", encaminhado: "Encaminhado", resolvido: "Resolvido", descartado: "Descartado" };
const ABERTOS = new Set(["novo", "em_analise", "encaminhado"]);
const TELAS = { visao: "Visão geral", frota: "Frota", alertas: "Alertas", cidadao: "Cidadão", crivo: "Crivo" };

const S = {
  tela: "visao", linhas: new Set(), semSelecao: true, sentido: "todos", t: 0, fonte: "vivo",
  meta: null, rede: null, mov: null, frota: null, alertas: [], usuario: null, sel: null,
};

const API = {
  async get(u) {
    const r = await fetch(u, { headers: { Accept: "application/json", "X-Fonte": S.fonte } });
    if (r.status === 401) { location.href = "/login" + location.search; throw new Error("sessão expirada"); }
    if (!r.ok) throw new Error(`${u}: ${r.status}`);
    return r.json();
  },
  async post(u, corpo) {
    const r = await fetch(u, { method: "POST", headers: { "Content-Type": "application/json", "X-Fonte": S.fonte }, body: JSON.stringify(corpo || {}) });
    if (r.status === 401) { location.href = "/login"; throw new Error("sessão expirada"); }
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || `erro ${r.status}`);
    return j;
  },
};

function toast(msg, erro = false) {
  const el = document.createElement("div");
  el.className = "toast" + (erro ? " erro" : "");
  el.textContent = msg;
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 3200);
}

const Dica = {
  mostrar(ev, html) { const d = $("#dica"); d.innerHTML = html; d.hidden = false; Dica.mover(ev); },
  mover(ev) {
    const d = $("#dica"), w = d.offsetWidth, h = d.offsetHeight;
    let x = ev.clientX + 14, y = ev.clientY + 14;
    if (x + w > innerWidth - 8) x = ev.clientX - w - 14;
    if (y + h > innerHeight - 8) y = ev.clientY - h - 14;
    d.style.left = x + "px"; d.style.top = y + "px";
  },
  esconder() { $("#dica").hidden = true; },
};

/* ---------- acesso aos dados ---------- */
const Dados = {
  linha(l) { return S.meta.linhas.find((x) => x.linha === l); },
  linhasAtivas() { return S.meta.linhas.filter((l) => S.linhas.has(l.linha)); },
  idx(t = S.t) { return Math.max(0, Math.min(S.mov.minutos.length - 1, Math.round((t - S.mov.minutos[0]) / 60))); },
  /** rumo em graus (0 = norte) pelo deslocamento dos últimos minutos; null se parado */
  rumo(v, i) {
    if (v.lat[i] == null) return null;
    for (let j = i - 1; j >= Math.max(0, i - 6); j--) {
      if (v.lat[j] == null) continue;
      const dy = (v.lat[i] - v.lat[j]) * 110540, dx = (v.lon[i] - v.lon[j]) * 102470;
      if (Math.hypot(dx, dy) > 40) return (Math.atan2(dx, dy) * 180 / Math.PI + 360) % 360;
    }
    return null;
  },
  estadoEm(v, i) {
    let estado = S.mov.codigos[v.estado[i]] || "fora";
    if (estado === "em_viagem" && (v.dist?.[i] ?? 0) > (S.mov.fora_tracado_m || 300)) estado = "fora_tracado";   // diz que está em viagem, mas longe do traçado
    return { estado, sentido: v.sentido[i], pct: v.pct[i], lat: v.lat[i], lon: v.lon[i], vel: v.vel[i], viagem: v.viagem[i], rumo: Dados.rumo(v, i) };
  },
  passaSentido(sentido) { return S.sentido === "todos" || !sentido || sentido === S.sentido || sentido === "circular"; },
  veiculosAgora() {
    const i = Dados.idx(), abertosV = Dados.veiculosEmAlertaAberto();
    return S.mov.veiculos.filter((v) => S.linhas.has(v.linha)).map((v) => ({ ...v, agora: Dados.estadoEm(v, i), emAlerta: abertosV.has(v.linha + "|" + v.id) }))
      .filter((v) => !Dados.emRota(v) || Dados.passaSentido(v.agora.sentido));
  },
  emRota(v) { return v.agora.estado === "em_viagem" || v.agora.estado === "fora_tracado"; },
  embarquesViagem(id) { return id ? S.mov.viagens?.[id] : null; },
  temJae(l) { return (Dados.linha(l)?.embarques || 0) > 0; },
  alertaVisivel(a) { return a.detectado_em <= S.t; },
  estadoGestao(a) { return a.gestao?.estado || "novo"; },
  alertaAberto(a) { return Dados.alertaVisivel(a) && ABERTOS.has(Dados.estadoGestao(a)); },
  alertasFiltrados() { return S.alertas.filter((a) => S.linhas.has(a.linha) && Dados.alertaVisivel(a) && Dados.passaSentido(a.sentido)); },
  veiculosEmAlertaAberto() {
    const s = new Set();
    for (const a of S.alertas) if (Dados.alertaAberto(a)) for (const v of a.veiculos || []) s.add(a.linha + "|" + v);
    return s;
  },
  tipo(t) { return S.meta.catalogo.tipos[t] || { nome: t, categoria: "", prioridade: "P4", acoes: [] }; },
  prazo(a) {
    const sla = (a.triagem.sla_min || 0) * 60;
    const ref = a.primeira_acao && a.primeira_acao <= S.t ? a.primeira_acao : null;
    if (ref) return { estourado: ref - a.detectado_em > sla, texto: ref - a.detectado_em > sla ? "resposta fora do prazo" : "resposta no prazo", resolvido: true };
    const resta = a.detectado_em + sla - S.t;
    return { estourado: resta < 0, texto: resta < 0 ? `fora do prazo · ${fmtMin(-resta)}` : `prazo · ${fmtMin(resta)}`, resolvido: false };
  },
};

/* ---------- componentes ---------- */
const COR_ESCURA = new Set(["#f2a600", "#ee7fac", "#00b894", "#f47230"]);
function chipLinha(l) {
  const L = typeof l === "string" ? Dados.linha(l) : l;
  return `<span class="linha-num ${COR_ESCURA.has(L?.cor) ? "escuro" : ""}" style="--cor:${L?.cor}" title="${esc(L?.nome)}">${esc(L?.linha)}</span>`;
}
function selo(estado) {
  const e = ESTADOS_VEIC[estado] || ESTADOS_VEIC.fora;
  return `<span class="estado" style="--c:${e.cor}"><i></i>${e.rotulo}</span>`;
}
function prio(p) { const n = nivelDe(p); return `<span class="prio ${n}" style="--pc:${NIVEIS[n].cor}" title="Prioridade ${NIVEIS[n].rotulo.toLowerCase()}">${NIVEIS[n].rotulo}</span>`; }

/** ícone de ônibus em SVG: círculo com seta na direção (dir em graus, 90 = direita) */
function iconeOnibus(x, y, cor, vazado, dir, extra = "", alerta = false) {
  const fundo = vazado ? "#fff" : cor, tinta = vazado ? cor : "#fff";
  const seta = dir == null ? "" : `<path d="M0 -13 L4.8 -6.4 L-4.8 -6.4 Z" fill="#0b2540" stroke="#fff" stroke-width=".8" transform="rotate(${dir})"/>`;
  return `<g transform="translate(${x.toFixed(1)} ${y.toFixed(1)})" ${extra}>${alerta ? '<circle r="11" fill="rgba(220,60,61,.14)" stroke="#dc3c3d" stroke-width="1.6"/>' : ""}${seta}
    <circle r="7.4" fill="${fundo}" stroke="#0b2540" stroke-width="1.6"/>
    <rect x="-3.4" y="-3.9" width="6.8" height="6.6" rx="1.4" fill="none" stroke="${tinta}" stroke-width="1.3"/>
    <path d="M-3.4 -0.6 H3.4 M-1.9 3.6 V4.4 M1.9 3.6 V4.4" stroke="${tinta}" stroke-width="1.3" stroke-linecap="round"/></g>`;
}

/** Diagrama da linha de terminal a terminal: A à esquerda, B à direita. Ida anda para a direita, volta para a esquerda. */
function diagramaLinha(L, veics, alertas = [], opts = {}) {
  const ida = (L.tracados || []).find((t) => t.sentido === "ida"), volta = (L.tracados || []).find((t) => t.sentido === "volta");
  const circ = (L.tracados || []).find((t) => t.sentido === "circular");
  const W = Math.max(260, opts.largura || 380), gx = 46, x0 = gx + 10, x1 = W - 12;
  const X = (p) => x0 + (x1 - x0) * Math.max(0, Math.min(1, p ?? 0));
  const trilhas = (circ ? [{ s: "circular", tr: circ, dir: 90, xp: (p) => p }] : [
    ida && { s: "ida", tr: ida, dir: 90, xp: (p) => p },
    volta && { s: "volta", tr: volta, dir: 270, xp: (p) => 1 - p },
  ]).filter(Boolean).filter((t) => !opts.sentidos || opts.sentidos.includes(t.s));
  const A = circ ? "Início" : (volta?.destino || ""), B = circ ? "Fim" : (ida?.destino || "");
  const H = 26 + trilhas.length * 34;
  const pts = S.rede?.pontos || [];
  const corpo = trilhas.map((t, k) => {
    const y = 34 + k * 34;
    const vs = veics.filter((v) => v.linha === L.linha && Dados.emRota(v) && v.agora.sentido === t.s);
    const ticks = pts.filter((p) => p.shape_id === t.tr.shape_id && p.pct != null).filter((_, i) => i % 3 === 0)
      .map((p) => `<circle cx="${X(t.xp(p.pct)).toFixed(1)}" cy="${y}" r="1.8" fill="#c9ced6"><title>${esc(p.nome)}</title></circle>`).join("");
    const als = alertas.filter((a) => a.sentido === t.s && a._pct != null).map((a) => {
      const x = X(t.xp(a._pct));
      return `<path d="M${x} ${y - 18} l5 6 l-5 6 l-5 -6 z" fill="${PRIO_HEX[a.triagem.prioridade]}" stroke="#fff" stroke-width="1.2" data-alerta="${esc(a.id_evento)}" style="cursor:pointer"/>`;
    }).join("");
    const bus = vs.sort((a, b) => (a.emAlerta - b.emAlerta)).map((v) => iconeOnibus(X(t.xp(v.agora.pct)), y, v.agora.estado === "fora_tracado" ? "#e8590c" : L.cor, t.s === "volta", t.dir,
      `class="veic" data-veic="${esc(v.linha)}|${esc(v.id)}"`, v.emAlerta)).join("");
    return `<text x="0" y="${y + 4}" class="trilha-rot">${SENTIDO_ROT[t.s]}</text><text x="0" y="${y + 15}" class="trilha-n">${vs.length} ônib.</text>
      <line x1="${x0}" x2="${x1}" y1="${y}" y2="${y}" class="trilho"/>
      <path d="${t.dir === 90 ? `M${x1 - 2} ${y} l-6 -4 v8 z` : `M${x0 + 2} ${y} l6 -4 v8 z`}" fill="#b5bcc6"/>${ticks}${als}${bus}`;
  }).join("");
  return `<svg class="diagrama" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Linha ${esc(L.linha)}: ${esc(A)} a ${esc(B)}">
    <text x="${x0}" y="11" class="terminal">${esc(A.slice(0, Math.floor(W / 16)))}</text>
    <text x="${x1}" y="11" class="terminal" text-anchor="end">${esc(B.slice(0, Math.floor(W / 16)))}</text>${corpo}</svg>`;
}
function regua(L, sentido, veics, alertas = [], opts = {}) { return diagramaLinha(L, veics, alertas, { ...opts, sentidos: sentido ? [sentido] : null }); }

/** dicas e cliques de diagramas */
function ligarRegua(el) {
  el.addEventListener("mousemove", (ev) => {
    const c = ev.target.closest("[data-veic],[data-alerta]");
    if (!c) return Dica.esconder();
    if (c.dataset.veic) {
      const [l, id] = c.dataset.veic.split("|"), v = S.mov.veiculos.find((x) => x.linha === l && x.id === id), e = Dados.estadoEm(v, Dados.idx());
      Dica.mostrar(ev, `<b>${esc(id)}</b> · ${esc(l)}<br>${SENTIDO_ROT[e.sentido] || ""} · ${pct(e.pct)}${e.vel != null ? " · " + fmtNum(e.vel) + " km/h" : ""}`);
    } else {
      const a = S.alertas.find((x) => x.id_evento === c.dataset.alerta);
      Dica.mostrar(ev, `<b>${NIVEIS[nivelDe(a.triagem.prioridade)].rotulo} · ${esc(Dados.tipo(a.tipo).nome)}</b><br>${esc(a.descricao)}`);
    }
  });
  el.addEventListener("mouseleave", Dica.esconder);
  el.addEventListener("click", (ev) => {
    const c = ev.target.closest("[data-veic],[data-alerta]");
    if (!c) return;
    ev.stopPropagation(); Dica.esconder();
    if (c.dataset.veic) { const [l, id] = c.dataset.veic.split("|"); Frota.abrirVeiculo(l, id); }
    else Nucleo.irPara("alertas", { sel: c.dataset.alerta });
  });
}

function pctDoAlerta(a) {
  const i = Dados.idx(a.detectado_em);
  for (const id of a.veiculos || []) {
    const v = S.mov.veiculos.find((x) => x.linha === a.linha && x.id === id);
    if (v && v.pct[i] != null && (!a.sentido || v.sentido[i] === a.sentido)) return v.pct[i];
  }
  if (a.lat == null) return null;
  const L = Dados.linha(a.linha), tr = (L.tracados || []).find((t) => t.sentido === a.sentido);
  if (!tr) return null;
  let best = null, bd = Infinity;
  for (const p of S.rede.pontos) if (p.shape_id === tr.shape_id) { const d = (p.lat - a.lat) ** 2 + (p.lon - a.lon) ** 2; if (d < bd) { bd = d; best = p.pct; } }
  return best;
}

/* ---------- seleção de linhas: lista suspensa com busca e múltipla escolha ---------- */
const SeletorLinhas = {
  montar(el) {
    this.el = el;
    el.innerHTML = `<button type="button" class="multi-btn" aria-haspopup="listbox" aria-expanded="false"></button>
      <div class="multi-pop" hidden>
        <input type="search" placeholder="Linha ou nome" aria-label="Busca de linha">
        <div class="multi-acoes"><button type="button" data-a="todas">Todas</button><button type="button" data-a="nenhuma">Nenhuma</button><span class="fraco" data-n></span></div>
        <ul role="listbox" aria-multiselectable="true"></ul>
        <div class="multi-rodape"><button type="button" class="btn primario pequeno" data-a="aplicar">Aplicação</button></div>
      </div>`;
    this.btn = $(".multi-btn", el); this.pop = $(".multi-pop", el); this.lista = $("ul", el); this.busca = $("input", el);
    this.btn.onclick = () => (this.pop.hidden ? this.abrir() : this.fechar(true));
    this.busca.oninput = () => this.desenhar();
    this.lista.onchange = (ev) => { const c = ev.target.closest("input[data-l]"); if (c) { c.checked ? this.rasc.add(c.dataset.l) : this.rasc.delete(c.dataset.l); this.contar(); } };
    $(".multi-acoes", el).onclick = (ev) => {
      const a = ev.target.closest("[data-a]")?.dataset.a; if (!a) return;
      const vis = this.visiveis().map((l) => l.linha);
      if (a === "todas") vis.forEach((l) => this.rasc.add(l)); else vis.forEach((l) => this.rasc.delete(l));
      this.desenhar();
    };
    $("[data-a=aplicar]", el).onclick = () => this.fechar(true);
    document.addEventListener("mousedown", (ev) => { if (!this.pop.hidden && !el.contains(ev.target)) this.fechar(true); });
    document.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && !this.pop.hidden) this.fechar(false); });
    this.rotulo();
  },
  visiveis() {
    const q = this.busca.value.trim().toLowerCase();
    return S.meta.linhas.filter((l) => !q || l.linha.toLowerCase().includes(q) || l.nome.toLowerCase().includes(q));
  },
  abrir() { this.rasc = new Set(S.semSelecao ? [] : S.linhas); this.busca.value = ""; this.desenhar(); this.pop.hidden = false; this.btn.setAttribute("aria-expanded", "true"); this.busca.focus(); },
  fechar(aplicar) {
    this.pop.hidden = true; this.btn.setAttribute("aria-expanded", "false");
    if (!aplicar) return;
    const vazio = !this.rasc.size, alvo = vazio ? new Set(S.meta.linhas.map((l) => l.linha)) : this.rasc;
    const mudou = vazio !== S.semSelecao || alvo.size !== S.linhas.size || [...alvo].some((l) => !S.linhas.has(l));
    if (mudou) { S.linhas = new Set(alvo); S.semSelecao = vazio; this.rotulo(); Nucleo.trocarLinhas(); }
  },
  contar() { $("[data-n]", this.el).textContent = `${this.rasc.size} de ${S.meta.linhas.length}`; },
  desenhar() {
    this.lista.innerHTML = this.visiveis().map((l) => `<li><label><input type="checkbox" data-l="${esc(l.linha)}" ${this.rasc.has(l.linha) ? "checked" : ""}>
      <i style="background:${l.cor}"></i><b>${esc(l.linha)}</b><span class="nome">${esc(l.nome)}</span><span class="fraco">${l.veiculos} ônib. · ${l.alertas} alertas</span></label></li>`).join("")
      || `<li class="fraco" style="padding:10px">Nenhuma linha</li>`;
    this.contar();
  },
  rotulo() {
    const n = S.linhas.size, tot = S.meta.linhas.length;
    const nomes = [...S.linhas].sort();
    this.btn.innerHTML = `<span class="rotulo-filtro">Linhas</span><span class="multi-val">${S.semSelecao ? '<span class="fraco" style="font-weight:500">Nenhuma selecionada</span>' : n === tot ? "Todas" : nomes.slice(0, 4).map((l) => `<i style="background:${Dados.linha(l).cor}"></i>${esc(l)}`).join(" ") + (n > 4 ? ` +${n - 4}` : "")}</span><span class="fraco">${S.semSelecao ? "" : `${n} de ${tot}`}</span><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><path d="m6 9 6 6 6-6"/></svg>`;
  },
};

/* ---------- aplicação ---------- */
const Nucleo = {
  async iniciar() {
    const u = new URLSearchParams(location.search);
    // fonte: ?fonte= > última escolha > ao vivo; sem dados na escolhida, cai na outra
    S.fonte = ["vivo", "replay"].includes(u.get("fonte")) ? u.get("fonte") : (localStorage.getItem("mc_fonte") || "vivo");
    try {
      [S.usuario, S.meta] = await Promise.all([API.get("/api/eu"), API.get("/api/meta")]);
      if (!S.meta.fontes?.[S.fonte]) {
        const outra = Object.keys(S.meta.fontes || {}).find((k) => S.meta.fontes[k]);
        if (outra && outra !== S.fonte) { S.fonte = outra; S.meta = await API.get("/api/meta"); }
      }
    } catch (e) { $("#conteudo").innerHTML = `<div class="vazio">Falha no carregamento · ${esc(e.message)}</div>`; return; }
    this.montarFonte();
    S.tela = TELAS[u.get("tela")] ? u.get("tela") : "visao";
    const escolhidas = (u.get("linhas") || "").split(",").filter((x) => Dados.linha(x));
    S.semSelecao = !escolhidas.length;                       // sem seleção: Visão geral e Alertas mostram a rede; Frota pede a linha
    S.linhas = new Set(escolhidas.length ? escolhidas : S.meta.linhas.map((l) => l.linha));
    S.sentido = ["ida", "volta"].includes(u.get("sentido")) ? u.get("sentido") : "todos";
    S.sel = u.get("sel");
    this.montarLateral();
    SeletorLinhas.montar($("#filtro-linhas"));
    $("#filtro-sentido").onclick = (ev) => {
      const b = ev.target.closest("[data-v]"); if (!b) return;
      S.sentido = b.dataset.v; $$("#filtro-sentido button").forEach((x) => x.setAttribute("aria-pressed", x === b)); this.render(true);
    };
    $$("#filtro-sentido button").forEach((x) => x.setAttribute("aria-pressed", x.dataset.v === S.sentido));
    document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") Frota.fecharVeiculo(); });
    await this.carregar();
    this.render(true);
    setInterval(async () => { try { await this.recarregarAlertas(); this.render(false); } catch { /* segue com o que tem */ } }, 30000);
    if (S.fonte === "vivo") setInterval(() => this.atualizarVivo(), 60000);   // o coletor troca a janela a cada minuto
  },
  async carregar() {
    $("#conteudo").innerHTML = `<div class="vazio">…</div>`;
    const q = "?linhas=" + encodeURIComponent([...S.linhas].join(","));
    [S.rede, S.mov, S.frota, S.alertas, S.feedbacks] = await Promise.all([API.get("/api/rede" + q), API.get("/api/frota/movimento" + q),
      API.get("/api/frota/veiculos" + q), API.get("/api/alertas" + q), API.get("/api/feedbacks" + (S.semSelecao ? "" : q))]);
    S.t = S.mov.minutos.at(-1);
    for (const a of S.alertas) a._pct = pctDoAlerta(a);
    this.rotuloPosicao();
  },
  rotuloPosicao() {
    $("#posicao").innerHTML = S.fonte === "vivo"
      ? `<span class="ponto-vivo"></span>Ao vivo · ${fmtHora(S.t)}`
      : `<span class="ponto-vivo replay"></span>Replay · ${fmtHora(S.t)} · ${fmtData(S.t)}`;
  },
  async atualizarVivo() {
    if (this._atualizando) return;
    this._atualizando = true;
    try {
      const q = "?linhas=" + encodeURIComponent([...S.linhas].join(","));
      const [mov, frota, alertas, fbs] = await Promise.all([API.get("/api/frota/movimento" + q), API.get("/api/frota/veiculos" + q),
        API.get("/api/alertas" + q), API.get("/api/feedbacks" + (S.semSelecao ? "" : q))]);
      if (!mov.minutos.length || mov.minutos.at(-1) === S.t) return;
      [S.mov, S.frota, S.alertas, S.feedbacks] = [mov, frota, alertas, fbs];
      S.t = mov.minutos.at(-1);
      for (const a of S.alertas) a._pct = pctDoAlerta(a);
      this.rotuloPosicao();
      this.render(false);
    } catch { /* segue com o que tem; tenta no próximo minuto */ } finally { this._atualizando = false; }
  },
  montarFonte() {
    const el = $("#filtro-fonte");
    el.innerHTML = Object.entries(S.meta.fontes || {}).map(([k, f]) =>
      `<button type="button" data-v="${k}" aria-pressed="${k === S.fonte}" ${f ? "" : "disabled"}>${k === "vivo" ? '<span class="ponto-vivo"></span>' : ""}${esc(f?.rotulo || (k === "vivo" ? "Ao vivo" : "Replay 21/11"))}</button>`).join("");
    el.onclick = (ev) => {
      const b = ev.target.closest("[data-v]"); if (!b || b.disabled || b.dataset.v === S.fonte) return;
      localStorage.setItem("mc_fonte", b.dataset.v);
      const p = new URLSearchParams(location.search); p.set("fonte", b.dataset.v); p.delete("sel");
      location.search = p.toString();                        // recarrega: meta, linhas e telas da outra fonte
    };
  },
  async trocarLinhas() {
    this._telaAtual = null;
    Frota.desmontar?.(); Alertas.desmontar?.(); Visao.desmontar?.(); Cidadao.desmontar?.(); Crivo.desmontar?.();
    await this.carregar();
    this.render(true);
  },
  montarLateral() {
    $("#nome-usuario").textContent = S.usuario.nome;
    $("#avatar").textContent = S.usuario.nome.split(" ").map((p) => p[0]).slice(0, 2).join("").toUpperCase();
    $("#sair").onclick = async () => { await API.post("/api/sair"); location.href = "/login"; };
    $$(".nav a").forEach((a) => a.onclick = (ev) => { ev.preventDefault(); this.irPara(a.dataset.tela); });
  },
  irPara(tela, extra = {}) {
    S.tela = tela;
    if ("sel" in extra) S.sel = extra.sel;
    Frota.fecharVeiculo();
    this.render(true);
    $("#conteudo").scrollTop = 0;
  },
  async verLinha(l) { S.linhas = new Set([l]); S.semSelecao = false; SeletorLinhas.rotulo(); await this.trocarLinhas(); },
  async recarregarAlertas() {
    S.alertas = await API.get("/api/alertas?linhas=" + encodeURIComponent([...S.linhas].join(",")));
    for (const a of S.alertas) a._pct = pctDoAlerta(a);
  },
  url() {
    const p = new URLSearchParams();
    p.set("tela", S.tela);
    p.set("fonte", S.fonte);
    if (!S.semSelecao) p.set("linhas", [...S.linhas].join(","));
    if (S.sentido !== "todos") p.set("sentido", S.sentido);
    if (S.tela === "alertas" && S.sel) p.set("sel", S.sel);
    if (S.tela === "alertas" && Alertas.f.visao === "kanban") p.set("visao", "kanban");
    history.replaceState(null, "", "?" + p.toString());
  },
  render(completo) {
    if (!S.mov) return;
    $("#titulo").textContent = TELAS[S.tela];
    $$(".nav a").forEach((a) => a.classList.toggle("ativo", a.dataset.tela === S.tela));
    const vs = Dados.veiculosAgora();
    $("#cont-frota").textContent = vs.filter((v) => v.agora.estado === "em_viagem").length;
    const ab = S.alertas.filter((a) => S.linhas.has(a.linha) && Dados.alertaAberto(a));
    const c = $("#cont-alertas");
    c.textContent = ab.length;
    c.classList.toggle("alerta", ab.some((a) => nivelDe(a.triagem.prioridade) === "alta"));
    const tela = { visao: Visao, frota: Frota, alertas: Alertas, cidadao: Cidadao, crivo: Crivo }[S.tela];
    if (completo || this._telaAtual !== S.tela) {
      [Visao, Frota, Alertas, Cidadao, Crivo].filter((x) => x !== tela).forEach((x) => x.desmontar?.());
      tela.montar($("#conteudo")); this._telaAtual = S.tela;
    }
    tela.atualizar();
    this.url();
  },
};
