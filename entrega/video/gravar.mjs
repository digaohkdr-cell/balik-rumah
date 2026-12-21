// Grava as telas reais do sistema local com o Chrome instalado. Uso: node gravar.mjs PASTA URL [cenas]
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
const [,, DIR, URL_, SO] = process.argv;
const W = 375, H = 760, sleep = ms => new Promise(r => setTimeout(r, ms));
const chrome = spawn('C:/Program Files/Google/Chrome/Application/chrome.exe', ['--headless=new', '--remote-debugging-port=9333',
  '--user-data-dir=' + path.join(DIR, 'perfil'), '--no-first-run', '--hide-scrollbars', '--disable-gpu', '--force-device-scale-factor=2', '--disable-renderer-backgrounding', '--disable-backgrounding-occluded-windows', '--disable-background-timer-throttling', '--lang=en-GB', 'about:blank'], { stdio: 'ignore' });
let ws, n = 0; const espera = new Map();
async function ligar() {
  for (let i = 0; i < 50; i++) { try {
    const j = await (await fetch('http://127.0.0.1:9333/json/version')).json();
    ws = new WebSocket(j.webSocketDebuggerUrl); await new Promise((a, b) => { ws.onopen = a; ws.onerror = b; }); break;
  } catch { await sleep(200); } }
  ws.onmessage = m => { const d = JSON.parse(m.data); const p = espera.get(d.id); if (!p) return; espera.delete(d.id);
    d.error ? p[1](new Error(d.error.message)) : p[0](d.result); };
}
const cdp = (method, params = {}, sessionId) => new Promise((a, b) => { espera.set(++n, [a, b]); ws.send(JSON.stringify({ id: n, method, params, sessionId })); });
class Fone {
  static async novo(nome, ctx) {
    const f = new Fone(); f.nome = nome;
    fones.push(f); f.ctx = ctx || (await cdp('Target.createBrowserContext')).browserContextId;
    const { targetId } = await cdp('Target.createTarget', { url: 'about:blank', browserContextId: f.ctx, newWindow: true, width: W, height: H });
    f.s = (await cdp('Target.attachToTarget', { targetId, flatten: true })).sessionId;
    await f.c('Page.enable'); await f.c('DOM.enable'); await f.c('Runtime.enable');
    await f.c('Emulation.setDeviceMetricsOverride', { width: W, height: H, deviceScaleFactor: 0, mobile: true });
    await f.c('Emulation.setFocusEmulationEnabled', { enabled: true });
    return f;
  }
  c(m, p) { return cdp(m, p, this.s); }
  async js(e) { const r = await this.c('Runtime.evaluate', { expression: e, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(this.nome + ': ' + (r.exceptionDetails.exception?.description || r.exceptionDetails.text) + ' <- ' + e.slice(0, 120)); return r.result.value; }
  async ate(e, ms = 15000) { const t = Date.now(); while (Date.now() - t < ms) { try { if (await this.js(`!!(${e})`)) return; } catch {} await sleep(80); } throw new Error(this.nome + ' esperou: ' + e); }
  async ir(p) { await this.c('Page.navigate', { url: p.startsWith('http') ? p : URL_ + p }); await sleep(250); await this.ate(`document.readyState==='complete' && document.querySelector('h1')`); await sleep(300); }
  async rolar(e, off = 90) { await this.js(`(()=>{const x=${e};window.scrollTo({top:Math.max(0,x.getBoundingClientRect().top+scrollY-${off}),behavior:'smooth'})})()`); await sleep(650); }
  async tocar(e, fazer = true) { // mostra onde o dedo toca e clica de verdade
    await this.ate(e);
    const ler = () => this.js(`(()=>{const b=(${e}).getBoundingClientRect();return [b.left+b.width/2,b.top+b.height/2]})()`);
    let r = await ler(); for (let i = 0; i < 40; i++) { await sleep(70); const x = await ler(); if (Math.abs(x[1] - r[1]) < 1) break; r = x; }
    if (r[1] < 60 || r[1] > H - 60) { await this.rolar(e, H / 2); return this.tocar(e, fazer); }
    await this.js(`(()=>{const d=document.createElement('div');d.style.cssText='position:fixed;z-index:99999;pointer-events:none;width:46px;height:46px;border-radius:50%;background:rgba(240,180,41,.55);border:3px solid #1B2530;left:${r[0] - 26}px;top:${r[1] - 26}px;transition:opacity .35s';document.body.appendChild(d);setTimeout(()=>d.style.opacity=0,450);setTimeout(()=>d.remove(),850)})()`);
    await sleep(320);
    if (fazer) for (const type of ['mousePressed', 'mouseReleased']) await this.c('Input.dispatchMouseEvent', { type, x: r[0], y: r[1], button: 'left', clickCount: 1 });
    await sleep(200);
  }
  async digitar(e, txt, ms = 45) { await this.tocar(e); await this.js(`(${e}).focus()`); for (const k of txt) { await this.c('Input.insertText', { text: k }); await sleep(ms); } }
  async arquivos(sel, files) { const { root } = await this.c('DOM.getDocument', {}); const { nodeId } = await this.c('DOM.querySelector', { nodeId: root.nodeId, selector: sel }); await this.c('DOM.setFileInputFiles', { nodeId, files }); }
  gravar(cena) {
    const d = path.join(DIR, `q${cena}_${this.nome}`); fs.rmSync(d, { recursive: true, force: true }); fs.mkdirSync(d);
    this.on = true; const t0 = Date.now(); const q = [];
    this.fim = (async () => { while (this.on) { const t = Date.now(); try {
        const { data } = await Promise.race([this.c('Page.captureScreenshot', { format: 'jpeg', quality: 90, optimizeForSpeed: true }), sleep(700).then(() => { throw 0; })]);
        const f = String(q.length).padStart(5, '0') + '.jpg'; fs.writeFileSync(path.join(d, f), data, 'base64'); q.push([f, t - t0]);
      } catch { await sleep(30); } const g = Date.now() - t; if (g < 45) await sleep(45 - g); }
      const total = Date.now() - t0; let s = 'ffconcat version 1.0\n';
      q.forEach((x, i) => { s += `file ${x[0]}\nduration ${(((q[i + 1]?.[1] ?? total) - (i ? x[1] : 0)) / 1000).toFixed(3)}\n`; });
      fs.writeFileSync(path.join(d, 'lista.txt'), s + `file ${q.at(-1)[0]}\n`); console.log(cena, this.nome, q.length, 'quadros', (total / 1000).toFixed(1), 's'); })();
  }
  async parar() { this.on = false; await this.fim; }
}
const fones = [];
const cenas = JSON.parse(fs.readFileSync(new URL('./cenas.json', import.meta.url)));
const durs = JSON.parse(fs.readFileSync(path.join(DIR, 'duracoes.json')));
let t0; const relogio = c => { t0 = Date.now(); const ini = durs[c].inicios; return async (i, mais = 0) => { const f = t0 + (ini[i] + mais) * 1000 - Date.now(); if (f > 0) await sleep(f); else if (f < -400) console.log('  atraso cena', c, 'frase', i, (-f / 1000).toFixed(1), 's'); }; };
const fimDe = async c => { const f = t0 + durs[c].total * 1000 - Date.now(); if (f > 0) await sleep(f); else console.log('  cena', c, 'passou', (-f / 1000).toFixed(1), 's'); };
const quer = c => !SO || SO.split(',').includes(c);
const foto = v => path.resolve(DIR, `tofu_${v}.jpg`);
const btn = t => `[...document.querySelectorAll('button,a.btn')].find(b=>b.textContent.trim()===${JSON.stringify(t)}&&b.offsetParent)`;
const cartao = `[...document.querySelectorAll('#cards li')].find(l=>!/synthetic demo/i.test(l.textContent))`;
try {
  await ligar();
  const dono = await Fone.novo('dono'), achou = await Fone.novo('achou');
  // preparo, fora da gravacao: o dono cadastra o Tofu com dois desenhos
  await dono.ir('/register.html');
  await dono.arquivos('#photos input[type=file]', [foto('reg1'), foto('reg2')]);
  await dono.ate(`document.querySelectorAll('#photos img').length>=2`); await dono.ate(`!document.getElementById('save').disabled`, 25000);
  await dono.js(`document.querySelector('input[name=species][value=dog]').click();document.getElementById('colour').value='3';document.getElementById('area').value='Demo District North';document.getElementById('name').value='Tofu';document.getElementById('secret').value='blue sock tail'`);
  await dono.js(`document.getElementById('save').click()`); await dono.ate(`/Tofu/.test(document.getElementById('pets').innerText)`, 25000);
  let a;
  if (quer('1')) { await achou.ir('/index.html'); achou.gravar('1'); a = relogio('1'); await a(1); await achou.rolar(`document.querySelector('main').lastElementChild`, 300); await a(1, 2.8); await achou.js(`window.scrollTo({top:0,behavior:'smooth'})`); await sleep(700); await achou.tocar(`document.querySelector('main a[href*="found"]')`); await fimDe('1'); await achou.parar(); }
  // 2: foto nova
  await achou.ir('/found.html'); achou.gravar('2'); a = relogio('2');
  await sleep(500); await achou.tocar(`document.querySelector('#photo-field label, #photo label, #photo button, #photo input')`, false);
  await achou.arquivos('#photo input[type=file]', [foto('found')]); await achou.ate(`document.querySelector('#photo img')`);
  await a(0, 2.6); await achou.tocar(`document.querySelector('input[name=species][value=dog]').labels[0]`);
  await achou.digitar(`document.getElementById('area')`, 'Demo District North', 25);
  await achou.ate(`!document.getElementById('search').disabled`); await achou.tocar(`document.getElementById('search')`);
  await achou.ate(`document.querySelectorAll('#cards li').length`, 25000); await sleep(300);
  await achou.rolar(`document.getElementById('results-title')`); await a(2); await sleep(600);
  await achou.rolar(`document.querySelector('#cards li')`, 60); await a(3); await achou.rolar(`document.querySelectorAll('#cards li')[1]`, 60); await a(3, 2.4); await achou.rolar(`document.querySelectorAll('#cards > li')[2]`, 60);
  await fimDe('2'); await achou.parar();
  console.log('posicao do Tofu:', await achou.js(`[...document.querySelectorAll('#cards > li')].map(l=>l.innerText.slice(0,60).replace(/\\n/g,' ')).join(' | ')`));
  // 3: dois celulares
  await achou.rolar(cartao, 100); await dono.ir('/register.html');
  achou.gravar('3'); dono.gravar('3'); a = relogio('3');
  await sleep(500); await achou.tocar(`[...(${cartao}).querySelectorAll('button')].find(b=>/Contact/.test(b.textContent))`);
  await achou.ate(`location.pathname.includes('chat') && document.getElementById('chat-state')?.textContent`); await achou.rolar(`document.getElementById('pair')`, 80);
  await dono.ir('/chat.html'); await a(0, 2.4); await dono.tocar(`document.querySelector('#list a')`); await dono.ate(`document.getElementById('mark')?.offsetParent`);
  await dono.rolar(`document.getElementById('mark')`, 380); await a(1, .8); await dono.digitar(`document.getElementById('mark')`, 'blue sock tail', 40); await dono.tocar(`document.getElementById('mark-btn')`);
  await dono.ate(`document.getElementById('msg')?.offsetParent && !document.getElementById('send-btn').disabled`);
  await achou.js(`document.dispatchEvent(new Event('visibilitychange'))`); // a pagina ja relê a conversa quando volta a ficar visivel
  await achou.ate(`document.getElementById('msg')?.offsetParent && !document.getElementById('send-btn').disabled`, 15000);
  await achou.rolar(`document.getElementById('msg-form')`, 420); await dono.rolar(`document.getElementById('msg-form')`, 420);
  await a(2); await achou.digitar(`document.getElementById('msg')`, 'Call me: 012-345 6789', 35); await achou.tocar(`document.getElementById('send-btn')`); await sleep(500);
  await achou.js(`document.getElementById('notice').scrollIntoView({block:'center',behavior:'smooth'})`);
  await fimDe('3'); await sleep(900); await achou.parar(); await dono.parar();
  // 4: perdido e de volta
  await dono.ir('/lost.html'); dono.gravar('4'); a = relogio('4'); await sleep(500);
  await dono.tocar(`document.getElementById('mark')`); await dono.ate(`document.getElementById('confirm-yes').offsetParent`); await dono.tocar(`document.getElementById('confirm-yes')`);
  await dono.ate(`document.getElementById('poster-link').offsetParent`); await a(0, 2.6); await dono.tocar(`document.getElementById('poster-link')`); await dono.ate(`location.pathname.includes('poster')`); await sleep(400);
  await a(1, -.4); await dono.ir('/lost.html'); await dono.tocar(`document.getElementById('found')`); await dono.ate(btn('Support a shelter') + `||document.querySelector('a[href="support.html"].btn')`);
  await dono.rolar(`document.querySelector('main a[href="support.html"].btn')`, 330); await fimDe('4'); await sleep(500); await dono.parar();
  // 5: apoio e painel
  await dono.js(`document.querySelector('main a[href="support.html"].btn').click()`); await dono.ate(`document.getElementById('pay-btn')?.offsetParent`); await sleep(400);
  dono.gravar('5'); a = relogio('5'); await a(0, 1.6); await dono.rolar(`document.getElementById('shelter')`, 150); await a(0, 4.4); await dono.rolar(`document.getElementById('pay-btn')`, 480); await a(1, -.3); await dono.tocar(`document.getElementById('pay-btn')`);
  await a(2, -.2); await dono.ir('/panel.html'); await dono.ate(`document.getElementById('lines').children.length`); await dono.rolar(`document.getElementById('receipt-title')`, 90); await a(2, 3.2); await dono.rolar(`document.getElementById('rows')`, 160);
  await fimDe('5'); await dono.parar();
  // 8
  await achou.ir('/found.html'); achou.gravar('8'); a = relogio('8'); await a(1); await achou.rolar(`document.getElementById('search')`, 420); await a(2); await achou.js(`window.scrollTo({top:0,behavior:'smooth'})`); await fimDe('8'); await achou.parar();
  console.log('GRAVADO');
} catch (e) { console.log('ERRO', e.message); for (const f of fones) { const { data } = await f.c('Page.captureScreenshot', { format: 'png' }); fs.writeFileSync(path.join(DIR, 'erro_' + f.nome + '.png'), data, 'base64'); } process.exitCode = 1; } finally { chrome.kill(); process.exit(); }
