/* Tela Frota: onde está cada ônibus das linhas selecionadas, em que estado e em que ponto da linha. */
"use strict";

const Frota = {
  filtroEstado: "todos", busca: "", soAlerta: false, ordem: { col: "linha", dir: 1 }, foco: null,

  montar(el) {
    if (S.semSelecao) return this.montarEscolha(el);
    el.innerHTML = `
      <div class="pilha">
        <div class="kpis" id="f-kpis"></div>
        <div class="grade-frota">
          <section class="cartao">
            <div class="cartao-cab"><h2>Mapa da frota</h2><span class="sub" id="f-mapa-sub"></span>
              <div class="dir"><button class="btn pequeno" id="f-enquadrar" type="button">Enquadramento</button></div></div>
            <div class="mapa-wrap"><div class="mapa" id="f-mapa"></div><div class="legenda-mapa">${legendaOnibus()}</div></div>
          </section>
          <section class="cartao">
            <div class="cartao-cab"><h2>Linhas</h2><span class="sub">ônibus entre os terminais</span></div>
            <div class="linhas-lista" id="f-linhas"></div>
          </section>
        </div>
        <section class="cartao">
          <div class="cartao-cab"><h2>Veículos</h2><span class="sub" id="f-tab-sub"></span>
            <div class="dir">
              <div class="seg" id="f-estado">${["todos", "em_viagem", "fora_tracado", "sem_tracado", "sem_sinal", "garagem"].map((e) =>
                `<button type="button" data-e="${e}" aria-pressed="${this.filtroEstado === e}" title="${e === "todos" ? "Todos os ônibus" : esc(ESTADOS_VEIC[e].ajuda)}">${e === "todos" ? "Todos" : ESTADOS_VEIC[e].rotulo}</button>`).join("")}</div>
              <label class="suave" style="display:flex;gap:6px;align-items:center;font-size:12.5px"><input type="checkbox" id="f-so-alerta" ${this.soAlerta ? "checked" : ""}>Alerta aberto</label>
              <input type="search" id="f-busca" placeholder="Veículo" value="${esc(this.busca)}" style="width:140px">
            </div></div>
          <div class="tabela-wrap"><table class="dados"><thead><tr>
            <th data-ord="id">Veículo</th><th data-ord="linha">Linha</th><th data-ord="estado">Estado</th><th>Sentido · direção</th>
            <th data-ord="pct" title="Quanto do trajeto deste sentido já foi percorrido, do terminal de origem ao de destino">Percorrido no sentido</th>
            <th data-ord="emb" class="n" title="Embarques do Jaé na viagem em curso">Embarques · viagem</th>
            <th data-ord="viagens" class="n">Viagens</th><th data-ord="km" class="n">Km</th><th data-ord="sinal" class="n">Sinal</th><th data-ord="alertas" class="n">Alertas</th></tr></thead>
            <tbody id="f-tbody"></tbody></table></div>
        </section>
      </div>`;
    this.mapa = criarMapa($("#f-mapa"), { aoClicarVeiculo: (l, id) => this.abrirVeiculo(l, id), aoClicarAlerta: (id) => Nucleo.irPara("alertas", { sel: id }) });
    this.mapa.enquadrarLinhas(S.linhas);
    $("#f-enquadrar").onclick = () => { this.foco = null; this.mapa.enquadrarLinhas(S.linhas); this.atualizar(); };
    ligarRegua($("#f-linhas"));
    $("#f-linhas").addEventListener("click", (ev) => {
      if (ev.target.closest("[data-veic],[data-alerta]")) return;
      const ver = ev.target.closest("[data-ver]"); if (ver) { ev.stopPropagation(); return Nucleo.verLinha(ver.dataset.ver); }
      const b = ev.target.closest("[data-linha]"); if (!b) return;
      this.foco = this.foco === b.dataset.linha ? null : b.dataset.linha;
      this.mapa.enquadrarLinhas(new Set([this.foco || [...S.linhas]].flat()));
      this.atualizar();
    });
    $("#f-estado").onclick = (ev) => { const b = ev.target.closest("[data-e]"); if (b) this.filtrar(b.dataset.e); };
    $("#f-so-alerta").onchange = (ev) => { this.soAlerta = ev.target.checked; this.atualizar(); };
    $("#f-busca").oninput = (ev) => { this.busca = ev.target.value.trim().toUpperCase(); this.atualizar(); };
    $("thead", el).onclick = (ev) => { const th = ev.target.closest("[data-ord]"); if (!th) return; const c = th.dataset.ord; this.ordem = { col: c, dir: this.ordem.col === c ? -this.ordem.dir : 1 }; this.atualizar(); };
    $("#f-tbody").onclick = (ev) => { const tr = ev.target.closest("[data-veic]"); if (tr) { const [l, id] = tr.dataset.veic.split("|"); this.abrirVeiculo(l, id); } };
  },
  desmontar() { this.mapa?.destruir(); this.mapa = null; this.foco = null; },

  /** um filtro de estado só, para o mapa e a tabela (cartões do topo, botões da tabela e "mostrar todos") */
  filtrar(e) {
    this.filtroEstado = e;
    $$("#f-estado button").forEach((x) => x.setAttribute("aria-pressed", x.dataset.e === e));
    this.atualizar();
  },

  /** sem linha selecionada: escolha da linha a analisar */
  montarEscolha(el) {
    const vs = Dados.veiculosAgora(), ab = S.alertas.filter((a) => Dados.alertaAberto(a));
    el.innerHTML = `<div class="escolha"><h2>Seleção de linha</h2><p class="suave">Frota por linha · uma ou mais linhas</p>
      <div class="escolha-grade">${S.meta.linhas.map((L) => {
        const n = vs.filter((v) => v.linha === L.linha && v.agora.estado !== "fora").length, a = ab.filter((x) => x.linha === L.linha).length;
        return `<button type="button" class="escolha-linha" data-l="${esc(L.linha)}">${chipLinha(L)}<span class="nome">${esc(L.nome)}</span>
          <span class="fraco">${n} ônibus · ${a ? `<b style="color:#b42323">${a} alertas</b>` : "0 alertas"}</span></button>`; }).join("")}</div>
      <p class="fraco" style="margin-top:14px">Várias linhas · filtro Linhas no topo</p></div>`;
    el.querySelector(".escolha-grade").onclick = (ev) => { const b = ev.target.closest("[data-l]"); if (b) Nucleo.verLinha(b.dataset.l); };
  },

  atualizar() {
    if (!this.mapa) return;
    const vs = Dados.veiculosAgora();
    const conta = (e) => vs.filter((v) => v.agora.estado === e).length;
    const viagem = vs.filter((v) => v.agora.estado === "em_viagem");
    const ab = S.alertas.filter((a) => S.linhas.has(a.linha) && Dados.alertaAberto(a) && Dados.passaSentido(a.sentido));
    const p1 = ab.filter((a) => nivelDe(a.triagem.prioridade) === "alta").length;
    const total = vs.filter((v) => v.agora.estado !== "fora").length;
    const porS = (s) => viagem.filter((v) => v.agora.sentido === s).length;
    $("#f-kpis").innerHTML = [
      { r: "Em viagem", e: "em_viagem", c: "var(--st-viagem)", v: viagem.length, d: S.sentido === "todos" ? `ida ${porS("ida")} · volta ${porS("volta")}${porS("circular") ? ` · circular ${porS("circular")}` : ""}` : `${total} em operação`, meta: total ? viagem.length / total : 0 },
      { r: "Fora do traçado", c: "var(--serio)", v: conta("fora_tracado"), d: `em viagem · > ${S.mov.fora_tracado_m || 300} m da rota`, e: "fora_tracado" },
      { r: "Fora de viagem", c: "var(--st-tracado)", v: conta("sem_tracado"), d: "longe dos trajetos da linha", e: "sem_tracado" },
      { r: "Sem sinal", c: "var(--st-sinal)", v: conta("sem_sinal"), d: "GPS > 2 min", e: "sem_sinal" },
      { r: "Garagem", c: "var(--st-garagem)", v: conta("garagem"), d: "fora do trajeto", e: "garagem" },
      { r: "Alertas abertos", c: "var(--critico)", v: ab.length, d: `prioridade alta · ${p1}`, clic: true },
    ].map((k) => `<div class="kpi ${k.clic || k.e ? "clicavel" : ""} ${k.e && this.filtroEstado === k.e ? "ativo" : ""}" style="--c:${k.c}" ${k.clic ? 'data-ir="alertas"' : ""} ${k.e ? `data-filtro="${k.e}" role="button" tabindex="0" aria-pressed="${this.filtroEstado === k.e}" title="${esc(ESTADOS_VEIC[k.e].ajuda)} Clique para mostrar só estes no mapa e na tabela."` : ""}><div class="r"><i></i>${k.r}</div><div class="v num">${fmtNum(k.v)}</div><div class="d">${k.d}</div>${k.meta != null ? `<span class="meta" style="width:${k.meta * 100}%"></span>` : ""}</div>`).join("");
    const ir = $("[data-ir]", $("#f-kpis")); if (ir) ir.onclick = () => Nucleo.irPara("alertas");
    $$("[data-filtro]", $("#f-kpis")).forEach((k) => { k.onclick = () => this.filtrar(this.filtroEstado === k.dataset.filtro ? "todos" : k.dataset.filtro);
      k.onkeydown = (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); k.click(); } }; });

    const filtrado = this.filtroEstado !== "todos";
    $("#f-mapa-sub").innerHTML = `${total} ônibus · ${S.linhas.size} ${S.linhas.size === 1 ? "linha" : "linhas"}`
      + (filtrado ? ` · mostrando <b>${esc(ESTADOS_VEIC[this.filtroEstado].rotulo.toLowerCase())}</b> <button type="button" class="link" id="f-limpar">mostrar todos</button>` : "");
    if (filtrado) $("#f-limpar").onclick = () => this.filtrar("todos");
    this.mapa.tracados(S.linhas, this.foco);
    this.mapa.veiculos(vs.filter((v) => (!this.foco || v.linha === this.foco) && (!filtrado || v.agora.estado === this.filtroEstado)));
    this.mapa.alertas(ab.filter((a) => !this.foco || a.linha === this.foco));

    const w = ($("#f-linhas").clientWidth || 392) - 32, varias = S.linhas.size > 1;
    $("#f-linhas").innerHTML = Dados.linhasAtivas().map((L) => {
      const lv = vs.filter((v) => v.linha === L.linha), op = lv.filter((v) => v.agora.estado !== "fora");
      const la = ab.filter((a) => a.linha === L.linha);
      const ms = ["fora_tracado", "sem_tracado", "sem_sinal", "garagem"].map((e) => [e, lv.filter((v) => v.agora.estado === e).length]).filter(([, n]) => n);
      return `<div class="linha-bloco ${this.foco === L.linha ? "foco" : ""}" data-linha="${L.linha}">
        <div class="linha-tit">${chipLinha(L)}<span class="nome">${esc(L.nome)}</span>
          <span class="cnt">${op.length} ônibus${la.length ? ` · <b style="color:#b42323">${la.length} alerta${la.length > 1 ? "s" : ""}</b>` : ""}</span>
          ${varias ? `<button class="btn pequeno" type="button" data-ver="${L.linha}">Detalhe</button>` : ""}</div>
        ${diagramaLinha(L, lv, la, { largura: w })}
        ${ms.length ? `<div class="mini-status">${ms.map(([e, n]) => `<span style="--c:${ESTADOS_VEIC[e].cor}"><i></i>${n} ${ESTADOS_VEIC[e].rotulo.toLowerCase()}</span>`).join("")}</div>` : ""}
      </div>`;
    }).join("") || `<div class="vazio">Nenhuma linha</div>`;

    this.tabela(vs);
  },

  tabela(vs) {
    const info = new Map(S.frota.map((f) => [f.linha + "|" + f.id_veiculo, f]));
    let rows = vs.filter((v) => v.agora.estado !== "fora" && (this.filtroEstado === "todos" || v.agora.estado === this.filtroEstado) && (!this.soAlerta || v.emAlerta) && (!this.busca || v.id.includes(this.busca)))
      .map((v) => { const f = info.get(v.linha + "|" + v.id) || {}; return { v, f, alertas: (f.alertas || []).filter((a) => a.t <= S.t).length, vg: Dados.emRota(v) ? Dados.embarquesViagem(v.agora.viagem) : null }; });
    const ORD = { id: (r) => r.v.id, linha: (r) => r.v.linha + r.v.id, estado: (r) => r.v.agora.estado, viagens: (r) => r.f.viagens || 0, km: (r) => r.f.km || 0, sinal: (r) => r.f.sinal_pct || 0, alertas: (r) => r.alertas,
      pct: (r) => (Dados.emRota(r.v) ? r.v.agora.pct : -1), emb: (r) => r.vg?.embarques ?? -1 };
    const k = ORD[this.ordem.col] || ORD.linha;
    rows.sort((a, b) => (k(a) > k(b) ? 1 : k(a) < k(b) ? -1 : 0) * this.ordem.dir);
    $("#f-tab-sub").textContent = `${rows.length} veículos`;
    $("#f-tbody").innerHTML = rows.map(({ v, f, alertas, vg }) => {
      const e = v.agora, L = Dados.linha(v.linha), tr = (L.tracados || []).find((t) => t.sentido === e.sentido);
      const outro = (L.tracados || []).find((t) => t.sentido !== e.sentido && t.sentido !== "circular");
      const rota = Dados.emRota(v), origem = e.sentido === "circular" ? "" : (outro?.destino || "");
      const km = tr ? (tr.comprimento_m || 0) / 1000 : 0;
      const sentido = rota ? `<div class="direcao"><b>${SENTIDO_ROT[e.sentido]}</b><span>${origem ? esc(origem) + " " : ""}<svg width="14" height="10" viewBox="0 0 14 10"><path d="M1 5h11M8 1l4 4-4 4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg> ${esc(tr?.destino || "")}</span></div>` : '<span class="fraco">·</span>';
      const pos = rota ? `<div class="barra-pos"><i style="width:${pct(e.pct)};background:${L.cor}"></i></div><span class="num"><b>${pct(e.pct)}</b> <span class="fraco">${fmtNum(km * (e.pct || 0), 1)} de ${fmtNum(km, 1)} km</span></span>` : '<span class="fraco">·</span>';
      const emb = !Dados.temJae(v.linha) ? '<span class="fraco">n/d</span>' : vg ? `<b>${vg.embarques}</b> <span class="fraco">desde ${fmtHora(vg.inicio)}</span>` : '<span class="fraco">·</span>';
      return `<tr class="clic" data-veic="${v.linha}|${v.id}"><td class="mono"><b>${esc(v.id)}</b></td><td>${chipLinha(v.linha)}</td>
        <td>${selo(e.estado)}</td><td>${sentido}</td>
        <td><div class="pos-celula">${pos}</div></td><td class="n" style="white-space:nowrap">${emb}</td>
        <td class="n">${f.viagens ?? ""}</td><td class="n">${fmtNum(f.km, 1)}</td><td class="n">${f.sinal_pct ?? ""}%</td>
        <td class="n">${alertas ? `<span class="tag vermelho">${alertas}</span>` : '<span class="fraco">0</span>'}</td></tr>`;
    }).join("") || `<tr><td colspan="10" class="vazio">Nenhum veículo</td></tr>`;
  },

  /* ---------- gaveta do veículo ---------- */
  async abrirVeiculo(linha, id) {
    this.fecharVeiculo();
    const fundo = document.createElement("div"); fundo.className = "gaveta-fundo"; fundo.onclick = () => this.fecharVeiculo();
    const g = document.createElement("aside"); g.className = "gaveta"; g.setAttribute("role", "dialog"); g.setAttribute("aria-label", "Veículo " + id);
    document.body.append(fundo, g);
    this._gaveta = [fundo, g];
    g.innerHTML = `<div class="gaveta-cab">${chipLinha(linha)}<h2 class="mono">${esc(id)}</h2><span id="g-estado"></span><button class="btn-ic" style="margin-left:auto" id="g-fechar" type="button" aria-label="Fechar">✕</button></div><div class="gaveta-corpo" id="g-corpo"><div class="vazio">…</div></div>`;
    $("#g-fechar").onclick = () => this.fecharVeiculo();
    let d;
    try { d = await API.get(`/api/frota/veiculo/${encodeURIComponent(linha)}/${encodeURIComponent(id)}`); } catch (e) { $("#g-corpo").innerHTML = `<div class="vazio">${esc(e.message)}</div>`; return; }
    const v = S.mov.veiculos.find((x) => x.linha === linha && x.id === id), L = Dados.linha(linha), n = Dados.idx();
    const agora = Dados.estadoEm(v, n), ve = d.veiculo;
    $("#g-estado").innerHTML = selo(agora.estado) + (agora.estado === "em_viagem" ? ` <span class="suave">${SENTIDO_ROT[agora.sentido]} · ${pct(agora.pct)}</span>` : "");
    const viagens = d.viagens.filter((x) => x.inicio <= S.t);
    const mins = S.mov.minutos;
    $("#g-corpo").innerHTML = `
      <div class="suave" style="margin-bottom:12px">${esc(L.nome)} · ${esc(ve.operadora || "operadora n/d")}${ve.consorcio ? " · " + esc(ve.consorcio) : ""}</div>
      <div class="kpis" style="grid-template-columns:repeat(4,1fr)">
        <div class="kpi"><div class="r">Viagens</div><div class="v num">${d.viagens.filter((x) => x.situacao !== "fragmento").length}</div><div class="d">${ve.viagens_completas} completas</div></div>
        <div class="kpi"><div class="r">Km</div><div class="v num">${fmtNum(ve.km, 1)}</div></div>
        <div class="kpi" title="Sinal: minutos com posição do GPS. Abaixo, a qualidade do dado: em quantos minutos o GPS informou o sentido (shape_id) e, destes, em quantos acertou, comparado com o movimento do ônibus.">
          <div class="r">Sinal do GPS</div><div class="v num">${ve.sinal_pct}%</div>
          <div class="d">${ve.informado_pct == null ? "" : `sentido informado em ${ve.informado_pct}%${ve.informado_certo_pct == null ? "" : ` · certo em ${ve.informado_certo_pct}%`}`}</div></div>
        <div class="kpi"><div class="r">Embarques (Jaé)</div><div class="v num">${d.embarques.length ? fmtNum(ve.embarques) : '<span class="fraco" style="font-size:16px">n/d</span>'}</div><div class="d">${d.embarques.length ? "entradas" : ""}</div></div>
      </div>
      <div class="secao"><h3>Trajeto</h3><div class="det-mapa" id="g-mapa"></div></div>
      <div class="secao"><h3>Viagens</h3>
        <table class="dados"><thead><tr><th>Horário</th><th>Sentido</th><th>Trajeto</th><th class="n">Km</th><th class="n">km/h</th><th class="n">Embarques (Jaé)</th></tr></thead>
        <tbody id="g-viagens">${viagens.map((x) => `<tr class="clic" data-vg="${esc(x.id_viagem)}"><td style="white-space:nowrap">${fmtHora(x.inicio)} a ${fmtHora(Math.min(x.fim, S.t))}</td><td>${SENTIDO_ROT[x.sentido] || ""} <span class="fraco">${esc(x.destino || "")}</span>${x.id_viagem === agora.viagem ? ' <span class="tag azul">em curso</span>' : ""}${x.situacao === "fragmento" ? ' <span class="tag">fragmento</span>' : x.situacao === "completa" ? ' <span class="tag verde">completa</span>' : ""}</td><td style="white-space:nowrap">${x.inicio_pct}% a ${x.fim_pct}%</td><td class="n">${fmtNum(x.km, 1)}</td><td class="n">${fmtNum(x.velocidade_kmh, 1)}</td><td class="n">${d.embarques.length ? x.embarques : '<span class="fraco">n/d</span>'}</td></tr>`).join("") || `<tr><td colspan="6" class="vazio">Nenhuma viagem</td></tr>`}</tbody></table></div>
      ${d.embarques.length ? `<div class="secao"><h3>Embarques · 5 min <span class="fraco" style="text-transform:none;letter-spacing:0;font-weight:400">Jaé</span></h3><div class="histo" id="g-histo"></div><div class="fraco" style="font-size:11.5px;display:flex;justify-content:space-between;margin-top:3px"><span>${fmtHora(mins[0])}</span><span>${fmtHora(mins.at(-1) + 60)}</span></div>
        <p class="suave" style="font-size:12.5px">${Object.entries(ve.perfil_usuario || {}).map(([k, n]) => `${esc(k)}: ${n}`).join(" · ")}</p></div>` : ""}
      <div class="secao"><h3>Alertas</h3>${d.alertas.filter((a) => a.detectado_em <= S.t).map((a) => `<div class="alerta-linha" style="grid-template-columns:56px 1fr auto;border:1px solid var(--fio);border-radius:8px;margin-bottom:6px" data-ir="${esc(a.id_evento)}">${prio(a.prioridade)}<div><div class="tit">${esc(Dados.tipo(a.tipo).nome)}</div><div class="sub">${esc(a.descricao)}</div></div><div class="lado">${fmtHora(a.detectado_em)}</div></div>`).join("") || '<p class="fraco">Nenhum</p>'}</div>`;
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
