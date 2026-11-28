/* Mapa (MapLibre + OpenFreeMap). Traçados por linha com ida e volta lado a lado (deslocamento), ônibus por estado,
   alertas por prioridade. Sem fundo (offline), continua desenhando sobre uma cor lisa. */
"use strict";

const ESTILO = "https://tiles.openfreemap.org/styles/positron";
const ESTILO_LISO = { version: 8, sources: {}, layers: [{ id: "fundo", type: "background", paint: { "background-color": "#eceef1" } }] };

function criarMapa(el, opts = {}) {
  const m = { el, pronto: false, fila: [], aoClicarVeiculo: opts.aoClicarVeiculo, aoClicarAlerta: opts.aoClicarAlerta };
  let liso = false;
  const map = new maplibregl.Map({ container: el, style: ESTILO, center: [-43.35, -22.92], zoom: 10.2, attributionControl: { compact: true },
    cooperativeGestures: false, dragRotate: false, pitchWithRotate: false });
  map.touchZoomRotate.disableRotation();
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
  m.map = map;
  const falhou = setTimeout(() => { if (!m.pronto) { liso = true; map.setStyle(ESTILO_LISO); aviso(); } }, 6000);
  map.on("error", (e) => { if (!m.pronto && !liso && /style|tiles|fetch/i.test(String(e?.error?.message))) { liso = true; clearTimeout(falhou); map.setStyle(ESTILO_LISO); aviso(); } });
  function aviso() { const d = document.createElement("div"); d.className = "mapa-fora"; d.textContent = "Sem fundo de mapa: traçados e ônibus continuam valendo"; el.appendChild(d); }

  map.on("load", () => configurar());
  map.on("style.load", () => { if (liso) configurar(); });

  function configurar() {
    if (map.getSource("tracados")) return;
    clearTimeout(falhou);
    map.addSource("tracados", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
    map.addSource("trilho", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
    map.addSource("veiculos", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
    map.addSource("alertas", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
    map.addLayer({ id: "tracado-borda", type: "line", source: "tracados", layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": "#ffffff", "line-width": ["interpolate", ["linear"], ["zoom"], 10, 4, 15, 9],
        "line-offset": ["case", ["==", ["get", "sentido"], "volta"], -2.5, 2.5], "line-opacity": ["coalesce", ["get", "op"], 1] } });
    map.addLayer({ id: "tracado", type: "line", source: "tracados", layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": ["get", "cor"], "line-width": ["interpolate", ["linear"], ["zoom"], 10, 2, 15, 5],
        "line-offset": ["case", ["==", ["get", "sentido"], "volta"], -2.5, 2.5],
        "line-opacity": ["*", ["coalesce", ["get", "op"], 1], ["case", ["==", ["get", "sentido"], "volta"], 0.55, 0.95]] } });
    map.addLayer({ id: "trilho", type: "line", source: "trilho", layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": ["coalesce", ["get", "cor"], "#191919"], "line-width": ["coalesce", ["get", "w"], 3], "line-opacity": ["coalesce", ["get", "op"], 0.9] } });
    map.addLayer({ id: "veic-alerta", type: "circle", source: "veiculos", filter: ["==", ["get", "alerta"], 1],
      paint: { "circle-radius": ["interpolate", ["linear"], ["zoom"], 10, 8, 15, 13], "circle-color": "rgba(220,60,61,0.14)", "circle-stroke-color": "#dc3c3d", "circle-stroke-width": 1.6 } });
    map.addLayer({ id: "veiculos", type: "circle", source: "veiculos",
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 10, ["case", ["==", ["get", "estado"], "em_viagem"], 4, 3.2], 15, 8],
        "circle-color": ["match", ["get", "estado"], "em_viagem", ["case", ["==", ["get", "sentido"], "volta"], "#ffffff", ["get", "cor"]],
          "sem_tracado", "#fbb315", "sem_sinal", "#9aa1ab", "garagem", "#c9cdd3", "#eef0f2"],
        "circle-stroke-color": ["match", ["get", "estado"], "em_viagem", ["case", ["==", ["get", "sentido"], "volta"], ["get", "cor"], "#ffffff"], ["get", "cor"]],
        "circle-stroke-width": ["case", ["==", ["get", "sentido"], "volta"], 2.4, 1.6],
        "circle-opacity": ["case", ["==", ["get", "estado"], "sem_sinal"], 0.7, 1],
        "circle-stroke-opacity": ["case", ["==", ["get", "estado"], "sem_sinal"], 0.7, 1] } });
    if (!liso) map.addLayer({ id: "veic-rotulo", type: "symbol", source: "veiculos", minzoom: 13.2,
      layout: { "text-field": ["get", "id"], "text-size": 11, "text-offset": [0, 1.25], "text-font": ["Noto Sans Regular"], "text-allow-overlap": false },
      paint: { "text-color": "#191919", "text-halo-color": "#fff", "text-halo-width": 1.4 } });
    map.addLayer({ id: "alertas", type: "circle", source: "alertas",
      paint: { "circle-radius": ["case", ["==", ["get", "sel"], 1], 10, 7], "circle-color": ["get", "cor"], "circle-stroke-color": ["case", ["==", ["get", "sel"], 1], "#191919", "#ffffff"],
        "circle-stroke-width": ["case", ["==", ["get", "sel"], 1], 3, 2] } });
    if (!liso) map.addLayer({ id: "alertas-rotulo", type: "symbol", source: "alertas",
      layout: { "text-field": ["get", "p"], "text-size": 9, "text-font": ["Noto Sans Bold"], "text-allow-overlap": true },
      paint: { "text-color": ["case", ["==", ["get", "p"], "P3"], "#0b0b0b", "#ffffff"] } });

    const pop = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 10 });
    const hover = (camada, html) => {
      map.on("mousemove", camada, (e) => { map.getCanvas().style.cursor = "pointer"; pop.setLngLat(e.lngLat).setHTML(html(e.features[0].properties)).addTo(map); });
      map.on("mouseleave", camada, () => { map.getCanvas().style.cursor = ""; pop.remove(); });
    };
    hover("veiculos", (p) => `<b>${esc(p.id)}</b> · linha ${esc(p.linha)}<br>${esc(ESTADOS_VEIC[p.estado]?.rotulo)}${p.sentido && p.sentido !== "null" ? " · " + esc(SENTIDO_ROT[p.sentido] || "") + " · " + p.pctxt : ""}${p.alerta ? "<br><span style='color:#dc3c3d'>em alerta aberto</span>" : ""}`);
    hover("alertas", (p) => `<b>${esc(p.p)} · ${esc(p.nome)}</b><br>Linha ${esc(p.linha)} · ${esc(p.hora)}`);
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
    map.getSource("veiculos").setData({ type: "FeatureCollection", features: vs.filter((v) => v.agora.lat != null && v.agora.estado !== "fora").map((v) => ({
      type: "Feature", geometry: { type: "Point", coordinates: [v.agora.lon, v.agora.lat] },
      properties: { id: v.id, linha: v.linha, estado: v.agora.estado, sentido: v.agora.sentido, pctxt: pct(v.agora.pct), cor: Dados.linha(v.linha).cor, alerta: v.emAlerta ? 1 : 0 } })) });
  });
  m.alertas = (as, sel) => quandoPronto(() => {
    map.getSource("alertas").setData({ type: "FeatureCollection", features: as.filter((a) => a.lat != null).map((a) => ({
      type: "Feature", geometry: { type: "Point", coordinates: [a.lon, a.lat] },
      properties: { id: a.id_evento, p: a.triagem.prioridade, cor: { P1: "#dc3c3d", P2: "#f18a59", P3: "#fbb315", P4: "#a3a9b2" }[a.triagem.prioridade],
        nome: Dados.tipo(a.tipo).nome, linha: a.linha, hora: fmtHora(a.detectado_em), sel: a.id_evento === sel ? 1 : 0 } })) });
  });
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
  m.redimensionar = () => map.resize();
  m.destruir = () => map.remove();
  return m;
}
