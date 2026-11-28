/* Mapa (MapLibre + OpenFreeMap). Traçados por linha com ida e volta lado a lado, ônibus como ícone com seta na
   direção do movimento (ida: ícone cheio na cor da linha; volta: vazado), alertas por prioridade.
   Sem mapa base (offline), continua desenhando sobre cor lisa. */
"use strict";

const ESTILO = "https://tiles.openfreemap.org/styles/positron";
const ESTILO_LISO = { version: 8, sources: {}, layers: [{ id: "fundo", type: "background", paint: { "background-color": "#eceef1" } }] };

/** desenha o ícone do ônibus num canvas: círculo com pictograma e, se houver rumo, seta (apontando para o norte; o mapa gira) */
function desenharIcone(cor, modo, seta) {
  const R = 2, S = 40 * R, c = document.createElement("canvas");
  c.width = c.height = S;
  const g = c.getContext("2d"), m = S / 2;
  const fundo = { cheio: cor, vazado: "#ffffff", fora: "#e8590c", tracado: "#fbb315", sinal: "#b9bec6", garagem: "#dfe2e6" }[modo];
  const borda = "#0b2540";                                    // borda escura: o ícone se destaca do traçado da mesma cor
  const tinta = modo === "cheio" || modo === "fora" ? "#ffffff" : modo === "vazado" ? cor : "#2b3138";
  if (seta) {
    g.beginPath(); g.moveTo(m, m - 18 * R); g.lineTo(m + 6.5 * R, m - 9 * R); g.lineTo(m - 6.5 * R, m - 9 * R); g.closePath();
    g.fillStyle = "#0b2540"; g.strokeStyle = "#ffffff"; g.lineWidth = 1.5 * R; g.stroke(); g.fill();
  }
  g.beginPath(); g.arc(m, m, 10.5 * R, 0, Math.PI * 2);
  g.fillStyle = fundo; g.fill(); g.lineWidth = 2.2 * R; g.strokeStyle = borda; g.stroke();
  // pictograma do ônibus (frente)
  g.strokeStyle = tinta; g.fillStyle = tinta; g.lineWidth = 1.7 * R; g.lineCap = "round"; g.lineJoin = "round";
  const x = m - 5 * R, y = m - 5.6 * R, w = 10 * R, h = 9.6 * R;
  g.beginPath(); g.roundRect(x, y, w, h, 2 * R); g.stroke();
  g.beginPath(); g.moveTo(x, y + 4.6 * R); g.lineTo(x + w, y + 4.6 * R); g.stroke();
  g.beginPath(); g.arc(x + 2.6 * R, y + 7 * R, 0.9 * R, 0, 7); g.arc(x + w - 2.6 * R, y + 7 * R, 0.9 * R, 0, 7); g.fill();
  g.beginPath(); g.moveTo(x + 2.3 * R, y + h); g.lineTo(x + 2.3 * R, y + h + 1.6 * R); g.moveTo(x + w - 2.3 * R, y + h); g.lineTo(x + w - 2.3 * R, y + h + 1.6 * R); g.stroke();
  return { width: S, height: S, data: g.getImageData(0, 0, S, S).data };
}

function criarMapa(el, opts = {}) {
  const m = { el, pronto: false, fila: [], aoClicarVeiculo: opts.aoClicarVeiculo, aoClicarAlerta: opts.aoClicarAlerta };
  let liso = false;
  const map = new maplibregl.Map({ container: el, style: ESTILO, center: [-43.35, -22.92], zoom: 10.2, attributionControl: { compact: true },
    dragRotate: false, pitchWithRotate: false });
  map.touchZoomRotate.disableRotation();
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
  m.map = map;
  const obs = new ResizeObserver(() => map.resize());       // container muda de tamanho depois do layout: o mapa acompanha
  obs.observe(el);
  const falhou = setTimeout(() => { if (!m.pronto) { liso = true; map.setStyle(ESTILO_LISO); aviso(); } }, 6000);
  map.on("error", (e) => { if (!m.pronto && !liso && /style|tiles|fetch/i.test(String(e?.error?.message))) { liso = true; clearTimeout(falhou); map.setStyle(ESTILO_LISO); aviso(); } });
  function aviso() { const d = document.createElement("div"); d.className = "mapa-fora"; d.textContent = "Mapa base indisponível"; el.appendChild(d); }
  map.on("load", () => configurar());
  map.on("style.load", () => { if (liso) configurar(); });

  const icone = (cor, modo, seta) => {
    const nome = `bus-${cor}-${modo}-${seta ? 1 : 0}`;
    if (!map.hasImage(nome)) map.addImage(nome, desenharIcone(cor, modo, seta), { pixelRatio: 2 });
    return nome;
  };

  function configurar() {
    if (map.getSource("tracados")) return;
    clearTimeout(falhou);
    for (const id of ["tracados", "trilho", "veiculos", "alertas", "bolhas"]) map.addSource(id, { type: "geojson", data: { type: "FeatureCollection", features: [] } });
    const off = ["case", ["==", ["get", "sentido"], "volta"], -2.5, 2.5];
    map.addLayer({ id: "tracado-borda", type: "line", source: "tracados", layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": "#ffffff", "line-width": ["interpolate", ["linear"], ["zoom"], 10, 4, 15, 9], "line-offset": off, "line-opacity": ["coalesce", ["get", "op"], 1] } });
    map.addLayer({ id: "tracado", type: "line", source: "tracados", layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": ["get", "cor"], "line-width": ["interpolate", ["linear"], ["zoom"], 10, 1.6, 15, 4], "line-offset": off,
        "line-opacity": ["*", ["coalesce", ["get", "op"], 1], ["case", ["==", ["get", "sentido"], "volta"], 0.3, 0.45]] } });
    map.addLayer({ id: "trilho", type: "line", source: "trilho", layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": ["coalesce", ["get", "cor"], "#191919"], "line-width": ["coalesce", ["get", "w"], 3], "line-opacity": ["coalesce", ["get", "op"], 0.9] } });
    map.addLayer({ id: "bolhas", type: "circle", source: "bolhas",
      paint: { "circle-radius": ["interpolate", ["linear"], ["get", "n"], 1, 5, 5, 10, 20, 22], "circle-color": ["get", "cor"], "circle-opacity": 0.55,
        "circle-stroke-color": "#ffffff", "circle-stroke-width": 1.4 } });
    map.addLayer({ id: "veic-alerta", type: "circle", source: "veiculos", filter: ["==", ["get", "alerta"], 1],
      paint: { "circle-radius": ["interpolate", ["linear"], ["zoom"], 10, 9, 15, 16], "circle-color": "rgba(220,60,61,0.10)", "circle-stroke-color": "#dc3c3d", "circle-stroke-width": 1.4 } });
    map.addLayer({ id: "veiculos", type: "symbol", source: "veiculos",
      layout: { "icon-image": ["get", "icone"], "icon-rotate": ["get", "rumo"], "icon-rotation-alignment": "map",
        "icon-size": ["interpolate", ["linear"], ["zoom"], 10, 0.62, 13, 0.85, 16, 1.05], "icon-allow-overlap": true, "icon-ignore-placement": true,
        "symbol-sort-key": ["get", "ordem"] },
      paint: { "icon-opacity": ["case", ["==", ["get", "estado"], "sem_sinal"], 0.75, 1] } });
    if (!liso) map.addLayer({ id: "veic-rotulo", type: "symbol", source: "veiculos", minzoom: 13.5,
      layout: { "text-field": ["get", "id"], "text-size": 11, "text-offset": [0, 1.7], "text-font": ["Noto Sans Regular"] },
      paint: { "text-color": "#191919", "text-halo-color": "#fff", "text-halo-width": 1.4 } });
    map.addLayer({ id: "alertas", type: "circle", source: "alertas",
      paint: { "circle-radius": ["case", ["==", ["get", "sel"], 1], 10, ["interpolate", ["linear"], ["zoom"], 10, 5.5, 14, 7.5]], "circle-color": ["get", "cor"], "circle-stroke-color": ["case", ["==", ["get", "sel"], 1], "#191919", "#ffffff"],
        "circle-stroke-width": ["case", ["==", ["get", "sel"], 1], 3, 2] } });
    if (!liso) map.addLayer({ id: "alertas-rotulo", type: "symbol", source: "alertas",
      minzoom: 11.5, layout: { "text-field": ["get", "p"], "text-size": 9, "text-font": ["Noto Sans Bold"], "text-allow-overlap": true },
      paint: { "text-color": ["case", ["==", ["get", "p"], "P3"], "#0b0b0b", "#ffffff"] } });

    const pop = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 14 });
    const hover = (camada, html) => {
      map.on("mousemove", camada, (e) => { map.getCanvas().style.cursor = "pointer"; pop.setLngLat(e.lngLat).setHTML(html(e.features[0].properties)).addTo(map); });
      map.on("mouseleave", camada, () => { map.getCanvas().style.cursor = ""; pop.remove(); });
    };
    hover("veiculos", (p) => `<b>${esc(p.id)}</b> · ${esc(p.linha)}<br>${esc(ESTADOS_VEIC[p.estado]?.rotulo)}${p.sentido && p.sentido !== "null" ? " · " + esc(SENTIDO_ROT[p.sentido] || "") + " · " + esc(p.destino) + " · " + p.pctxt : ""}${p.alerta ? "<br><span style='color:#dc3c3d'>Alerta aberto</span>" : ""}`);
    hover("bolhas", (p) => p.html);
    hover("alertas", (p) => `<b>${esc(p.p)} · ${esc(p.nome)}</b><br>${esc(p.linha)} · ${esc(p.hora)}`);
    map.on("click", "veiculos", (e) => m.aoClicarVeiculo?.(e.features[0].properties.linha, e.features[0].properties.id));
    map.on("click", "alertas", (e) => m.aoClicarAlerta?.(e.features[0].properties.id));
    m.pronto = true;
    m.fila.splice(0).forEach((f) => f());
  }

  const quandoPronto = (f) => (m.pronto ? f() : m.fila.push(f));
  m.tracados = (linhas, foco) => quandoPronto(() => {
    const fs = S.rede.tracados.features.filter((f) => linhas.has(f.properties.linha) && Dados.passaSentido(f.properties.sentido))
      .map((f) => ({ ...f, properties: { ...f.properties, op: foco && f.properties.linha !== foco ? 0.25 : 1 } }));
    map.getSource("tracados").setData({ type: "FeatureCollection", features: fs });
  });
  m.veiculos = (vs) => quandoPronto(() => {
    const ORDEM = { garagem: 0, sem_sinal: 1, sem_tracado: 2, em_viagem: 3, fora_tracado: 4 };
    map.getSource("veiculos").setData({ type: "FeatureCollection", features: vs.filter((v) => v.agora.lat != null && v.agora.estado !== "fora").map((v) => {
      const L = Dados.linha(v.linha), e = v.agora.estado, viagem = e === "em_viagem";
      const modo = viagem ? (v.agora.sentido === "volta" ? "vazado" : "cheio") : { fora_tracado: "fora", sem_tracado: "tracado", sem_sinal: "sinal", garagem: "garagem" }[e];
      const seta = (viagem || e === "fora_tracado" || e === "sem_tracado") && v.agora.rumo != null;
      const tr = (L.tracados || []).find((t) => t.sentido === v.agora.sentido);
      return { type: "Feature", geometry: { type: "Point", coordinates: [v.agora.lon, v.agora.lat] },
        properties: { id: v.id, linha: v.linha, estado: e, sentido: v.agora.sentido, destino: tr?.destino || "", pctxt: pct(v.agora.pct),
          icone: icone(L.cor, modo, seta), rumo: seta ? v.agora.rumo : 0, alerta: v.emAlerta ? 1 : 0, ordem: (ORDEM[e] ?? 0) + (v.emAlerta ? 10 : 0) } };
    }) });
  });
  m.alertas = (as, sel) => quandoPronto(() => {
    map.getSource("alertas").setData({ type: "FeatureCollection", features: as.filter((a) => a.lat != null).map((a) => ({
      type: "Feature", geometry: { type: "Point", coordinates: [a.lon, a.lat] },
      properties: { id: a.id_evento, p: a.triagem.prioridade, cor: PRIO_HEX[a.triagem.prioridade], nome: Dados.tipo(a.tipo).nome,
        linha: a.linha, hora: fmtHora(a.detectado_em), sel: a.id_evento === sel ? 1 : 0 } })) });
  });
  m.bolhas = (xs) => quandoPronto(() => map.getSource("bolhas").setData({ type: "FeatureCollection", features: xs.sort((a, b) => b.n - a.n).map((x) => ({
    type: "Feature", geometry: { type: "Point", coordinates: [x.lon, x.lat] }, properties: { n: x.n, cor: x.cor, html: x.html } })) }));
  m.trilho = (features) => quandoPronto(() => map.getSource("trilho").setData({ type: "FeatureCollection", features }));
  m.enquadrar = (coords, pad = 40) => quandoPronto(() => {
    if (!coords.length) return;
    const b = coords.reduce((b, c) => b.extend(c), new maplibregl.LngLatBounds(coords[0], coords[0]));
    map.fitBounds(b, { padding: pad, maxZoom: 15, duration: 600 });
  });
  m.enquadrarLinhas = (linhas) => {
    const cs = S.rede.tracados.features.filter((f) => linhas.has(f.properties.linha)).flatMap((f) => f.geometry.coordinates);
    m.enquadrar(cs.filter((_, i) => i % 8 === 0));
  };
  m.destruir = () => { obs.disconnect(); map.remove(); };
  return m;
}

/** legenda dos ícones (SVG estático) para usar ao lado do mapa */
function legendaOnibus() {
  const cor = "#257de0";
  const item = (svg, txt) => `<span><svg width="22" height="22" viewBox="-11 -13 22 24">${svg}</svg>${txt}</span>`;
  return item(iconeOnibus(0, 0, cor, false, 0), "Ida") + item(iconeOnibus(0, 0, cor, true, 0), "Volta")
    + item(iconeOnibus(0, 0, "#e8590c", false, 0), "Fora do traçado")
    + item(`<circle r="7.4" fill="#fbb315" stroke="#0b2540" stroke-width="1.6"/>`, "Sem traçado")
    + item(`<circle r="7.4" fill="#b9bec6" stroke="#0b2540" stroke-width="1.6" opacity=".8"/>`, "Sem sinal")
    + item(`<circle r="7.4" fill="#dfe2e6" stroke="#0b2540" stroke-width="1.6"/>`, "Garagem")
    + item(`<circle r="9.5" fill="rgba(220,60,61,.16)" stroke="#dc3c3d" stroke-width="1.6"/>`, "Alerta aberto")
    + `<span class="fraco" style="grid-column:1/-1">Seta: direção do ônibus</span>`;
}
