// QA de ponta a ponta no Chrome headless: login, Frota (mapa, réguas, espaço-tempo, veículos, gaveta) e Alertas
// (detalhe, aviso público, lote). Uso: node qa/qa.cjs [url]   (lê usuário e senha de prototipo/.credenciais)
const PW = process.env.PLAYWRIGHT || 'playwright';
const { chromium } = require(PW); const fs = require('fs'), path = require('path');
const BASE = process.argv[2] || 'http://localhost:8765';
const cred = Object.fromEntries(fs.readFileSync(path.join(__dirname, '..', '.credenciais'), 'utf8').trim().split('\n').map(l => l.split(': ')));
const OUT = path.join(__dirname, 'capturas'); fs.mkdirSync(OUT, { recursive: true });
(async () => {
  const b = await chromium.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
  const p = await b.newPage({ viewport: { width: 1440, height: 900 } });
  const erros = []; p.on('pageerror', e => erros.push(e.message)); p.on('console', m => { if (m.type() === 'error' && !/tiles|Failed to load resource/.test(m.text())) erros.push(m.text()); });
  const foto = (n) => p.screenshot({ path: path.join(OUT, n + '.png') });
  try {
    await p.goto(BASE + '/?tela=visao'); await p.waitForURL(/login/); await foto('00-login');
    await p.fill('input[name=login]', cred.login); await p.fill('input[name=senha]', cred.senha); await p.click('button[type=submit]');
    await p.waitForSelector('#v-kpis-frota .kpi'); await p.waitForTimeout(3500); await foto('01-visao');
    await p.locator('#v-criticos').scrollIntoViewIfNeeded(); await foto('02-visao-baixo');
    await p.click('[data-tela=frota]'); await p.waitForSelector('#f-kpis .kpi'); await p.waitForTimeout(3500); await foto('03-frota');
    await p.locator('#f-tbody').scrollIntoViewIfNeeded(); await foto('04-veiculos');
    await p.locator('#f-tbody tr.clic').first().click(); await p.waitForSelector('#g-viagens'); await p.waitForTimeout(2500); await foto('05-veiculo');
    await p.keyboard.press('Escape');
    // seleção de linhas pela lista suspensa: só a 629
    await p.click('.multi-btn'); await p.click('.multi-acoes [data-a=nenhuma]'); await p.fill('.multi-pop input[type=search]', '629');
    await p.check('.multi-pop input[data-l="629"]'); await foto('06-seletor'); await p.click('[data-a=aplicar]');
    await p.waitForSelector('#f-linhas .linha-bloco'); await p.waitForTimeout(2500); await p.click('#conteudo'); await foto('07-frota-629');
    await p.click('[data-tela=alertas]'); await p.waitForSelector('#a-lista .alerta-linha'); await p.waitForTimeout(2500); await foto('08-alertas');
    // alerta com aviso público sugerido
    const id = await p.evaluate(() => S.alertas.find(a => a.linha === '629' && a.triagem.recomendacao === 'avisar' && a.detectado_em <= S.t).id_evento);
    await p.locator(`[data-id="${id}"]`).click(); await p.waitForSelector('#d-publicar'); await p.waitForTimeout(2000); await foto('09-alerta-detalhe');
    await p.click('#d-publicar'); await p.waitForSelector('.registro'); await p.waitForTimeout(500); await foto('10-aviso-publicado');
    const csv = await p.evaluate(() => fetch('/api/export/decisoes.csv').then(r => r.text()));
    if (!csv.includes(id)) throw Error('decisão não foi para o banco');
    // assédio: sem controle de aviso
    const ass = await p.evaluate(() => (S.alertas.find(a => a.tipo === 'assedio') || {}).id_evento);
    if (ass) { await p.locator(`[data-id="${ass}"]`).click(); await p.waitForSelector('#d-atalho'); await p.waitForTimeout(1200);
      if (await p.locator('#d-texto').count()) throw Error('assédio com texto de aviso'); await foto('11-assedio'); }
    // lote
    await p.click('.multi-btn'); await p.click('.multi-acoes [data-a=todas]'); await p.click('[data-a=aplicar]'); await p.waitForSelector('#a-lista input[data-ck]'); await p.waitForTimeout(800);
    const cks = p.locator('#a-lista input[data-ck]'); await cks.nth(0).check(); await cks.nth(1).check(); await cks.nth(2).check();
    await p.selectOption('#l-estado', 'em_analise'); await p.click('#l-aplicar'); await p.click('#l-aplicar'); await p.waitForTimeout(1200); await foto('12-lote');
    const g = await p.evaluate(() => fetch('/api/export/gestao.csv').then(r => r.text()));
    if ((g.match(/em_analise/g) || []).length < 3) throw Error('lote não gravou');
    await p.setViewportSize({ width: 1366, height: 768 }); await p.click('[data-tela=visao]'); await p.waitForTimeout(2500); await foto('13-visao-1366'); await p.click('[data-tela=frota]'); await p.waitForTimeout(2500); await foto('14-frota-1366');
    console.log(JSON.stringify({ erros, overflow: await p.evaluate(() => document.documentElement.scrollWidth > innerWidth) }));
    if (erros.length) process.exitCode = 1;
  } catch (e) { console.error(e); await foto('99-erro'); process.exitCode = 1; console.log(JSON.stringify({ erros })); }
  finally { await p.evaluate(() => fetch('/api/limpar', { method: 'POST' })).catch(() => {}); await b.close(); }
})();
