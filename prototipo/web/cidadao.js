/* Tela Cidadão: análise dos feedbacks do WhatsApp (check-in a bordo, atraso pelo GPS, não parou, abandono).
   Percepção a bordo, pontos críticos, temas, linhas, ônibus mais citados, participação e relatos livres. */
"use strict";

const TIPO_FB = { checkin: { rotulo: "Check-in a bordo", cor: "#257de0" }, atraso: { rotulo: "Atraso (GPS)", cor: "#f47230" },
  nao_parou: { rotulo: "Não parou", cor: "#00b894" }, abandono: { rotulo: "Abandono", cor: "#f2a600" } };
const ESCALAS = {
  lotacao: { rotulo: "Lotação", ordem: ["vazio", "tranquilo", "cheio", "lotado"], ruim: ["cheio", "lotado"], nomes: { vazio: "Vazio", tranquilo: "Tranquilo", cheio: "Cheio", lotado: "Lotado" } },
  seguranca: { rotulo: "Sensação de segurança", ordem: ["alto", "medio", "baixo"], ruim: ["baixo"], nomes: { alto: "Alta", medio: "Média", baixo: "Baixa" } },
  ar_condicionado: { rotulo: "Ar-condicionado", ordem: ["funcionando", "fraco", "quebrado", "sem"], ruim: ["fraco", "quebrado", "sem"], nomes: { funcionando: "Funcionando", fraco: "Fraco", quebrado: "Quebrado", sem: "Sem ar" } },
};
const TAG_ROT = { superlotacao: "Superlotação", ar_condicionado: "Ar-condicionado", direcao_perigosa: "Direção perigosa", inseguranca: "Insegurança",
  sujeira: "Sujeira", motorista_cordial: "Motorista cordial", demora: "Demora" };

const Cidadao = {
  tipo: "todos", soQualificados: false,

  montar(el) {
    el.innerHTML = `
      <div class="pilha">
        <div class="cartao" style="padding:10px 14px"><div class="barra-filtros">
          <span class="rotulo-filtro">Tipo</span><div class="seg" id="c-tipo"><button type="button" data-t="todos">Todos</button>${Object.entries(TIPO_FB).map(([k, t]) => `<button type="button" data-t="${k}">${t.rotulo}</button>`).join("")}</div>
          <label><input type="checkbox" id="c-qual" ${this.soQualificados ? "checked" : ""}>Só qualificados</label>
          <span class="fraco" style="margin-left:auto;font-size:12px" id="c-fonte"></span></div></div>
        <div class="kpis" id="c-kpis"></div>
        <div class="grade-visao">
          <section class="cartao"><div class="cartao-cab"><h2>Pontos críticos</h2><span class="sub">atraso, não parou e abandono por ponto</span>
            <div class="dir legenda-inline">${["atraso", "nao_parou", "abandono"].map((k) => `<span><i style="background:${TIPO_FB[k].cor};border-radius:50%"></i>${TIPO_FB[k].rotulo}</span>`).join("")}</div></div>
            <div class="mapa-wrap" style="height:380px"><div class="mapa" id="c-mapa"></div></div></section>
          <section class="cartao"><div class="cartao-cab"><h2>Ranking de pontos</h2></div>
            <div class="tabela-wrap" style="max-height:380px;overflow-y:auto"><table class="dados"><thead><tr><th>Ponto</th><th class="n">Atraso</th><th class="n">Não parou</th><th class="n">Abandono</th><th class="n">Total</th></tr></thead><tbody id="c-pontos"></tbody></table></div></section>
        </div>
        <div class="grade-3">
          <section class="cartao"><div class="cartao-cab"><h2>Percepção a bordo</h2><span class="sub">check-ins</span></div><div class="cartao-corpo" id="c-percepcao"></div></section>
          <section class="cartao"><div class="cartao-cab"><h2>Temas</h2><span class="sub">tags dos relatos</span></div><div class="cartao-corpo" id="c-temas"></div></section>
          <section class="cartao"><div class="cartao-cab"><h2>Relatos por horário</h2><span class="sub">faixas de 10 min</span></div><div class="cartao-corpo" id="c-horario"></div></section>
        </div>
        <section class="cartao"><div class="cartao-cab"><h2>Por linha</h2></div>
          <div class="tabela-wrap"><table class="dados"><thead><tr><th>Linha</th><th class="n">Relatos</th><th class="n">Check-ins</th><th class="n">Cheio ou lotado</th>
            <th class="n">Ar com problema</th><th class="n">Segurança baixa</th><th class="n">Não parou</th><th class="n">Abandonos</th><th class="n">Atraso médio</th></tr></thead><tbody id="c-linhas"></tbody></table></div></section>
        <div class="grade-visao">
          <section class="cartao"><div class="cartao-cab"><h2>Ônibus mais citados</h2></div>
            <div class="tabela-wrap"><table class="dados"><thead><tr><th>Ônibus</th><th>Linha</th><th class="n">Relatos</th><th>Lotação</th><th>Ar</th><th>Temas</th></tr></thead><tbody id="c-onibus"></tbody></table></div></section>
          <section class="cartao"><div class="cartao-cab"><h2>Participação</h2><span class="sub">cidadãos e pontos distribuídos</span></div><div class="cartao-corpo" id="c-part"></div></section>
        </div>
        <section class="cartao"><div class="cartao-cab"><h2>Relatos livres</h2><span class="sub" id="c-livres-sub"></span></div><div id="c-livres" class="livres"></div></section>
      </div>`;
    $("#c-tipo").onclick = (ev) => { const b = ev.target.closest("[data-t]"); if (b) { this.tipo = b.dataset.t; this.atualizar(); } };
    $("#c-qual").onchange = (ev) => { this.soQualificados = ev.target.checked; this.atualizar(); };
    this.mapa = criarMapa($("#c-mapa"));
    this.mapa.enquadrarLinhas(S.linhas);
    el.addEventListener("mousemove", (ev) => { const d = ev.target.closest("[data-d]"); d ? Dica.mostrar(ev, d.dataset.d) : Dica.esconder(); });
    el.addEventListener("mouseleave", Dica.esconder);
    el.addEventListener("click", (ev) => {
      const v = ev.target.closest("[data-veic]"); if (v) { const [l, id] = v.dataset.veic.split("|"); if (S.mov.veiculos.some((x) => x.linha === l && x.id === id)) Frota.abrirVeiculo(l, id); }
      const p = ev.target.closest("[data-ponto]"); if (p) { const f = this._pontos?.get(p.dataset.ponto); if (f?.lat != null) this.mapa.enquadrar([[f.lon, f.lat]], 120); }
    });
  },
  desmontar() { this.mapa?.destruir(); this.mapa = null; },

  base() {
    return (S.feedbacks || []).filter((f) => (S.semSelecao || S.linhas.has(f.linha)) && (!this.soQualificados || f.qualificado));
  },

  atualizar() {
    if (!this.mapa) return;
    $$("#c-tipo button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.t === this.tipo));
    const todos = this.base(), xs = todos.filter((f) => this.tipo === "todos" || f.tipo === this.tipo);
    const ck = todos.filter((f) => f.tipo === "checkin"), n = (t) => todos.filter((f) => f.tipo === t).length;
    const at = todos.filter((f) => f.tipo === "atraso" && f.atraso_min != null);
    const parte = (arr, campo, ruins) => { const c = arr.filter((f) => f[campo]); return c.length ? c.filter((f) => ruins.includes(f[campo])).length / c.length : null; };
    const contatos = new Map(); todos.forEach((f) => f.contato && contatos.set(f.contato, (contatos.get(f.contato) || 0) + 1));
    const origens = [...new Set(todos.map((f) => f.origem))];
    const real = todos.filter((f) => f.origem === "whatsapp").length;
    $("#c-fonte").textContent = `WhatsApp ${fmtNum(real)} · simulados ${fmtNum(todos.length - real)}`;
    const kpi = (r, c, v, d) => `<div class="kpi" style="--c:${c}"><div class="r"><i></i>${r}</div><div class="v num">${v}</div><div class="d">${d}</div></div>`;
    const qual = todos.filter((f) => f.qualificado).length;
    $("#c-kpis").innerHTML = [
      kpi("Relatos", "var(--marca)", fmtNum(todos.length), `${todos.length ? pct(qual / todos.length) : "n/d"} qualificados`),
      kpi("Check-ins a bordo", TIPO_FB.checkin.cor, fmtNum(ck.length), `cheio ou lotado · ${parte(ck, "lotacao", ESCALAS.lotacao.ruim) != null ? pct(parte(ck, "lotacao", ESCALAS.lotacao.ruim)) : "n/d"}`),
      kpi("Ar com problema", "var(--serio)", parte(ck, "ar_condicionado", ESCALAS.ar_condicionado.ruim) != null ? pct(parte(ck, "ar_condicionado", ESCALAS.ar_condicionado.ruim)) : "n/d", "dos check-ins"),
      kpi("Abandonos", TIPO_FB.abandono.cor, fmtNum(n("abandono")), "desistência no ponto"),
      kpi("Não parou", TIPO_FB.nao_parou.cor, fmtNum(n("nao_parou")), "ônibus sem parada"),
      kpi("Atraso médio", TIPO_FB.atraso.cor, at.length ? `${fmtNum(at.reduce((s, f) => s + f.atraso_min, 0) / at.length, 1)} min` : "n/d", `${at.length} registros do GPS`),
      kpi("Cidadãos", "var(--bom)", fmtNum(contatos.size), `${[...contatos.values()].filter((k) => k > 1).length} recorrentes`),
    ].join("");

    // pontos críticos (mapa e ranking)
    const pts = new Map();
    for (const f of todos) {
      if (!["atraso", "nao_parou", "abandono"].includes(f.tipo) || !f.ponto_id) continue;
      const p = pts.get(f.ponto_id) || { id: f.ponto_id, nome: f.ponto_nome, lat: f.lat, lon: f.lon, linhas: new Set(), atraso: 0, nao_parou: 0, abandono: 0 };
      p[f.tipo]++; p.linhas.add(f.linha); pts.set(f.ponto_id, p);
    }
    this._pontos = pts;
    const tot = (p) => p.atraso + p.nao_parou + p.abandono;
    const ranking = [...pts.values()].filter((p) => this.tipo === "todos" || this.tipo === "checkin" || p[this.tipo]).sort((a, b) => tot(b) - tot(a));
    this.mapa.tracados(S.semSelecao ? new Set(S.meta.linhas.map((l) => l.linha)) : S.linhas);
    this.mapa.bolhas(ranking.filter((p) => p.lat != null).map((p) => {
      const dom = ["atraso", "nao_parou", "abandono"].sort((a, b) => p[b] - p[a])[0];
      return { lat: p.lat, lon: p.lon, n: this.tipo === "todos" || this.tipo === "checkin" ? tot(p) : p[this.tipo], cor: TIPO_FB[this.tipo !== "todos" && this.tipo !== "checkin" ? this.tipo : dom].cor,
        html: `<b>${esc(p.nome)}</b><br>Atraso ${p.atraso} · não parou ${p.nao_parou} · abandono ${p.abandono}<br>Linhas ${[...p.linhas].join(", ")}` };
    }));
    $("#c-pontos").innerHTML = ranking.slice(0, 40).map((p) => `<tr class="clic" data-ponto="${esc(p.id)}"><td><div>${esc(p.nome)}</div><div class="fraco" style="font-size:11.5px">${[...p.linhas].map((l) => Dados.linha(l) ? chipLinha(l) : `<span class="tag">${esc(l)}</span>`).join(" ")}</div></td>
      <td class="n">${p.atraso || '<span class="fraco">0</span>'}</td><td class="n">${p.nao_parou || '<span class="fraco">0</span>'}</td><td class="n">${p.abandono || '<span class="fraco">0</span>'}</td><td class="n"><b>${tot(p)}</b></td></tr>`).join("")
      || `<tr><td colspan="5" class="vazio">Nenhum ponto</td></tr>`;

    // percepção a bordo
    $("#c-percepcao").innerHTML = Object.entries(ESCALAS).map(([campo, e]) => {
      const c = ck.filter((f) => f[campo]), mx = Math.max(1, ...e.ordem.map((k) => c.filter((f) => f[campo] === k).length));
      return `<div class="mini-tit" style="margin-top:6px">${e.rotulo} <span class="fraco">· ${c.length}</span></div>` + e.ordem.map((k) => {
        const q = c.filter((f) => f[campo] === k).length;
        return `<div class="barra-lin"><span class="rot">${e.nomes[k]}</span><div class="trilha-b"><i style="width:${q / mx * 100}%;background:${e.ruim.includes(k) ? "var(--serio)" : "var(--marca)"}" data-d="${e.rotulo} · ${e.nomes[k]}: ${q} (${c.length ? pct(q / c.length) : "0%"})"></i></div><span class="val num">${c.length ? pct(q / c.length) : "0%"}</span></div>`;
      }).join("");
    }).join("");

    // temas
    const tags = new Map(); xs.forEach((f) => (f.tags || []).forEach((t) => tags.set(t, (tags.get(t) || 0) + 1)));
    const mxT = Math.max(1, ...tags.values());
    $("#c-temas").innerHTML = [...tags].sort((a, b) => b[1] - a[1]).map(([t, k]) => `<div class="barra-lin"><span class="rot">${esc(TAG_ROT[t] || t)}</span><div class="trilha-b"><i style="width:${k / mxT * 100}%;background:${t === "motorista_cordial" ? "var(--bom)" : "var(--marca)"}" data-d="${esc(TAG_ROT[t] || t)}: ${k}"></i></div><span class="val num">${k}</span></div>`).join("") || '<div class="fraco">Sem temas</div>';

    // por horário do dia (todas as datas juntas), barras empilhadas por tipo em faixas de 10 min
    const hdia = (ts) => { const d = new Date(new Date(ts * 1000).toLocaleString("en-US", { timeZone: "America/Sao_Paulo" })); return Math.floor((d.getHours() * 60 + d.getMinutes()) / 10) * 10; };
    const janela = xs;
    if (janela.length) {
      const ms = janela.map((f) => hdia(f.ts)), m0 = Math.min(...ms), m1 = Math.max(...ms);
      const faixas = []; for (let m = m0; m <= m1; m += 10) faixas.push(m);
      const cont = faixas.map((m) => Object.fromEntries(Object.keys(TIPO_FB).map((k) => [k, janela.filter((f, i) => f.tipo === k && ms[i] === m).length])));
      const hm = (m) => `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
      const mxH = Math.max(1, ...cont.map((c) => Object.values(c).reduce((s, x) => s + x, 0)));
      $("#c-horario").innerHTML = `<div class="colunas">${faixas.map((t, i) => `<div class="coluna" data-d="<b>${hm(t)}</b><br>${Object.entries(cont[i]).filter(([, k]) => k).map(([k, q]) => `${TIPO_FB[k].rotulo}: ${q}`).join("<br>") || "sem relatos"}">
          ${Object.keys(TIPO_FB).map((k) => cont[i][k] ? `<i style="height:${cont[i][k] / mxH * 100}%;background:${TIPO_FB[k].cor}"></i>` : "").join("")}</div>`).join("")}</div>
        <div class="fraco" style="display:flex;justify-content:space-between;font-size:11px;margin-top:4px"><span>${hm(m0)}</span><span>${hm(m1 + 10)}</span></div>
        <div class="legenda-inline" style="margin-top:8px">${Object.values(TIPO_FB).map((t) => `<span><i style="background:${t.cor}"></i>${t.rotulo}</span>`).join("")}</div>`;
    } else $("#c-horario").innerHTML = '<div class="fraco">Sem relatos</div>';

    // por linha
    const linhas = [...new Set(todos.map((f) => f.linha))].sort();
    $("#c-linhas").innerHTML = linhas.map((l) => {
      const lf = todos.filter((f) => f.linha === l), lc = lf.filter((f) => f.tipo === "checkin"), la = lf.filter((f) => f.tipo === "atraso" && f.atraso_min != null);
      const p = (campo, ruins) => { const v = parte(lc, campo, ruins); return v == null ? '<span class="fraco">n/d</span>' : `<span class="${v >= 0.4 ? "prazo estourado" : ""}">${pct(v)}</span>`; };
      return `<tr><td>${Dados.linha(l) ? chipLinha(l) + " " + esc(Dados.linha(l).nome) : `<span class="tag">${esc(l)}</span> <span class="fraco">fora da base de frota</span>`}</td>
        <td class="n">${lf.length}</td><td class="n">${lc.length}</td><td class="n">${p("lotacao", ESCALAS.lotacao.ruim)}</td><td class="n">${p("ar_condicionado", ESCALAS.ar_condicionado.ruim)}</td>
        <td class="n">${p("seguranca", ESCALAS.seguranca.ruim)}</td><td class="n">${lf.filter((f) => f.tipo === "nao_parou").length}</td><td class="n">${lf.filter((f) => f.tipo === "abandono").length}</td>
        <td class="n">${la.length ? fmtNum(la.reduce((s, f) => s + f.atraso_min, 0) / la.length, 1) + " min" : '<span class="fraco">n/d</span>'}</td></tr>`;
    }).join("") || `<tr><td colspan="9" class="vazio">Nenhum relato</td></tr>`;

    // ônibus mais citados
    const bus = new Map();
    for (const f of xs) { if (!f.onibus) continue; const k = f.linha + "|" + f.onibus; const b = bus.get(k) || { linha: f.linha, id: f.onibus, n: 0, lot: [], ar: [], tags: new Map() }; b.n++;
      if (f.lotacao) b.lot.push(f.lotacao); if (f.ar_condicionado) b.ar.push(f.ar_condicionado); (f.tags || []).forEach((t) => b.tags.set(t, (b.tags.get(t) || 0) + 1)); bus.set(k, b); }
    const moda = (a) => a.length ? [...a.reduce((m, x) => m.set(x, (m.get(x) || 0) + 1), new Map())].sort((x, y) => y[1] - x[1])[0][0] : null;
    $("#c-onibus").innerHTML = [...bus.values()].sort((a, b) => b.n - a.n).slice(0, 12).map((b) => {
      const ar = moda(b.ar), lot = moda(b.lot);
      return `<tr class="clic" data-veic="${esc(b.linha)}|${esc(b.id)}"><td class="mono"><b>${esc(b.id)}</b></td><td>${Dados.linha(b.linha) ? chipLinha(b.linha) : esc(b.linha)}</td><td class="n">${b.n}</td>
        <td>${lot ? `<span class="tag ${ESCALAS.lotacao.ruim.includes(lot) ? "laranja" : ""}">${ESCALAS.lotacao.nomes[lot]}</span>` : '<span class="fraco">·</span>'}</td>
        <td>${ar ? `<span class="tag ${ESCALAS.ar_condicionado.ruim.includes(ar) ? "vermelho" : "verde"}">${ESCALAS.ar_condicionado.nomes[ar]}</span>` : '<span class="fraco">·</span>'}</td>
        <td>${[...b.tags].sort((x, y) => y[1] - x[1]).slice(0, 2).map(([t]) => `<span class="tag">${esc(TAG_ROT[t] || t)}</span>`).join(" ")}</td></tr>`;
    }).join("") || `<tr><td colspan="6" class="vazio">Nenhum ônibus</td></tr>`;

    // participação
    const pontosDist = todos.reduce((s, f) => s + (f.pontos || 0), 0), top = [...contatos].sort((a, b) => b[1] - a[1]).slice(0, 6);
    const confMed = todos.length ? todos.reduce((s, f) => s + (f.confianca || 0), 0) / todos.length : 0;
    const locConf = ck.length ? ck.filter((f) => f.localizacao_confirmada).length / ck.length : 0;
    $("#c-part").innerHTML = `<div class="kpis" style="grid-template-columns:repeat(3,1fr);margin-bottom:12px">
        <div class="kpi"><div class="r">Pontos distribuídos</div><div class="v num">${fmtNum(pontosDist)}</div></div>
        <div class="kpi"><div class="r">Confiança média</div><div class="v num">${pct(confMed)}</div></div>
        <div class="kpi"><div class="r">Localização confirmada</div><div class="v num">${pct(locConf)}</div><div class="d">dos check-ins</div></div></div>
      <div class="mini-tit">Mais ativos</div>${top.map(([c, k]) => { const pf = todos.filter((f) => f.contato === c); return `<div class="barra-lin"><span class="rot mono">${esc(c)}</span><div class="trilha-b"><i style="width:${k / (top[0]?.[1] || 1) * 100}%;background:var(--marca)" data-d="${k} relatos · ${pf.reduce((s, f) => s + (f.pontos || 0), 0)} pontos"></i></div><span class="val num">${k}</span></div>`; }).join("") || '<div class="fraco">Sem identificação de contato no payload</div>'}`;

    // relatos livres
    const livres = xs.filter((f) => f.relato_livre).sort((a, b) => b.ts - a.ts);
    $("#c-livres-sub").textContent = `${livres.length} com texto · interpretação IA pendente`;
    $("#c-livres").innerHTML = livres.slice(0, 30).map((f) => `<div class="livre">
      <div class="livre-top"><span class="tag" style="background:${TIPO_FB[f.tipo].cor}1f;color:#1d2a3a">${TIPO_FB[f.tipo].rotulo}</span>${Dados.linha(f.linha) ? chipLinha(f.linha) : `<span class="tag">${esc(f.linha)}</span>`}
        <span class="mono fraco">${esc(f.onibus || "")}</span><span class="fraco">${esc(f.ponto_nome || "")}</span><span class="fraco" style="margin-left:auto">${fmtData(f.ts)} ${fmtHora(f.ts)}</span></div>
      <div class="livre-txt">“${esc(f.relato_livre)}”</div>
      <div class="tags">${(f.tags || []).map((t) => `<span class="tag">${esc(TAG_ROT[t] || t)}</span>`).join("")}${f.lotacao ? `<span class="tag">Lotação · ${ESCALAS.lotacao.nomes[f.lotacao] || f.lotacao}</span>` : ""}${f.ar_condicionado ? `<span class="tag">Ar · ${ESCALAS.ar_condicionado.nomes[f.ar_condicionado] || f.ar_condicionado}</span>` : ""}
        <span class="tag ${f.qualificado ? "verde" : ""}">${f.qualificado ? "Qualificado" : "Não qualificado"} · ${pct(f.confianca)}</span></div></div>`).join("") || `<div class="vazio">Nenhum relato livre</div>`;
  },
};
