// Основной процесс: окно, протоколы app:// (интерфейс) и docfile:// (документы с Range),
// Python-ядро (JSON Lines), диалоги, режим автоматических замеров (--test-scenario=путь.json).
const { app, BrowserWindow, ipcMain, dialog, protocol, net, shell } = require('electron');
const path = require('path');
const fs = require('fs');
const { spawn } = require('child_process');
const { Readable } = require('stream');
const { pathToFileURL } = require('url');
const readline = require('readline');

// установленная программа: ядро и значок — в resources; DOCCONV_ROOT — корень проекта для автотестов сборки
const PACKED = app.isPackaged;
const ROOT = process.env.DOCCONV_ROOT || (PACKED ? process.resourcesPath : path.resolve(__dirname, '..'));
const ICON = PACKED ? path.join(process.resourcesPath, 'app.ico') : path.join(__dirname, '..', 'build', 'app.ico');
const UI = path.join(__dirname, 'renderer');
const PDFJS = path.join(__dirname, 'node_modules', 'pdfjs-dist');
const TEST_OUT = (process.argv.find(a => a.startsWith('--test-scenario=')) || '').split('=').slice(1).join('=');
// только для автотестов: звук «микрофона» из файла WAV (проверка диктовки без человека у микрофона)
const FAKE_AUDIO = TEST_OUT ? (process.argv.find(a => a.startsWith('--fake-audio=')) || '').split('=').slice(1).join('=') : '';
if (FAKE_AUDIO) {
  app.commandLine.appendSwitch('use-fake-device-for-media-stream');
  app.commandLine.appendSwitch('use-fake-ui-for-media-stream');
  app.commandLine.appendSwitch('use-file-for-fake-audio-capture', FAKE_AUDIO);
}

protocol.registerSchemesAsPrivileged([
  { scheme: 'app', privileges: { standard: true, secure: true, supportFetchAPI: true, corsEnabled: true } },
  { scheme: 'docfile', privileges: { standard: true, secure: true, supportFetchAPI: true, corsEnabled: true, stream: true } },
]);

// ------------------------------------------------------------------ Python-ядро
class Core {
  constructor() { this.seq = 0; this.wait = new Map(); this.start(); }
  start() {
    const frozen = path.join(process.resourcesPath, 'core', 'docconv-core.exe');
    const [exe, args, cwd] = PACKED
      ? [frozen, [], path.dirname(frozen)]
      : [process.env.DOCCONV_PYTHON || path.join(ROOT, '.venv', 'Scripts', 'python.exe'), ['-m', 'docconv.core'], path.resolve(__dirname, '..')];
    this.proc = spawn(exe, args, {
      cwd, windowsHide: true,
      env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' },
    });
    this.ready = new Promise(res => { this._ready = res; });
    readline.createInterface({ input: this.proc.stdout }).on('line', line => this.onLine(line));
    readline.createInterface({ input: this.proc.stderr }).on('line', line => log('[core] ' + line));
    this.proc.on('exit', code => {
      log(`[core] завершилось с кодом ${code}`);
      for (const [, w] of this.wait) w.reject(new Error('Ядро остановилось; перезапуск'));
      this.wait.clear();
      if (!app.isQuitting) setTimeout(() => this.start(), 500);
    });
  }
  onLine(line) {
    let msg; try { msg = JSON.parse(line); } catch { return log('[core?] ' + line); }
    if (msg.event === 'ready') {
      // язык отчётов ядра переживает перезапуск ядра
      if (this.lang) this.proc.stdin.write(JSON.stringify({ id: ++this.seq, method: 'set_lang', params: this.lang }) + '\n');
      return this._ready(msg);
    }
    if (msg.event) return broadcast('core-event', msg);
    const w = this.wait.get(msg.id); if (!w) return;
    this.wait.delete(msg.id);
    if (msg.error) {
      if (msg.error.kind !== 'Cancelled') errLog(`[ядро] ${w.method}: ${msg.error.kind}: ${msg.error.message}`);
      return w.reject(Object.assign(new Error(msg.error.message), { kind: msg.error.kind }));
    }
    const r = msg.result;
    // списки и простые значения — как есть; к объектам добавляем время выполнения в ядре
    w.resolve(r && typeof r === 'object' && !Array.isArray(r) ? { ...r, _ms: msg.ms } : r);
  }
  async call(method, params) {
    if (method === 'set_lang') this.lang = params;
    await this.ready;
    const id = ++this.seq;
    return new Promise((resolve, reject) => {
      this.wait.set(id, { resolve, reject, method });
      this.proc.stdin.write(JSON.stringify({ id, method, params }) + '\n');
    });
  }
}

const logFile = path.join(process.env.LOCALAPPDATA || app.getPath('temp'), 'docconv', 'studio.log');
fs.mkdirSync(path.dirname(logFile), { recursive: true });
function log(s) { try { fs.appendFileSync(logFile, `${new Date().toISOString()} ${s}\n`); } catch {} }
// Журнал ошибок и замечаний в личной папке «Ошибки». Из исходников — папка проекта; установленная программа
// пишет туда, только если на этом компьютере есть файл %LOCALAPPDATA%\docconv\errors-dir.txt с путём к папке
// (в установщик и в git он не входит). В автотестах журнал не ведётся.
function errDir() {
  if (TEST_OUT) return null;
  if (!PACKED) return path.resolve(__dirname, '..', 'Ошибки');
  try { const d = fs.readFileSync(path.join(path.dirname(logFile), 'errors-dir.txt'), 'utf8').trim(); return d || null; } catch { return null; }
}
const ERR_DIR = errDir();
let lastErr = '', lastErrAt = 0;
function errLog(s) {
  if (!ERR_DIR) return;
  const now = Date.now();
  if (s === lastErr && now - lastErrAt < 5000) return;          // одно и то же подряд — один раз
  lastErr = s; lastErrAt = now;
  try { fs.mkdirSync(ERR_DIR, { recursive: true }); fs.appendFileSync(path.join(ERR_DIR, 'журнал.log'), `${new Date().toLocaleString('ru')}  ${s}\n`); } catch {}
}
ipcMain.on('err:log', (_e, s) => errLog(String(s).slice(0, 4000)));
process.on('uncaughtException', e => { log('[main] ' + e.stack); errLog('[основной процесс] ' + e.stack); });
function broadcast(ch, msg) { for (const w of BrowserWindow.getAllWindows()) w.webContents.send(ch, msg); }

// ------------------------------------------------------------------ протоколы
function contentType(p) {
  return { '.html': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css',
    '.svg': 'image/svg+xml', '.json': 'application/json', '.wasm': 'application/wasm', '.pdf': 'application/pdf',
    '.bcmap': 'application/octet-stream', '.pfb': 'application/octet-stream', '.ttf': 'font/ttf' }[path.extname(p).toLowerCase()]
    || 'application/octet-stream';
}

function serveFile(file, req) {
  let st;
  try { st = fs.statSync(file); } catch { return new Response('not found', { status: 404 }); }
  const range = req.headers.get('range');
  const headers = { 'Content-Type': contentType(file), 'Accept-Ranges': 'bytes', 'Cache-Control': 'no-store' };
  if (range) {                                  // pdf.js читает большие файлы кусками
    const m = /bytes=(\d*)-(\d*)/.exec(range);
    let start = m[1] ? +m[1] : 0, end = m[2] ? +m[2] : st.size - 1;
    if (!m[1]) { start = Math.max(0, st.size - +m[2]); end = st.size - 1; }
    end = Math.min(end, st.size - 1);
    return new Response(Readable.toWeb(fs.createReadStream(file, { start, end })), {
      status: 206, headers: { ...headers, 'Content-Range': `bytes ${start}-${end}/${st.size}`, 'Content-Length': String(end - start + 1) } });
  }
  if (req.method === 'HEAD') return new Response(null, { status: 200, headers: { ...headers, 'Content-Length': String(st.size) } });
  return new Response(Readable.toWeb(fs.createReadStream(file)), { status: 200, headers: { ...headers, 'Content-Length': String(st.size) } });
}

function registerProtocols() {
  protocol.handle('app', req => {
    const u = new URL(req.url);
    const rel = decodeURIComponent(u.pathname).replace(/^\/+/, '');
    const base = u.host === 'pdfjs' ? PDFJS : UI;
    const file = path.normalize(path.join(base, rel));
    if (!file.startsWith(base)) return new Response('forbidden', { status: 403 });
    return serveFile(file, req);
  });
  protocol.handle('docfile', req => {
    const u = new URL(req.url);                 // docfile://f/<закодированный путь>
    const file = decodeURIComponent(u.pathname.slice(1));
    return serveFile(file, req);
  });
}

// ------------------------------------------------------------------ окно
let core, win;
function createWindow() {
  win = new BrowserWindow({
    width: 1560, height: 980, minWidth: 980, minHeight: 640, show: false, backgroundColor: '#F3F4F6',
    title: 'DocConv Studio', autoHideMenuBar: true,
    icon: ICON,
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, sandbox: false,
      backgroundThrottling: false, spellcheck: false },
  });
  win.setMenuBarVisibility(false);
  win.loadURL('app://ui/index.html' + (TEST_OUT ? '?test=1' : ''));
  win.once('ready-to-show', () => { win.show(); if (TEST_OUT) win.focus(); });
  win.webContents.on('console-message', (e) => {
    const { level, message, sourceId, lineNumber } = e;
    if (TEST_OUT) try { fs.appendFileSync(TEST_OUT.replace(/\.json$/i, '') + '.console.log', `${new Date().toISOString().slice(11, 19)} ${message}\n`); } catch {}   // ход автотеста
    if (level === 'error' || level === 3) { errors.push(`${message} (${sourceId}:${lineNumber})`); log('[ui] ' + message); errLog(`[интерфейс] ${message} (${sourceId}:${lineNumber})`); }
    else if (level === 'warning' || level === 2) errLog(`[предупреждение] ${message}`);      // pdf.js: шрифты, повреждённые части файла
  });
  win.webContents.on('render-process-gone', (_e, d) => { errors.push('renderer gone: ' + d.reason); log('renderer gone ' + d.reason); errLog('[интерфейс] процесс завершился: ' + d.reason); });
  win.on('close', e => {
    if (win.forceClose || TEST_OUT) return;
    e.preventDefault();
    win.webContents.send('app-close-request');
  });
}
const errors = [];

// одна копия программы: файл, открытый из проводника («Открыть с помощью»), — вкладкой в уже открытом окне
const DOC_RX = /\.(pdf|docx?|xlsx?|odt|ods|rtf|pptx?|png|jpe?g|tiff?|bmp|gif|webp)$/i;
const fileArgs = argv => argv.slice(1).filter(a => !a.startsWith('--') && DOC_RX.test(a) && fs.existsSync(a)).map(a => path.resolve(a));
let pendingFiles = fileArgs(process.argv);
if (!TEST_OUT && !app.requestSingleInstanceLock()) app.quit();
app.on('second-instance', (_e, argv) => {
  if (!win) return;
  if (win.isMinimized()) win.restore();
  win.focus();
  const f = fileArgs(argv);
  if (f.length) win.webContents.send('open-files', f);
});
ipcMain.handle('app:initial-files', () => { const f = pendingFiles; pendingFiles = []; return f; });

app.whenReady().then(() => {
  registerProtocols();
  core = new Core();
  createWindow();
});
app.on('before-quit', () => { app.isQuitting = true; try { core.proc.stdin.write('{"method":"shutdown"}\n'); } catch {} });
app.on('window-all-closed', () => app.quit());

// ------------------------------------------------------------------ IPC
ipcMain.handle('core', (_e, method, params) => core.call(method, params));
ipcMain.handle('dialog:open', async (_e, opts) => {
  const r = await dialog.showOpenDialog(win, { properties: ['openFile', 'multiSelections'], ...opts });
  return r.canceled ? [] : r.filePaths;
});
ipcMain.handle('dialog:save', async (_e, opts) => {
  const r = await dialog.showSaveDialog(win, opts);
  return r.canceled ? null : r.filePath;
});
ipcMain.handle('dialog:dir', async (_e, opts) => {
  const r = await dialog.showOpenDialog(win, { properties: ['openDirectory', 'createDirectory'], ...opts });
  return r.canceled ? null : r.filePaths[0];
});
ipcMain.handle('shell:show', (_e, p) => shell.showItemInFolder(p));

// ---- ODA File Converter: официальный установщик с opendesign.com, запускается с обычным окном установки
const ODA_URL = 'https://www.opendesign.com/guestfiles/get?filename=ODAFileConverter_QT6_vc16_amd64dll.msi';
ipcMain.handle('oda:install', async () => {
  try {
    const r = await fetch(ODA_URL);
    if (!r.ok) return { ok: false, error: `HTTP ${r.status}` };
    const buf = Buffer.from(await r.arrayBuffer());
    if (buf.length < 1e6 || buf.readUInt32LE(0) !== 0xE011CFD0) return { ok: false, error: 'not an MSI' };
    const f = path.join(app.getPath('temp'), 'ODAFileConverter_setup.msi');
    fs.writeFileSync(f, buf);
    const err = await shell.openPath(f);
    return err ? { ok: false, error: err } : { ok: true };
  } catch (e) { return { ok: false, error: e.message }; }
});

// ---- печать: страницы-картинки (их готовит ядро) в скрытом окне, каждая — на листе своего размера;
// системное окно печати Windows (принтер, диапазон страниц, копии). toPdf — для автотестов: вместо принтера в PDF.
ipcMain.handle('print:pages', async (_e, { dir, pages, title, toPdf }) => {
  const sizes = [...new Set(pages.map(p => `${p.w}x${p.h}`))];
  const cls = Object.fromEntries(sizes.map((s, i) => [s, `s${i}`]));
  const css = sizes.map(s => { const [w, h] = s.split('x'); return `@page ${cls[s]} { size: ${w}mm ${h}mm; margin: 0 }\n.${cls[s]} { page: ${cls[s]}; width: ${w}mm; height: ${h}mm }`; }).join('\n');
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const body = pages.map((p, i) => `<img class="${cls[`${p.w}x${p.h}`]}" src="${pathToFileURL(p.path).href}"${i < pages.length - 1 ? ' style="break-after: page"' : ''}>`).join('\n');
  const html = path.join(dir, 'print.html');
  fs.writeFileSync(html, `<!doctype html><html><head><meta charset="utf-8"><title>${esc(title || 'DocConv Studio')}</title><style>\n`
    + `@page { margin: 0 }\nhtml, body { margin: 0; padding: 0 }\nimg { display: block; object-fit: fill }\n${css}\n</style></head><body>\n${body}\n</body></html>`);
  const pw = new BrowserWindow({ show: false, parent: win, webPreferences: { sandbox: true, contextIsolation: true, javascript: false } });
  const cleanup = () => { try { pw.destroy(); } catch {} setTimeout(() => { try { fs.rmSync(dir, { recursive: true, force: true }); } catch {} }, 2000); };
  try {
    await pw.loadFile(html);
    if (toPdf) {
      const data = await pw.webContents.printToPDF({ preferCSSPageSize: true, printBackground: true, margins: { marginType: 'none' } });
      fs.writeFileSync(toPdf, data);
      return { ok: true, pdf: toPdf };
    }
    return await new Promise(resolve => pw.webContents.print({ silent: false, printBackground: true, margins: { marginType: 'none' } },
      (ok, reason) => resolve({ ok, reason: ok ? '' : reason })));
  } finally { cleanup(); }
});
ipcMain.handle('app:close-confirmed', () => { win.forceClose = true; win.close(); });
const TEST_PART = (process.argv.find(a => a.startsWith('--test-part=')) || '').split('=')[1] || 'all';
ipcMain.handle('app:info', () => ({ test: !!TEST_OUT, part: TEST_PART, fakeAudio: !!FAKE_AUDIO, root: ROOT, version: require('./package.json').version }));

// ---- автоматические замеры: настоящие события мыши и снимки окна
ipcMain.handle('test:mouse', async (_e, events) => {
  for (const ev of events) {
    if (ev.wait) { await new Promise(r => setTimeout(r, ev.wait)); continue; }
    win.webContents.sendInputEvent(ev);
  }
});
ipcMain.handle('test:shot', async (_e, name) => {
  const img = await win.webContents.capturePage();
  const dir = path.join(ROOT, 'out', 'studio');
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, name), img.toPNG());
});
ipcMain.handle('test:done', (_e, report) => {
  report.console_errors = errors;
  fs.mkdirSync(path.dirname(TEST_OUT), { recursive: true });
  fs.writeFileSync(TEST_OUT, JSON.stringify(report, null, 1), 'utf-8');
  setTimeout(() => app.exit(0), 200);
});
