/* Tela Alertas: fila de todas as linhas filtradas, gestão em lote, detalhe com evidência, relatos, triagem da IA,
   decisão de aviso ao público (formato da trilha) e ciclo de vida do alerta. */
"use strict";

const ROT_CHUVA = { sem_chuva: "Sem chuva", fraca: "Chuva fraca", moderada: "Chuva moderada", forte: "Chuva forte", muito_forte: "Chuva muito forte" };
const NIVEL_COM = { nenhuma: { rotulo: "Nenhuma", alcance: "sem aviso" }, generica: { rotulo: "Genérica", alcance: "aviso da linha no feed público" },
  ativa: { rotulo: "Ativa", alcance: "feed público e mensagem a quem relatou ou espera no sentido" } };
const chuvaForte = (a) => a.tipo !== "chuva" && ["moderada", "forte", "muito_forte"].includes(a.contexto?.chuva?.nivel);

const ATALHO_TIPO = {
  assedio: { rotulo: "Acionamento da segurança", classe: "perigo", estado: "encaminhado", responsavel: "seguranca", acao: "acionar_seguranca" },
  lotacao: { rotulo: "Encaminhamento ao planejamento", classe: "azul", estado: "encaminhado", responsavel: "planejamento", acao: "propor_reforco" },
  sem_tracado: { rotulo: "Pedido de traçado à operadora", classe: "azul", estado: "encaminhado", responsavel: "operadora", acao: "pedir_cadastro" },
  gps_mudo: { rotulo: "Manutenção do GPS", classe: "azul", estado: "encaminhado", responsavel: "operadora", acao: "pedir_manutencao" },
  comboio: { rotulo: "Separação dos ônibus", classe: "azul", estado: "encaminhado", responsavel: "cco", acao: "regular_comboio" },
  buraco: { rotulo: "Carro reserva", classe: "azul", estado: "encaminhado", responsavel: "operadora", acao: "despachar_reserva" },
  desvio: { rotulo: "Confirmação do motivo", classe: "azul", estado: "em_analise", responsavel: "operadora", acao: "confirmar_motivo" },
  ar_condicionado: { rotulo: "Notificação à operadora", classe: "azul", estado: "encaminhado", responsavel: "operadora", acao: "avisar_operadora" },
  conducao: { rotulo: "Notificação à operadora", classe: "azul", estado: "encaminhado", responsavel: "operadora", acao: "avisar_operadora" },
  nao_parou: { rotulo: "Notificação à operadora", classe: "azul", estado: "encaminhado", responsavel: "operadora", acao: "avisar_operadora" },
};
const ORD_P = { P1: 1, P2: 2, P3: 3, P4: 4 };

const Alertas = {
  f: { prio: new Set(["alta", "media", "baixa"]), categoria: "", tipo: "", estado: "abertos", estourado: false, iaAviso: false, agrupar: "linha",
       visao: new URLSearchParams(location.search).get("visao") || localStorage.getItem("mc_alertas_visao") || "lista" },
  marcados: new Set(),

  montar(el) {
    const tipos = S.meta.catalogo.tipos, cats = [...new Set(Object.values(tipos).map((t) => t.categoria))].sort();
    el.innerHTML = `
      <div class="pilha">
        <div class="kpis" id="a-kpis"></div>
        <div class="cartao" style="padding:10px 14px"><div class="barra-filtros">
          <span class="rotulo-filtro">Visão</span><div class="seg" id="a-visao"><button type="button" data-v="lista">Lista</button><button type="button" data-v="kanban">Kanban</button></div>
          <span class="rotulo-filtro">Prioridade</span><div class="seg" id="a-prio">${Object.entries(NIVEIS).map(([k, n]) => `<button type="button" data-p="${k}">${n.rotulo}</button>`).join("")}</div>
          <span class="rotulo-filtro">Situação</span><div class="seg" id="a-estado"><button type="button" data-e="abertos">Abertos</button><button type="button" data-e="encerrados">Encerrados</button><button type="button" data-e="todos">Todos</button></div>
          <select id="a-cat" aria-label="Categoria"><option value="">Categoria</option>${cats.map((c) => `<option>${esc(c)}</option>`).join("")}</select>
          <select id="a-tipo" aria-label="Tipo"><option value="">Tipo</option>${Object.entries(tipos).map(([k, t]) => `<option value="${k}">${esc(t.nome)}</option>`).join("")}</select>
          <label><input type="checkbox" id="a-estourado">Fora do prazo</label>
          <label><input type="checkbox" id="a-ia">Aviso sugerido</label>
          <span class="agrup"><span class="rotulo-filtro">Agrupamento</span>
          <select id="a-agrupar" aria-label="Agrupar por"><option value="linha">Linha e sentido</option><option value="tipo">Tipo</option><option value="categoria">Categoria</option><option value="responsavel">Responsável</option><option value="">Nenhum</option></select></span>
        </div></div>
        <div class="grade-alertas" id="a-grade">
          <section class="cartao" id="a-principal">
            <div class="cartao-cab"><label style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="a-todos" aria-label="Selecionar todos"><h2>Fila de alertas</h2></label><span class="sub" id="a-sub"></span>
              <div class="dir"><a class="btn pequeno" href="/api/export/decisoes.csv?fonte=${S.fonte}">decisoes.csv</a><a class="btn pequeno" href="/api/export/eventos.csv?fonte=${S.fonte}">eventos.csv</a></div></div>
            <div class="lista-alertas" id="a-lista"></div>
            <div class="kb" id="a-kb" hidden></div>
            <div id="a-lote"></div>
          </section>
          <section class="cartao detalhe" id="a-painel">
            <button type="button" class="btn pequeno kb-fechar" id="a-fechar">Fechar detalhe</button>
            <div class="det-mapa"><div class="mapa" id="a-mapa"></div></div>
            <div class="det-corpo" id="a-det"></div>
          </section>
        </div>
      </div>`;
    const F = this.f;
    $("#a-prio").onclick = (ev) => { const b = ev.target.closest("[data-p]"); if (!b) return; F.prio.has(b.dataset.p) && F.prio.size > 1 ? F.prio.delete(b.dataset.p) : F.prio.add(b.dataset.p); this.atualizar(); };
    $("#a-visao").onclick = (ev) => { const b = ev.target.closest("[data-v]"); if (!b || F.visao === b.dataset.v) return; F.visao = b.dataset.v; localStorage.setItem("mc_alertas_visao", F.visao); this.atualizar(); Nucleo.url(); };
    $("#a-fechar").onclick = () => { S.sel = null; this._detId = null; this.atualizar(); Nucleo.url(); };
    this._esc = this._esc || ((ev) => { if (ev.key === "Escape" && S.tela === "alertas" && this.f.visao === "kanban" && S.sel && !$("#gaveta-veiculo:not([hidden])")) $("#a-fechar")?.click(); });
    document.addEventListener("keydown", this._esc);
    $("#a-estado").onclick = (ev) => { const b = ev.target.closest("[data-e]"); if (b) { F.estado = b.dataset.e; this.atualizar(); } };
    $("#a-cat").onchange = (ev) => { F.categoria = ev.target.value; this.atualizar(); };
    $("#a-tipo").onchange = (ev) => { F.tipo = ev.target.value; this.atualizar(); };
    $("#a-estourado").onchange = (ev) => { F.estourado = ev.target.checked; this.atualizar(); };
    $("#a-ia").onchange = (ev) => { F.iaAviso = ev.target.checked; this.atualizar(); };
    $("#a-agrupar").onchange = (ev) => { F.agrupar = ev.target.value; this.atualizar(); };
    $("#a-cat").value = F.categoria; $("#a-tipo").value = F.tipo; $("#a-agrupar").value = F.agrupar;
    $("#a-estourado").checked = F.estourado; $("#a-ia").checked = F.iaAviso;
    $("#a-todos").onchange = (ev) => { const vis = this.lista().map((a) => a.id_evento); ev.target.checked ? vis.forEach((i) => this.marcados.add(i)) : this.marcados.clear(); this.atualizar(); };
    this.ligarKanban();
    $("#a-lista").onclick = (ev) => {
      const ck = ev.target.closest("input[data-ck]");
      if (ck) { ck.checked ? this.marcados.add(ck.dataset.ck) : this.marcados.delete(ck.dataset.ck); this.desenharLote(); return; }
      const li = ev.target.closest("[data-id]"); if (li) this.selecionar(li.dataset.id);
    };
    this.mapa = criarMapa($("#a-mapa"), { aoClicarAlerta: (id) => this.selecionar(id), aoClicarVeiculo: (l, id) => Frota.abrirVeiculo(l, id) });
    this.mapa.enquadrarLinhas(S.linhas);
    this._detId = null;
    this.atualizar();
  },
  desmontar() { document.removeEventListener("keydown", this._esc); this.mapa?.destruir(); this.mapa = null; this._detId = null; },

  lista() {
    const F = this.f, kb = F.visao === "kanban";                // no kanban a situação é a própria coluna
    return Dados.alertasFiltrados().filter((a) => {
      const e = Dados.estadoGestao(a), t = a.triagem;
      if (!kb && F.estado === "abertos" && !ABERTOS.has(e)) return false;
      if (!kb && F.estado === "encerrados" && ABERTOS.has(e)) return false;
      if (!F.prio.has(nivelDe(t.prioridade))) return false;
      if (F.categoria && t.categoria !== F.categoria) return false;
      if (F.tipo && a.tipo !== F.tipo) return false;
      if (F.estourado && !Dados.prazo(a).estourado) return false;
      if (F.iaAviso && t.recomendacao !== "avisar") return false;
      return true;
    }).sort(this.maisNovoPrimeiro);
  },
  // mais novos no topo, na lista e em cada coluna do kanban; na lista os abertos vêm antes dos encerrados
  maisNovoPrimeiro: (a, b) => (ABERTOS.has(Dados.estadoGestao(b)) - ABERTOS.has(Dados.estadoGestao(a))) || (b.detectado_em - a.detectado_em) || (a.id_evento < b.id_evento ? 1 : -1),

  atualizar() {
    const F = this.f;
    $$("#a-prio button").forEach((b) => b.setAttribute("aria-pressed", F.prio.has(b.dataset.p)));
    $$("#a-estado button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.e === F.estado));
    $$("#a-visao button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.v === F.visao));
    const kb = F.visao === "kanban";
    $("#a-grade").classList.toggle("modo-kb", kb);
    $("#a-grade").classList.toggle("com-sel", kb && !!S.sel);
    $("#a-estado").classList.toggle("inativo", kb);
    $("#a-estado").title = kb ? "No kanban a situação é a coluna" : "";
    $("#a-agrupar").disabled = kb;
    $("#a-lista").hidden = kb; $("#a-kb").hidden = !kb; $("#a-todos").disabled = kb;
    if (kb) this.marcados.clear();
    this.kpis();
    const xs = this.lista();
    for (const id of [...this.marcados]) if (!xs.some((a) => a.id_evento === id)) this.marcados.delete(id);
    $("#a-sub").textContent = `${xs.length} · ${fmtHora(S.t)}`;
    const chave = { linha: (a) => a.linha + "|" + (a.sentido || ""), tipo: (a) => a.tipo, categoria: (a) => a.triagem.categoria,
      responsavel: (a) => a.gestao?.responsavel || a.triagem.responsavel_sugerido, "": () => "" }[F.agrupar];
    const grupos = new Map();
    for (const a of xs) { const k = chave(a); if (!grupos.has(k)) grupos.set(k, []); grupos.get(k).push(a); }
    const nomeGrupo = (k, as) => {
      if (F.agrupar === "linha") { const [l, s] = k.split("|"), L = Dados.linha(l), tr = L.tracados.find((t) => t.sentido === s); return `${chipLinha(L)} <span>${s ? SENTIDO_ROT[s] + (tr?.destino ? " · " + esc(tr.destino) : "") : "Sentido n/d"}</span>`; }
      if (F.agrupar === "tipo") return esc(Dados.tipo(k).nome);
      if (F.agrupar === "responsavel") return esc(S.meta.catalogo.responsaveis[k] || k);
      return esc(k);
    };
    if (kb) this.desenharKanban(xs);
    else $("#a-lista").innerHTML = [...grupos].map(([k, as]) => {
      const pior = as.map((a) => a.triagem.prioridade).sort((a, b) => ORD_P[a] - ORD_P[b])[0], est = as.filter((a) => Dados.prazo(a).estourado && !Dados.prazo(a).resolvido).length;
      return (F.agrupar ? `<div class="grupo-cab"><span class="g-nome">${nomeGrupo(k, as)}</span><span class="fraco g-cont">${as.length} ${as.length === 1 ? "alerta" : "alertas"}${est ? ` · <b style="color:#b42323">${est} fora do prazo</b>` : ""}</span></div>` : "") + as.map((a) => this.item(a)).join("");
    }).join("") || `<div class="vazio">Nenhum alerta</div>`;
    $("#a-todos").checked = !kb && xs.length > 0 && xs.every((a) => this.marcados.has(a.id_evento));
    this.desenharLote();

    const sel = S.sel && S.alertas.find((a) => a.id_evento === S.sel);
    const vs = Dados.veiculosAgora();
    if (sel) {
      const env = new Set(sel.veiculos || []);
      this.mapa.tracados(new Set([sel.linha]));
      this.mapa.veiculos(vs.filter((v) => v.linha === sel.linha).map((v) => ({ ...v, emAlerta: env.has(v.id) })));
      this.mapa.alertas(xs.filter((a) => a.linha === sel.linha).concat(xs.includes(sel) ? [] : [sel]), sel.id_evento);
    } else {
      this.mapa.tracados(S.linhas);
      this.mapa.veiculos(vs.filter((v) => v.emAlerta));
      this.mapa.alertas(xs, null);
    }
    if (!sel) { if (this._detId !== null) { this._detId = null; } $("#a-det").innerHTML = this.resumoSemSelecao(xs); }
    else if (this._detId !== sel.id_evento) this.detalhe(sel);
    else this.atualizarIdade(sel);
  },

  kpis() {
    const vis = S.alertas.filter((a) => S.linhas.has(a.linha) && Dados.alertaVisivel(a) && Dados.passaSentido(a.sentido));
    const ab = vis.filter((a) => ABERTOS.has(Dados.estadoGestao(a)));
    const est = ab.filter((a) => Dados.prazo(a).estourado && !Dados.prazo(a).resolvido).length;
    const pend = vis.filter((a) => a.triagem.aviso_publico === "sim" && a.triagem.recomendacao === "avisar" && !a.decisao).length;
    const dec = vis.filter((a) => a.decisao), conc = dec.filter((a) => a.decisao.decisao_humana === "aceitou").length;
    const prim = vis.filter((a) => a.primeira_acao && a.primeira_acao <= S.t).map((a) => a.primeira_acao - a.detectado_em);
    const porP = Object.entries(NIVEIS).map(([k, n]) => [n.rotulo, ab.filter((a) => nivelDe(a.triagem.prioridade) === k).length]);
    $("#a-kpis").innerHTML = `
      <div class="kpi" style="--c:var(--critico)"><div class="r"><i></i>Abertos</div><div class="v num">${ab.length}</div><div class="d">${porP.map(([p, n]) => `${p} <b>${n}</b>`).join(" · ")}</div></div>
      <div class="kpi" style="--c:var(--serio)"><div class="r"><i></i>Fora do prazo</div><div class="v num">${est}</div><div class="d">sem resposta no prazo</div></div>
      <div class="kpi" style="--c:var(--acento)"><div class="r"><i></i>Avisos a decidir</div><div class="v num">${pend}</div><div class="d">aviso ao público sugerido pela IA</div></div>
      <div class="kpi" style="--c:var(--bom)"><div class="r"><i></i>Acordo com a IA</div><div class="v num">${dec.length ? Math.round(conc / dec.length * 100) + "%" : '<span class="fraco" style="font-size:16px">n/d</span>'}</div><div class="d">meta 85% · ${dec.length} decisões</div>${dec.length ? `<span class="meta" style="width:${conc / dec.length * 100}%"></span>` : ""}</div>
      <div class="kpi" style="--c:var(--tinta-3)"><div class="r"><i></i>Tempo de resposta</div><div class="v num">${prim.length ? fmtMin(prim.reduce((s, x) => s + x, 0) / prim.length) : '<span class="fraco" style="font-size:16px">n/d</span>'}</div><div class="d">média · ${prim.length} ${prim.length === 1 ? "alerta" : "alertas"}</div></div>`;
  },

  item(a) {
    const t = a.triagem, tipo = Dados.tipo(a.tipo), pz = Dados.prazo(a), e = Dados.estadoGestao(a), L = Dados.linha(a.linha);
    const idade = S.t - a.detectado_em;
    const local = a.ponto || (a.veiculos?.length ? a.veiculos.join(", ") : "");
    return `<div class="alerta-linha ${S.sel === a.id_evento ? "sel" : ""} ${ABERTOS.has(e) ? "" : "encerrado"}" data-id="${esc(a.id_evento)}">
      <input type="checkbox" data-ck="${esc(a.id_evento)}" ${this.marcados.has(a.id_evento) ? "checked" : ""} aria-label="Selecionar">
      ${prio(t.prioridade)}
      <div style="min-width:0"><div class="tit">${esc(tipo.nome)}${a.dado_sensivel ? ' <span class="tag vermelho">dado sensível</span>' : ""}</div>
        <div class="sub">${a.dado_sensivel ? "Relato protegido" : esc(a.descricao)}</div>
        <div class="tags"><span class="tag" style="--cor:${L.cor}"><i class="ponto-l"></i>${esc(a.linha)}${a.sentido ? " · " + SENTIDO_ROT[a.sentido] : ""}</span>
          ${local ? `<span class="tag">${esc(local)}</span>` : ""}
          <span class="tag ${{ novo: "amarelo", em_analise: "azul", encaminhado: "azul", resolvido: "verde", descartado: "" }[e]}">${ESTADO_GESTAO[e]}</span>
          ${t.recomendacao === "avisar" ? `<span class="tag ${a.decisao ? "" : "verde"}">${a.decisao ? "Aviso: " + ({ aceitou: "aceito", ajustou: "ajustado", rejeitou: "rejeitado" }[a.decisao.decisao_humana]) : "Aviso sugerido"}</span>` : ""}
          ${a.n_relatos ? `<span class="tag azul">${a.n_relatos} relato${a.n_relatos > 1 ? "s" : ""}</span>` : ""}
          ${this.tagReincidente(a)}
          ${chuvaForte(a) ? `<span class="tag laranja">${ROT_CHUVA[a.contexto.chuva.nivel]}</span>` : ""}
          ${t.horizonte === "estrategico" ? '<span class="tag">Sem urgência</span>' : ""}</div></div>
      <div class="lado"><span class="num">há ${fmtMin(idade)}</span><span class="prazo ${pz.estourado ? "estourado" : "ok"}">${ABERTOS.has(e) ? esc(pz.texto) : ""}</span><span class="fraco">${fmtHora(a.detectado_em)}</span>${a.gestao ? `<span class="fraco" title="Última tratativa">${this.ultimaTratativa(a)}</span>` : ""}</div>
    </div>`;
  },

  tagReincidente(a) {
    if (!a.reincidente_de) return "";
    const p = a.anterior, dica = p ? `Voltou depois de um tempo. O anterior, detectado ${p.detectado_em ? "às " + fmtHora(p.detectado_em) : "antes"}, ${p.estado ? "ficou " + ESTADO_GESTAO[p.estado].toLowerCase() + " por " + p.operador : "não foi tratado"}` : "Voltou depois de um tempo";
    return `<span class="tag laranja" title="${esc(dica)}">Reincidente</span>`;
  },

  // quem tratou por último e quando, para o cartão e a lista
  ultimaTratativa(a) { const g = a.gestao; return g ? `${esc(g.operador)} · ${fmtHora(g.quando)}` : ""; },

  // ---------- kanban: uma coluna por situação da tratativa ----------
  desenharKanban(xs) {
    const el = $("#a-kb"), antes = { x: el.scrollLeft, ys: Object.fromEntries($$(".kb-col", el).map((c) => [c.dataset.col, $(".kb-cards", c).scrollTop])) };
    const porEstado = Object.fromEntries(S.meta.catalogo.estados.map((e) => [e, []]));
    for (const a of xs) (porEstado[Dados.estadoGestao(a)] || (porEstado[Dados.estadoGestao(a)] = [])).push(a);
    el.innerHTML = Object.entries(porEstado).map(([e, as]) => `
      <section class="kb-col" data-col="${e}" aria-label="${esc(ESTADO_GESTAO[e])}, ${as.length}">
        <header><span class="tag ${{ novo: "amarelo", em_analise: "azul", encaminhado: "azul", resolvido: "verde", descartado: "" }[e]}">${ESTADO_GESTAO[e]}</span><b class="num">${as.length}</b></header>
        <div class="kb-cards">${as.sort(this.maisNovoPrimeiro).map((a) => this.cartao(a, e)).join("") || '<div class="kb-vazio">Nenhum alerta</div>'}</div>
      </section>`).join("");
    el.scrollLeft = antes.x;
    $$(".kb-col", el).forEach((c) => { $(".kb-cards", c).scrollTop = antes.ys[c.dataset.col] || 0; });
  },

  cartao(a, e) {
    const t = a.triagem, tipo = Dados.tipo(a.tipo), pz = Dados.prazo(a), L = Dados.linha(a.linha), tr = this.ultimaTratativa(a);
    const local = a.ponto || (a.veiculos?.length ? a.veiculos.join(", ") : "");
    return `<article class="kb-card ${S.sel === a.id_evento ? "sel" : ""}" data-id="${esc(a.id_evento)}" draggable="true" tabindex="0">
      <div class="kb-topo">${prio(t.prioridade)}<b>${esc(tipo.nome)}</b>${a.dado_sensivel ? '<span class="tag vermelho">dado sensível</span>' : ""}</div>
      <div class="sub">${a.dado_sensivel ? "Relato protegido" : esc(a.descricao)}</div>
      <div class="tags"><span class="tag" style="--cor:${L.cor}"><i class="ponto-l"></i>${esc(a.linha)}${a.sentido ? " · " + SENTIDO_ROT[a.sentido] : ""}</span>
        ${local ? `<span class="tag">${esc(local)}</span>` : ""}${this.tagReincidente(a)}${a.n_relatos ? `<span class="tag azul">${a.n_relatos} relato${a.n_relatos > 1 ? "s" : ""}</span>` : ""}</div>
      <div class="kb-rodape"><span class="num">há ${fmtMin(S.t - a.detectado_em)} · ${fmtHora(a.detectado_em)}</span>${ABERTOS.has(e) ? `<span class="prazo ${pz.estourado ? "estourado" : "ok"}">${esc(pz.texto)}</span>` : ""}</div>
      <div class="kb-quem fraco">${tr ? "Tratado por " + tr : "Sem tratativa"}</div>
      <label class="kb-mover">Mover para <select data-mover aria-label="Mover alerta para outra situação">${S.meta.catalogo.estados.map((x) => `<option value="${x}" ${x === e ? "selected" : ""}>${ESTADO_GESTAO[x]}</option>`).join("")}</select></label>
    </article>`;
  },

  async mover(id, estado) {
    const a = S.alertas.find((x) => x.id_evento === id);
    if (!a || Dados.estadoGestao(a) === estado) return;
    await this.gravarLote([id], { estado, responsavel: a.gestao?.responsavel || "", acao: "", nota: "" });
  },

  ligarKanban() {
    const el = $("#a-kb");
    el.onclick = (ev) => { if (ev.target.closest("[data-mover]")) return; const c = ev.target.closest("[data-id]"); if (c) this.selecionar(c.dataset.id); };
    el.onkeydown = (ev) => { if ((ev.key === "Enter" || ev.key === " ") && ev.target.matches(".kb-card")) { ev.preventDefault(); this.selecionar(ev.target.dataset.id); } };
    el.onchange = (ev) => { const s = ev.target.closest("[data-mover]"); if (s) this.mover(s.closest("[data-id]").dataset.id, s.value); };
    el.ondragstart = (ev) => { const c = ev.target.closest(".kb-card"); if (!c) return; ev.dataTransfer.setData("text/plain", c.dataset.id); ev.dataTransfer.effectAllowed = "move"; };
    el.ondragover = (ev) => { const col = ev.target.closest(".kb-col"); if (!col) return; ev.preventDefault(); $$(".kb-col.alvo", el).forEach((c) => c !== col && c.classList.remove("alvo")); col.classList.add("alvo"); };
    el.ondragleave = (ev) => { if (!el.contains(ev.relatedTarget)) $$(".kb-col.alvo", el).forEach((c) => c.classList.remove("alvo")); };
    el.ondrop = (ev) => { const col = ev.target.closest(".kb-col"); if (!col) return; ev.preventDefault(); col.classList.remove("alvo"); this.mover(ev.dataTransfer.getData("text/plain"), col.dataset.col); };
  },

  resumoSemSelecao(xs) {
    const porTipo = new Map(); xs.forEach((a) => porTipo.set(a.tipo, (porTipo.get(a.tipo) || 0) + 1));
    return `<div class="det-cab"><div><h2>Nenhum alerta selecionado</h2><div class="sub">${xs.length} alertas no mapa</div></div></div>
      <div class="secao"><h3>Fila por tipo</h3>${[...porTipo].sort((a, b) => b[1] - a[1]).map(([t, n]) => `<div style="display:flex;justify-content:space-between;padding:5px 0;border-bottom:1px dashed var(--fio)"><span>${esc(Dados.tipo(t).nome)}</span><b class="num">${n}</b></div>`).join("") || '<p class="fraco">Fila vazia</p>'}</div>`;
  },

  selecionar(id) {
    S.sel = S.sel === id && this._detId === id ? id : id;
    this._detId = null;
    this.atualizar();
    Nucleo.url();
  },

  atualizarIdade(a) {
    const el = $("#d-idade"); if (el) el.textContent = `há ${fmtMin(S.t - a.detectado_em)}`;
    const pz = $("#d-prazo"); if (pz && ABERTOS.has(Dados.estadoGestao(a))) { const p = Dados.prazo(a); pz.textContent = p.texto; pz.className = "prazo " + (p.estourado ? "estourado" : "ok"); }
  },

  async detalhe(resumo) {
    this._detId = resumo.id_evento;
    const det = $("#a-det");
    det.innerHTML = `<div class="vazio">…</div>`;
    let a;
    try { a = await API.get("/api/alertas/" + encodeURIComponent(resumo.id_evento)); } catch (e) { det.innerHTML = `<div class="vazio">${esc(e.message)}</div>`; return; }
    if (this._detId !== resumo.id_evento) return;
    a._pct = resumo._pct;
    const t = a.triagem, tipo = Dados.tipo(a.tipo), L = Dados.linha(a.linha), e = Dados.estadoGestao(a), pz = Dados.prazo(a);
    const tr = L.tracados.find((x) => x.sentido === a.sentido);
    const vs = Dados.veiculosAgora().filter((v) => v.linha === a.linha).map((v) => ({ ...v, emAlerta: (a.veiculos || []).includes(v.id) }));
    if (a.lat != null) this.mapa.enquadrar([[a.lon, a.lat], ...vs.filter((v) => v.emAlerta && v.agora.lat != null).map((v) => [v.agora.lon, v.agora.lat])], 60);
    else this.mapa.enquadrarLinhas(new Set([a.linha]));
    const feitos = new Set(a.historico.map((h) => h.acao).filter(Boolean));
    const atalho = ATALHO_TIPO[a.tipo];
    const resp = tipo.responsaveis || [];

    let faixa = "";
    if (a.tipo === "assedio") faixa = `<div class="faixa-aviso critico"><span>⚠</span><div><b>Protocolo de segurança · prioridade alta · ${t.sla_min} min</b>Acionamento imediato · sem aviso público · relato restrito</div></div>`;
    else if (t.horizonte === "estrategico" || a.tipo === "lotacao") faixa = `<div class="faixa-aviso info"><span>ℹ</span><div><b>Sem urgência</b>Destino: planejamento</div></div>`;
    else if (t.categoria === "Cadastro e dados") faixa = `<div class="faixa-aviso neutro"><span>ℹ</span><div><b>Impacto</b>Fora da previsão de chegada e do km apurado · destino: operadora</div></div>`;

    const sens = a.dado_sensivel;
    det.innerHTML = `
      <div class="det-cab">${prio(t.prioridade)}<div style="flex:1;min-width:0"><h2>${esc(tipo.nome)}</h2>
        <div class="sub">${chipLinha(L)} ${esc(L.nome)}${a.sentido ? ` · ${SENTIDO_ROT[a.sentido]}${tr?.destino ? " · " + esc(tr.destino) : ""}` : ""}</div>
        <div class="sub">Detectado ${fmtHora(a.detectado_em)} · <span id="d-idade">há ${fmtMin(S.t - a.detectado_em)}</span> · prazo de resposta ${t.sla_min} min · <span id="d-prazo" class="prazo ${pz.estourado ? "estourado" : "ok"}">${ABERTOS.has(e) ? esc(pz.texto) : ESTADO_GESTAO[e]}</span></div></div>
        <span class="tag ${{ novo: "amarelo", em_analise: "azul", encaminhado: "azul", resolvido: "verde", descartado: "" }[e]}">${ESTADO_GESTAO[e]}</span></div>
      ${faixa}
      ${a.reincidente_de ? `<div class="faixa-aviso neutro"><span>↻</span><div><b>Reincidente</b>A condição voltou depois de um tempo. ${a.anterior ? `O alerta anterior${a.anterior.detectado_em ? ", detectado às " + fmtHora(a.anterior.detectado_em) + "," : ""} ${a.anterior.estado ? "ficou " + ESTADO_GESTAO[a.anterior.estado].toLowerCase() + " por " + esc(a.anterior.operador) + " às " + fmtHora(a.anterior.quando) : "não chegou a ser tratado"}.` : ""}</div></div>` : ""}
      ${atalho && ABERTOS.has(e) && !feitos.has(atalho.acao) ? `<div class="botoes"><button class="btn ${atalho.classe}" id="d-atalho" type="button">${esc(atalho.rotulo)}</button><span class="fraco" style="font-size:12px;align-self:center">${ESTADO_GESTAO[atalho.estado]} · ${esc(S.meta.catalogo.responsaveis[atalho.responsavel])}</span></div>` : ""}

      <div class="secao"><h3>Ocorrência</h3><p style="margin:0 0 8px">${esc(a.descricao)}</p>
        <div class="evid">${esc(a.evidencia || "")}</div>
        <div class="fraco" style="font-size:12px;margin-top:5px"><span title="${esc(a.modelo_detector)}">${/^relato/.test(a.modelo_detector) ? "Relato do cidadão" : /^contexto/.test(a.modelo_detector) ? "Camada de contexto · Alerta Rio" : "Detecção automática pelo GPS"}</span> · confiança ${pct(a.confianca)}${a.veiculos?.length ? ` · ônibus ${a.veiculos.map((v) => `<a href="#" data-veic="${esc(a.linha)}|${esc(v)}" class="mono">${esc(v)}</a>`).join(", ")}` : ""}</div></div>

      ${a.contexto?.chuva && a.tipo !== "chuva" ? `<div class="secao"><h3>Contexto</h3><div class="caixa" style="display:flex;gap:10px;align-items:center;flex-wrap:wrap">
        <span class="tag ${{ moderada: "amarelo", forte: "laranja", muito_forte: "vermelho", fraca: "azul" }[a.contexto.chuva.nivel] || ""}">${ROT_CHUVA[a.contexto.chuva.nivel]}</span>
        <span>${fmtNum(a.contexto.chuva.mm_h, 1)} mm/h · ${fmtNum(a.contexto.chuva.mm_24h, 1)} mm em 24 h</span>
        <span class="fraco" style="font-size:12px">Alerta Rio · estação ${esc(a.contexto.chuva.estacao)} · ${fmtNum(a.contexto.chuva.dist_m / 1000, 1)} km · leitura ${fmtHora(a.contexto.chuva.lido_em)}</span></div></div>` : ""}

      ${(L.tracados || []).length ? `<div class="secao"><h3>Posição na linha</h3><div id="d-regua">${diagramaLinha(L, vs, [a], { largura: det.clientWidth - 38 })}</div></div>` : ""}

      ${a.relacionados.length ? `<div class="secao"><h3>Alertas relacionados</h3>${a.relacionados.map((r) => `<div class="alerta-linha" style="grid-template-columns:56px 1fr auto;border:1px solid var(--fio);border-radius:8px;margin-bottom:6px" data-rel="${esc(r.id_evento)}">${prio(r.prioridade)}<div><div class="tit">${esc(Dados.tipo(r.tipo).nome)}</div><div class="sub">${esc(r.descricao)}</div></div><div class="lado">${fmtHora(r.detectado_em)}</div></div>`).join("")}</div>` : ""}

      ${a.relatos.length ? `<div class="secao"><h3>Relatos <span>${a.relatos.length}</span></h3>
        ${sens ? `<div class="faixa-aviso critico" style="margin:0 0 8px"><div><b>Dado sensível</b>Acesso restrito à segurança <button class="btn pequeno" id="d-revelar" type="button">Exibição</button></div></div>` : ""}
        ${a.relatos.map((r) => `<div class="bolha ${sens ? "oculto" : ""}"><div class="meta"><span>${{ whatsapp_audio: "WhatsApp · áudio transcrito", simulador: "Celular simulado" }[r.canal] || "WhatsApp"} · <span class="txt">${esc(r.contato)}</span></span><span>${fmtHora(r.recebido_em)}</span></div>
          <div class="txt">${esc(r.texto)}</div>
          <div class="extraido">${Object.entries(r.extraido || {}).filter(([k, v]) => v && k !== "extrator").map(([k, v]) => `<span>${esc(k)}: ${esc(v)}</span>`).join("")}</div>
          <span class="tag ${r.conferencia === "confirmado" ? "verde" : r.conferencia === "nao_confirmado" ? "vermelho" : ""}">${{ confirmado: "Confirmado (GPS)", nao_confirmado: "Não confirmado (GPS)", sem_conferencia: "Sem conferência", fora_de_escopo: "Fora de escopo" }[r.conferencia] || esc(r.conferencia)}</span> <span class="fraco" style="font-size:12px">${esc(r.nota)}</span></div>
          <div class="resposta">${esc(r.resposta)}<small>Resposta automática</small></div>`).join("")}</div>` : ""}

      <div class="secao"><h3>Análise da IA</h3><div class="ia">
        <div class="ia-top"><b style="font-size:14.5px;color:${t.recomendacao === "avisar" ? "var(--bom-texto)" : "var(--tinta)"}">${t.recomendacao === "avisar" ? "IA recomenda avisar o público" : "IA recomenda não avisar o público"}</b>
          <span class="medidor">Confiança <span class="b"><i style="width:${pct(t.confianca_triagem)}"></i></span>${pct(t.confianca_triagem)}</span></div>
        <p>${esc(t.justificativa)}</p>
        <p style="margin-bottom:0"><b>Ação sugerida ·</b> ${esc(t.acao_operacional)}</p>
        ${t.recomendacao === "avisar" && NIVEL_COM[t.nivel_comunicacao] ? `<p style="margin:6px 0 0"><b>Comunicação ·</b> ${NIVEL_COM[t.nivel_comunicacao].rotulo} <span class="fraco">${NIVEL_COM[t.nivel_comunicacao].alcance}</span></p>` : ""}
        ${t.parecer?.retro ? `<p style="margin:6px 0 0" class="suave"><b>Histórico de decisões ·</b> ${t.parecer.retro.mantidas} de ${t.parecer.retro.decisoes} recomendações mantidas · confiança ${t.parecer.retro.fator >= 1 ? "mantida" : "reduzida"}</p>` : ""}
        ${t.parecer?.llm ? `<div class="caixa" style="margin-top:8px"><b>Segunda leitura · ${t.parecer.llm.concorda ? "concordância" : "divergência"}</b> <span class="tag ${t.parecer.llm.concorda ? "verde" : "laranja"}">${t.parecer.llm.recomendacao === "avisar" ? "Aviso" : "Sem aviso"} · ${pct(t.parecer.llm.confianca)}</span>
          <p class="suave" style="margin:5px 0 0">${esc(t.parecer.llm.justificativa)}</p><div class="fraco" style="font-size:11.5px;margin-top:4px">Modelo ${esc(t.parecer.llm.modelo)}</div></div>` : ""}
        <div class="fraco" style="font-size:11.5px;margin-top:6px"><span title="Modelo ${esc(t.modelo_triagem)}, diferente do detector">Responsável sugerido</span> · ${esc(S.meta.catalogo.responsaveis[t.responsavel_sugerido] || "")}</div></div></div>

      <div class="secao"><h3>Aviso ao público</h3>${this.blocoAviso(a)}</div>

      <div class="secao"><h3>Ações recomendadas</h3><ul class="roteiro">${(tipo.acoes || []).map((x) => `<li class="${feitos.has(x.id) ? "feito" : ""}"><span class="ck">${feitos.has(x.id) ? "✓" : ""}</span><span>${esc(x.rotulo)}</span></li>`).join("")}</ul></div>

      <div class="secao"><h3>Tratamento</h3><div class="caixa"><div class="form-grade">
        <label>Situação<select id="d-estado">${S.meta.catalogo.estados.map((s) => `<option value="${s}" ${s === (e === "novo" ? "em_analise" : e) ? "selected" : ""}>${ESTADO_GESTAO[s]}</option>`).join("")}</select></label>
        <label>Responsável<select id="d-resp"><option value="">(atual)</option>${resp.map((r) => `<option value="${r.id}">${esc(r.nome)}</option>`).join("")}${Object.entries(S.meta.catalogo.responsaveis).filter(([k]) => !resp.some((r) => r.id === k)).map(([k, n]) => `<option value="${k}">${esc(n)}</option>`).join("")}</select></label>
        <label class="largo">Ação<select id="d-acao"><option value="">(nenhuma)</option>${(tipo.acoes || []).map((x) => `<option value="${x.id}">${esc(x.rotulo)}</option>`).join("")}</select></label>
        <label class="largo">Nota<input type="text" id="d-nota"></label></div>
        <div class="botoes"><button class="btn primario" id="d-registrar" type="button">Registro</button><span class="fraco" style="font-size:12px;align-self:center">${esc(S.usuario.nome)} · ${fmtHora(S.t)}</span></div></div></div>

      <div class="secao"><h3>Histórico</h3>${a.historico.length ? `<ul class="historico">${a.historico.slice().reverse().map((h) => `<li><span class="num fraco">${fmtHora(h.quando)}</span><span><b>${ESTADO_GESTAO[h.estado]}</b>${h.responsavel ? " · " + esc(S.meta.catalogo.responsaveis[h.responsavel]) : ""}${h.acao ? " · " + esc((tipo.acoes.find((x) => x.id === h.acao) || {}).rotulo || h.acao) : ""}${h.nota ? ` · “${esc(h.nota)}”` : ""}<br><span class="fraco">${esc(h.operador)}</span></span></li>`).join("")}</ul>` : '<p class="fraco" style="margin:0">Sem registros</p>'}</div>`;

    ligarRegua(det);
    $$("[data-rel]", det).forEach((x) => x.onclick = () => this.selecionar(x.dataset.rel));
    $$("a[data-veic]", det).forEach((x) => x.onclick = (ev) => { ev.preventDefault(); const [l, id] = x.dataset.veic.split("|"); Frota.abrirVeiculo(l, id); });
    $("#d-revelar") && ($("#d-revelar").onclick = () => $$(".bolha.oculto", det).forEach((b) => b.classList.remove("oculto")));
    $("#d-atalho") && ($("#d-atalho").onclick = () => this.gravarLote([a.id_evento], { estado: atalho.estado, responsavel: atalho.responsavel, acao: atalho.acao, nota: "" }));
    $("#d-registrar").onclick = () => this.gravarLote([a.id_evento], { estado: $("#d-estado").value, responsavel: $("#d-resp").value, acao: $("#d-acao").value, nota: $("#d-nota").value });
    this.ligarAviso(a);
  },

  blocoAviso(a) {
    const t = a.triagem, d = a.decisao;
    if (t.aviso_publico === "proibido") return `<div class="faixa-aviso critico" style="margin:0"><div><b>Aviso público vedado</b>Proteção da vítima · protocolo de segurança</div></div>`;
    if (d) return `<div class="registro ${d.decisao_humana === "rejeitou" ? "rejeitou" : ""}"><b>${{ aceitou: "Sugestão aceita", ajustou: "Aviso ajustado e publicado", rejeitou: "Sugestão rejeitada" }[d.decisao_humana]}</b> · ${esc(d.operador)} · ${fmtHora(d.decidido_em)}
        ${d.texto_final ? `<div style="margin-top:6px">“${esc(d.texto_final)}”</div><div class="suave" style="margin-top:6px;font-size:12px">Comunicação ${(NIVEL_COM[d.nivel_comunicacao || "ativa"]).rotulo.toLowerCase()} · ${NIVEL_COM[d.nivel_comunicacao || "ativa"].alcance}</div>` : `<div class="suave" style="margin-top:4px">Sem aviso</div>`}
        ${d.texto_final && S.fonte === "vivo" && (d.nivel_comunicacao || "ativa") === "ativa" ? `<div class="suave" style="margin-top:6px;font-size:12px">${a.entrega ? `WhatsApp · ${a.entrega.enviados} ${a.entrega.enviados === 1 ? "passageiro" : "passageiros"} · ${fmtHora(a.entrega.entregue_em)}` : "WhatsApp · entrega em curso"}</div>` : ""}
        <div class="botoes"><button class="btn pequeno" id="d-desfazer" type="button">Reversão</button><a class="btn pequeno fantasma" href="/api/export/decisoes.csv?fonte=${S.fonte}">decisoes.csv</a></div></div>`;
    if (t.aviso_publico === "nao") return `<div class="caixa"><p class="suave" style="margin:0 0 8px">Tipo sem aviso público · IA: sem aviso</p>
        <div class="botoes"><button class="btn primario" data-dec="aceitou" type="button">Concordância</button><button class="btn" data-dec="rejeitou" type="button">Discordância</button></div></div>`;
    const sug = t.recomendacao === "avisar";
    return `<div class="caixa">
      <label class="suave" style="font-size:12px;display:block;margin-bottom:5px">Texto do aviso · ${sug ? "sugestão IA" : "IA: sem aviso"}</label>
      <textarea id="d-texto" rows="3" placeholder="Linha ${esc(a.linha)} · intervalo acima do normal">${esc(t.texto_sugerido || "")}</textarea>
      <div style="display:flex;gap:8px;align-items:center;margin-top:8px"><span class="suave" style="font-size:12px">Comunicação</span>
        <div class="seg" id="d-nivel">${Object.entries(NIVEL_COM).filter(([k]) => k !== "nenhuma").map(([k, n]) => `<button type="button" data-n="${k}" aria-pressed="${k === (t.nivel_comunicacao === "generica" ? "generica" : "ativa")}" title="${n.alcance}">${n.rotulo}</button>`).join("")}</div>
        ${NIVEL_COM[t.nivel_comunicacao] && t.nivel_comunicacao !== "nenhuma" ? `<span class="fraco" style="font-size:12px">sugestão IA · ${NIVEL_COM[t.nivel_comunicacao].rotulo.toLowerCase()}</span>` : ""}</div>
      <div class="previa" id="d-previa"></div>
      <div class="botoes">${sug ? `<button class="btn azul" id="d-publicar" type="button">Publicação</button><button class="btn" data-dec="rejeitou" type="button">Rejeição</button>`
        : `<button class="btn primario" data-dec="aceitou" type="button">Concordância: sem aviso</button><button class="btn azul" id="d-publicar" type="button">Publicação</button>`}</div>
      <div class="fraco" id="d-vai" style="font-size:12px;margin-top:6px"></div></div>`;
  },

  ligarAviso(a) {
    const t = a.triagem, txt = $("#d-texto");
    const decidir = async (decisao, texto) => {
      const nivel = texto ? $('#d-nivel [aria-pressed="true"]')?.dataset.n : null;
      try { await API.post("/api/decisoes", { id_evento: a.id_evento, decisao_humana: decisao, decidido_em: S.t, texto_final: texto || "", nivel_comunicacao: nivel || null }); toast(decisao ? "Decisão registrada" : "Decisão revertida"); }
      catch (e) { return toast("Falha no registro · " + e.message, true); }
      await Nucleo.recarregarAlertas(); this._detId = null; Nucleo.render(false);
    };
    $$("[data-dec]").forEach((b) => b.onclick = () => decidir(b.dataset.dec, ""));
    $("#d-desfazer") && ($("#d-desfazer").onclick = () => decidir(null, ""));
    if (!txt) return;
    const sug = t.recomendacao === "avisar";
    const nivelSug = t.nivel_comunicacao === "generica" ? "generica" : "ativa";
    const nivelAgora = () => $('#d-nivel [aria-pressed="true"]')?.dataset.n || nivelSug;
    $("#d-nivel").onclick = (ev) => { const b = ev.target.closest("[data-n]"); if (!b) return; $$("#d-nivel button").forEach((x) => x.setAttribute("aria-pressed", x === b)); prev(); };
    const prev = () => {
      const v = txt.value.trim(), mudou = v !== (t.texto_sugerido || "").trim() || (sug && nivelAgora() !== nivelSug);
      $("#d-previa").innerHTML = v ? `<div class="painel"><small>Painel do ponto${a.ponto ? " · " + esc(a.ponto) : ""}</small>${esc(a.linha)} · ${esc(v)}</div>
        ${nivelAgora() === "ativa" ? `<div class="zap"><small>WhatsApp · ${a.relatos.length ? a.relatos.length + (a.relatos.length === 1 ? " pessoa que relatou" : " pessoas que relataram") : "inscritos da linha"}</small>SMTR · ${esc(v)}</div>` : ""}
        <div class="fraco" style="font-size:12px;margin-top:6px">Feed público GTFS-Realtime · Service Alerts${nivelAgora() === "ativa" ? " · WhatsApp" : ""}</div>` : "";
      const reg = sug ? (mudou ? "ajustou" : "aceitou") : "ajustou";
      $("#d-vai").textContent = v ? `Registro · ${reg} · ${S.usuario.nome} · ${fmtHora(S.t)}` : "Texto obrigatório";
      $("#d-publicar").disabled = !v;
      $("#d-publicar").dataset.reg = reg;
    };
    txt.oninput = prev; prev();
    $("#d-publicar").onclick = () => decidir($("#d-publicar").dataset.reg, txt.value.trim());
  },

  desenharLote() {
    const el = $("#a-lote"); if (!el) return;
    const ids = [...this.marcados];
    if (!ids.length) { el.innerHTML = ""; return; }
    const as = ids.map((i) => S.alertas.find((a) => a.id_evento === i)).filter(Boolean);
    const comuns = as.map((a) => Dados.tipo(a.tipo).acoes.map((x) => x.id)).reduce((acc, xs) => acc.filter((x) => xs.includes(x)));
    const rot = Object.fromEntries(as.flatMap((a) => Dados.tipo(a.tipo).acoes.map((x) => [x.id, x.rotulo])));
    const prev = { estado: $("#l-estado")?.value, resp: $("#l-resp")?.value, nota: $("#l-nota")?.value };
    el.innerHTML = `<div class="lote"><b>${ids.length} selecionado${ids.length > 1 ? "s" : ""}</b>
      <select id="l-estado" aria-label="Situação">${S.meta.catalogo.estados.map((s) => `<option value="${s}">${ESTADO_GESTAO[s]}</option>`).join("")}</select>
      <select id="l-resp" aria-label="Responsável"><option value="">Responsável (atual)</option>${Object.entries(S.meta.catalogo.responsaveis).map(([k, n]) => `<option value="${k}">${esc(n)}</option>`).join("")}</select>
      <select id="l-acao" aria-label="Ação" ${comuns.length ? "" : "disabled"}><option value="">${comuns.length ? "Ação comum" : "Sem ação comum"}</option>${comuns.map((x) => `<option value="${x}">${esc(rot[x])}</option>`).join("")}</select>
      <input type="text" id="l-nota" placeholder="Nota" style="width:150px">
      <button class="btn azul" id="l-aplicar" type="button">Aplicação · ${ids.length}</button><button class="btn" id="l-limpar" type="button">Limpeza</button></div>`;
    if (prev.estado) { $("#l-estado").value = prev.estado; $("#l-resp").value = prev.resp; $("#l-nota").value = prev.nota; } else $("#l-estado").value = "encaminhado";
    $("#l-limpar").onclick = () => { this.marcados.clear(); this.atualizar(); };
    $("#l-aplicar").onclick = (ev) => {
      const est = $("#l-estado").value, b = ev.currentTarget;
      if (!b.dataset.ok) { b.dataset.ok = "1"; b.textContent = `Confirmação · ${ESTADO_GESTAO[est]} · ${ids.length}`; return; }
      this.gravarLote(ids, { estado: est, responsavel: $("#l-resp").value, acao: $("#l-acao").value, nota: $("#l-nota").value }).then(() => { this.marcados.clear(); this.atualizar(); });
    };
  },

  async gravarLote(ids, corpo) {
    try { const r = await API.post("/api/alertas/lote", { ids, quando: S.t, ...corpo }); toast(`${r.gravados} registro(s)`); }
    catch (e) { return toast("Falha no registro · " + e.message, true); }
    await Nucleo.recarregarAlertas();
    this._detId = null;
    Nucleo.render(false);
  },
};
