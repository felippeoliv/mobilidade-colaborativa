/* Núcleo do Monitor Colaborativo: estado global, API, filtros, relógio do replay, rotas e componentes comuns.
   Telas: Frota (frota.js) e Alertas (alertas.js). Tudo vem da API (backend/app.py), que lê o Postgres. */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtHora = (t) => new Date(t * 1000).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", timeZone: "America/Sao_Paulo" });
const fmtNum = (n, d = 0) => (n ?? 0).toLocaleString("pt-BR", { minimumFractionDigits: d, maximumFractionDigits: d });
const fmtMin = (s) => { const m = Math.round(s / 60); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}`; };
const pct = (x) => `${Math.round((x ?? 0) * 100)}%`;

const ESTADOS_VEIC = {
  em_viagem: { rotulo: "Em viagem", cor: "var(--st-viagem)", hex: "#257de0" },
  sem_tracado: { rotulo: "Sem traçado", cor: "var(--st-tracado)", hex: "#fbb315" },
  sem_sinal: { rotulo: "Sem sinal", cor: "var(--st-sinal)", hex: "#9aa1ab" },
  garagem: { rotulo: "Na garagem", cor: "var(--st-garagem)", hex: "#c9cdd3" },
  fora: { rotulo: "Fora de operação", cor: "var(--st-fora)", hex: "#eef0f2" },
};
const SENTIDO_ROT = { ida: "Ida", volta: "Volta", circular: "Circular" };
const PRIO_COR = { P1: "var(--p1)", P2: "var(--p2)", P3: "var(--p3)", P4: "var(--p4)" };
const ESTADO_GESTAO = { novo: "Novo", em_analise: "Em análise", encaminhado: "Encaminhado", resolvido: "Resolvido", descartado: "Descartado" };
const ABERTOS = new Set(["novo", "em_analise", "encaminhado"]);

const S = {
  tela: "frota", linhas: new Set(), sentido: "todos", t: 0, tocando: false, vel: 60,
  meta: null, rede: null, mov: null, frota: null, alertas: [], usuario: null,
  sel: null, veic: null,
};

const API = {
  async get(u) {
    const r = await fetch(u, { headers: { Accept: "application/json" } });
    if (r.status === 401) { location.href = "/login" + location.search; throw new Error("sessão expirada"); }
    if (!r.ok) throw new Error(`${u}: ${r.status}`);
    return r.json();
  },
  async post(u, corpo) {
    const r = await fetch(u, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corpo || {}) });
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

/* ---------- dica (tooltip) ---------- */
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
  estadoEm(v, i) {
    const c = v.estado[i];
    return { estado: S.mov.codigos[c] || "fora", sentido: v.sentido[i], pct: v.pct[i], lat: v.lat[i], lon: v.lon[i], vel: v.vel[i], viagem: v.viagem[i] };
  },
  passaSentido(sentido) { return S.sentido === "todos" || !sentido || sentido === S.sentido || sentido === "circular"; },
  /** veículos das linhas filtradas com o estado no minuto atual (respeita o filtro de sentido para quem está em viagem) */
  veiculosAgora() {
    const i = Dados.idx();
    const abertosV = Dados.veiculosEmAlertaAberto();
    return S.mov.veiculos.filter((v) => S.linhas.has(v.linha)).map((v) => ({ ...v, agora: Dados.estadoEm(v, i), emAlerta: abertosV.has(v.linha + "|" + v.id) }))
      .filter((v) => v.agora.estado !== "em_viagem" || Dados.passaSentido(v.agora.sentido));   // parado não tem sentido: aparece sempre
  },
  alertaVisivel(a) { return a.detectado_em <= S.t; },
  estadoGestao(a) { return a.gestao?.estado || "novo"; },
  alertaAberto(a) { return Dados.alertaVisivel(a) && ABERTOS.has(Dados.estadoGestao(a)); },
  alertasFiltrados() {
    return S.alertas.filter((a) => S.linhas.has(a.linha) && Dados.alertaVisivel(a) && Dados.passaSentido(a.sentido));
  },
  veiculosEmAlertaAberto() {
    const s = new Set();
    for (const a of S.alertas) if (Dados.alertaAberto(a)) for (const v of a.veiculos || []) s.add(a.linha + "|" + v);
    return s;
  },
  tipo(t) { return S.meta.catalogo.tipos[t] || { nome: t, categoria: "", prioridade: "P4" }; },
  prazo(a) {
    const sla = (a.triagem.sla_min || 0) * 60;
    const ref = a.primeira_acao && a.primeira_acao <= S.t ? a.primeira_acao : null;
    if (ref) return { estourado: ref - a.detectado_em > sla, texto: ref - a.detectado_em > sla ? "1ª ação fora do prazo" : "1ª ação no prazo", resolvido: true };
    const resta = a.detectado_em + sla - S.t;
    return { estourado: resta < 0, texto: resta < 0 ? `estourou há ${fmtMin(-resta)}` : `${fmtMin(resta)} para agir`, resolvido: false };
  },
};

/* ---------- componentes ---------- */
function chipLinha(l, extra = "") {
  const L = typeof l === "string" ? Dados.linha(l) : l;
  const escuro = ["#f2a600", "#ee7fac", "#00b894", "#f47230"].includes(L?.cor);
  return `<span class="linha-num ${escuro ? "escuro" : ""}" style="--cor:${L?.cor}" title="${esc(L?.nome)}">${esc(L?.linha)}</span>${extra}`;
}
function selo(estado) {
  const e = ESTADOS_VEIC[estado] || ESTADOS_VEIC.fora;
  return `<span class="estado" style="--c:${e.cor}"><i></i>${e.rotulo}</span>`;
}
function prio(p) { return `<span class="prio ${p}" style="--pc:${PRIO_COR[p]}" title="Prioridade ${p}">${p}</span>`; }

/** Régua da linha: um eixo por sentido, ônibus como pontos na posição do trajeto. */
function regua(L, sentido, veics, alertas = [], opts = {}) {
  const tr = (L.tracados || []).find((t) => t.sentido === sentido);
  if (!tr) return "";
  const W = Math.max(240, opts.largura || 360), H = opts.alto ? 50 : 44, x0 = 6, x1 = W - 6, y = opts.alto ? 26 : 22;
  const X = (p) => x0 + (x1 - x0) * Math.max(0, Math.min(1, p ?? 0));
  const pts = (S.rede?.pontos || []).filter((p) => p.shape_id === tr.shape_id && p.pct != null);
  const origem = pts.length ? pts[0].nome : "";
  const vs = veics.filter((v) => v.agora.estado === "em_viagem" && v.agora.sentido === sentido);
  const seta = sentido === "circular" ? "circular" : `${SENTIDO_ROT[sentido]} · para ${tr.destino || ""}`;
  return `<svg class="regua" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(L.linha)} ${esc(seta)}: ${vs.length} ônibus">
    <text x="${x0}" y="9" style="font-weight:600;fill:var(--tinta)">${esc(seta)}</text>
    <text x="${x1}" y="9" text-anchor="end">${vs.length} em viagem</text>
    <line class="trilho" x1="${x0}" x2="${x1}" y1="${y}" y2="${y}"/>
    ${pts.filter((_, i) => i % 3 === 0).map((p) => `<circle class="ponto" cx="${X(p.pct)}" cy="${y}" r="2.2"><title>${esc(p.nome)}</title></circle>`).join("")}
    ${alertas.filter((a) => a.sentido === sentido && a._pct != null).map((a) => `<path d="M${X(a._pct)} ${y - 13} l5 6 l-5 6 l-5 -6 z" fill="${PRIO_COR[a.triagem.prioridade]}" stroke="#fff" stroke-width="1.2" data-alerta="${esc(a.id_evento)}" style="cursor:pointer"/>`).join("")}
    ${vs.map((v) => `<circle class="veic" cx="${X(v.agora.pct)}" cy="${y}" r="${v.emAlerta ? 6.5 : 5.5}" fill="${sentido === "volta" ? "#fff" : L.cor}" stroke="${v.emAlerta ? "#dc3c3d" : sentido === "volta" ? L.cor : "#fff"}" data-veic="${esc(v.linha)}|${esc(v.id)}"/>`).join("")}
    <text x="${x0}" y="${H - 2}" class="fraco">${esc(origem.slice(0, Math.floor(W / 14)))}</text><text x="${x1}" y="${H - 2}" text-anchor="end">${esc((pts.at(-1)?.nome || "").slice(0, Math.floor(W / 14)))}</text>
  </svg>`;
}

/** liga dicas e cliques de qualquer régua dentro de el */
function ligarRegua(el) {
  el.addEventListener("mousemove", (ev) => {
    const c = ev.target.closest("[data-veic],[data-alerta]");
    if (!c) return Dica.esconder();
    if (c.dataset.veic) {
      const [l, id] = c.dataset.veic.split("|"), v = S.mov.veiculos.find((x) => x.linha === l && x.id === id), e = Dados.estadoEm(v, Dados.idx());
      Dica.mostrar(ev, `<b>${esc(id)}</b> · linha ${esc(l)}<br>${SENTIDO_ROT[e.sentido] || ""} · ${pct(e.pct)} do trajeto<br>${e.vel != null ? fmtNum(e.vel) + " km/h" : ""}`);
    } else {
      const a = S.alertas.find((x) => x.id_evento === c.dataset.alerta);
      Dica.mostrar(ev, `<b>${a.triagem.prioridade} · ${esc(Dados.tipo(a.tipo).nome)}</b><br>${esc(a.descricao)}`);
    }
  });
  el.addEventListener("mouseleave", Dica.esconder);
  el.addEventListener("click", (ev) => {
    const c = ev.target.closest("[data-veic],[data-alerta]");
    if (!c) return;
    ev.stopPropagation();
    Dica.esconder();
    if (c.dataset.veic) { const [l, id] = c.dataset.veic.split("|"); Frota.abrirVeiculo(l, id); }
    else Nucleo.irPara("alertas", { sel: c.dataset.alerta });
  });
}

/** posição (0 a 1) do alerta no trajeto: pelo veículo envolvido no minuto da detecção, ou pelo ponto mais próximo */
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

/* ---------- aplicação ---------- */
const Nucleo = {
  telas: {},
  async iniciar() {
    const u = new URLSearchParams(location.search);
    try {
      [S.usuario, S.meta] = await Promise.all([API.get("/api/eu"), API.get("/api/meta")]);
      [S.rede, S.mov, S.frota, S.alertas] = await Promise.all([API.get("/api/rede"), API.get("/api/frota/movimento"),
        API.get("/api/frota/veiculos"), API.get("/api/alertas")]);
    } catch (e) {
      $("#conteudo").innerHTML = `<div class="vazio">Não foi possível carregar os dados (${esc(e.message)}).</div>`;
      return;
    }
    for (const a of S.alertas) a._pct = pctDoAlerta(a);
    S.tela = u.get("tela") === "alertas" ? "alertas" : "frota";
    const ls = (u.get("linhas") || "").split(",").filter((x) => Dados.linha(x));
    S.linhas = new Set(ls.length ? ls : S.meta.linhas.map((l) => l.linha));
    S.sentido = ["ida", "volta"].includes(u.get("sentido")) ? u.get("sentido") : "todos";
    S.sel = u.get("sel");
    const ini = S.mov.minutos[0], fim = S.mov.minutos.at(-1);
    const hm = (u.get("t") || "11:00").match(/^(\d{1,2}):(\d{2})$/);
    let t = ini + 60 * 60;
    if (hm) { const base = new Date(ini * 1000); const d = new Date(base.toLocaleString("en-US", { timeZone: "America/Sao_Paulo" })); t = ini + ((+hm[1] - d.getHours()) * 60 + (+hm[2] - d.getMinutes())) * 60; }
    S.t = Math.max(ini, Math.min(fim, t));
    $("#barra-tempo").max = S.mov.minutos.length - 1;
    this.montarLateral();
    this.montarFiltros();
    this.montarReplay();
    this.render(true);
  },
  montarLateral() {
    $("#nome-usuario").textContent = S.usuario.nome;
    $("#avatar").textContent = S.usuario.nome.split(" ").map((p) => p[0]).slice(0, 2).join("").toUpperCase();
    $("#sair").onclick = async () => { await API.post("/api/sair"); location.href = "/login"; };
    $("#fontes").innerHTML = `<h4>De onde vêm os dados</h4>` + S.meta.transparencia.map((x) => `<div><b>${esc(x.rotulo)}:</b> ${esc(x.texto)}</div>`).join("");
    $$(".nav a").forEach((a) => a.onclick = (ev) => { ev.preventDefault(); this.irPara(a.dataset.tela); });
  },
  montarFiltros() {
    const el = $("#filtro-linhas");
    const todas = () => S.linhas.size === S.meta.linhas.length;
    const desenha = () => {
      el.innerHTML = `<button type="button" class="chip-linha todas" aria-pressed="${todas()}" data-l="*">Todas</button>` +
        S.meta.linhas.map((l) => `<button type="button" class="chip-linha" style="--cor:${l.cor}" aria-pressed="${!todas() && S.linhas.has(l.linha)}" data-l="${l.linha}" title="${esc(l.nome)} · ${l.veiculos} veículos"><i></i>${l.linha}</button>`).join("");
    };
    el.onclick = (ev) => {
      const b = ev.target.closest("[data-l]"); if (!b) return;
      const l = b.dataset.l;
      if (l === "*") S.linhas = new Set(S.meta.linhas.map((x) => x.linha));
      else if (todas()) S.linhas = new Set([l]);
      else { S.linhas.has(l) ? S.linhas.delete(l) : S.linhas.add(l); if (!S.linhas.size) S.linhas = new Set(S.meta.linhas.map((x) => x.linha)); }
      desenha(); this.render(true);
    };
    desenha();
    $("#filtro-sentido").onclick = (ev) => {
      const b = ev.target.closest("[data-v]"); if (!b) return;
      S.sentido = b.dataset.v;
      $$("#filtro-sentido button").forEach((x) => x.setAttribute("aria-pressed", x === b));
      this.render(true);
    };
    $$("#filtro-sentido button").forEach((x) => x.setAttribute("aria-pressed", x.dataset.v === S.sentido));
  },
  montarReplay() {
    const barra = $("#barra-tempo");
    barra.oninput = () => { S.t = S.mov.minutos[+barra.value]; this.render(false); };
    $("#tocar").onclick = () => this.tocar(!S.tocando);
    $("#voltar").onclick = () => { S.t = Math.max(S.mov.minutos[0], S.t - 300); this.render(false); };
    $("#velocidade").onchange = (ev) => { S.vel = +ev.target.value; if (S.tocando) { this.tocar(false); this.tocar(true); } };
    document.addEventListener("keydown", (ev) => {
      if (ev.code === "Space" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { ev.preventDefault(); this.tocar(!S.tocando); }
      if (ev.key === "Escape") Frota.fecharVeiculo();
    });
  },
  tocar(on) {
    S.tocando = on;
    clearInterval(this._timer);
    $("#tocar").innerHTML = on ? `<svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M6 5h4v14H6zM14 5h4v14h-4z"/></svg>` : `<svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor"><path d="M7 5v14l12-7z"/></svg>`;
    if (on) this._timer = setInterval(() => {
      if (S.t >= S.mov.minutos.at(-1)) return this.tocar(false);
      S.t += 60; this.render(false);
    }, 60000 / S.vel);
  },
  irPara(tela, extra = {}) {
    S.tela = tela;
    if ("sel" in extra) S.sel = extra.sel;
    if (extra.linha && !S.linhas.has(extra.linha)) S.linhas.add(extra.linha);
    Frota.fecharVeiculo();
    this.render(true);
    $("#conteudo").scrollTop = 0;
  },
  async recarregarAlertas() {
    S.alertas = await API.get("/api/alertas");
    for (const a of S.alertas) a._pct = pctDoAlerta(a);
  },
  url() {
    const p = new URLSearchParams();
    p.set("tela", S.tela);
    if (S.linhas.size !== S.meta.linhas.length) p.set("linhas", [...S.linhas].join(","));
    if (S.sentido !== "todos") p.set("sentido", S.sentido);
    p.set("t", fmtHora(S.t));
    if (S.tela === "alertas" && S.sel) p.set("sel", S.sel);
    history.replaceState(null, "", "?" + p.toString());
  },
  /** completo = troca de tela ou de filtro (redesenha estrutura); senão só atualiza o que depende do relógio */
  render(completo) {
    $("#hora").textContent = fmtHora(S.t);
    $("#barra-tempo").value = Dados.idx();
    $("#titulo").textContent = S.tela === "frota" ? "Frota" : "Alertas";
    $$(".nav a").forEach((a) => a.classList.toggle("ativo", a.dataset.tela === S.tela));
    const vs = Dados.veiculosAgora();
    $("#cont-frota").textContent = vs.filter((v) => v.agora.estado === "em_viagem").length;
    const ab = S.alertas.filter((a) => S.linhas.has(a.linha) && Dados.alertaAberto(a));
    const c = $("#cont-alertas");
    c.textContent = ab.length;
    c.classList.toggle("alerta", ab.some((a) => a.triagem.prioridade === "P1"));
    const tela = S.tela === "frota" ? Frota : Alertas;
    const outra = S.tela === "frota" ? Alertas : Frota;
    if (completo || this._telaAtual !== S.tela) { outra.desmontar?.(); tela.montar($("#conteudo")); this._telaAtual = S.tela; }
    tela.atualizar();
    this.url();
  },
};
