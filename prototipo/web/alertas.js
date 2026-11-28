/* Tela Alertas: fila de todas as linhas filtradas, gestão em lote, detalhe com evidência, relatos, triagem da IA,
   decisão de aviso ao público (formato da trilha) e ciclo de vida do alerta. */
"use strict";

const ATALHO_TIPO = {
  assedio: { rotulo: "Acionar segurança agora", classe: "perigo", estado: "encaminhado", responsavel: "seguranca", acao: "acionar_seguranca" },
  lotacao: { rotulo: "Enviar ao planejamento", classe: "azul", estado: "encaminhado", responsavel: "planejamento", acao: "propor_reforco" },
  sem_tracado: { rotulo: "Pedir cadastro à operadora", classe: "azul", estado: "encaminhado", responsavel: "operadora", acao: "pedir_cadastro" },
  gps_mudo: { rotulo: "Pedir manutenção do GPS", classe: "azul", estado: "encaminhado", responsavel: "operadora", acao: "pedir_manutencao" },
  comboio: { rotulo: "Regular o comboio", classe: "azul", estado: "encaminhado", responsavel: "cco", acao: "regular_comboio" },
  buraco: { rotulo: "Pedir carro reserva", classe: "azul", estado: "encaminhado", responsavel: "operadora", acao: "despachar_reserva" },
  desvio: { rotulo: "Confirmar motivo com a operadora", classe: "azul", estado: "em_analise", responsavel: "operadora", acao: "confirmar_motivo" },
  ar_condicionado: { rotulo: "Avisar a operadora", classe: "azul", estado: "encaminhado", responsavel: "operadora", acao: "avisar_operadora" },
  conducao: { rotulo: "Avisar a operadora", classe: "azul", estado: "encaminhado", responsavel: "operadora", acao: "avisar_operadora" },
};
const ORD_P = { P1: 1, P2: 2, P3: 3, P4: 4 };

const Alertas = {
  f: { prio: new Set(["P1", "P2", "P3", "P4"]), categoria: "", tipo: "", estado: "abertos", estourado: false, iaAviso: false, agrupar: "linha" },
  marcados: new Set(),

  montar(el) {
    const tipos = S.meta.catalogo.tipos, cats = [...new Set(Object.values(tipos).map((t) => t.categoria))].sort();
    el.innerHTML = `
      <div class="pilha">
        <div class="kpis" id="a-kpis"></div>
        <div class="cartao" style="padding:10px 14px"><div class="barra-filtros">
          <span class="rotulo-filtro">Prioridade</span><div class="seg" id="a-prio">${["P1", "P2", "P3", "P4"].map((p) => `<button type="button" data-p="${p}">${p}</button>`).join("")}</div>
          <span class="rotulo-filtro">Situação</span><div class="seg" id="a-estado"><button type="button" data-e="abertos">Abertos</button><button type="button" data-e="encerrados">Encerrados</button><button type="button" data-e="todos">Todos</button></div>
          <select id="a-cat" aria-label="Categoria"><option value="">Todas as categorias</option>${cats.map((c) => `<option>${esc(c)}</option>`).join("")}</select>
          <select id="a-tipo" aria-label="Tipo"><option value="">Todos os tipos</option>${Object.entries(tipos).map(([k, t]) => `<option value="${k}">${esc(t.nome)}</option>`).join("")}</select>
          <label><input type="checkbox" id="a-estourado">Prazo estourado</label>
          <label><input type="checkbox" id="a-ia">IA sugere aviso</label>
          <span style="margin-left:auto" class="rotulo-filtro">Agrupar</span>
          <select id="a-agrupar" aria-label="Agrupar por"><option value="linha">Linha e sentido</option><option value="tipo">Tipo</option><option value="categoria">Categoria</option><option value="responsavel">Responsável</option><option value="">Sem grupo</option></select>
        </div></div>
        <div class="grade-alertas">
          <section class="cartao">
            <div class="cartao-cab"><label style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="a-todos" aria-label="Selecionar todos"><h2>Fila de alertas</h2></label><span class="sub" id="a-sub"></span>
              <div class="dir"><a class="btn pequeno" href="/api/export/decisoes.csv">decisoes.csv</a><a class="btn pequeno" href="/api/export/eventos.csv">eventos.csv</a></div></div>
            <div class="lista-alertas" id="a-lista"></div>
            <div id="a-lote"></div>
          </section>
          <section class="cartao detalhe">
            <div class="det-mapa"><div class="mapa" id="a-mapa"></div></div>
            <div class="det-corpo" id="a-det"></div>
          </section>
        </div>
      </div>`;
    const F = this.f;
    $("#a-prio").onclick = (ev) => { const b = ev.target.closest("[data-p]"); if (!b) return; F.prio.has(b.dataset.p) && F.prio.size > 1 ? F.prio.delete(b.dataset.p) : F.prio.add(b.dataset.p); this.atualizar(); };
    $("#a-estado").onclick = (ev) => { const b = ev.target.closest("[data-e]"); if (b) { F.estado = b.dataset.e; this.atualizar(); } };
    $("#a-cat").onchange = (ev) => { F.categoria = ev.target.value; this.atualizar(); };
    $("#a-tipo").onchange = (ev) => { F.tipo = ev.target.value; this.atualizar(); };
    $("#a-estourado").onchange = (ev) => { F.estourado = ev.target.checked; this.atualizar(); };
    $("#a-ia").onchange = (ev) => { F.iaAviso = ev.target.checked; this.atualizar(); };
    $("#a-agrupar").onchange = (ev) => { F.agrupar = ev.target.value; this.atualizar(); };
    $("#a-cat").value = F.categoria; $("#a-tipo").value = F.tipo; $("#a-agrupar").value = F.agrupar;
    $("#a-estourado").checked = F.estourado; $("#a-ia").checked = F.iaAviso;
    $("#a-todos").onchange = (ev) => { const vis = this.lista().map((a) => a.id_evento); ev.target.checked ? vis.forEach((i) => this.marcados.add(i)) : this.marcados.clear(); this.atualizar(); };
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
  desmontar() { this.mapa?.destruir(); this.mapa = null; this._detId = null; },

  lista() {
    const F = this.f;
    return Dados.alertasFiltrados().filter((a) => {
      const e = Dados.estadoGestao(a), t = a.triagem;
      if (F.estado === "abertos" && !ABERTOS.has(e)) return false;
      if (F.estado === "encerrados" && ABERTOS.has(e)) return false;
      if (!F.prio.has(t.prioridade)) return false;
      if (F.categoria && t.categoria !== F.categoria) return false;
      if (F.tipo && a.tipo !== F.tipo) return false;
      if (F.estourado && !Dados.prazo(a).estourado) return false;
      if (F.iaAviso && t.recomendacao !== "avisar") return false;
      return true;
    }).sort((a, b) => (ABERTOS.has(Dados.estadoGestao(b)) - ABERTOS.has(Dados.estadoGestao(a))) || (ORD_P[a.triagem.prioridade] - ORD_P[b.triagem.prioridade])
      || ((a.detectado_em + a.triagem.sla_min * 60) - (b.detectado_em + b.triagem.sla_min * 60)));
  },

  atualizar() {
    const F = this.f;
    $$("#a-prio button").forEach((b) => b.setAttribute("aria-pressed", F.prio.has(b.dataset.p)));
    $$("#a-estado button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.e === F.estado));
    this.kpis();
    const xs = this.lista();
    for (const id of [...this.marcados]) if (!xs.some((a) => a.id_evento === id)) this.marcados.delete(id);
    $("#a-sub").textContent = `${xs.length} ${xs.length === 1 ? "alerta" : "alertas"} até ${fmtHora(S.t)}`;
    const chave = { linha: (a) => a.linha + "|" + (a.sentido || ""), tipo: (a) => a.tipo, categoria: (a) => a.triagem.categoria,
      responsavel: (a) => a.gestao?.responsavel || a.triagem.responsavel_sugerido, "": () => "" }[F.agrupar];
    const grupos = new Map();
    for (const a of xs) { const k = chave(a); if (!grupos.has(k)) grupos.set(k, []); grupos.get(k).push(a); }
    const nomeGrupo = (k, as) => {
      if (F.agrupar === "linha") { const [l, s] = k.split("|"), L = Dados.linha(l), tr = L.tracados.find((t) => t.sentido === s); return `${chipLinha(L)} <span>${s ? SENTIDO_ROT[s] + (tr?.destino ? " para " + esc(tr.destino) : "") : "Sem sentido definido"}</span>`; }
      if (F.agrupar === "tipo") return esc(Dados.tipo(k).nome);
      if (F.agrupar === "responsavel") return esc(S.meta.catalogo.responsaveis[k] || k);
      return esc(k);
    };
    $("#a-lista").innerHTML = [...grupos].map(([k, as]) => {
      const pior = as.map((a) => a.triagem.prioridade).sort((a, b) => ORD_P[a] - ORD_P[b])[0], est = as.filter((a) => Dados.prazo(a).estourado && !Dados.prazo(a).resolvido).length;
      return (F.agrupar ? `<div class="grupo-cab"><span class="g-nome">${nomeGrupo(k, as)}</span><span class="fraco g-cont">${as.length} ${as.length === 1 ? "alerta" : "alertas"} · pior ${pior}${est ? ` · <b style="color:#b42323">${est} com prazo estourado</b>` : ""}</span></div>` : "") + as.map((a) => this.item(a)).join("");
    }).join("") || `<div class="vazio">Nenhum alerta com esses filtros até ${fmtHora(S.t)}.<br>Avance o relógio do replay ou mude os filtros.</div>`;
    $("#a-todos").checked = xs.length > 0 && xs.every((a) => this.marcados.has(a.id_evento));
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
    const porP = ["P1", "P2", "P3", "P4"].map((p) => [p, ab.filter((a) => a.triagem.prioridade === p).length]);
    $("#a-kpis").innerHTML = `
      <div class="kpi" style="--c:var(--critico)"><div class="r"><i></i>Abertos</div><div class="v num">${ab.length}</div><div class="d">${porP.map(([p, n]) => `${p} <b>${n}</b>`).join(" · ")}</div></div>
      <div class="kpi" style="--c:var(--serio)"><div class="r"><i></i>Prazo estourado</div><div class="v num">${est}</div><div class="d">sem primeira ação no prazo do tipo</div></div>
      <div class="kpi" style="--c:var(--acento)"><div class="r"><i></i>Aviso ao público pendente</div><div class="v num">${pend}</div><div class="d">IA sugere avisar e ninguém decidiu</div></div>
      <div class="kpi" style="--c:var(--bom)"><div class="r"><i></i>Concordância IA × operador</div><div class="v num">${dec.length ? Math.round(conc / dec.length * 100) + "%" : '<span class="fraco" style="font-size:16px">sem decisões</span>'}</div><div class="d">meta da Prefeitura: 85% · ${dec.length} decisões</div>${dec.length ? `<span class="meta" style="width:${conc / dec.length * 100}%"></span>` : ""}</div>
      <div class="kpi" style="--c:var(--tinta-3)"><div class="r"><i></i>Até a 1ª ação</div><div class="v num">${prim.length ? fmtMin(prim.reduce((s, x) => s + x, 0) / prim.length) : '<span class="fraco" style="font-size:16px">nenhum tratado</span>'}</div><div class="d">média de ${prim.length} alertas tratados</div></div>`;
  },

  item(a) {
    const t = a.triagem, tipo = Dados.tipo(a.tipo), pz = Dados.prazo(a), e = Dados.estadoGestao(a), L = Dados.linha(a.linha);
    const idade = S.t - a.detectado_em;
    const local = a.ponto || (a.veiculos?.length ? a.veiculos.join(", ") : "");
    return `<div class="alerta-linha ${S.sel === a.id_evento ? "sel" : ""} ${ABERTOS.has(e) ? "" : "encerrado"}" data-id="${esc(a.id_evento)}">
      <input type="checkbox" data-ck="${esc(a.id_evento)}" ${this.marcados.has(a.id_evento) ? "checked" : ""} aria-label="Selecionar">
      ${prio(t.prioridade)}
      <div style="min-width:0"><div class="tit">${esc(tipo.nome)}${a.dado_sensivel ? ' <span class="tag vermelho">dado sensível</span>' : ""}</div>
        <div class="sub">${a.dado_sensivel ? "Relato protegido: abra o detalhe" : esc(a.descricao)}</div>
        <div class="tags"><span class="tag" style="--cor:${L.cor}"><i class="ponto-l"></i>${esc(a.linha)}${a.sentido ? " · " + SENTIDO_ROT[a.sentido] : ""}</span>
          ${local ? `<span class="tag">${esc(local)}</span>` : ""}
          <span class="tag ${{ novo: "amarelo", em_analise: "azul", encaminhado: "azul", resolvido: "verde", descartado: "" }[e]}">${ESTADO_GESTAO[e]}</span>
          ${t.recomendacao === "avisar" ? `<span class="tag ${a.decisao ? "" : "verde"}">${a.decisao ? "aviso: " + a.decisao.decisao_humana : "IA: avisar público"}</span>` : ""}
          ${a.n_relatos ? `<span class="tag azul">${a.n_relatos} relato${a.n_relatos > 1 ? "s" : ""}</span>` : ""}
          ${t.horizonte === "estrategico" ? '<span class="tag">estratégico</span>' : ""}</div></div>
      <div class="lado"><span class="num">há ${fmtMin(idade)}</span><span class="prazo ${pz.estourado ? "estourado" : "ok"}">${ABERTOS.has(e) ? esc(pz.texto) : ""}</span><span class="fraco">${fmtHora(a.detectado_em)}</span></div>
    </div>`;
  },

  resumoSemSelecao(xs) {
    const porTipo = new Map(); xs.forEach((a) => porTipo.set(a.tipo, (porTipo.get(a.tipo) || 0) + 1));
    return `<div class="det-cab"><div><h2>Selecione um alerta</h2><div class="sub">O mapa mostra os ${xs.length} alertas da fila e os ônibus envolvidos em alertas abertos.</div></div></div>
      <div class="secao"><h3>Na fila agora</h3>${[...porTipo].sort((a, b) => b[1] - a[1]).map(([t, n]) => `<div style="display:flex;justify-content:space-between;padding:5px 0;border-bottom:1px dashed var(--fio)"><span>${esc(Dados.tipo(t).nome)}</span><b class="num">${n}</b></div>`).join("") || '<p class="fraco">Nada na fila.</p>'}</div>
      <div class="secao"><h3>Como funciona</h3><p class="suave" style="margin:0">Os detectores leem o GPS de cada linha e os relatos do cidadão. Uma IA de triagem (outro modelo) dá prioridade, prazo, responsável e sugere se vale avisar o público. Você decide e tudo fica registrado no banco, com o seu usuário.</p></div>`;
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
    det.innerHTML = `<div class="vazio">Carregando…</div>`;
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
    if (a.tipo === "assedio") faixa = `<div class="faixa-aviso critico"><span>⚠</span><div><b>Protocolo de segurança (P1, prazo de ${t.sla_min} min)</b>Acione a segurança com o veículo e a posição ao vivo. Este alerta nunca vira aviso público e o relato só aparece para a equipe.</div></div>`;
    else if (t.horizonte === "estrategico" || a.tipo === "lotacao") faixa = `<div class="faixa-aviso info"><span>ℹ</span><div><b>Alerta estratégico</b>Sem urgência operacional: o caminho natural é agrupar com outros da mesma linha e enviar ao planejamento.</div></div>`;
    else if (t.categoria === "Cadastro e dados") faixa = `<div class="faixa-aviso neutro"><span>ℹ</span><div><b>Impacto</b>Ônibus sem traçado ou sem GPS sai da previsão de chegada e o km rodado não é apurado. Encaminhe à operadora.</div></div>`;

    const sens = a.dado_sensivel;
    det.innerHTML = `
      <div class="det-cab">${prio(t.prioridade)}<div style="flex:1;min-width:0"><h2>${esc(tipo.nome)}</h2>
        <div class="sub">${chipLinha(L)} ${esc(L.nome)}${a.sentido ? ` · ${SENTIDO_ROT[a.sentido]}${tr?.destino ? " para " + esc(tr.destino) : ""}` : ""}</div>
        <div class="sub">Detectado às ${fmtHora(a.detectado_em)} (<span id="d-idade">há ${fmtMin(S.t - a.detectado_em)}</span>) · prazo do tipo ${t.sla_min} min · <span id="d-prazo" class="prazo ${pz.estourado ? "estourado" : "ok"}">${ABERTOS.has(e) ? esc(pz.texto) : ESTADO_GESTAO[e]}</span></div></div>
        <span class="tag ${{ novo: "amarelo", em_analise: "azul", encaminhado: "azul", resolvido: "verde", descartado: "" }[e]}">${ESTADO_GESTAO[e]}</span></div>
      ${faixa}
      ${atalho && ABERTOS.has(e) && !feitos.has(atalho.acao) ? `<div class="botoes"><button class="btn ${atalho.classe}" id="d-atalho" type="button">${esc(atalho.rotulo)}</button><span class="fraco" style="font-size:12px;align-self:center">registra: ${ESTADO_GESTAO[atalho.estado].toLowerCase()} para ${esc(S.meta.catalogo.responsaveis[atalho.responsavel])}</span></div>` : ""}

      <div class="secao"><h3>O que aconteceu</h3><p style="margin:0 0 8px">${esc(a.descricao)}</p>
        <div class="evid">${esc(a.evidencia || "")}</div>
        <div class="fraco" style="font-size:12px;margin-top:5px">Detector: <span class="mono">${esc(a.modelo_detector)}</span> · confiança ${pct(a.confianca)}${a.veiculos?.length ? ` · veículos ${a.veiculos.map((v) => `<a href="#" data-veic="${esc(a.linha)}|${esc(v)}" class="mono">${esc(v)}</a>`).join(", ")}` : ""}</div></div>

      ${tr ? `<div class="secao"><h3>Onde está na linha agora</h3><div id="d-regua">${regua(L, a.sentido, vs, [a], { alto: true, largura: det.clientWidth - 38 })}</div></div>` : ""}

      ${a.relacionados.length ? `<div class="secao"><h3>Ligados a este alerta</h3>${a.relacionados.map((r) => `<div class="alerta-linha" style="grid-template-columns:34px 1fr auto;border:1px solid var(--fio);border-radius:8px;margin-bottom:6px" data-rel="${esc(r.id_evento)}">${prio(r.prioridade)}<div><div class="tit">${esc(Dados.tipo(r.tipo).nome)}</div><div class="sub">${esc(r.descricao)}</div></div><div class="lado">${fmtHora(r.detectado_em)}</div></div>`).join("")}</div>` : ""}

      ${a.relatos.length ? `<div class="secao"><h3>Relatos do cidadão <span>${a.relatos.length}</span></h3>
        ${sens ? `<div class="faixa-aviso critico" style="margin:0 0 8px"><div><b>Dado sensível</b>Conteúdo visível só para a equipe de segurança. <button class="btn pequeno" id="d-revelar" type="button">Mostrar relato</button></div></div>` : ""}
        ${a.relatos.map((r) => `<div class="bolha ${sens ? "oculto" : ""}"><div class="meta"><span>${r.canal === "whatsapp_audio" ? "WhatsApp · áudio transcrito" : "WhatsApp"} · <span class="txt">${esc(r.contato)}</span></span><span>${fmtHora(r.recebido_em)}</span></div>
          <div class="txt">${esc(r.texto)}</div>
          <div class="extraido">${Object.entries(r.extraido || {}).filter(([k, v]) => v && k !== "extrator").map(([k, v]) => `<span>${esc(k)}: ${esc(v)}</span>`).join("")}</div>
          <span class="tag ${r.conferencia === "confirmado" ? "verde" : r.conferencia === "nao_confirmado" ? "vermelho" : ""}">${{ confirmado: "confirmado pelo GPS", nao_confirmado: "GPS não confirma", sem_conferencia: "sem como conferir", fora_de_escopo: "fora de escopo" }[r.conferencia] || esc(r.conferencia)}</span> <span class="fraco" style="font-size:12px">${esc(r.nota)}</span></div>
          <div class="resposta">${esc(r.resposta)}<small>resposta automática</small></div>`).join("")}</div>` : ""}

      <div class="secao"><h3>Triagem da IA</h3><div class="ia">
        <div class="ia-top"><b style="font-size:14.5px;color:${t.recomendacao === "avisar" ? "var(--bom-texto)" : "var(--tinta)"}">${t.recomendacao === "avisar" ? "Sugere avisar o público" : "Sugere não avisar o público"}</b>
          <span class="medidor">confiança <span class="b"><i style="width:${pct(t.confianca_triagem)}"></i></span>${pct(t.confianca_triagem)}</span></div>
        <p>${esc(t.justificativa)}</p>
        <p style="margin-bottom:0"><b>Ação sugerida:</b> ${esc(t.acao_operacional)}</p>
        <div class="fraco" style="font-size:11.5px;margin-top:6px">Modelo <span class="mono">${esc(t.modelo_triagem)}</span>, diferente do detector · responsável sugerido: ${esc(S.meta.catalogo.responsaveis[t.responsavel_sugerido] || "")}</div></div></div>

      <div class="secao"><h3>Aviso ao público</h3>${this.blocoAviso(a)}</div>

      <div class="secao"><h3>Roteiro do tipo</h3><ul class="roteiro">${(tipo.acoes || []).map((x) => `<li class="${feitos.has(x.id) ? "feito" : ""}"><span class="ck">${feitos.has(x.id) ? "✓" : ""}</span><span>${esc(x.rotulo)}</span></li>`).join("")}</ul></div>

      <div class="secao"><h3>Registrar tratamento</h3><div class="caixa"><div class="form-grade">
        <label>Situação<select id="d-estado">${S.meta.catalogo.estados.map((s) => `<option value="${s}" ${s === (e === "novo" ? "em_analise" : e) ? "selected" : ""}>${ESTADO_GESTAO[s]}</option>`).join("")}</select></label>
        <label>Responsável<select id="d-resp"><option value="">(manter)</option>${resp.map((r) => `<option value="${r.id}">${esc(r.nome)}</option>`).join("")}${Object.entries(S.meta.catalogo.responsaveis).filter(([k]) => !resp.some((r) => r.id === k)).map(([k, n]) => `<option value="${k}">${esc(n)}</option>`).join("")}</select></label>
        <label class="largo">Ação do roteiro<select id="d-acao"><option value="">(nenhuma)</option>${(tipo.acoes || []).map((x) => `<option value="${x.id}">${esc(x.rotulo)}</option>`).join("")}</select></label>
        <label class="largo">Nota<input type="text" id="d-nota" placeholder="Opcional"></label></div>
        <div class="botoes"><button class="btn primario" id="d-registrar" type="button">Registrar</button><span class="fraco" style="font-size:12px;align-self:center">fica no histórico com ${esc(S.usuario.nome)} e o horário do replay (${fmtHora(S.t)})</span></div></div></div>

      <div class="secao"><h3>Histórico</h3>${a.historico.length ? `<ul class="historico">${a.historico.slice().reverse().map((h) => `<li><span class="num fraco">${fmtHora(h.quando)}</span><span><b>${ESTADO_GESTAO[h.estado]}</b>${h.responsavel ? " · " + esc(S.meta.catalogo.responsaveis[h.responsavel]) : ""}${h.acao ? " · " + esc((tipo.acoes.find((x) => x.id === h.acao) || {}).rotulo || h.acao) : ""}${h.nota ? ` · “${esc(h.nota)}”` : ""}<br><span class="fraco">${esc(h.operador)}</span></span></li>`).join("")}</ul>` : '<p class="fraco" style="margin:0">Nenhum registro ainda.</p>'}</div>`;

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
    if (t.aviso_publico === "proibido") return `<div class="faixa-aviso critico" style="margin:0"><div><b>Nunca vira aviso público</b>Expor o caso põe a vítima em risco e não ajuda quem espera no ponto. O tratamento é o protocolo de segurança.</div></div>`;
    if (d) return `<div class="registro ${d.decisao_humana === "rejeitou" ? "rejeitou" : ""}"><b>${{ aceitou: "Sugestão aceita", ajustou: "Aviso ajustado e publicado", rejeitou: "Sugestão rejeitada" }[d.decisao_humana]}</b> por ${esc(d.operador)} às ${fmtHora(d.decidido_em)}
        ${d.texto_final ? `<div style="margin-top:6px">“${esc(d.texto_final)}”</div>` : `<div class="suave" style="margin-top:4px">Sem aviso ao público.</div>`}
        <div class="botoes"><button class="btn pequeno" id="d-desfazer" type="button">Desfazer</button><a class="btn pequeno fantasma" href="/api/export/decisoes.csv">ver decisoes.csv</a></div></div>`;
    if (t.aviso_publico === "nao") return `<div class="caixa"><p class="suave" style="margin:0 0 8px">Este tipo é tratado pela operação e não vira aviso ao público. A IA também sugere não avisar: confirme ou discorde para medir a concordância.</p>
        <div class="botoes"><button class="btn primario" data-dec="aceitou" type="button">Concordo: sem aviso</button><button class="btn" data-dec="rejeitou" type="button">Discordo da triagem</button></div></div>`;
    const sug = t.recomendacao === "avisar";
    return `<div class="caixa">
      <label class="suave" style="font-size:12px;display:block;margin-bottom:5px">Texto do aviso ${sug ? "(sugerido pela IA, pode ajustar)" : "(a IA sugere não avisar; escreva se quiser publicar)"}</label>
      <textarea id="d-texto" rows="3" placeholder="Ex.: Linha ${esc(a.linha)} com intervalo acima do normal...">${esc(t.texto_sugerido || "")}</textarea>
      <div class="previa" id="d-previa"></div>
      <div class="botoes">${sug ? `<button class="btn azul" id="d-publicar" type="button">Publicar aviso</button><button class="btn" data-dec="rejeitou" type="button">Rejeitar: não avisar</button>`
        : `<button class="btn primario" data-dec="aceitou" type="button">Concordo: não avisar</button><button class="btn azul" id="d-publicar" type="button">Publicar mesmo assim</button>`}</div>
      <div class="fraco" id="d-vai" style="font-size:12px;margin-top:6px"></div></div>`;
  },

  ligarAviso(a) {
    const t = a.triagem, txt = $("#d-texto");
    const decidir = async (decisao, texto) => {
      try { await API.post("/api/decisoes", { id_evento: a.id_evento, decisao_humana: decisao, decidido_em: S.t, texto_final: texto || "" }); toast(decisao ? "Decisão registrada no banco." : "Decisão desfeita."); }
      catch (e) { return toast("Não foi salvo: " + e.message, true); }
      await Nucleo.recarregarAlertas(); this._detId = null; Nucleo.render(false);
    };
    $$("[data-dec]").forEach((b) => b.onclick = () => decidir(b.dataset.dec, ""));
    $("#d-desfazer") && ($("#d-desfazer").onclick = () => decidir(null, ""));
    if (!txt) return;
    const sug = t.recomendacao === "avisar";
    const prev = () => {
      const v = txt.value.trim(), mudou = v !== (t.texto_sugerido || "").trim();
      $("#d-previa").innerHTML = v ? `<div class="painel"><small>Painel do ponto${a.ponto ? " · " + esc(a.ponto) : ""}</small>${esc(a.linha)} · ${esc(v)}</div>
        <div class="zap"><small>WhatsApp para ${a.relatos.length ? a.relatos.length + " pessoa(s) que relataram" : "inscritos na linha"}</small>A SMTR confirmou e publicou: ${esc(v)}</div>` : "";
      const reg = sug ? (mudou ? "ajustou" : "aceitou") : "ajustou";
      $("#d-vai").textContent = v ? `Ao publicar, fica registrado como “${reg}” por ${S.usuario.nome}, às ${fmtHora(S.t)} do replay, no formato da trilha (decisoes.csv).` : "Escreva o texto para publicar.";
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
      <select id="l-resp" aria-label="Responsável"><option value="">Responsável (manter)</option>${Object.entries(S.meta.catalogo.responsaveis).map(([k, n]) => `<option value="${k}">${esc(n)}</option>`).join("")}</select>
      <select id="l-acao" aria-label="Ação" ${comuns.length ? "" : "disabled"}><option value="">${comuns.length ? "Ação comum (opcional)" : "Sem ação comum aos tipos"}</option>${comuns.map((x) => `<option value="${x}">${esc(rot[x])}</option>`).join("")}</select>
      <input type="text" id="l-nota" placeholder="Nota" style="width:150px">
      <button class="btn azul" id="l-aplicar" type="button">Aplicar a ${ids.length}</button><button class="btn" id="l-limpar" type="button">Limpar</button></div>`;
    if (prev.estado) { $("#l-estado").value = prev.estado; $("#l-resp").value = prev.resp; $("#l-nota").value = prev.nota; } else $("#l-estado").value = "encaminhado";
    $("#l-limpar").onclick = () => { this.marcados.clear(); this.atualizar(); };
    $("#l-aplicar").onclick = (ev) => {
      const est = $("#l-estado").value, b = ev.currentTarget;
      if (!b.dataset.ok) { b.dataset.ok = "1"; b.textContent = `Confirmar: ${ESTADO_GESTAO[est]} em ${ids.length}, como ${S.usuario.nome}`; return; }
      this.gravarLote(ids, { estado: est, responsavel: $("#l-resp").value, acao: $("#l-acao").value, nota: $("#l-nota").value }).then(() => { this.marcados.clear(); this.atualizar(); });
    };
  },

  async gravarLote(ids, corpo) {
    try { const r = await API.post("/api/alertas/lote", { ids, quando: S.t, ...corpo }); toast(`${r.gravados} registro(s) gravados no banco.`); }
    catch (e) { return toast("Não foi salvo: " + e.message, true); }
    await Nucleo.recarregarAlertas();
    this._detId = null;
    Nucleo.render(false);
  },
};
