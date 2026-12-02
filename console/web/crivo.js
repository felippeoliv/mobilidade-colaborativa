/* Tela Crivo: o motor por dentro. Camadas de dado que entram, regras que decidem (determinísticas e não
   determinísticas), feed GTFS-Realtime que sai, chuva agora e a ontologia que os agentes consultam. */
"use strict";

const NATUREZA = { deterministica: { rotulo: "Determinística", classe: "azul" }, nao_deterministica: { rotulo: "Não determinística", classe: "laranja" } };
const METODO = { regra: "Regra", llm: "Modelo de linguagem", aprendizado: "Aprendizado" };
const SITUACAO_CAMADA = { ativa: ["Ativa", "verde"], carga: ["Carga", "amarelo"], prevista: ["Prevista", ""] };
const NIVEL_CHUVA = (mm) => mm < 0.2 ? ["Sem chuva", ""] : mm < 5 ? ["Fraca", "azul"] : mm <= 25 ? ["Moderada", "amarelo"] : mm <= 50 ? ["Forte", "laranja"] : ["Muito forte", "vermelho"];

const Crivo = {
  dados: null, onto: null, lidoEm: 0, entidade: null,

  montar(el) {
    el.innerHTML = `
      <div class="pilha">
        <div class="kpis" id="k-kpis"></div>
        <div class="grade-visao">
          <section class="cartao"><div class="cartao-cab"><h2>Camadas</h2><span class="sub" id="k-camadas-sub"></span></div>
            <div class="tabela-wrap"><table class="dados"><thead><tr><th>Camada</th><th>Grupo</th><th>Origem</th><th>Cadência</th><th>Latência</th>
              <th>Última leitura</th><th>Situação</th></tr></thead><tbody id="k-camadas"></tbody></table></div></section>
          <section class="cartao"><div class="cartao-cab"><h2>Saídas</h2><span class="sub">padrão aberto</span></div>
            <div class="cartao-corpo" id="k-saidas"></div></section>
        </div>
        <section class="cartao"><div class="cartao-cab"><h2>Regras</h2><span class="sub" id="k-regras-sub"></span>
          <div class="dir legenda-inline"><span><i style="background:var(--acento)"></i>Determinística</span><span><i style="background:#f47230"></i>Não determinística</span></div></div>
          <div class="tabela-wrap"><table class="dados"><thead><tr><th>Etapa</th><th>Regra</th><th>Natureza</th><th>Camadas</th><th>Produto</th>
            <th class="n">Alertas</th><th>Situação</th></tr></thead><tbody id="k-regras"></tbody></table></div></section>
        <div class="grade-visao">
          <section class="cartao"><div class="cartao-cab"><h2>Ontologia</h2><span class="sub" id="k-onto-sub"></span></div>
            <div class="cartao-corpo" id="k-onto"></div></section>
          <section class="cartao"><div class="cartao-cab"><h2>Chuva</h2><span class="sub" id="k-chuva-sub"></span></div>
            <div class="tabela-wrap" style="max-height:420px;overflow-y:auto"><table class="dados"><thead><tr><th>Estação</th><th class="n">15 min</th><th class="n">1 h</th>
              <th class="n">24 h</th><th>Nível</th></tr></thead><tbody id="k-chuva"></tbody></table></div></section>
        </div>
      </div>`;
    el.addEventListener("click", (ev) => {
      const e = ev.target.closest("[data-ent]"); if (!e) return;
      this.entidade = this.entidade === e.dataset.ent ? null : e.dataset.ent; this.desenharOntologia();
    });
    el.addEventListener("mousemove", (ev) => { const d = ev.target.closest("[data-d]"); d ? Dica.mostrar(ev, d.dataset.d) : Dica.esconder(); });
    el.addEventListener("mouseleave", Dica.esconder);
    this.carregar();
  },
  desmontar() {},

  async carregar() {
    try {
      [this.dados, this.onto] = await Promise.all([API.get("/api/crivo"), this.onto || API.get("/api/ontologia")]);
      this.lidoEm = Date.now();
      this.desenhar();
    } catch (e) { $("#k-kpis").innerHTML = `<div class="vazio">Falha no carregamento · ${esc(e.message)}</div>`; }
  },

  atualizar() {
    if (!$("#k-kpis")) return;
    if (this.dados && Date.now() - this.lidoEm > 55000) this.carregar();
    else if (this.dados) this.desenhar();
  },

  desenhar() {
    const d = this.dados; if (!d || !$("#k-kpis")) return;
    const agora = Math.floor(Date.now() / 1000);
    const ha = (t) => t ? (agora - t < 90 ? "agora" : `há ${fmtMin(agora - t)}`) : "n/d";
    const ativas = d.camadas.filter((c) => c.situacao !== "prevista").length;
    const det = d.regras.filter((r) => r.natureza === "deterministica").length, ndet = d.regras.length - det;
    const pico = d.chuva[0], vp = d.feeds["vehicle-positions"], tu = d.feeds["trip-updates"], sa = d.feeds["service-alerts"];
    const kpi = (k) => `<div class="kpi" style="--c:${k.c}"><div class="r"><i></i>${k.r}</div><div class="v num">${k.v}</div><div class="d">${k.d}</div></div>`;
    $("#k-kpis").innerHTML = [
      { r: "Camadas", c: "var(--marca)", v: `${ativas}<span class="fraco" style="font-size:15px"> de ${d.camadas.length}</span>`, d: "em uso · restante prevista" },
      { r: "Regras", c: "var(--acento)", v: fmtNum(d.regras.length), d: `${det} determinísticas · ${ndet} não determinísticas` },
      { r: "Chuva", c: "#257de0", v: pico ? `${fmtNum(pico.mm_h, 1)}<span class="fraco" style="font-size:15px"> mm/h</span>` : "n/d", d: pico ? `${esc(pico.estacao)} · ${ha(pico.lido_em)}` : "sem leitura" },
      { r: "Ônibus no feed", c: "var(--st-viagem)", v: fmtNum(vp.entidades), d: `GTFS-Realtime · dado ${ha(vp.dado_de)}` },
      { r: "Previsões", c: "var(--bom)", v: fmtNum(tu.entidades), d: "viagens com chegada por ponto" },
      { r: "Avisos públicos", c: "var(--serio)", v: fmtNum(sa.entidades), d: "publicados pelo operador" },
    ].map(kpi).join("");

    $("#k-camadas-sub").textContent = `${d.nome} · entrada`;
    $("#k-camadas").innerHTML = d.camadas.map((c) => { const [rot, cl] = SITUACAO_CAMADA[c.situacao] || [c.situacao, ""]; return `<tr>
      <td><b>${esc(c.nome)}</b></td><td>${esc(c.grupo_nome)}</td><td class="suave">${esc(c.origem)}</td><td>${esc(c.cadencia)}</td><td>${esc(c.latencia)}</td>
      <td class="num">${c.situacao === "prevista" ? '<span class="fraco">n/d</span>' : c.ultima ? `${fmtHora(c.ultima)} <span class="fraco">${ha(c.ultima)}</span>` : '<span class="fraco">sem dado</span>'}</td>
      <td><span class="tag ${cl}">${rot}</span></td></tr>`; }).join("");

    const nomeCamada = Object.fromEntries(d.camadas.map((c) => [c.id, c.nome]));
    const tipos = S.meta.catalogo.tipos;
    $("#k-regras-sub").textContent = `${d.nome} · ${d.lema.toLowerCase()}`;
    let etapa = null;
    $("#k-regras").innerHTML = d.regras.map((r) => { const n = NATUREZA[r.natureza], nova = r.etapa !== etapa; etapa = r.etapa; return `<tr${r.situacao === "desligada" ? ' style="opacity:.55"' : ""}>
      <td>${nova ? `<b>${esc(r.etapa_nome)}</b>` : ""}</td>
      <td data-d="${esc(r.descricao)}"><b>${esc(r.nome)}</b><div class="fraco mono" style="font-size:11px">${esc(r.id)}</div></td>
      <td><span class="tag ${n.classe}">${n.rotulo}</span> <span class="fraco" style="font-size:12px">${METODO[r.metodo]}</span></td>
      <td>${r.camadas.map((c) => `<span class="tag">${esc(nomeCamada[c] || c)}</span>`).join(" ")}</td>
      <td class="suave">${r.produz.map((p) => esc(tipos[p]?.nome || { posicao: "Posição", passagem: "Passagem", viagem: "Viagem", embarque: "Embarque", relato: "Relato", triagem: "Triagem" }[p] || p)).join(", ")}</td>
      <td class="n num">${r.alertas == null ? '<span class="fraco">n/a</span>' : fmtNum(r.alertas)}</td>
      <td><span class="tag ${r.situacao === "ativa" ? "verde" : ""}">${r.situacao === "ativa" ? "Ativa" : "Desligada"}</span></td></tr>`; }).join("");

    const kb = (b) => b < 1024 ? `${b} B` : `${fmtNum(b / 1024, 1)} kB`;
    $("#k-saidas").innerHTML = `<div class="mini-tit">GTFS-Realtime · público</div>
      ${Object.values(d.feeds).map((f) => `<div style="display:flex;gap:10px;align-items:center;padding:7px 0;border-bottom:1px dashed var(--fio)">
        <div style="flex:1;min-width:0"><b>${esc(f.nome)}</b><div class="fraco mono" style="font-size:11.5px">${esc(f.url)}</div></div>
        <span class="num">${fmtNum(f.entidades)}</span><span class="fraco num" style="width:62px;text-align:right">${kb(f.bytes)}</span>
        <a class="btn pequeno fantasma" href="${esc(f.url)}?formato=json" target="_blank" rel="noopener">JSON</a></div>`).join("")}
      <div class="fraco" style="font-size:12px;margin-top:6px">Protocol Buffers · atualização a cada minuto · dado ${ha(vp.dado_de)}</div>
      <div class="mini-tit" style="margin-top:16px">Agentes · MCP</div>
      <div style="display:flex;gap:10px;align-items:center;padding:7px 0">
        <div style="flex:1;min-width:0"><b>Ontologia e consulta</b><div class="fraco mono" style="font-size:11.5px">${esc(d.agentes.url)}</div></div>
        <span class="num">${d.agentes.entidades} entidades</span><span class="tag ${d.agentes.mcp ? "verde" : ""}">${d.agentes.mcp ? "Ativa" : "Desligada"}</span></div>
      <div class="fraco" style="font-size:12px">Só leitura · sem dado pessoal · acesso por token</div>
      <div class="mini-tit" style="margin-top:16px">Decisões do operador</div>
      <div style="display:flex;gap:10px;align-items:center;padding:7px 0">
        <div style="flex:1"><b>Recomendação mantida</b></div><span class="num">${d.decisoes.n ? pct(d.decisoes.mantidas / d.decisoes.n) : "n/d"}</span>
        <span class="fraco">meta 85% · ${fmtNum(d.decisoes.n)} decisões</span></div>`;

    const comChuva = d.chuva.filter((c) => c.mm_h >= 0.2 || c.h24 >= 1);
    $("#k-chuva-sub").textContent = pico ? `Alerta Rio · ${d.chuva.length} estações · leitura ${fmtHora(pico.lido_em)}` : "Alerta Rio";
    $("#k-chuva").innerHTML = comChuva.map((c) => { const [rot, cl] = NIVEL_CHUVA(c.mm_h); return `<tr><td>${esc(c.estacao)}</td>
      <td class="n num">${fmtNum(c.m15, 1)}</td><td class="n num">${fmtNum(c.h01, 1)}</td><td class="n num">${fmtNum(c.h24, 1)}</td>
      <td><span class="tag ${cl}">${rot}</span></td></tr>`; }).join("") || `<tr><td colspan="5" class="vazio">${d.chuva.length ? "Sem chuva nas últimas 24 h" : "Sem leitura"}</td></tr>`;
    this.desenharOntologia();
  },

  desenharOntologia() {
    const o = this.onto, el = $("#k-onto"); if (!o || !el) return;
    $("#k-onto-sub").textContent = `${Object.keys(o.entidades).length} entidades · ${o.processos.length} processos`;
    const e = this.entidade && o.entidades[this.entidade];
    el.innerHTML = o.processos.map((p) => `<div style="display:grid;grid-template-columns:118px minmax(0,1fr);gap:10px;padding:6px 0;border-bottom:1px dashed var(--fio)">
        <div data-d="${esc(p.descricao)}"><b>${esc(p.nome)}</b></div>
        <div style="display:flex;flex-wrap:wrap;gap:5px">${p.entidades.map((k) => `<button type="button" class="tag ${k === this.entidade ? "azul" : ""}" data-ent="${k}" style="border:0;cursor:pointer;font:inherit;font-size:11.5px">${esc(o.entidades[k].nome)}</button>`).join("")}</div></div>`).join("")
      + (e ? `<div class="caixa" style="margin-top:12px"><b>${esc(e.nome)}</b> <span class="fraco mono" style="font-size:11.5px">ontologia.${esc(this.entidade)} · chave ${esc(e.chave)}</span>
          <p class="suave" style="margin:5px 0 8px">${esc(e.descricao)}</p>
          ${e.relacoes.length ? `<div class="mini-tit">Relações</div><div style="display:flex;flex-wrap:wrap;gap:5px;margin-bottom:8px">${e.relacoes.map((r) => `<span class="tag" data-ent="${esc(r.alvo)}" style="cursor:pointer" data-d="${esc(r.via)}">${esc(r.verbo)} <b>${esc(o.entidades[r.alvo]?.nome || r.alvo)}</b></span>`).join("")}</div>` : ""}
          <div class="mini-tit">Atributos</div><div class="extraido">${e.colunas.map((c) => `<span>${esc(c.nome)} <i class="fraco" style="font-style:normal">${esc(c.tipo)}</i></span>`).join("")}</div></div>`
        : `<div class="fraco" style="font-size:12px;margin-top:10px">Entidade · atributos e relações</div>`);
  },
};
