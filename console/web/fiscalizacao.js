/* Tela Fiscalização: para a Prefeitura, o que o GPS diz sobre o serviço de cada operadora na janela: quilômetros
   rodados em viagem, viagens completas, tempo parado no meio da viagem (fora dos terminais), sinal do GPS, intervalos
   irregulares e relatos de passageiros. Dados de /api/fiscalizacao/* (backend/fiscalizacao.py, onde estão as regras).
   É estimativa pelo GPS: não substitui a apuração oficial do subsídio. Não mostra valores em reais. */
"use strict";

const FZ_CAT = {
  andando: { rotulo: "Em viagem, andando", cor: "#257de0" },
  parado: { rotulo: "Parado pouco tempo", cor: "#9cc3ee", ajuda: "Parado menos de 5 min seguidos: ponto, semáforo, trânsito." },
  parado_longo: { rotulo: "Parada longa em viagem", cor: "#dc3c3d", ajuda: "5 min ou mais parado no meio da viagem, longe dos terminais." },
  terminal: { rotulo: "No terminal", cor: "#0b4b7f", ajuda: "A até 300 m do início ou do fim do trajeto: espera de horário é normal." },
  fora_viagem: { rotulo: "Fora de viagem", cor: "#fbb315", ajuda: "Longe dos trajetos da linha: deslocamento sem passageiros ou recolhimento." },
  garagem: { rotulo: "Garagem", cor: "#c9cdd3" },
  sem_sinal: { rotulo: "Sem sinal do GPS", cor: "#9aa1ab", ajuda: "Nenhuma posição recebida no minuto. Não sabemos o que o ônibus fez: não conta como parado." },
  fora: { rotulo: "Ainda não operando", cor: "#eef0f2" },
};

const fzHoras = (min) => { const m = Math.round(min || 0); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}`; };
const fzPct = (x) => (x == null ? "n/d" : `${fmtNum(x, 1)}%`);
const FZ_I = '<svg class="fz-i" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="12" cy="12" r="9.5"/><path d="M12 11v6M12 7.5v.01"/></svg>';
const fzOp = (o) => (o ? esc(o) : '<span class="fraco">operadora não informada</span>');

const Fiscalizacao = {
  dados: null, paradas: null, ordem: { col: "min_parado_viagem", dir: -1 },

  ajuda() {
    const r = this.dados?.regras || { parada_min: 5, terminal_m: 300, parado_kmh: 3, parado_desloc_m: 60, retencao_m: 250, retencao_outros: 2 };
    return {
      km: `Soma dos quilômetros das viagens completas e parciais na janela, medidos pelo avanço do ônibus ao longo do trajeto da linha. Trechos curtos demais (fragmentos) ficam de fora.`,
      completas: `Viagem completa: o ônibus saiu de perto de um terminal (antes de 10% do trajeto) e chegou perto do outro (depois de 90%), como na regra do subsídio. Parcial: começou ou terminou no meio, ou a janela cortou.`,
      parado: `Tempo somado das paradas longas: ${r.parada_min} minutos ou mais seguidos parado (andou até ${r.parado_desloc_m} m por minuto e velocidade até ${r.parado_kmh} km/h), em viagem e a mais de ${r.terminal_m} m dos terminais. Minuto sem sinal não entra na conta.`,
      paradas: `Quantas vezes um ônibus ficou ${r.parada_min} min ou mais parado no meio da viagem. "Possível retenção": ${r.retencao_outros} ou mais outros ônibus parados a até ${r.retencao_m} m ao mesmo tempo, o que sugere trânsito ou obra e não falta do motorista.`,
      sinal: `Minutos sem posição do GPS entre a primeira e a última posição de cada ônibus na janela, sobre o total desses minutos. É qualidade do dado do fornecedor de GPS, não comportamento do motorista.`,
      intervalo: `Alertas do detector da linha: "comboio" (ônibus colados um no outro) e "intervalo longo" (passageiro esperando além do normal no ponto). Contados para o ônibus que causou o alerta.`,
      relatos: `Relatos de passageiros pelo WhatsApp na janela: ar-condicionado fraco, quebrado ou ausente, e atraso informado. É a única fonte sobre o ar-condicionado. No replay, os relatos são simulados.`,
      retencao: `Outros ônibus parados perto, ao mesmo tempo: provável trânsito, obra ou ponto movimentado.`,
      dist: `Maior distância do ônibus ao trajeto da linha durante a parada. Longe do trajeto pode ser desvio ou parada fora do itinerário.`,
    };
  },

  montar(el) {
    this.el = el;
    const A = this.ajuda();
    el.innerHTML = `
      <div class="pilha fz">
        <div class="fz-aviso" role="note"><b>Estimativa pelo GPS da SMTR.</b> Não substitui a apuração oficial do subsídio.
          Uma parada longa é um indício para verificar, não uma prova: pode ser trânsito, acidente, obra ou embarque demorado.
          <button type="button" class="link" id="fz-ver-regras">Como cada número é calculado</button></div>
        <div class="fz-regras" id="fz-regras" hidden></div>
        <div class="kpis" id="fz-kpis"><div class="vazio" style="grid-column:1/-1">…</div></div>
        <div class="bloco-tit">Qualidade do dado e relatos</div>
        <div class="kpis fz-kpis-2" id="fz-kpis-2"></div>
        <div class="fz-grade">
          <section class="cartao">
            <div class="cartao-cab"><h2>Mapa das paradas longas</h2><span class="sub" id="fz-mapa-sub"></span>
              <div class="dir legenda-inline"><span><i style="background:#dc3c3d;border-radius:50%"></i>Parada longa</span><span><i style="background:#f2a600;border-radius:50%"></i>Possível retenção</span><span class="fraco">tamanho = minutos parado</span></div></div>
            <div class="mapa-wrap fz-mapa-wrap"><div class="mapa" id="fz-mapa"></div></div>
          </section>
          <section class="cartao">
            <div class="cartao-cab"><h2>Ônibus com mais tempo parado</h2><span class="sub" data-ajuda="${esc(A.parado)}">em viagem, fora do terminal</span><span class="sub fraco fz-nota">* parte com possível retenção</span></div>
            <div id="fz-ranking"></div>
          </section>
        </div>
        <section class="cartao">
          <div class="cartao-cab"><h2>Por operadora e linha</h2><span class="sub" id="fz-tab-sub"></span>
            <div class="dir fraco" style="font-size:12px">Passe o mouse nos títulos das colunas para ver a regra</div></div>
          <div class="tabela-wrap"><table class="dados fz-tabela"><thead><tr>
            <th>Operadora · linha</th>
            <th class="n" data-ajuda="Ônibus da operadora que apareceram no GPS na janela.">Ônibus</th>
            <th class="n" data-ajuda="${esc(A.km)}">Km realizados</th>
            <th class="n" data-ajuda="${esc(A.completas)}">Viagens completas</th>
            <th class="n" data-ajuda="${esc(A.parado)}">Tempo parado em viagem</th>
            <th class="n" data-ajuda="${esc(A.paradas)}">Paradas longas</th>
            <th class="n" data-ajuda="${esc(A.sinal)}">Sem sinal</th>
            <th class="n" data-ajuda="${esc(A.intervalo)}">Intervalo irregular</th>
            <th class="n" data-ajuda="${esc(A.relatos)}">Relatos · ar · atraso</th></tr></thead>
            <tbody id="fz-tbody"></tbody></table></div>
        </section>
        <section class="cartao">
          <div class="cartao-cab"><h2>Paradas longas</h2><span class="sub" id="fz-paradas-sub"></span>
            <div class="dir"><label class="suave" style="display:flex;gap:6px;align-items:center;font-size:12.5px" title="${esc(A.retencao)}"><input type="checkbox" id="fz-sem-retencao">Esconder possível retenção</label></div></div>
          <div class="tabela-wrap fz-paradas-wrap"><table class="dados"><thead><tr>
            <th>Veículo</th><th>Linha</th><th>Operadora</th><th>Início</th>
            <th class="n" data-ajuda="${esc(A.parado)}">Duração</th>
            <th class="n" data-ajuda="${esc(A.dist)}">Distância do trajeto</th>
            <th data-ajuda="${esc(A.retencao)}">Contexto</th></tr></thead>
            <tbody id="fz-paradas"></tbody></table></div>
        </section>
      </div>`;
    this.mapa = criarMapa($("#fz-mapa"));
    this.mapa.enquadrarLinhas(S.linhas);
    this.mapa.map.on("click", "bolhas", (e) => { const p = this.paradaPerto(e.features[0].geometry.coordinates); if (p) this.abrirVeiculo(p.linha, p.id_veiculo); });
    $("#fz-ver-regras").onclick = () => { const r = $("#fz-regras"); r.hidden = !r.hidden; };
    $("#fz-sem-retencao").onchange = () => this.desenhar();
    el.addEventListener("mousemove", (ev) => { const d = ev.target.closest("[data-ajuda]"); d ? Dica.mostrar(ev, esc(d.dataset.ajuda)) : Dica.esconder(); });
    el.addEventListener("mouseleave", Dica.esconder);
    el.addEventListener("click", (ev) => { const v = ev.target.closest("[data-fz-veic]"); if (v) { const [l, id] = v.dataset.fzVeic.split("|"); this.abrirVeiculo(l, id); } });
    this.carregar();
  },
  desmontar() { this.fecharVeiculo(); this.mapa?.destruir(); this.mapa = null; this.dados = null; this.paradas = null; this.el = null; },

  async carregar() {
    const q = "?linhas=" + encodeURIComponent([...S.linhas].join(","));
    this._t = S.t;
    try {
      const [d, p] = await Promise.all([API.get("/api/fiscalizacao/resumo" + q), API.get("/api/fiscalizacao/paradas" + q)]);
      if (!this.el) return;
      this.dados = d; this.paradas = p.paradas;
      this.desenhar();
    } catch (e) { if (this.el) $("#fz-kpis").innerHTML = `<div class="vazio" style="grid-column:1/-1">Falha no carregamento · ${esc(e.message)}</div>`; }
  },
  atualizar() { if (this.dados && S.t !== this._t) this.carregar(); },     // ao vivo: o coletor trocou a janela

  paradaPerto([lon, lat]) {
    let best = null, bd = Infinity;
    for (const p of this.paradas || []) { const d = (p.lat - lat) ** 2 + (p.lon - lon) ** 2; if (d < bd) { bd = d; best = p; } }
    return best;
  },

  desenhar() {
    const d = this.dados, t = d.total, A = this.ajuda(), r = d.regras;
    const jan = d.janela ? `${fmtHora(d.janela.inicio)} a ${fmtHora(d.janela.fim)} de ${fmtData(d.janela.inicio)}` : "janela n/d";
    $("#fz-regras").innerHTML = `<b>Janela analisada:</b> ${jan}${S.fonte === "vivo" ? " (ao vivo, últimas horas)" : " (replay)"}<ul>
      <li><b>Km realizados.</b> ${esc(A.km)}</li><li><b>Viagens completas.</b> ${esc(A.completas)}</li>
      <li><b>Tempo parado em viagem.</b> ${esc(A.parado)}</li><li><b>Paradas longas.</b> ${esc(A.paradas)}</li>
      <li><b>Sem sinal.</b> ${esc(A.sinal)}</li><li><b>Intervalo irregular.</b> ${esc(A.intervalo)}</li><li><b>Relatos.</b> ${esc(A.relatos)}</li>
      <li><b>O que não está aqui.</b> Quilometragem planejada (programação oficial da SMTR) e valores em reais: a apuração do subsídio é da SMTR.</li></ul>`;
    const kpi = (k) => `<div class="kpi" style="--c:${k.c}" data-ajuda="${esc(k.a)}"><div class="r"><i></i>${k.r}${FZ_I}</div><div class="v num">${k.v}</div><div class="d">${k.d}</div></div>`;
    $("#fz-kpis").innerHTML = [
      { r: "Km realizados", c: "var(--st-viagem)", v: fmtNum(t.km_realizado), d: `${fmtNum(t.km_completas)} km em viagens completas · ${jan}`, a: A.km },
      { r: "Viagens completas", c: "var(--bom)", v: fmtNum(t.viagens_completas), d: `+ ${fmtNum(t.viagens_parciais)} parciais · ${fmtNum(t.veiculos)} ônibus`, a: A.completas },
      { r: "Tempo parado em viagem", c: "var(--critico)", v: fzHoras(t.min_parado_viagem), d: `paradas de ${r.parada_min} min ou mais, fora dos terminais`, a: A.parado },
      { r: "Paradas longas", c: "var(--serio)", v: fmtNum(t.paradas_longas), d: `${fmtNum(t.paradas_retencao)} com possível retenção (trânsito)`, a: A.paradas },
    ].map(kpi).join("");
    $("#fz-kpis-2").innerHTML = [
      { r: "Sem sinal do GPS", c: "var(--st-sinal)", v: fzPct(t.sem_sinal_pct), d: `${fzHoras(t.min_sem_sinal)} de ${fzHoras(t.min_observados)} · qualidade do dado`, a: A.sinal },
      { r: "Intervalo irregular", c: "var(--atencao)", v: fmtNum(t.eventos_intervalo), d: `${t.eventos_comboio} comboio · ${t.eventos_buraco} intervalo longo`, a: A.intervalo },
      { r: "Relatos sobre ar-condicionado", c: "var(--acento)", v: fmtNum(t.relatos_ar), d: `de ${t.relatos} relatos${t.relatos_simulados ? ` · ${t.relatos_simulados} simulados` : ""}`, a: A.relatos },
      { r: "Relatos de atraso", c: "var(--acento)", v: fmtNum(t.relatos_atraso), d: "passageiros pelo WhatsApp", a: A.relatos },
    ].map(kpi).join("");

    // tabela por operadora e linha
    const linhasDe = (op) => d.grupos.filter((g) => g.operadora === op.operadora);
    const celulas = (x) => `<td class="n">${fmtNum(x.veiculos)}</td><td class="n">${fmtNum(x.km_realizado, 1)}</td>
      <td class="n">${fmtNum(x.viagens_completas)} <span class="fraco">+${fmtNum(x.viagens_parciais)}</span></td>
      <td class="n"><b>${fzHoras(x.min_parado_viagem)}</b></td>
      <td class="n">${fmtNum(x.paradas_longas)}${x.paradas_retencao ? ` <span class="fraco" title="com possível retenção">(${x.paradas_retencao} ret.)</span>` : ""}</td>
      <td class="n">${x.sem_sinal_pct != null && x.sem_sinal_pct >= 20 ? `<span class="tag amarelo">${fzPct(x.sem_sinal_pct)}</span>` : fzPct(x.sem_sinal_pct)}</td>
      <td class="n">${x.eventos_intervalo ? `<span class="tag laranja">${x.eventos_intervalo}</span>` : '<span class="fraco">0</span>'}</td>
      <td class="n">${fmtNum(x.relatos)} · ${x.relatos_ar ? `<b>${x.relatos_ar}</b>` : "0"} · ${x.relatos_atraso}</td>`;
    $("#fz-tab-sub").textContent = `${d.operadoras.length} ${d.operadoras.length === 1 ? "operadora" : "operadoras"} · ${t.linhas} ${t.linhas === 1 ? "linha" : "linhas"} · mais tempo parado primeiro`;
    $("#fz-tbody").innerHTML = d.operadoras.map((o) => `<tr class="fz-op"><td><b>${fzOp(o.operadora)}</b><div class="fraco fz-mini">${esc(o.consorcios.join(", "))}</div></td>${celulas(o)}</tr>`
      + linhasDe(o).map((g) => `<tr class="fz-lin"><td><span class="fz-recuo" title="${esc(Dados.linha(g.linha)?.nome || "")}">${chipLinha(g.linha)} <span class="suave fz-nome">${esc(Dados.linha(g.linha)?.nome || "")}</span></span></td>${celulas(g)}</tr>`).join("")).join("")
      || `<tr><td colspan="9" class="vazio">Sem dados na janela</td></tr>`;

    // ranking de veículos
    const rk = d.veiculos.filter((v) => v.min_parado_viagem > 0).slice(0, 10), mx = Math.max(1, ...rk.map((v) => v.min_parado_viagem));
    $("#fz-ranking").innerHTML = rk.length ? `<div class="tabela-wrap"><table class="dados fz-ranking"><thead><tr><th>Veículo</th><th>Linha</th><th>Tempo parado</th><th class="n">Paradas</th><th class="n" data-ajuda="${esc(A.sinal)}">Sem sinal</th></tr></thead><tbody>
      ${rk.map((v, i) => `<tr class="clic" data-fz-veic="${esc(v.linha)}|${esc(v.id_veiculo)}" title="Abrir a linha do tempo do veículo"><td><span class="fraco">${i + 1}.</span> <b class="mono">${esc(v.id_veiculo)}</b><div class="fraco fz-mini fz-corta">${v.operadora ? esc(v.operadora) : "operadora n/d"}</div></td><td>${chipLinha(v.linha)}</td>
        <td><div class="fz-barra"><i style="width:${v.min_parado_viagem / mx * 100}%"></i></div><span class="num">${fzHoras(v.min_parado_viagem)}</span></td>
        <td class="n" ${v.paradas_retencao ? `title="${v.paradas_retencao} com possível retenção (outros ônibus parados perto)"` : ""}>${v.paradas_longas}${v.paradas_retencao ? `<span class="fraco">*</span>` : ""}</td><td class="n">${fzPct(v.sem_sinal_pct)}</td></tr>`).join("")}</tbody></table></div>`
      : `<div class="vazio">Nenhum ônibus com parada longa em viagem na janela</div>`;

    // paradas: mapa e tabela
    const semRet = $("#fz-sem-retencao").checked, ps = this.paradas.filter((p) => !semRet || !p.possivel_retencao);
    $("#fz-mapa-sub").textContent = `${ps.length} paradas`;
    $("#fz-paradas-sub").textContent = `${ps.length} na janela · mais longas primeiro`;
    this.mapa.tracados(S.linhas);
    this.mapa.bolhas(ps.map((p) => ({ lat: p.lat, lon: p.lon, n: p.minutos, cor: p.possivel_retencao ? "#f2a600" : "#dc3c3d",
      html: `<b>${esc(p.id_veiculo)}</b> · linha ${esc(p.linha)}<br>${fmtHora(p.inicio)} a ${fmtHora(p.fim)} · <b>${fzHoras(p.minutos)}</b> parado${p.possivel_retencao ? `<br><span style="color:#8a5a00">Possível retenção: ${p.outros_parados_perto} outros ônibus parados perto</span>` : ""}<br><span class="fraco">clique para a linha do tempo</span>` })));
    $("#fz-paradas").innerHTML = ps.slice(0, 200).map((p) => `<tr class="clic" data-fz-veic="${esc(p.linha)}|${esc(p.id_veiculo)}">
      <td class="mono"><b>${esc(p.id_veiculo)}</b></td><td>${chipLinha(p.linha)}</td><td>${fzOp(p.operadora)}</td>
      <td style="white-space:nowrap">${fmtHora(p.inicio)} a ${fmtHora(p.fim)}</td><td class="n"><b>${fzHoras(p.minutos)}</b></td>
      <td class="n">${p.dist_tracado_m == null ? '<span class="fraco">n/d</span>' : p.dist_tracado_m > r.terminal_m ? `<span class="tag laranja">${fmtNum(p.dist_tracado_m)} m</span>` : `${fmtNum(p.dist_tracado_m)} m`}</td>
      <td>${p.possivel_retencao ? `<span class="tag amarelo" title="${esc(A.retencao)}">possível retenção · ${p.outros_parados_perto} ônibus perto</span>` : '<span class="tag vermelho">sem outros ônibus parados perto</span>'}</td></tr>`).join("")
      || `<tr><td colspan="7" class="vazio">Nenhuma parada longa em viagem na janela</td></tr>`;
  },

  /* ---------- gaveta: linha do tempo do veículo, para auditoria ---------- */
  async abrirVeiculo(linha, id) {
    this.fecharVeiculo(); Dica.esconder();
    const fundo = document.createElement("div"); fundo.className = "gaveta-fundo"; fundo.onclick = () => this.fecharVeiculo();
    const g = document.createElement("aside"); g.className = "gaveta"; g.setAttribute("role", "dialog"); g.setAttribute("aria-label", "Auditoria do veículo " + id);
    document.body.append(fundo, g);
    this._gaveta = [fundo, g];
    this._esc = (ev) => { if (ev.key === "Escape") this.fecharVeiculo(); };
    document.addEventListener("keydown", this._esc);
    g.innerHTML = `<div class="gaveta-cab">${chipLinha(linha)}<h2 class="mono">${esc(id)}</h2><span class="suave">auditoria</span><button class="btn-ic" style="margin-left:auto" id="fz-g-fechar" type="button" aria-label="Fechar">✕</button></div><div class="gaveta-corpo" id="fz-g-corpo"><div class="vazio">…</div></div>`;
    $("#fz-g-fechar").onclick = () => this.fecharVeiculo();
    let d;
    try { d = await API.get(`/api/fiscalizacao/veiculo/${encodeURIComponent(linha)}/${encodeURIComponent(id)}`); }
    catch (e) { $("#fz-g-corpo").innerHTML = `<div class="vazio">${esc(e.message)}</div>`; return; }
    if (!this._gaveta) return;
    const A = this.ajuda(), v = d.veiculo, rs = d.resumo, tl = d.linha_do_tempo;
    const ini = d.janela?.inicio ?? tl[0]?.inicio, fim = d.janela?.fim ?? tl.at(-1)?.fim, dur = Math.max(60, fim - ini);
    const usados = [...new Set(tl.map((s) => s.categoria))];
    $("#fz-g-corpo").innerHTML = `
      <div class="suave" style="margin-bottom:12px">${esc(Dados.linha(linha)?.nome || "")} · ${fzOp(v.operadora)}${v.consorcio ? " · " + esc(v.consorcio) : ""}</div>
      <div class="kpis" style="grid-template-columns:repeat(4,1fr)">
        <div class="kpi" data-ajuda="${esc(A.parado)}"><div class="r">Parado em viagem</div><div class="v num">${fzHoras(rs.min_parado_viagem)}</div><div class="d">${rs.paradas_longas} paradas longas</div></div>
        <div class="kpi" data-ajuda="${esc(A.km)}"><div class="r">Km realizados</div><div class="v num">${fmtNum(d.viagens.filter((x) => x.situacao !== "fragmento").reduce((s, x) => s + (x.km || 0), 0), 1)}</div><div class="d">${d.viagens.filter((x) => x.situacao === "completa").length} viagens completas</div></div>
        <div class="kpi" data-ajuda="${esc(A.sinal)}"><div class="r">Sem sinal</div><div class="v num">${fzPct(rs.sem_sinal_pct)}</div><div class="d">${fzHoras(rs.min_sem_sinal)} de ${fzHoras(rs.min_observados)}</div></div>
        <div class="kpi" data-ajuda="${esc(A.intervalo)}"><div class="r">Alertas</div><div class="v num">${d.eventos.length}</div><div class="d">${d.eventos.filter((e) => ["comboio", "buraco"].includes(e.tipo)).length} de intervalo</div></div>
      </div>
      <div class="secao"><h3>Linha do tempo <span class="fraco" style="text-transform:none;letter-spacing:0;font-weight:400">${fmtHora(ini)} a ${fmtHora(fim)}</span></h3>
        <div class="fz-tl" id="fz-tl">${tl.filter((s) => s.fim > ini && s.inicio < fim).map((s) => { const a = Math.max(s.inicio, ini), b = Math.min(s.fim, fim);
          return `<i class="fz-tl-${s.categoria}" style="left:${(a - ini) / dur * 100}%;width:${(b - a) / dur * 100}%;background:${FZ_CAT[s.categoria]?.cor}" data-ajuda="${esc(`${FZ_CAT[s.categoria]?.rotulo}: ${fmtHora(s.inicio)} a ${fmtHora(s.fim)} (${fzHoras(s.minutos)})`)}"></i>`; }).join("")}</div>
        <div class="fz-tl-eixo fraco"><span>${fmtHora(ini)}</span><span>${fmtHora(ini + dur / 2)}</span><span>${fmtHora(fim)}</span></div>
        <div class="fz-tl-legenda">${usados.map((c) => `<span data-ajuda="${esc(FZ_CAT[c]?.ajuda || FZ_CAT[c]?.rotulo || c)}"><i class="fz-tl-${c}" style="background:${FZ_CAT[c]?.cor}"></i>${esc(FZ_CAT[c]?.rotulo || c)}</span>`).join("")}</div></div>
      <div class="secao"><h3>Trajeto na janela</h3><div class="det-mapa" id="fz-g-mapa"></div>
        <p class="fraco" style="font-size:12px;margin:6px 0 0">Linha do trajeto pela cor do estado. Círculos vermelhos: paradas longas. Círculos azul-escuros: terminais (300 m ao redor não contam).</p></div>
      <div class="secao"><h3>Paradas longas</h3>
        <table class="dados"><thead><tr><th>Horário</th><th class="n">Duração</th><th class="n" data-ajuda="${esc(A.dist)}">Distância do trajeto</th><th>Posição</th></tr></thead>
        <tbody>${d.paradas.map((p) => `<tr><td>${fmtHora(p.inicio)} a ${fmtHora(p.fim)}</td><td class="n"><b>${fzHoras(p.minutos)}</b></td><td class="n">${p.dist_tracado_m == null ? "n/d" : fmtNum(p.dist_tracado_m) + " m"}</td><td class="mono fraco">${p.lat.toFixed(5)}, ${p.lon.toFixed(5)}</td></tr>`).join("") || `<tr><td colspan="4" class="vazio">Nenhuma parada longa</td></tr>`}</tbody></table></div>
      <div class="secao"><h3>Viagens</h3>
        <table class="dados"><thead><tr><th>Horário</th><th>Sentido</th><th>Trajeto</th><th class="n">Km</th><th class="n">km/h</th></tr></thead>
        <tbody>${d.viagens.map((x) => `<tr><td style="white-space:nowrap">${fmtHora(x.inicio)} a ${fmtHora(x.fim)}</td><td>${SENTIDO_ROT[x.sentido] || ""} <span class="fraco">${esc(x.destino || "")}</span> ${x.situacao === "completa" ? '<span class="tag verde">completa</span>' : x.situacao === "fragmento" ? '<span class="tag">fragmento</span>' : '<span class="tag">parcial</span>'}</td><td>${x.inicio_pct}% a ${x.fim_pct}%</td><td class="n">${fmtNum(x.km, 1)}</td><td class="n">${fmtNum(x.velocidade_kmh, 1)}</td></tr>`).join("") || `<tr><td colspan="5" class="vazio">Nenhuma viagem</td></tr>`}</tbody></table></div>
      ${d.eventos.length ? `<div class="secao"><h3>Alertas do veículo</h3>${d.eventos.map((e) => `<div class="fz-evento"><span class="fraco">${fmtHora(e.detectado_em)}</span> ${esc(Dados.tipo(e.tipo).nome)} · <span class="suave">${esc(e.descricao)}</span></div>`).join("")}</div>` : ""}`;
    const corpo = $("#fz-g-corpo");
    corpo.addEventListener("mousemove", (ev) => { const x = ev.target.closest("[data-ajuda]"); x ? Dica.mostrar(ev, esc(x.dataset.ajuda)) : Dica.esconder(); });
    corpo.addEventListener("mouseleave", Dica.esconder);
    const gm = criarMapa($("#fz-g-mapa"));
    this._gm = gm;
    gm.tracados(new Set([linha]));
    const fs = []; let seg = null, antT = null;
    for (const [t, la, lo, c] of d.trilha) {
      const cor = FZ_CAT[c === "parado" ? "andando" : c]?.cor || "#191919";
      if (!seg || seg.properties.cor !== cor || t - antT > 60) {
        const ult = seg && t - antT === 60 ? seg.geometry.coordinates.at(-1) : null;
        seg = { type: "Feature", geometry: { type: "LineString", coordinates: ult ? [ult] : [] }, properties: { cor, w: 3, op: 0.85 } }; fs.push(seg);
      }
      seg.geometry.coordinates.push([lo, la]); antT = t;
    }
    gm.trilho(fs.filter((f) => f.geometry.coordinates.length > 1));
    gm.bolhas([...d.paradas.map((p) => ({ lat: p.lat, lon: p.lon, n: p.minutos, cor: "#dc3c3d", html: `${fmtHora(p.inicio)} a ${fmtHora(p.fim)} · <b>${fzHoras(p.minutos)}</b> parado` })),
      ...d.terminais.map(([lo, la]) => ({ lat: la, lon: lo, n: 1, cor: "#0b4b7f", html: "Terminal (300 m ao redor não contam como parada em viagem)" }))]);
    const cs = d.trilha.map(([, la, lo]) => [lo, la]);
    gm.enquadrar(cs.length ? cs : d.terminais, 30);
  },
  fecharVeiculo() {
    this._gm?.destruir(); this._gm = null;
    (this._gaveta || []).forEach((x) => x.remove()); this._gaveta = null;
    if (this._esc) { document.removeEventListener("keydown", this._esc); this._esc = null; }
  },
};

/* Registro da tela no núcleo sem mexer em nucleo.js: entra em TELAS (rota ?tela=fiscalizacao) e o render passa a
   saber montar e desmontar a Fiscalização; as outras telas seguem pelo render original. */
TELAS.fiscalizacao = "Fiscalização";
(() => {
  const render = Nucleo.render, trocar = Nucleo.trocarLinhas;
  Nucleo.render = function (completo) {
    if (S.tela !== "fiscalizacao") {
      if (this._telaAtual === "fiscalizacao") { Fiscalizacao.desmontar(); this._telaAtual = null; }
      return render.call(this, completo);
    }
    if (!S.mov) return;
    $("#titulo").textContent = TELAS[S.tela];
    $$(".nav a").forEach((a) => a.classList.toggle("ativo", a.dataset.tela === S.tela));
    $("#cont-frota").textContent = Dados.veiculosAgora().filter((v) => v.agora.estado === "em_viagem").length;
    const ab = S.alertas.filter((a) => S.linhas.has(a.linha) && Dados.alertaAberto(a)), c = $("#cont-alertas");
    c.textContent = ab.length;
    c.classList.toggle("alerta", ab.some((a) => nivelDe(a.triagem.prioridade) === "alta"));
    if (completo || this._telaAtual !== "fiscalizacao") {
      [Visao, Frota, Alertas, Cidadao, Crivo].forEach((x) => x.desmontar?.());
      Fiscalizacao.desmontar();
      Fiscalizacao.montar($("#conteudo")); this._telaAtual = "fiscalizacao";
    }
    Fiscalizacao.atualizar();
    this.url();
  };
  Nucleo.trocarLinhas = async function () { Fiscalizacao.desmontar(); return trocar.call(this); };
})();
