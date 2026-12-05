/* Service worker do app do passageiro: abre sem internet (casca em cache) e, sem rede, devolve a última resposta da API.
   A API é sempre buscada na rede primeiro: horário de ônibus velho só aparece quando não há sinal (o app avisa). */
"use strict";
const VERSAO = "passageiro-v1";
const CASCA = ["./", "index.html", "app.js", "app.css", "manifest.webmanifest", "icones/icone.svg", "icones/icone-192.png", "icones/icone-180.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VERSAO).then((c) => c.addAll(CASCA)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== VERSAO).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  const daApi = url.origin === location.origin && url.pathname.startsWith("/api/publico/");
  const daCasca = url.origin === location.origin && url.pathname.startsWith("/passageiro/");
  if (!daApi && !daCasca) return;                       // mapa, fontes e MapLibre: o navegador cuida
  e.respondWith(fetch(req).then((r) => {
    if (r.ok) { const copia = r.clone(); caches.open(VERSAO).then((c) => c.put(req, copia)); }
    return r;
  }).catch(() => caches.match(req).then((r) => r || (daCasca ? caches.match("index.html") : Promise.reject(new Error("sem rede"))))));
});
