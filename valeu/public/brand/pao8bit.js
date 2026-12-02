// Valeu · Pão de Açúcar à noite, em 8 bits.
// Uso: <canvas data-pao data-px="4"></canvas>  (data-px = tamanho do pixel em px de CSS)
// Desenha num canvas de baixa resolução e o CSS amplia com image-rendering: pixelated.
(function () {
  const C = {
    sky: ['#070B18', '#0C1430', '#16204A', '#2A2557', '#4A2B5E', '#7A3558', '#A8465A'],
    moon: '#FFE9B0', moonDark: '#E6C886',
    star: ['#FFF4D6', '#C7CCE8', '#8B93BD'],
    rock: '#0B1222', rockMid: '#111B33', rim: '#41598F', rimHi: '#6E86BF', mato: '#0E2A22',
    cable: '#5C5B78', bonde: '#FFC25A', beacon: '#FF3B30',
    sea: ['#121D3A', '#0D1730', '#0A1226'], shimmer: '#2C4272', reflect: '#070D1C',
    light: '#FFB347', lightHi: '#FFE2A0',
    road: '#17161E', dash: '#8C8270', lamp: '#FFC25A', glow: '#3A2A1C', post: '#2B2A33',
    bus: '#F4B400', busDark: '#B88500', win: '#2A2218', winLit: '#FFD27A', led: '#FF8A1E', tire: '#0A0A0A',
    cream: '#C9B795', ink: '#1B1511', palm: '#0F1A12',
  };
  const BAYER = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]];
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;

  function rng(seed) { return () => { seed |= 0; seed = (seed + 0x6D2B79F5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }

  function setup(canvas) {
    const ctx = canvas.getContext('2d');
    const layer = document.createElement('canvas');
    const lctx = layer.getContext('2d');
    let S = null, raf = 0, last = 0;

    function build() {
      const px = +canvas.dataset.px || 4;
      const r = canvas.getBoundingClientRect();
      const W = Math.max(64, Math.ceil(r.width / px)), H = Math.max(48, Math.ceil(r.height / px));
      canvas.width = layer.width = W; canvas.height = layer.height = H;
      const R = rng(1965);
      const calcH = Math.max(7, Math.round(H * 0.11));
      const roadH = 6;
      const yRoad = H - calcH - roadH;
      const ySea = Math.round(yRoad - Math.max(10, H * 0.16));
      const wide = W / H > 1.2;

      // morros: Pão (íngreme do lado do mar) e Urca (baixo e largo)
      const pao = { cx: W * (wide ? 0.70 : 0.70), rwL: W * (wide ? 0.12 : 0.2), rwR: W * (wide ? 0.09 : 0.15), h: Math.min(ySea * 0.62, H * 0.42), nL: 1.55, nR: 2.1 };
      const urca = { cx: W * (wide ? 0.44 : 0.30), rwL: W * (wide ? 0.13 : 0.2), rwR: W * (wide ? 0.12 : 0.2), h: pao.h * 0.36, nL: 2.4, nR: 2.4 };
      const hill = (m, x) => { const d = x - m.cx, rw = d < 0 ? m.rwL : m.rwR; if (Math.abs(d) >= rw) return 0; const u = Math.abs(d) / rw, n = d < 0 ? m.nL : m.nR; return m.h * Math.pow(1 - Math.pow(u, n), 1 / n); };
      const top = new Array(W).fill(0).map((_, x) => Math.max(hill(pao, x), hill(urca, x)));

      const p = (c, x, y, w = 1, h = 1) => { lctx.fillStyle = c; lctx.fillRect(x, y, w, h); };

      // céu com dithering
      for (let y = 0; y < ySea; y++) {
        const t = y / ySea * (C.sky.length - 1), i = Math.floor(t), f = t - i;
        for (let x = 0; x < W; x++) p(C.sky[Math.min(C.sky.length - 1, i + (BAYER[y & 3][x & 3] / 16 < f ? 1 : 0))], x, y);
      }
      // lua
      const moon = { x: Math.round(W * (wide ? 0.16 : 0.22)), y: Math.round(ySea * (wide ? 0.26 : 0.36)), r: Math.max(4, Math.round(H * 0.05)) };
      for (let dy = -moon.r - 3; dy <= moon.r + 3; dy++) for (let dx = -moon.r - 3; dx <= moon.r + 3; dx++) {
        const d = Math.hypot(dx, dy);
        if (d <= moon.r) p((dx + dy * 0.6 > moon.r * 0.5 && (dx * 3 + dy) % 5 === 0) ? C.moonDark : C.moon, moon.x + dx, moon.y + dy);
        else if (d <= moon.r + 3 && BAYER[(moon.y + dy) & 3][(moon.x + dx) & 3] < 6 - (d - moon.r) * 2) p('#3A3466', moon.x + dx, moon.y + dy);
      }
      // morros
      for (let x = 0; x < W; x++) {
        const h = Math.round(top[x]); if (!h) continue;
        for (let y = ySea - h; y < ySea; y++) {
          const depth = y - (ySea - h);
          let c = C.rock;
          if (depth > h * 0.55 && R() < 0.35) c = C.mato;
          else if (R() < 0.08) c = C.rockMid;
          p(c, x, y);
        }
        // contorno iluminado pela lua (lado esquerdo das encostas)
        if (top[x] > top[x - 1 < 0 ? 0 : x - 1] - 0.01 || x < pao.cx) { p(C.rim, x, ySea - h); if (R() < 0.5) p(C.rimHi, x, ySea - h); }
      }
      // luzes da Urca e Botafogo na base
      for (let x = 0; x < W; x++) if (R() < 0.18) p(R() < 0.3 ? C.lightHi : C.light, x, ySea - 1 - Math.floor(R() * 2));
      // mar (base)
      for (let y = ySea; y < yRoad; y++) {
        const t = (y - ySea) / (yRoad - ySea) * (C.sea.length - 1), i = Math.floor(t), f = t - i;
        for (let x = 0; x < W; x++) {
          let c = C.sea[Math.min(C.sea.length - 1, i + (BAYER[y & 3][x & 3] / 16 < f ? 1 : 0))];
          if (top[x] * 0.5 > (y - ySea) && (x + y) % 2 === 0) c = C.reflect; // reflexo dos morros
          p(c, x, y);
        }
      }
      // pista da orla
      p(C.road, 0, yRoad, W, roadH);
      for (let x = 0; x < W; x += 8) p(C.dash, x, yRoad + 3, 4, 1);
      const lamps = []; for (let x = 6; x < W; x += 26) lamps.push(x);
      lamps.forEach((x) => { p(C.post, x, yRoad - 7, 1, 7); p(C.post, x, yRoad - 7, 3, 1); p(C.lamp, x + 2, yRoad - 6); for (let gx = -3; gx <= 5; gx++) if ((gx + yRoad) % 2 === 0) p(C.glow, x + gx, yRoad + roadH - 1); });
      // calçadão de Copacabana em pixel
      for (let y = H - calcH; y < H; y++) for (let x = 0; x < W; x++) {
        const v = Math.round(Math.sin(x / 14 * Math.PI * 2) * 2);
        p(Math.floor((y - (H - calcH) + v + 20) / 3) % 2 ? C.ink : C.cream, x, y);
      }
      // coqueiros
      const palm = (x, y, h) => {
        for (let i = 0; i < h; i++) p(C.palm, x + Math.round(Math.sin(i / h * 1.4) * 2), y - i);
        const tx = x + Math.round(Math.sin(1.4) * 2), ty = y - h;
        [[-5, 2], [-4, 1], [-3, 0], [-2, 0], [-1, -1], [1, -1], [2, 0], [3, 0], [4, 1], [5, 2], [-2, -2], [2, -2], [0, -2], [-3, 3], [3, 3], [-6, 3], [6, 3]].forEach(([dx, dy]) => p(C.palm, tx + dx, ty + dy));
      };
      palm(Math.round(W * 0.06), H - calcH, Math.round(H * 0.22));
      palm(Math.round(W * 0.93), H - calcH, Math.round(H * 0.17));

      // estrelas (só no céu livre)
      const stars = [];
      for (let i = 0; i < W * ySea / 90; i++) {
        const x = Math.floor(R() * W), y = Math.floor(R() * ySea * 0.8);
        if (y < ySea - top[x] - 2 && Math.hypot(x - moon.x, y - moon.y) > moon.r + 4) stars.push({ x, y, ph: R() * 6.28, sp: 0.6 + R() * 2, big: R() < 0.12 });
      }
      const A = { x: Math.round(urca.cx), y: ySea - Math.round(urca.h) - 1 };
      const B = { x: Math.round(pao.cx), y: ySea - Math.round(pao.h) - 1 };
      S = { W, H, ySea, yRoad, roadH, stars, moon, A, B, top };
      draw(0);
    }

    function draw(t) {
      const { W, H, ySea, yRoad, roadH, stars, moon, A, B } = S;
      ctx.drawImage(layer, 0, 0);
      const p = (c, x, y, w = 1, h = 1) => { ctx.fillStyle = c; ctx.fillRect(x, y, w, h); };
      const s = t / 1000;
      stars.forEach((st) => {
        const b = (Math.sin(s * st.sp + st.ph) + 1) / 2;
        if (b < 0.15) return;
        p(C.star[b > 0.7 ? 0 : b > 0.4 ? 1 : 2], st.x, st.y);
        if (st.big && b > 0.8) { p(C.star[2], st.x - 1, st.y); p(C.star[2], st.x + 1, st.y); p(C.star[2], st.x, st.y - 1); p(C.star[2], st.x, st.y + 1); }
      });
      // cabo do bondinho
      const len = Math.hypot(B.x - A.x, B.y - A.y), sag = len * 0.06;
      const at = (u) => ({ x: Math.round(A.x + (B.x - A.x) * u), y: Math.round(A.y + (B.y - A.y) * u + Math.sin(Math.PI * u) * sag) });
      for (let i = 0; i <= len * 1.2; i++) { const q = at(i / (len * 1.2)); p(C.cable, q.x, q.y); }
      // bondinho (vai e volta)
      const k = (s / 14) % 2, u = k < 1 ? k : 2 - k, q = at(0.06 + u * 0.88);
      p(C.cable, q.x, q.y + 1); p(C.bonde, q.x - 1, q.y + 2, 3, 2); p('#FFF1C9', q.x, q.y + 2);
      // farol no topo
      if (Math.floor(s * 1.2) % 2 === 0) { p(C.beacon, B.x, B.y - 1); p('#7A1E1A', B.x - 1, B.y - 1); p('#7A1E1A', B.x + 1, B.y - 1); }
      // reflexo da lua no mar
      for (let y = ySea + 1; y < yRoad; y++) {
        const w = 1 + Math.floor((y - ySea) / 3);
        const off = Math.round(Math.sin(s * 3 + y * 1.7) * 1.5);
        if ((y + Math.floor(s * 6)) % 2 === 0) p(y % 3 ? C.moon : C.moonDark, moon.x - (w >> 1) + off, y, w, 1);
      }
      // brilho na água
      for (let i = 0; i < W / 10; i++) {
        const x = Math.floor((Math.sin(i * 91.7 + Math.floor(s * 2)) + 1) / 2 * W), y = ySea + 1 + Math.floor((Math.cos(i * 37.3 + Math.floor(s * 2)) + 1) / 2 * (yRoad - ySea - 2));
        p(C.shimmer, x, y, 2 + (i % 3), 1);
      }
      // busão da orla
      const bw = 22, bh = 8, span = W + bw * 2;
      const bx = Math.round(((s * 9) % span) - bw), by = yRoad + roadH - bh - 1;
      p(C.bus, bx, by + 1, bw, bh - 2); p(C.bus, bx + 1, by, bw - 2, 1);
      p(C.busDark, bx, by + bh - 2, bw, 1);
      for (let i = 0; i < 5; i++) p((i + Math.floor(s / 3)) % 3 ? C.winLit : C.win, bx + 2 + i * 3, by + 2, 2, 2);
      p(C.win, bx + bw - 4, by + 2, 3, 3);
      p(C.led, bx + bw - 6, by + 1, 5, 1);
      p('#FFF4D6', bx + bw - 1, by + bh - 3); // farol
      p(C.tire, bx + 3, by + bh - 1, 3, 1); p(C.tire, bx + bw - 6, by + bh - 1, 3, 1);
    }

    function loop(t) {
      raf = requestAnimationFrame(loop);
      if (t - last < 83) return; // ~12 fps, cara de videogame
      last = t; draw(t);
    }
    build();
    new ResizeObserver(() => { build(); }).observe(canvas);
    if (!reduce) raf = requestAnimationFrame(loop);
  }

  const init = () => document.querySelectorAll('canvas[data-pao]').forEach(setup);
  document.readyState === 'loading' ? document.addEventListener('DOMContentLoaded', init) : init();
})();
