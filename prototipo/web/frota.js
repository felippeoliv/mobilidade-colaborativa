/* Tela Frota: onde está cada ônibus das linhas filtradas, em que estado, e como a frota se comportou na janela. */
"use strict";

const Frota = {
  filtroEstado: "todos", busca: "", soAlerta: false, ordem: { col: "linha", dir: 1 }, aba: "tempo", foco: null,

  montar(el) {
    el.innerHTML = `
      <div class="pilha">
        <div class="kpis" id="f-kpis"></div>
        <div class="grade-frota">
          <section class="cartao">
            <div class="cartao-cab"><h2>Mapa da frota</h2><span class="sub" id="f-mapa-sub"></span>
              <div class="dir"><button class="btn pequeno" id="f-enquadrar" type="button">Enquadrar linhas</button></div></div>
            <div class="mapa-wrap"><div class="mapa" id="f-mapa"></div>
              <div class="legenda-mapa">
                <span><i class="bola" style="background:#257de0;border:2px solid #fff;box-shadow:0 0 0 1px #257de0"></i>Ida (cor da linha)</span>
                <span><i class="bola" style="background:#fff;border:2.5px solid #257de0"></i>Volta</span>
                <span><i class="bola" style="background:#fbb315"></i>Sem traçado</span>
                <span><i class="bola" style="background:#9aa1ab"></i>Sem sinal (última posição)</span>
                <span><i class="bola" style="background:#c9cdd3"></i>Na garagem</span>
                <span><i class="bola" style="border:1.6px solid #dc3c3d;background:rgba(220,60,61,.14)"></i>Em alerta aberto</span>
              </div></div>
          </section>
          <section class="cartao">
            <div class="cartao-cab"><h2>Linhas</h2><span class="sub">ônibus ao longo do trajeto agora</span></div>
            <div class="linhas-lista" id="f-linhas"></div>
          </section>
        </div>
        <section class="cartao">
          <div class="cartao-cab">
            <div class="seg" id="f-abas"><button type="button" data-a="tempo">Ao longo do tempo</button><button type="button" data-a="veiculos">Veículos</button></div>
            <span class="sub" id="f-aba-sub"></span>
            <div class="dir" id="f-filtros-tabela"></div>
          </div>
          <div id="f-aba"></div>
        </section>
      </div>`;
    this.mapa = criarMapa($("#f-mapa"), { aoClicarVeiculo: (l, id) => this.abrirVeiculo(l, id), aoClicarAlerta: (id) => Nucleo.irPara("alertas", { sel: id }) });
    this.mapa.enquadrarLinhas(S.linhas);
    this.mapa.tracados(S.linhas, this.foco);
    $("#f-enquadrar").onclick = () => { this.foco = null; this.mapa.tracados(S.linhas, null); this.mapa.enquadrarLinhas(S.linhas); this.atualizar(); };
    $("#f-abas").onclick = (ev) => { const b = ev.target.closest("[data-a]"); if (b) { this.aba = b.dataset.a; this.montarAba(); this.atualizar(); } };
    ligarRegua($("#f-linhas"));
    $("#f-linhas").addEventListener("click", (ev) => {
      if (ev.target.closest("[data-veic],[data-alerta]")) return;
      const b = ev.target.closest("[data-linha]"); if (!b) return;
      this.foco = this.foco === b.dataset.linha ? null : b.dataset.linha;
      this.mapa.tracados(S.linhas, this.foco);
      this.mapa.enquadrarLinhas(new Set([this.foco || [...S.linhas]].flat()));
      this.atualizar();
    });
    this.montarAba();
  },
  desmontar() { this.mapa?.destruir(); this.mapa = null; },

  montarAba() {
    $$("#f-abas button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.a === this.aba));
    const f = $("#f-filtros-tabela");
    if (this.aba === "veiculos") {
      f.innerHTML = `<div class="seg" id="f-estado">${["todos", "em_viagem", "sem_tracado", "sem_sinal", "garagem"].map((e) =>
        `<button type="button" data-e="${e}" aria-pressed="${this.filtroEstado === e}">${e === "todos" ? "Todos" : ESTADOS_VEIC[e].rotulo}</button>`).join("")}</div>
        <label class="suave" style="display:flex;gap:6px;align-items:center;font-size:12.5px"><input type="checkbox" id="f-so-alerta" ${this.soAlerta ? "checked" : ""}>Com alerta aberto</label>
        <input type="search" id="f-busca" placeholder="Buscar veículo" value="${esc(this.busca)}" style="width:150px">`;
      $("#f-estado").onclick = (ev) => { const b = ev.target.closest("[data-e]"); if (!b) return; this.filtroEstado = b.dataset.e; $$("#f-estado button").forEach((x) => x.setAttribute("aria-pressed", x === b)); this.atualizar(); };
      $("#f-so-alerta").onchange = (ev) => { this.soAlerta = ev.target.checked; this.atualizar(); };
      $("#f-busca").oninput = (ev) => { this.busca = ev.target.value.trim().toUpperCase(); this.atualizar(); };
      $("#f-aba").innerHTML = `<div class="tabela-wrap"><table class="dados"><thead><tr>
        <th data-ord="id">Veículo</th><th data-ord="linha">Linha</th><th data-ord="estado">Agora</th><th>Sentido · trajeto</th>
        <th>Janela 10h às 11h30</th><th data-ord="viagens" class="n">Viagens</th><th data-ord="km" class="n">Km</th>
        <th data-ord="sinal" class="n">Sinal</th><th data-ord="alertas" class="n">Alertas</th></tr></thead><tbody id="f-tbody"></tbody></table></div>`;
      $("#f-aba thead").onclick = (ev) => { const th = ev.target.closest("[data-ord]"); if (!th) return; const c = th.dataset.ord; this.ordem = { col: c, dir: this.ordem.col === c ? -this.ordem.dir : 1 }; this.atualizar(); };
      $("#f-tbody").onclick = (ev) => { const tr = ev.target.closest("[data-veic]"); if (tr) { const [l, id] = tr.dataset.veic.split("|"); this.abrirVeiculo(l, id); } };
    } else {
      f.innerHTML = `<span class="fraco" style="font-size:12px">Cada traço é um ônibus: sobe na ida, desce na volta. Traços colados = comboio; vão grande = buraco.</span>`;
      $("#f-aba").innerHTML = `<div id="f-marey"></div>`;
      const el = $("#f-marey");
      el.addEventListener("mousemove", (ev) => this.mareyHover(ev));
      el.addEventListener("mouseleave", () => { Dica.esconder(); $$(".marey", el).forEach((s) => { s.classList.remove("foco"); $$(".sel", s).forEach((p) => p.classList.remove("sel")); }); });
      el.addEventListener("click", (ev) => {
        const d = ev.target.closest("[data-alerta]"); if (d) return Nucleo.irPara("alertas", { sel: d.dataset.alerta });
        if (this._hover) this.abrirVeiculo(this._hover.linha, this._hover.id);
      });
    }
  },

  atualizar() {
    const vs = Dados.veiculosAgora();
    const conta = (e) => vs.filter((v) => v.agora.estado === e).length;
    const viagem = vs.filter((v) => v.agora.estado === "em_viagem");
    const ab = S.alertas.filter((a) => S.linhas.has(a.linha) && Dados.alertaAberto(a) && Dados.passaSentido(a.sentido));
    const p1 = ab.filter((a) => a.triagem.prioridade === "P1").length;
    const total = vs.filter((v) => v.agora.estado !== "fora").length;
    $("#f-kpis").innerHTML = [
      { r: "Em viagem", c: "var(--st-viagem)", v: viagem.length, d: S.sentido === "todos" ? `ida ${viagem.filter((v) => v.agora.sentido === "ida").length} · volta ${viagem.filter((v) => v.agora.sentido === "volta").length}${viagem.some((v) => v.agora.sentido === "circular") ? ` · circular ${viagem.filter((v) => v.agora.sentido === "circular").length}` : ""}` : `de ${total} em operação`, meta: total ? viagem.length / total : 0 },
      { r: "Sem traçado", c: "var(--st-tracado)", v: conta("sem_tracado"), d: "fora da previsão e do km apurado" },
      { r: "Sem sinal", c: "var(--st-sinal)", v: conta("sem_sinal"), d: "GPS mudo há mais de 2 min" },
      { r: "Na garagem", c: "var(--st-garagem)", v: conta("garagem"), d: "parados fora do trajeto" },
      { r: "Alertas abertos", c: "var(--critico)", v: ab.length, d: p1 ? `${p1} com prioridade P1` : "nenhum P1", clic: true },
    ].map((k) => `<div class="kpi ${k.clic ? "clicavel" : ""}" style="--c:${k.c}" ${k.clic ? 'data-ir="alertas"' : ""}><div class="r"><i></i>${k.r}</div><div class="v num">${fmtNum(k.v)}</div><div class="d">${k.d}</div>${k.meta != null ? `<span class="meta" style="width:${k.meta * 100}%"></span>` : ""}</div>`).join("");
    const ir = $("[data-ir]", $("#f-kpis")); if (ir) ir.onclick = () => Nucleo.irPara("alertas");

    $("#f-mapa-sub").textContent = `${vs.filter((v) => v.agora.estado !== "fora").length} ônibus em ${S.linhas.size} ${S.linhas.size === 1 ? "linha" : "linhas"} às ${fmtHora(S.t)}`;
    this.mapa.tracados(S.linhas, this.foco);
    this.mapa.veiculos(vs.filter((v) => !this.foco || v.linha === this.foco));
    this.mapa.alertas(ab.filter((a) => !this.foco || a.linha === this.foco));

    this._lw = ($("#f-linhas").clientWidth || 392) - 34;
    const sentidos = S.sentido === "todos" ? ["ida", "volta", "circular"] : [S.sentido, "circular"];
    $("#f-linhas").innerHTML = Dados.linhasAtivas().map((L) => {
      const lv = vs.filter((v) => v.linha === L.linha), op = lv.filter((v) => v.agora.estado !== "fora");
      const la = ab.filter((a) => a.linha === L.linha);
      const ms = ["em_viagem", "sem_tracado", "sem_sinal", "garagem"].map((e) => [e, lv.filter((v) => v.agora.estado === e).length]).filter(([, n]) => n);
      return `<div class="linha-bloco ${this.foco === L.linha ? "foco" : ""}" data-linha="${L.linha}">
        <div class="linha-tit">${chipLinha(L)}<span class="nome">${esc(L.nome)}</span><span class="cnt">${op.length} ônibus${la.length ? ` · <b style="color:#b42323">${la.length} alerta${la.length > 1 ? "s" : ""}</b>` : ""}</span></div>
        <div class="mini-status">${ms.map(([e, n]) => `<span style="--c:${ESTADOS_VEIC[e].cor}"><i></i>${n} ${ESTADOS_VEIC[e].rotulo.toLowerCase()}</span>`).join("")}</div>
        ${sentidos.map((s) => regua(L, s, lv, la, { largura: this._lw })).join("")}
      </div>`;
    }).join("") || `<div class="vazio">Nenhuma linha selecionada.</div>`;

    if (this.aba === "veiculos") this.tabela(vs); else this.marey();
  },

  /* ---------- tabela de veículos ---------- */
  tabela(vs) {
    const n = Dados.idx(), info = new Map(S.frota.map((f) => [f.linha + "|" + f.id_veiculo, f]));
    let rows = vs.filter((v) => (this.filtroEstado === "todos" || v.agora.estado === this.filtroEstado) && (!this.soAlerta || v.emAlerta) && (!this.busca || v.id.includes(this.busca)))
      .map((v) => { const f = info.get(v.linha + "|" + v.id) || {}; return { v, f, alertas: (f.alertas || []).filter((a) => a.t <= S.t).length }; });
    const ORD = { id: (r) => r.v.id, linha: (r) => r.v.linha + r.v.id, estado: (r) => r.v.agora.estado, viagens: (r) => r.f.viagens || 0, km: (r) => r.f.km || 0, sinal: (r) => r.f.sinal_pct || 0, alertas: (r) => r.alertas };
    const k = ORD[this.ordem.col] || ORD.linha;
    rows.sort((a, b) => (k(a) > k(b) ? 1 : k(a) < k(b) ? -1 : 0) * this.ordem.dir);
    $("#f-aba-sub").textContent = `${rows.length} veículos`;
    const cores = { v: "#257de0", t: "#fbb315", s: "#9aa1ab", g: "#c9cdd3", f: "#eef0f2" };
    $("#f-tbody").innerHTML = rows.map(({ v, f, alertas }) => {
      const e = v.agora;
      const faixa = [...v.estado].map((c, i) => `<i style="background:${i <= n ? cores[c] : "transparent"}"></i>`).join("");
      return `<tr class="clic" data-veic="${v.linha}|${v.id}"><td class="mono"><b>${esc(v.id)}</b></td><td>${chipLinha(v.linha)}</td>
        <td>${selo(e.estado)}</td><td>${e.estado === "em_viagem" ? `${SENTIDO_ROT[e.sentido]} · ${pct(e.pct)}` : '<span class="fraco">·</span>'}</td>
        <td><div class="faixa-tempo" title="cada fatia é 1 min; à direita do traço é o futuro do replay">${faixa}<span class="agora" style="left:${(n + 1) / v.estado.length * 100}%"></span></div></td>
        <td class="n">${f.viagens ?? ""}</td><td class="n">${fmtNum(f.km, 1)}</td><td class="n">${f.sinal_pct ?? ""}%</td>
        <td class="n">${alertas ? `<span class="tag vermelho">${alertas}</span>` : '<span class="fraco">0</span>'}</td></tr>`;
    }).join("") || `<tr><td colspan="9" class="vazio">Nenhum veículo com esses filtros.</td></tr>`;
  },

  /* ---------- diagrama espaço-tempo (Marey) ---------- */
  marey() {
    const el = $("#f-marey"); if (!el) return;
    const W = Math.max(600, el.clientWidth - 32), H = 210, ml = 132, mr = 14, mt = 10, mb = 22;
    const mins = S.mov.minutos, n = Dados.idx();
    const X = (i) => ml + (W - ml - mr) * (i / (mins.length - 1));
    const Y = (y) => mt + (H - mt - mb) * (1 - y);
    const yDe = (s, p) => (s === "volta" ? 1 - p : p);
    $("#f-aba-sub").textContent = `${fmtHora(mins[0])} às ${fmtHora(S.t)} · posição no trajeto por minuto`;
    this._geo = { X, Y, ml, mr, W, mins };
    el.innerHTML = Dados.linhasAtivas().map((L) => {
      const ida = L.tracados.find((t) => t.sentido === "ida" || t.sentido === "circular"), volta = L.tracados.find((t) => t.sentido === "volta");
      const topo = ida?.destino || "", base = volta?.destino || (ida?.sentido === "circular" ? "início" : "");
      const vs = S.mov.veiculos.filter((v) => v.linha === L.linha);
      const tracos = vs.map((v) => {
        let d = "", ant = null;
        for (let i = 0; i <= n; i++) {
          const ok = v.estado[i] === "v" && v.pct[i] != null && Dados.passaSentido(v.sentido[i]);
          if (!ok) { ant = null; continue; }
          const y = yDe(v.sentido[i], v.pct[i]);
          const novo = !ant || ant.s !== v.sentido[i] || Math.abs(ant.y - y) > 0.35;
          d += `${novo ? "M" : "L"}${X(i).toFixed(1)} ${Y(y).toFixed(1)}`;
          ant = { s: v.sentido[i], y };
        }
        return d ? `<path class="traco" d="${d}" stroke="${L.cor}" data-v="${esc(v.id)}"/>` : "";
      }).join("");
      const als = S.alertas.filter((a) => a.linha === L.linha && Dados.alertaVisivel(a) && a._pct != null && Dados.passaSentido(a.sentido)).map((a) => {
        const x = X(Dados.idx(a.detectado_em)), y = Y(yDe(a.sentido, a._pct));
        return `<path d="M${x} ${y - 7} l6 7 l-6 7 l-6 -7 z" fill="${PRIO_COR[a.triagem.prioridade]}" stroke="#fff" stroke-width="1.4" data-alerta="${esc(a.id_evento)}" style="cursor:pointer"><title>${esc(a.triagem.prioridade + " · " + Dados.tipo(a.tipo).nome)}</title></path>`;
      }).join("");
      const ticks = mins.map((m, i) => i % 15 === 0 ? `<line class="grade" x1="${X(i)}" x2="${X(i)}" y1="${mt}" y2="${H - mb}"/><text x="${X(i)}" y="${H - 6}" text-anchor="middle">${fmtHora(m)}</text>` : "").join("");
      return `<div class="marey-bloco"><div class="linha-tit" style="margin-bottom:4px">${chipLinha(L)}<span class="nome">${esc(L.nome)}</span></div>
        <svg class="marey" data-linha="${L.linha}" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Diagrama espaço-tempo da linha ${L.linha}">
          ${ticks}<line class="base" x1="${ml}" x2="${W - mr}" y1="${H - mb}" y2="${H - mb}"/>
          <line class="grade" x1="${ml}" x2="${W - mr}" y1="${Y(0.5)}" y2="${Y(0.5)}"/>
          <text x="${ml - 8}" y="${Y(1) + 4}" text-anchor="end" style="font-weight:600;fill:var(--tinta)">${esc(topo.slice(0, 20))}</text>
          <text x="${ml - 8}" y="${Y(0) + 4}" text-anchor="end" style="font-weight:600;fill:var(--tinta)">${esc(base.slice(0, 20))}</text>
          <text x="${ml - 8}" y="${Y(0.5) + 4}" text-anchor="end">meio do trajeto</text>
          ${tracos}${als}
          <line class="cursor" x1="${X(n)}" x2="${X(n)}" y1="${mt}" y2="${H - mb}"/>
        </svg></div>`;
    }).join("") || `<div class="vazio">Nenhuma linha selecionada.</div>`;
  },
  mareyHover(ev) {
    const svg = ev.target.closest(".marey");
    if (!svg || ev.target.closest("[data-alerta]")) { Dica.esconder(); this._hover = null; return; }
    const g = this._geo, r = svg.getBoundingClientRect(), x = ev.clientX - r.left, y = ev.clientY - r.top;
    const i = Math.round((x - g.ml) / (g.W - g.ml - g.mr) * (g.mins.length - 1));
    if (i < 0 || i > Dados.idx()) { Dica.esconder(); return; }
    const L = svg.dataset.linha;
    let best = null, bd = 16;
    for (const v of S.mov.veiculos) {
      if (v.linha !== L || v.estado[i] !== "v" || v.pct[i] == null) continue;
      const yy = g.Y(v.sentido[i] === "volta" ? 1 - v.pct[i] : v.pct[i]);
      if (Math.abs(yy - y) < bd) { bd = Math.abs(yy - y); best = v; }
    }
    svg.classList.toggle("foco", !!best);
    $$(".traco", svg).forEach((p) => p.classList.toggle("sel", !!best && p.dataset.v === best.id));
    this._hover = best;
    if (!best) return Dica.esconder();
    Dica.mostrar(ev, `<b>${esc(best.id)}</b> · linha ${esc(L)} · ${fmtHora(g.mins[i])}<br>${SENTIDO_ROT[best.sentido[i]]} · ${pct(best.pct[i])} do trajeto<br><span style="opacity:.7">clique para ver o veículo</span>`);
  },

  /* ---------- gaveta do veículo ---------- */
  async abrirVeiculo(linha, id) {
    this.fecharVeiculo();
    const fundo = document.createElement("div"); fundo.className = "gaveta-fundo"; fundo.onclick = () => this.fecharVeiculo();
    const g = document.createElement("aside"); g.className = "gaveta"; g.setAttribute("role", "dialog"); g.setAttribute("aria-label", "Veículo " + id);
    document.body.append(fundo, g);
    this._gaveta = [fundo, g];
    g.innerHTML = `<div class="gaveta-cab">${chipLinha(linha)}<h2 class="mono">${esc(id)}</h2><span id="g-estado"></span><button class="btn-ic" style="margin-left:auto" id="g-fechar" type="button" aria-label="Fechar">✕</button></div><div class="gaveta-corpo" id="g-corpo"><div class="vazio">Carregando…</div></div>`;
    $("#g-fechar").onclick = () => this.fecharVeiculo();
    let d;
    try { d = await API.get(`/api/frota/veiculo/${encodeURIComponent(linha)}/${encodeURIComponent(id)}`); } catch (e) { $("#g-corpo").innerHTML = `<div class="vazio">${esc(e.message)}</div>`; return; }
    const v = S.mov.veiculos.find((x) => x.linha === linha && x.id === id), L = Dados.linha(linha), n = Dados.idx();
    const agora = Dados.estadoEm(v, n), ve = d.veiculo;
    $("#g-estado").innerHTML = selo(agora.estado) + (agora.estado === "em_viagem" ? ` <span class="suave">${SENTIDO_ROT[agora.sentido]} · ${pct(agora.pct)}</span>` : "");
    const viagens = d.viagens.filter((x) => x.inicio <= S.t);
    const cores = { v: L.cor, t: "#fbb315", s: "#9aa1ab", g: "#c9cdd3", f: "#eef0f2" };
    const W = 560, mins = S.mov.minutos, X = (t) => (t - mins[0]) / (mins.at(-1) + 60 - mins[0]) * W;
    $("#g-corpo").innerHTML = `
      <div class="suave" style="margin-bottom:12px">${esc(L.nome)} · ${esc(ve.operadora || "operadora não informada")}${ve.consorcio ? " · " + esc(ve.consorcio) : ""}</div>
      <div class="kpis" style="grid-template-columns:repeat(4,1fr)">
        <div class="kpi"><div class="r">Viagens</div><div class="v num">${d.viagens.filter((x) => x.situacao !== "fragmento").length}</div><div class="d">${ve.viagens_completas} completas</div></div>
        <div class="kpi"><div class="r">Km na janela</div><div class="v num">${fmtNum(ve.km, 1)}</div></div>
        <div class="kpi"><div class="r">Sinal / traçado</div><div class="v num">${ve.sinal_pct}%</div><div class="d">${ve.tracado_pct}% com traçado</div></div>
        <div class="kpi"><div class="r">Embarques (Jaé)</div><div class="v num">${d.embarques.length ? fmtNum(ve.embarques) : '<span class="fraco" style="font-size:16px">sem dado</span>'}</div><div class="d">${d.embarques.length ? "entradas, não lotação" : "sem dado do Jaé nesta linha"}</div></div>
      </div>
      <div class="secao"><h3>Trajeto até ${fmtHora(S.t)}</h3><div class="det-mapa" id="g-mapa"></div></div>
      <div class="secao"><h3>Linha do tempo <span class="fraco" style="text-transform:none;letter-spacing:0;font-weight:400">${fmtHora(mins[0])} às ${fmtHora(mins.at(-1) + 60)}</span></h3>
        <svg width="100%" viewBox="0 0 ${W} 58" style="display:block">
          ${[...v.estado].map((c, i) => `<rect x="${X(mins[i])}" y="0" width="${W / mins.length + 0.3}" height="16" fill="${i <= n ? cores[c] : "#f4f5f7"}"><title>${fmtHora(mins[i])} · ${ESTADOS_VEIC[S.mov.codigos[c]].rotulo}</title></rect>`).join("")}
          ${d.viagens.map((x) => `<rect x="${X(x.inicio)}" y="22" width="${Math.max(2, X(x.fim) - X(x.inicio))}" height="14" rx="3" fill="${x.sentido === "volta" ? "#fff" : L.cor}" stroke="${L.cor}" stroke-width="1.5" opacity="${x.inicio <= S.t ? (x.situacao === "fragmento" ? 0.4 : 1) : 0.15}"><title>${fmtHora(x.inicio)} a ${fmtHora(x.fim)} · ${SENTIDO_ROT[x.sentido] || ""} · ${x.situacao}</title></rect>`).join("")}
          <line x1="${X(S.t)}" x2="${X(S.t)}" y1="-2" y2="40" stroke="#191919" stroke-width="1.5"/>
          ${mins.filter((_, i) => i % 15 === 0).map((m) => `<text x="${X(m)}" y="54" font-size="10" fill="#5d646e">${fmtHora(m)}</text>`).join("")}
        </svg>
        <div class="mini-status">${["v", "t", "s", "g"].map((c) => `<span style="--c:${cores[c]}"><i></i>${ESTADOS_VEIC[S.mov.codigos[c]].rotulo}</span>`).join("")}<span><i style="background:${L.cor};border-radius:2px"></i>viagem de ida</span><span><i style="background:#fff;border:1.5px solid ${L.cor};border-radius:2px"></i>viagem de volta</span></div>
      </div>
      <div class="secao"><h3>Viagens até agora</h3>
        <table class="dados"><thead><tr><th>Horário</th><th>Sentido</th><th>Trajeto</th><th class="n">Km</th><th class="n">km/h</th><th class="n">Embarques</th></tr></thead>
        <tbody id="g-viagens">${viagens.map((x) => `<tr class="clic" data-vg="${esc(x.id_viagem)}"><td style="white-space:nowrap">${fmtHora(x.inicio)} a ${fmtHora(Math.min(x.fim, S.t))}</td><td>${SENTIDO_ROT[x.sentido] || ""} <span class="fraco">${esc(x.destino || "")}</span>${x.situacao === "fragmento" ? ' <span class="tag">fragmento</span>' : x.situacao === "completa" ? ' <span class="tag verde">completa</span>' : ""}</td><td style="white-space:nowrap">${x.inicio_pct}% a ${x.fim_pct}%</td><td class="n">${fmtNum(x.km, 1)}</td><td class="n">${fmtNum(x.velocidade_kmh, 1)}</td><td class="n">${d.embarques.length ? x.embarques : '<span class="fraco">n/d</span>'}</td></tr>`).join("") || `<tr><td colspan="7" class="vazio">Nenhuma viagem até ${fmtHora(S.t)}.</td></tr>`}</tbody></table>
        <p class="fraco" style="font-size:12px">Clique numa viagem para destacá-la no mapa.</p></div>
      ${d.embarques.length ? `<div class="secao"><h3>Embarques a cada 5 min <span class="fraco" style="text-transform:none;letter-spacing:0;font-weight:400">Jaé, só entradas</span></h3><div class="histo" id="g-histo"></div><div class="fraco" style="font-size:11.5px;display:flex;justify-content:space-between;margin-top:3px"><span>${fmtHora(mins[0])}</span><span>${fmtHora(mins.at(-1) + 60)}</span></div>
        <p class="suave" style="font-size:12.5px">${Object.entries(ve.perfil_usuario || {}).map(([k, n]) => `${esc(k)}: ${n}`).join(" · ")}</p></div>` : ""}
      <div class="secao"><h3>Alertas com este veículo</h3>${d.alertas.filter((a) => a.detectado_em <= S.t).map((a) => `<div class="alerta-linha" style="grid-template-columns:34px 1fr auto;border:1px solid var(--fio);border-radius:8px;margin-bottom:6px" data-ir="${esc(a.id_evento)}">${prio(a.prioridade)}<div><div class="tit">${esc(Dados.tipo(a.tipo).nome)}</div><div class="sub">${esc(a.descricao)}</div></div><div class="lado">${fmtHora(a.detectado_em)}</div></div>`).join("") || '<p class="fraco">Nenhum até agora.</p>'}</div>`;
    $$("[data-ir]", $("#g-corpo")).forEach((x) => x.onclick = () => Nucleo.irPara("alertas", { sel: x.dataset.ir }));
    if (d.embarques.length) {
      const bins = Array(Math.ceil(mins.length / 5)).fill(0);
      d.embarques.forEach((b) => { if (b.t <= S.t) { const i = Math.floor((b.t - mins[0]) / 300); if (i >= 0 && i < bins.length) bins[i]++; } });
      const mx = Math.max(1, ...bins);
      $("#g-histo").innerHTML = bins.map((b, i) => `<i style="height:${b / mx * 100}%" data-d="${fmtHora(mins[0] + i * 300)} a ${fmtHora(mins[0] + i * 300 + 300)}: ${b} embarques"></i>`).join("");
      $("#g-histo").onmousemove = (ev) => ev.target.dataset.d ? Dica.mostrar(ev, ev.target.dataset.d) : Dica.esconder();
      $("#g-histo").onmouseleave = Dica.esconder;
    }
    const gm = criarMapa($("#g-mapa"));
    this._gm = gm;
    gm.tracados(new Set([linha]));
    const trilho = (vg) => {
      const fs = [], coords = [];
      let seg = null;
      for (let i = 0; i <= n; i++) {
        if (v.lat[i] == null || v.estado[i] === "f") { seg = null; continue; }
        const c = [v.lon[i], v.lat[i]], cor = v.estado[i] === "t" ? "#c98a00" : v.estado[i] === "s" ? "#9aa1ab" : "#191919";
        coords.push(c);
        if (!seg || seg.properties.cor !== cor) { const ultimo = seg?.geometry.coordinates.at(-1); seg = { type: "Feature", geometry: { type: "LineString", coordinates: ultimo ? [ultimo] : [] }, properties: { cor, w: 2.5, op: 0.75 } }; fs.push(seg); }
        seg.geometry.coordinates.push(c);
      }
      if (vg) {
        const cs = []; for (let i = 0; i <= n; i++) if (v.viagem[i] === vg && v.lat[i] != null) cs.push([v.lon[i], v.lat[i]]);
        if (cs.length > 1) { fs.push({ type: "Feature", geometry: { type: "LineString", coordinates: cs }, properties: { cor: "#dc3c3d", w: 5, op: 0.9 } }); gm.enquadrar(cs, 30); }
      } else gm.enquadrar(coords.length ? coords : S.rede.tracados.features.filter((f) => f.properties.linha === linha).flatMap((f) => f.geometry.coordinates), 30);
      gm.trilho(fs.filter((f) => f.geometry.coordinates.length > 1));
      gm.veiculos([{ ...v, agora, emAlerta: Dados.veiculosEmAlertaAberto().has(linha + "|" + id) }]);
    };
    trilho(null);
    $("#g-viagens").onclick = (ev) => { const tr = ev.target.closest("[data-vg]"); if (!tr) return; $$("#g-viagens tr").forEach((x) => x.classList.toggle("sel", x === tr)); trilho(tr.dataset.vg); };
  },
  fecharVeiculo() { this._gm?.destruir(); this._gm = null; (this._gaveta || []).forEach((x) => x.remove()); this._gaveta = null; },
};
