/* Tela "Onde o dinheiro vaza": para a Secretaria, quanto do serviço pago o GPS mostra como não conforme, em reais,
   por linha, separando ruído do detector de perda operacional. Dados de /api/vazamento (backend/vazamento.py, onde
   estão as regras). O backend devolve km e minutos; o valor em reais é calculado aqui com os parâmetros editáveis. */
"use strict";

const VZ_CONF = {
  alta: { rotulo: "Confiança alta", cls: "alta" },
  media: { rotulo: "Confiança média", cls: "media" },
  baixa: { rotulo: "Confiança baixa", cls: "baixa" },
};
const VZ_PRESETS = [
  { v: 9.94, rotulo: "R$ 9,94 · Sistema Rio", ajuda: "Tarifa de remuneração da concessão Sistema Rio, GTU lote A2, agosto de 2026." },
  { v: 6.42, rotulo: "R$ 6,42 · MobiRio/BRT", ajuda: "Valor por km da MobiRio/BRT, junho de 2026 (relatório SUBTT 055/2026)." },
];
const vzR = (x) => "R$ " + fmtNum(Math.round(x || 0));
const vzKm = (x) => fmtNum(Math.round(x || 0)) + " km";
const vzH = (min) => { const h = (min || 0) / 60; return h < 10 ? fmtNum(h, 1) + " h" : fmtNum(Math.round(h)) + " h"; };
const vzPill = (c) => `<span class="vz-pill ${VZ_CONF[c].cls}">${VZ_CONF[c].rotulo}</span>`;
const vzNum = (s) => { const n = parseFloat(String(s).replace(/\./g, "").replace(",", ".")); return isFinite(n) && n >= 0 ? n : null; };

const Vazamento = {
  dados: null, periodo: "10d",
  par: { rkm: 9.94, rh: 50 },

  montar(el) {
    this.el = el;
    document.body.classList.add("tela-vz");
    try { Object.assign(this.par, JSON.parse(localStorage.getItem("vz_par") || "{}")); } catch { /* padrão */ }
    const u = new URLSearchParams(location.search);
    if (["10d", "limpo"].includes(u.get("periodo"))) this.periodo = u.get("periodo");
    el.innerHTML = `
      <div class="vz">
        <section class="vz-topo">
          <div>
            <h2 class="vz-tit">Onde o dinheiro vaza</h2>
            <p class="vz-lead">Quanto do serviço de ônibus pago por quilômetro o GPS mostra que não foi prestado como deveria. São estimativas para verificar, não multa nem apuração oficial.</p>
          </div>
          <div class="vz-controles">
            <div class="vz-campo"><span>Período</span>
              <div class="seg" id="vz-periodo">
                <button type="button" data-v="10d">10 dias (29/11 a 08/12)</button><button type="button" data-v="limpo">Só 07 e 08/12</button></div></div>
            <div class="vz-campo"><span>Valor pago por km</span>
              <div class="vz-param"><span class="vz-rs">R$</span><input id="vz-rkm" inputmode="decimal" aria-label="Reais por km"><span class="fraco">/km</span></div>
              <div class="vz-presets" id="vz-presets">${VZ_PRESETS.map((p) => `<button type="button" class="vz-preset" data-v="${p.v}" title="${esc(p.ajuda)}">${esc(p.rotulo)}</button>`).join("")}</div></div>
            <div class="vz-campo"><span>Custo de uma hora de ônibus parado <b class="vz-suposto">suposição</b></span>
              <div class="vz-param"><span class="vz-rs">R$</span><input id="vz-rh" inputmode="decimal" aria-label="Reais por hora"><span class="fraco">/hora</span></div>
              <div class="vz-mini fraco">motorista e diesel ligado; ajuste se tiver o número da operadora</div></div>
          </div>
        </section>
        <div id="vz-corpo"><div class="vazio">Calculando os 10 dias de GPS…</div></div>
      </div>`;
    $("#vz-rkm").value = fmtNum(this.par.rkm, 2);
    $("#vz-rh").value = fmtNum(this.par.rh, 0);
    $("#vz-periodo").onclick = (ev) => { const b = ev.target.closest("[data-v]"); if (b && b.dataset.v !== this.periodo) { this.periodo = b.dataset.v; this.carregar(); } };
    $("#vz-presets").onclick = (ev) => { const b = ev.target.closest("[data-v]"); if (!b) return; this.par.rkm = +b.dataset.v; $("#vz-rkm").value = fmtNum(this.par.rkm, 2); this.salvar(); };
    for (const [id, k] of [["#vz-rkm", "rkm"], ["#vz-rh", "rh"]]) {
      $(id).oninput = (ev) => { const n = vzNum(ev.target.value); if (n != null) { this.par[k] = n; this.salvar(false); } };
      $(id).onchange = (ev) => { ev.target.value = fmtNum(this.par[k], k === "rkm" ? 2 : 0); };
    }
    this.carregar();
  },
  desmontar() { document.body.classList.remove("tela-vz"); this.el = null; this.dados = null; },
  salvar() { localStorage.setItem("vz_par", JSON.stringify(this.par)); this.desenhar(); },

  async carregar() {
    $$("#vz-periodo button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.v === this.periodo));
    const u = new URL(location.href); u.searchParams.set("periodo", this.periodo); history.replaceState(null, "", u);
    if (this.dados) $("#vz-corpo").classList.add("vz-carregando");
    try {
      const d = await API.get("/api/vazamento?periodo=" + this.periodo);
      if (!this.el) return;
      this.dados = d; $("#vz-corpo").classList.remove("vz-carregando"); this.desenhar();
    } catch (e) { if (this.el) $("#vz-corpo").innerHTML = `<div class="vazio">Falha no carregamento · ${esc(e.message)}</div>`; }
  },

  /* Separa cada linha em: defensável (confiança média), a verificar (baixa) e ruído do detector (fora da conta). */
  contas(l) {
    const c = l.confianca, R = this.par.rkm, H = this.par.rh;
    const encDef = c.encurtadas_novo === "media" ? l.encurtadas.novo : { viagens: 0, km_planejado: 0, km_gps: 0 };
    const encVer = { viagens: l.encurtadas.antigo.viagens + l.retornos.novo.viagens + l.retornos.antigo.viagens + (c.encurtadas_novo === "media" ? 0 : l.encurtadas.novo.viagens),
      km_planejado: l.encurtadas.antigo.km_planejado + l.retornos.novo.km_planejado + l.retornos.antigo.km_planejado + (c.encurtadas_novo === "media" ? 0 : l.encurtadas.novo.km_planejado) };
    const foraDef = c.fora_itinerario_novo === "media" ? l.fora_itinerario_km.novo : 0;
    const foraVer = c.fora_itinerario_novo === "media" ? 0 : l.fora_itinerario_km.novo;      // antes de 06/12 é ruído (campo de traçado vazio)
    const comb = { episodios: l.comboio.novo.episodios + l.comboio.antigo.episodios, km: l.comboio.novo.km + l.comboio.antigo.km };
    const parMin = l.parado.isolada.minutos, parVer = l.parado.recorrente.minutos;
    const ruidoKm = Object.values(l.ruido).reduce((s, x) => s + x.km, 0) + l.fora_itinerario_km.antigo;
    const ruidoV = Object.values(l.ruido).reduce((s, x) => s + x.viagens, 0);
    const brutoKm = Object.values(l.ruido).reduce((s, x) => s + x.km, 0) + l.encurtadas.novo.km_gps + l.encurtadas.antigo.km_gps + l.retornos.novo.km_gps + l.retornos.antigo.km_gps
      + l.quase_completas.km_gps + l.fora_itinerario_km.novo + l.fora_itinerario_km.antigo + comb.km;
    const r1 = (encDef.km_planejado + foraDef) * R, r2 = comb.km * R, r3 = parMin / 60 * H;
    return { encDef, encVer, foraDef, foraVer, comb, parMin, parVer, ruidoKm, ruidoV, brutoKm,
      r1, r2, r3, def: r1 + r2 + r3, ver: (encVer.km_planejado + foraVer) * R + parVer / 60 * H, bruto: brutoKm * R + (parMin + parVer + l.parado.terminal.minutos) / 60 * H };
  },

  desenhar() {
    const d = this.dados; if (!d || !this.el) return;
    const ls = d.linhas.map((l) => ({ ...l, k: this.contas(l) }));
    const soma = (f) => ls.reduce((s, l) => s + f(l.k), 0);
    const tot = { def: soma((k) => k.def), ver: soma((k) => k.ver), bruto: soma((k) => k.bruto), r1: soma((k) => k.r1), r2: soma((k) => k.r2), r3: soma((k) => k.r3),
      encV: soma((k) => k.encDef.viagens), encKm: soma((k) => k.encDef.km_planejado), foraKm: soma((k) => k.foraDef), combKm: soma((k) => k.comb.km),
      combEp: soma((k) => k.comb.episodios), parMin: soma((k) => k.parMin), parVer: soma((k) => k.parVer), encVerV: soma((k) => k.encVer.viagens),
      encVerKm: soma((k) => k.encVer.km_planejado), foraVer: soma((k) => k.foraVer), ruidoKm: soma((k) => k.ruidoKm), brutoKm: soma((k) => k.brutoKm) };
    const H = this.par.rh, t = d.total;
    const pctRuido = tot.brutoKm ? Math.round(100 * tot.ruidoKm / tot.brutoKm) : 0;
    const stAntes = t.posicoes.total - t.posicoes.novo ? Math.round(100 * (t.posicoes.sem_tracado - t.posicoes.sem_tracado_novo) / (t.posicoes.total - t.posicoes.novo)) : null;
    const stDepois = t.posicoes.novo ? Math.round(100 * t.posicoes.sem_tracado_novo / t.posicoes.novo) : null;
    const jae = d.jae.filter((j) => j.embarques_km != null).sort((a, b) => a.embarques_km - b.embarques_km);
    const top = d.paradas_top.slice(0, 6);

    $("#vz-corpo").innerHTML = `
      <section class="vz-resumo">
        <div class="vz-res-def">
          <div class="vz-rot">Valor que dá para defender</div>
          <div class="vz-grande">${vzR(tot.def)}</div>
          <div class="vz-sub">${esc(d.periodo.rotulo)} · ${ls.length} linhas · ${vzPill("media")}</div>
          <p>Soma dos três vazamentos abaixo com confiança média. É o número que pode ser mostrado, com o método ao lado.</p>
        </div>
        <div class="vz-res-out">
          <div class="vz-res-lin"><span class="vz-rot">A verificar antes de usar</span><b>${vzR(tot.ver)}</b>${vzPill("baixa")}</div>
          <p class="vz-mini">Viagens do período com o detector antigo, possíveis retornos antecipados, trajetos que o GTFS carregado não tem e locais onde vários ônibus param todo dia (provável pátio).</p>
          <div class="vz-res-lin vz-riscado"><span class="vz-rot">Número cru do detector, sem limpeza</span><b>${vzR(tot.bruto)}</b><span class="vz-pill nao">Não usar</span></div>
          <p class="vz-mini">${pctRuido}% dos km que o detector cru marcaria são defeito do próprio dado (veja "O que é ruído"). Mostrar esse número seria exagero.</p>
        </div>
      </section>

      <div class="vz-itens">
        ${this.item(1, "Viagens que não chegaram ao fim e km fora do trajeto", tot.r1, "media",
          `${fmtNum(tot.encV)} viagens largadas no meio do caminho, com GPS bom, que somam ${vzKm(tot.encKm)} planejados, e ${vzKm(tot.foraKm)} rodados longe do trajeto, fora da garagem.`,
          "Pela regra do subsídio, nada disso deveria ser pago. O valor é o que sairia do caixa se essas viagens fossem aceitas ou se o pagamento usasse o km informado pela operadora.",
          "Glosar e auditar: conferir se essas viagens entraram no km pago da quinzena e exigir que o km informado bata com o GPS.")}
        ${this.item(2, "Ônibus colados um no outro (comboio)", tot.r2, "media",
          `${fmtNum(tot.combEp)} vezes dois ônibus da mesma linha andaram juntos, por ${vzKm(tot.combKm)} no total.`,
          "O km é pago, mas o passageiro não ganha nada com o segundo ônibus: logo depois fica um buraco grande no ponto.",
          "Ajustar o despacho: cobrar saída regular do terminal nas linhas com mais comboio e medir de novo em 15 dias.")}
        ${this.item(3, "Ônibus parado fora da garagem e do terminal", tot.r3, "media",
          `${vzH(tot.parMin)} de ônibus parados 10 minutos ou mais, longe da garagem e das pontas da linha, de dia.`,
          `Motorista e veículo pagos sem levar ninguém. Valor com o custo suposto de ${vzR(H)} por hora.`,
          "Fiscalizar a parada: mandar agente aos locais da lista abaixo e verificar se é ponto de apoio não autorizado.")}
        ${this.itemJae(jae)}
      </div>

      <section class="vz-cartao">
        <h3>Por linha</h3>
        <div class="tabela-wrap"><table class="dados vz-tabela"><thead><tr>
          <th>Linha</th><th class="n">Viagens largadas</th><th class="n">Km fora do trajeto</th><th class="n">Km em comboio</th><th class="n">Parado</th>
          <th class="n">Defensável</th><th class="n">A verificar</th><th>Observação</th></tr></thead>
          <tbody>${ls.sort((a, b) => b.k.def - a.k.def).map((l) => this.linhaTab(l)).join("")}</tbody>
          <tfoot><tr><td><b>Total</b></td><td class="n">${fmtNum(tot.encV)}</td><td class="n">${vzKm(tot.foraKm)}</td><td class="n">${vzKm(tot.combKm)}</td>
            <td class="n">${vzH(tot.parMin)}</td><td class="n"><b>${vzR(tot.def)}</b></td><td class="n fraco">${vzR(tot.ver)}</td><td></td></tr></tfoot></table></div>
      </section>

      <div class="vz-duas">
        <section class="vz-cartao">
          <h3>Onde os ônibus mais ficaram parados</h3>
          <p class="vz-mini fraco">Paradas isoladas de 10 minutos ou mais, fora da garagem e do terminal, entre 5h e meia-noite.</p>
          <div class="tabela-wrap"><table class="dados vz-tab-mini"><thead><tr><th>Linha</th><th>Ônibus</th><th>Dia e hora</th><th class="n">Parado</th><th>Local</th></tr></thead><tbody>
          ${top.map((p) => `<tr><td>${esc(p.linha)}</td><td class="mono">${esc(p.id_veiculo)}</td><td>${fmtData(p.inicio).slice(0, 5)} ${fmtHora(p.inicio)}</td>
            <td class="n">${fmtNum(p.minutos)} min</td><td><a href="https://www.openstreetmap.org/?mlat=${p.lat}&mlon=${p.lon}#map=18/${p.lat}/${p.lon}" target="_blank" rel="noopener">ver no mapa</a></td></tr>`).join("")}
          </tbody></table></div>
        </section>
        <section class="vz-cartao vz-contexto">
          <h3>Por que isso importa agora</h3>
          <p>Em 2026, várias quinzenas da MobiRio foram pagas pelo km <b>informado pela operadora</b>, sem apuração pelo GPS. Só na 1ª quinzena de junho foram cerca de <b>R$ 14,8 milhões</b> nessa condição. Depois, entre janeiro e maio de 2026, houve restituição de valores pagos a mais.</p>
          <p>Quando o km informado substitui o GPS, as viagens largadas e o km fora do trajeto desta tela passam a ser pagos. A conferência pelo GPS é o que fecha essa porta.</p>
        </section>
      </div>

      <section class="vz-cartao vz-ruido">
        <h3>O que é ruído do detector (fica fora da conta)</h3>
        <p>Antes de falar em perda, separamos o que é defeito do dado. Estes números <b>não</b> entram no valor defensável:</p>
        <ul>
          <li><b>"Sem traçado" até 06/12:</b> ${stAntes != null ? `${stAntes}% das posições` : "metade das posições"} (${vzKm(t.fora_itinerario_km.antigo)} rodados) ficavam sem traçado porque o sistema usava o traçado que o GPS manda, e esse campo vem vazio em boa parte dos registros. Em 06/12 às 18h o traçado passou a ser reconhecido pelo movimento do ônibus: daí em diante, ${stDepois != null ? stDepois + "%" : "bem menos"}. Esses km não contam, e as viagens largadas antes dessa data ficam "a verificar".</li>
          <li><b>Pedaços de viagem:</b> ${fmtNum(t.ruido.fragmento.viagens)} trechos de menos de 10 minutos e menos de 3 km (${vzKm(t.ruido.fragmento.km)}). Em geral é o detector trocando de traçado, não o ônibus.</li>
          <li><b>Viagem partida em duas:</b> ${fmtNum(t.ruido.partida.viagens)} viagens (${vzKm(t.ruido.partida.km)}) que têm outra parte no mesmo trajeto logo antes ou logo depois. É uma viagem só.</li>
          <li><b>Viagem gravada duas vezes:</b> ${fmtNum(t.ruido.duplicada.viagens)} (${vzKm(t.ruido.duplicada.km)}). A janela do ao vivo anda a cada minuto e às vezes grava a mesma viagem com dois horários de início.</li>
          <li><b>Trajeto que não está no GTFS carregado:</b> ${fmtNum(t.ruido.escala.viagens)} viagens (${vzKm(t.ruido.escala.km)}) com progresso fora de escala, sobretudo nas linhas 565 e 880, que rodam variantes de trajeto. Nessas linhas, viagem largada e km fora do trajeto ficam "a verificar".</li>
          <li><b>GPS falhando:</b> ${fmtNum(t.ruido.gps_falho.viagens)} viagens com sinal em menos de 80% dos minutos.</li>
          <li><b>Parado no terminal ou de madrugada:</b> ${vzH(t.parado.terminal.minutos + t.parado.madrugada.minutos)} não contam: esperar horário no ponto final e dormir recolhido é normal.</li>
        </ul>
      </section>

      <footer class="vz-nota">
        <p><b>Como a Prefeitura paga.</b> A SMTR conta pelo GPS as viagens feitas e multiplica pelo km planejado de uma viagem; o subsídio é esse km vezes o valor por km. Linha abaixo de 80% do planejado no dia não recebe. Fonte: <a href="https://transportes.prefeitura.rio/subsidio/" target="_blank" rel="noopener">transportes.prefeitura.rio/subsidio</a>. Valores por km: MobiRio/BRT R$ 6,42 (junho de 2026, relatório SUBTT 055/2026); Sistema Rio R$ 9,94 de tarifa de remuneração (GTU lote A2, agosto de 2026).</p>
        <p><b>De onde vêm os números.</b> GPS da SMTR minuto a minuto guardado pelo console de ${fmtData(d.periodo.inicio)} a ${fmtData(d.periodo.fim - 1)} (linhas 483, 557, 629 e 867 até 03/12; 565, 692, 862 e 880 a partir de 03/12; 863 nos 10 dias). Jaé: transações reais de 21/11, 10h às 11h30. Valor por hora parado é suposição editável. É estimativa pelo GPS: não substitui a apuração oficial nem prova falta da operadora. Método completo em docs/vazamento.md.</p>
      </footer>`;
  },

  item(n, titulo, valor, conf, fato, porque, acao) {
    return `<section class="vz-item">
      <div class="vz-item-cab"><span class="vz-n">${n}</span><h3>${esc(titulo)}</h3></div>
      <div class="vz-item-v">${vzR(valor)}</div>
      ${vzPill(conf)}
      <p class="vz-fato">${fato}</p>
      <p class="vz-porque">${esc(porque)}</p>
      <div class="vz-acao"><b>O que fazer:</b> ${esc(acao)}</div>
    </section>`;
  },
  itemJae(jae) {
    const max = Math.max(2.5, ...jae.map((j) => j.embarques_km));
    const vaz = jae.reduce((s, j) => s + j.quase_vazias, 0), tot = jae.reduce((s, j) => s + j.com_km, 0);
    return `<section class="vz-item">
      <div class="vz-item-cab"><span class="vz-n">4</span><h3>Ônibus rodando quase vazio</h3></div>
      <div class="vz-item-v vz-item-v2">${fmtNum(vaz)} de ${fmtNum(tot)} viagens</div>
      ${vzPill("baixa")}
      <p class="vz-fato">com menos de 1 passageiro a cada 2 km, na amostra do Jaé (21/11, 10h às 11h30). Passageiros que embarcaram por km rodado:</p>
      <div class="vz-barras">${jae.map((j) => `<div class="vz-barra"><span>${esc(j.linha)}</span><i style="width:${Math.round(100 * j.embarques_km / max)}%"></i><b>${fmtNum(j.embarques_km, 1)}</b></div>`).join("")}</div>
      <p class="vz-porque">Uma manhã de sábado, 90 minutos: serve para mostrar o método, não para cortar frota. Não há Jaé nos 10 dias do GPS.</p>
      <div class="vz-acao"><b>O que fazer:</b> pedir o Jaé dos 10 dias e rever a frota no horário de menor movimento das linhas com menos embarques por km.</div>
    </section>`;
  },
  linhaTab(l) {
    const k = l.k, obs = [];
    if (l.variantes) obs.push("roda trajeto fora do GTFS carregado");
    if (l.posicoes.novo === 0) obs.push("só dados do detector antigo");
    else if (l.posicoes.novo < l.posicoes.total) obs.push("parte com detector antigo");
    if (l.espacamento_estimado) obs.push("espaçamento de pontos estimado");
    return `<tr><td><b>${esc(l.linha)}</b><div class="vz-mini fraco">${esc(l.nome || "")}</div></td>
      <td class="n">${fmtNum(k.encDef.viagens)}</td><td class="n">${vzKm(k.foraDef)}</td><td class="n">${vzKm(k.comb.km)}</td><td class="n">${vzH(k.parMin)}</td>
      <td class="n"><b>${vzR(k.def)}</b></td><td class="n fraco">${vzR(k.ver)}</td><td class="vz-mini">${esc(obs.join("; ") || "sem ressalva")}</td></tr>`;
  },
};

/* Registro da tela no núcleo (mesmo padrão da Fiscalização): ?tela=vazamento. */
TELAS.vazamento = "Onde o dinheiro vaza";
(() => {
  const render = Nucleo.render, trocar = Nucleo.trocarLinhas;
  Nucleo.render = function (completo) {
    if (S.tela !== "vazamento") {
      if (this._telaAtual === "vazamento") { Vazamento.desmontar(); this._telaAtual = null; }
      return render.call(this, completo);
    }
    $("#titulo").textContent = TELAS[S.tela];
    $$(".nav a").forEach((a) => a.classList.toggle("ativo", a.dataset.tela === S.tela));
    if (completo || this._telaAtual !== "vazamento") {
      [Visao, Frota, Alertas, Cidadao, Crivo, Fiscalizacao].forEach((x) => x.desmontar?.());
      Vazamento.desmontar();
      Vazamento.montar($("#conteudo")); this._telaAtual = "vazamento";
    }
  };
  Nucleo.trocarLinhas = async function () { if (S.tela === "vazamento") return; return trocar.call(this); };
})();
