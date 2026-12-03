/* Tela Visão geral: painel da operação das linhas selecionadas. Frota (estado agora, por linha) e alertas
   (prioridade, prazo, tipo, situação, responsável), com atalhos para Frota e Alertas. */
"use strict";

const Visao = {
  montar(el) {
    el.innerHTML = `
      <div class="pilha">
        <div class="bloco-tit">Frota</div>
        <div class="kpis" id="v-kpis-frota"></div>
        <div class="bloco-tit">Alertas</div>
        <div class="kpis" id="v-kpis-alertas"></div>
        <div class="grade-visao">
          <section class="cartao">
            <div class="cartao-cab"><h2>Situação por linha</h2><span class="sub" id="v-linhas-sub"></span>
              <div class="dir legenda-inline">${["em_viagem", "fora_tracado", "sem_tracado", "sem_sinal", "garagem"].map((e) => `<span><i style="background:${ESTADOS_VEIC[e].cor}"></i>${ESTADOS_VEIC[e].rotulo}</span>`).join("")}</div></div>
            <div class="tabela-wrap"><table class="dados"><thead><tr><th>Linha</th><th class="n">Ônibus</th><th style="width:34%">Estado da frota</th>
              <th class="n">Ida · volta</th><th>Alertas abertos</th><th class="n">Fora do prazo</th></tr></thead><tbody id="v-linhas"></tbody></table></div>
          </section>
          <section class="cartao">
            <div class="cartao-cab"><h2>Mapa da operação</h2><span class="sub">ônibus em alerta e alertas abertos</span></div>
            <div class="mapa-wrap" style="height:100%;min-height:330px"><div class="mapa" id="v-mapa"></div></div>
          </section>
        </div>
        <div class="grade-3">
          <section class="cartao"><div class="cartao-cab"><h2>Alertas críticos</h2><span class="sub">prioridade alta e média · abertos</span>
            <div class="dir"><button class="btn pequeno" type="button" data-ir="alertas">Fila</button></div></div><div id="v-criticos"></div></section>
          <section class="cartao"><div class="cartao-cab"><h2>Alertas por tipo</h2>
            <div class="dir legenda-inline"><span><i style="background:var(--acento)"></i>Abertos</span><span><i style="background:#c9d6e6"></i>Encerrados</span></div></div><div class="cartao-corpo" id="v-tipos"></div></section>
          <section class="cartao"><div class="cartao-cab"><h2>Tratamento</h2><span class="sub">situação e responsável</span></div><div class="cartao-corpo" id="v-trat"></div></section>
        </div>
      </div>`;
    this.mapa = criarMapa($("#v-mapa"), { aoClicarVeiculo: (l, id) => Frota.abrirVeiculo(l, id), aoClicarAlerta: (id) => Nucleo.irPara("alertas", { sel: id }) });
    this.mapa.enquadrarLinhas(S.linhas);
    el.addEventListener("click", (ev) => {
      const a = ev.target.closest("[data-alerta]"); if (a) return Nucleo.irPara("alertas", { sel: a.dataset.alerta });
      const ir = ev.target.closest("[data-ir]"); if (ir) return Nucleo.irPara(ir.dataset.ir);
      const l = ev.target.closest("[data-linha]"); if (l) { Nucleo.verLinha(l.dataset.linha).then(() => Nucleo.irPara("frota")); }
    });
    el.addEventListener("mousemove", (ev) => { const d = ev.target.closest("[data-d]"); d ? Dica.mostrar(ev, d.dataset.d) : Dica.esconder(); });
    el.addEventListener("mouseleave", Dica.esconder);
  },
  desmontar() { this.mapa?.destruir(); this.mapa = null; },

  atualizar() {
    if (!this.mapa) return;
    const vs = Dados.veiculosAgora(), op = vs.filter((v) => v.agora.estado !== "fora");
    const conta = (e, xs = op) => xs.filter((v) => v.agora.estado === e).length;
    const viagem = conta("em_viagem");
    const vis = Dados.alertasFiltrados(), ab = vis.filter((a) => ABERTOS.has(Dados.estadoGestao(a)));
    const fora = ab.filter((a) => Dados.prazo(a).estourado && !Dados.prazo(a).resolvido);
    const pend = vis.filter((a) => a.triagem.aviso_publico === "sim" && a.triagem.recomendacao === "avisar" && !a.decisao).length;
    const dec = vis.filter((a) => a.decisao), conc = dec.filter((a) => a.decisao.decisao_humana === "aceitou").length;
    const kpi = (k) => `<div class="kpi ${k.ir ? "clicavel" : ""}" style="--c:${k.c}" ${k.ir ? `data-ir="${k.ir}"` : ""}><div class="r"><i></i>${k.r}</div><div class="v num">${k.v}</div><div class="d">${k.d}</div>${k.meta != null ? `<span class="meta" style="width:${Math.min(1, k.meta) * 100}%"></span>` : ""}</div>`;
    const km = S.frota.reduce((s, f) => s + (f.km || 0), 0);
    $("#v-kpis-frota").innerHTML = [
      { r: "Em operação", c: "var(--marca)", v: fmtNum(op.length), d: `${S.semSelecao ? "rede" : S.linhas.size + (S.linhas.size === 1 ? " linha" : " linhas")} · ${fmtNum(km)} km rodados`, ir: "frota" },
      { r: "Em viagem", c: "var(--st-viagem)", v: op.length ? pct(viagem / op.length) : "n/d", d: `${viagem} ônibus`, meta: op.length ? viagem / op.length : 0, ir: "frota" },
      { r: "Sem sinal", c: "var(--st-sinal)", v: fmtNum(conta("sem_sinal")), d: "GPS > 2 min", ir: "frota" },
      { r: "Fora do traçado", c: "var(--serio)", v: fmtNum(conta("fora_tracado")), d: "em viagem · longe da rota", ir: "frota" },
      { r: "Fora de viagem", c: "var(--st-tracado)", v: fmtNum(conta("sem_tracado")), d: "longe dos trajetos da linha", ir: "frota" },
    ].map(kpi).join("");
    $("#v-kpis-alertas").innerHTML = [
      { r: "Abertos", c: "var(--critico)", v: fmtNum(ab.length), d: Object.entries(NIVEIS).map(([k, n]) => `${n.rotulo} <b>${ab.filter((a) => nivelDe(a.triagem.prioridade) === k).length}</b>`).join(" · "), ir: "alertas" },
      { r: "Fora do prazo", c: "var(--serio)", v: fmtNum(fora.length), d: ab.length ? `${pct(fora.length / ab.length)} dos abertos` : "n/d", ir: "alertas" },
      { r: "Avisos a decidir", c: "var(--acento)", v: fmtNum(pend), d: "aviso ao público sugerido pela IA", ir: "alertas" },
      { r: "Acordo com a IA", c: "var(--bom)", v: dec.length ? pct(conc / dec.length) : "n/d", d: `meta 85% · ${dec.length} decisões`, meta: dec.length ? conc / dec.length : null },
    ].map(kpi).join("");

    // situação por linha
    const linhas = Dados.linhasAtivas();
    $("#v-linhas-sub").textContent = `${linhas.length} ${linhas.length === 1 ? "linha" : "linhas"}`;
    $("#v-linhas").innerHTML = linhas.map((L) => {
      const lv = op.filter((v) => v.linha === L.linha), n = lv.length || 1;
      const la = ab.filter((a) => a.linha === L.linha), lf = fora.filter((a) => a.linha === L.linha);
      const seg = ["em_viagem", "fora_tracado", "sem_tracado", "sem_sinal", "garagem"].map((e) => [e, conta(e, lv)]).filter(([, k]) => k)
        .map(([e, k]) => `<i style="width:${k / n * 100}%;background:${ESTADOS_VEIC[e].cor}" data-d="<b>${L.linha}</b> · ${ESTADOS_VEIC[e].rotulo}: ${k} de ${lv.length}"></i>`).join("");
      const ida = lv.filter((v) => Dados.emRota(v) && v.agora.sentido !== "volta").length, volta = lv.filter((v) => Dados.emRota(v) && v.agora.sentido === "volta").length;
      return `<tr class="clic" data-linha="${L.linha}"><td><div style="display:flex;gap:8px;align-items:center">${chipLinha(L)}<span class="nome-linha">${esc(L.nome)}</span></div></td>
        <td class="n">${lv.length}</td><td><div class="barra-empilhada">${seg}</div></td>
        <td class="n">${ida} · ${volta}</td>
        <td>${la.length ? Object.entries(NIVEIS).map(([p, n]) => [n, la.filter((a) => nivelDe(a.triagem.prioridade) === p).length]).filter(([, k]) => k).map(([n, k]) => `<span class="prio-mini" style="--pc:${n.cor}">${n.rotulo} ${k}</span>`).join(" ") : '<span class="fraco">0</span>'}</td>
        <td class="n">${lf.length ? `<span class="tag vermelho">${lf.length}</span>` : '<span class="fraco">0</span>'}</td></tr>`;
    }).join("") || `<tr><td colspan="6" class="vazio">Nenhuma linha</td></tr>`;

    this.mapa.tracados(S.linhas);
    this.mapa.veiculos(vs.filter((v) => v.emAlerta || v.agora.estado === "em_viagem"));
    this.mapa.alertas(ab);

    // críticos
    const crit = ab.filter((a) => ["alta", "media"].includes(nivelDe(a.triagem.prioridade)))
      .sort((a, b) => a.triagem.prioridade.localeCompare(b.triagem.prioridade) || (a.detectado_em + a.triagem.sla_min * 60) - (b.detectado_em + b.triagem.sla_min * 60)).slice(0, 7);
    $("#v-criticos").innerHTML = crit.map((a) => { const pz = Dados.prazo(a); return `<div class="alerta-linha" style="grid-template-columns:56px minmax(0,1fr) auto" data-alerta="${esc(a.id_evento)}">${prio(a.triagem.prioridade)}
      <div style="min-width:0"><div class="tit">${esc(Dados.tipo(a.tipo).nome)}</div><div class="sub">${chipLinha(a.linha)} ${a.sentido ? SENTIDO_ROT[a.sentido] + " · " : ""}${esc(a.ponto || (a.veiculos || []).join(", "))}</div></div>
      <div class="lado"><span class="prazo ${pz.estourado ? "estourado" : "ok"}">${esc(pz.texto)}</span><span class="tag">${ESTADO_GESTAO[Dados.estadoGestao(a)]}</span></div></div>`; }).join("")
      || `<div class="vazio">Nenhum alerta crítico</div>`;

    // por tipo
    const tipos = new Map();
    for (const a of vis) { const t = tipos.get(a.tipo) || { ab: 0, enc: 0 }; ABERTOS.has(Dados.estadoGestao(a)) ? t.ab++ : t.enc++; tipos.set(a.tipo, t); }
    const mx = Math.max(1, ...[...tipos.values()].map((t) => t.ab + t.enc));
    $("#v-tipos").innerHTML = [...tipos].sort((a, b) => (b[1].ab + b[1].enc) - (a[1].ab + a[1].enc)).map(([t, v]) => `<div class="barra-lin">
      <span class="rot">${esc(Dados.tipo(t).nome)}</span>
      <div class="trilha-b"><i style="width:${v.ab / mx * 100}%;background:var(--acento)" data-d="${esc(Dados.tipo(t).nome)} · abertos: ${v.ab}"></i><i style="width:${v.enc / mx * 100}%;background:#c9d6e6" data-d="${esc(Dados.tipo(t).nome)} · encerrados: ${v.enc}"></i></div>
      <span class="val num">${v.ab}<span class="fraco">/${v.ab + v.enc}</span></span></div>`).join("") || `<div class="vazio">Sem alertas</div>`;

    // tratamento: situação e responsável
    const porEstado = S.meta.catalogo.estados.map((e) => [e, vis.filter((a) => Dados.estadoGestao(a) === e).length]);
    const mxE = Math.max(1, ...porEstado.map(([, k]) => k));
    const resp = new Map();
    for (const a of ab) { const r = a.gestao?.responsavel || a.triagem.responsavel_sugerido; resp.set(r, (resp.get(r) || 0) + 1); }
    const mxR = Math.max(1, ...resp.values());
    const barra = (rot, k, mxk, cor, d) => `<div class="barra-lin"><span class="rot">${rot}</span><div class="trilha-b"><i style="width:${k / mxk * 100}%;background:${cor}" data-d="${d}"></i></div><span class="val num">${k}</span></div>`;
    $("#v-trat").innerHTML = `<div class="mini-tit">Situação</div>${porEstado.map(([e, k]) => barra(ESTADO_GESTAO[e], k, mxE, "var(--marca)", `${ESTADO_GESTAO[e]}: ${k}`)).join("")}
      <div class="mini-tit" style="margin-top:14px">Abertos por responsável</div>${[...resp].sort((a, b) => b[1] - a[1]).map(([r, k]) => barra(esc(S.meta.catalogo.responsaveis[r] || r), k, mxR, "var(--marca)", `${esc(S.meta.catalogo.responsaveis[r] || r)}: ${k}`)).join("") || '<div class="fraco">Nenhum</div>'}`;
  },
};
