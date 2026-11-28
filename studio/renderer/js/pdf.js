// Отрисовка страниц через pdf.js: файлы читаются частями (Range), очередь с приоритетом видимых,
// отмена ушедших с экрана, LRU-кэш готовых изображений.
import * as pdfjs from 'app://pdfjs/build/pdf.min.mjs';

pdfjs.GlobalWorkerOptions.workerSrc = 'app://pdfjs/build/pdf.worker.min.mjs';

const docs = new Map();         // путь → Promise<PDFDocumentProxy>

export function openPdf(src) {
  if (!docs.has(src)) {
    const task = pdfjs.getDocument({
      url: window.host.docUrl(src),
      rangeChunkSize: 1 << 16,
      disableAutoFetch: true,          // не тянуть весь файл: только нужные страницы
      disableStream: false,
      cMapUrl: 'app://pdfjs/cmaps/', cMapPacked: true,
      standardFontDataUrl: 'app://pdfjs/standard_fonts/',
      wasmUrl: 'app://pdfjs/wasm/',
      isEvalSupported: false,
      enableXfa: false,
    });
    docs.set(src, task.promise);
  }
  return docs.get(src);
}

/** Файл перезаписан — закрыть загруженный документ (дальнейшие Range-запросы читали бы новый файл). */
export function forget(src) {
  const p = docs.get(src);
  docs.delete(src);
  for (const k of [...hot.keys()]) if (k.startsWith(src + '|')) hot.delete(k);
  p?.then(d => d.destroy()).catch(() => {});
}

export async function pageSizes(src) {
  const pdf = await openPdf(src);
  const out = [];
  // размеры страниц: первая и затем по мере загрузки; для 1000 страниц getPage дешёвый (без отрисовки)
  for (let i = 1; i <= pdf.numPages; i++) {
    const pg = await pdf.getPage(i);
    const vp = pg.getViewport({ scale: 1 });
    out.push({ w: vp.width, h: vp.height, rotate: pg.rotate });
  }
  return { count: pdf.numPages, sizes: out };
}

// ------------------------------------------------------------------ кэш изображений
class LRU {
  constructor(maxBytes) { this.max = maxBytes; this.map = new Map(); this.bytes = 0; }
  get(k) { const v = this.map.get(k); if (v) { this.map.delete(k); this.map.set(k, v); } return v; }
  set(k, v, bytes) {
    if (this.map.has(k)) this.delete(k);
    this.map.set(k, { v, bytes }); this.bytes += bytes;
    while (this.bytes > this.max && this.map.size > 1) {
      const [old, e] = this.map.entries().next().value;
      this.map.delete(old); this.bytes -= e.bytes; e.v.close?.();
    }
  }
  delete(k) { const e = this.map.get(k); if (e) { this.map.delete(k); this.bytes -= e.bytes; } }
}
const cache = new LRU(320 * 2 ** 20);   // ~320 МБ: миниатюры (~60 МБ) + страницы просмотра

// ------------------------------------------------------------------ очередь отрисовки
const queue = [];               // {key, job, resolve, reject, prio, gen}
let running = 0;
const MAX_PARALLEL = 2;
export const renderState = { paused: false };

function pump() {
  while (running < MAX_PARALLEL && queue.length && !renderState.paused) {
    queue.sort((a, b) => b.prio - a.prio);
    const t = queue.shift();
    running++;
    t.job().then(t.resolve, t.reject).finally(() => { running--; pump(); });
  }
}
export function resume() { renderState.paused = false; pump(); }
export function pause() { renderState.paused = true; }

const pending = new Map();      // key → promise (одна отрисовка на ключ)

// Слои (OCG): видимость по имени слоя для файла и «подсветка» одного слоя (остальные бледнее).
const layerView = new Map();    // путь → {state: {имя: bool}, highlight: имя|null, key}
export function setLayerView(src, state, highlight = null) {
  if (!state && !highlight) { layerView.delete(src); return; }
  layerView.set(src, { state: state || {}, highlight, key: JSON.stringify([state, highlight]) });
}
export const layerKey = src => layerView.get(src)?.key || '';
async function occFor(pdf, lv, only = null) {
  const occ = await pdf.getOptionalContentConfig();
  for (const [id, g] of [...occ]) {                     // pdf.js 6: конфигурация перебирается как [id, группа]
    const vis = only ? g.name === only : (lv.state[g.name] ?? g.visible ?? true);
    occ.setVisibility(id, vis, false);
  }
  return occ;
}

/**
 * Изображение страницы шириной targetW CSS-пикселей (с учётом devicePixelRatio).
 * Возвращает ImageBitmap; повторные запросы — из кэша.
 */
export function renderPage(page, targetW, prio = 0, isCancelled = () => false) {
  const dpr = window.devicePixelRatio || 1;
  const bucket = Math.ceil(targetW * dpr / 32) * 32;            // шаг 32 px — меньше повторных отрисовок при масштабе
  const key = page.kind === 'pdf' ? `${page.src}|${page.index}|${page.rotate}|${bucket}|${layerKey(page.src)}` : `${page.kind}|${page.w}x${page.h}|${page.rotate}|${page.title || ''}|${bucket}`;
  const hit = cache.get(key);
  if (hit) return Promise.resolve(hit.v);
  if (pending.has(key)) return pending.get(key);
  const p = new Promise((resolve, reject) => {
    queue.push({
      key, prio, resolve, reject,
      job: async () => {
        if (isCancelled()) throw Object.assign(new Error('cancelled'), { cancelled: true });
        const bmp = page.kind === 'pdf' ? await drawPdf(page, bucket) : await drawSynthetic(page, bucket);
        cache.set(key, bmp, bmp.width * bmp.height * 4);
        return bmp;
      },
    });
    pump();
  }).finally(() => pending.delete(key));
  pending.set(key, p);
  return p;
}

export function cached(page, targetW) {
  const dpr = window.devicePixelRatio || 1;
  const bucket = Math.ceil(targetW * dpr / 32) * 32;
  const key = page.kind === 'pdf' ? `${page.src}|${page.index}|${page.rotate}|${bucket}|${layerKey(page.src)}` : `${page.kind}|${page.w}x${page.h}|${page.rotate}|${page.title || ''}|${bucket}`;
  return cache.get(key)?.v || null;
}

async function drawPdf(page, pxW) {
  const pdf = await openPdf(page.src);
  const pg = await pdf.getPage(page.index + 1);
  const rot = (pg.rotate + page.rotate) % 360;
  const base = pg.getViewport({ scale: 1, rotation: rot });
  const vp = pg.getViewport({ scale: pxW / base.width, rotation: rot });
  const canvas = new OffscreenCanvas(Math.max(1, Math.round(vp.width)), Math.max(1, Math.round(vp.height)));
  const ctx = canvas.getContext('2d', { alpha: false });
  ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, canvas.width, canvas.height);
  const lv = layerView.get(page.src);
  if (!lv) await pg.render({ canvasContext: ctx, canvas, viewport: vp, background: '#ffffff' }).promise;
  else if (!lv.highlight) await pg.render({ canvasContext: ctx, canvas, viewport: vp, background: '#ffffff', optionalContentConfigPromise: occFor(pdf, lv) }).promise;
  else {
    // подсветка слоя: всё бледно, выбранный слой — поверх в полную силу
    const tmp = new OffscreenCanvas(canvas.width, canvas.height), tctx = tmp.getContext('2d');
    await pg.render({ canvasContext: tctx, canvas: tmp, viewport: vp, optionalContentConfigPromise: occFor(pdf, lv) }).promise;
    ctx.globalAlpha = 0.2; ctx.drawImage(tmp, 0, 0); ctx.globalAlpha = 1;
    const top = new OffscreenCanvas(canvas.width, canvas.height), topx = top.getContext('2d');
    await pg.render({ canvasContext: topx, canvas: top, viewport: vp, background: 'rgba(0,0,0,0)', optionalContentConfigPromise: occFor(pdf, lv, lv.highlight) }).promise;
    ctx.drawImage(top, 0, 0);
  }
  keepHot(page.src, page.index, pg);
  return canvas.transferToImageBitmap();
}

// Разобранные страницы (список команд pdf.js) держатся для нескольких последних страниц: тяжёлый чертёж
// разбирается один раз, а не при каждом шаге масштаба. Вытесненные — освобождаются.
const hot = new Map();
function keepHot(src, index, pg) {
  const k = `${src}|${index}`;
  hot.delete(k); hot.set(k, pg);
  while (hot.size > 6) {
    const [old, p] = hot.entries().next().value;
    hot.delete(old);
    try { p.cleanup(); } catch { /* страница ещё рисуется — освободится позже */ }
  }
}

/**
 * Часть страницы (прямоугольник rect в CSS-пикселях страницы шириной fullW) в полном разрешении —
 * для сильного увеличения больших листов: рисуется только видимое, без огромного изображения всего листа.
 */
export function renderRegion(page, fullW, rect, prio = 0, isCancelled = () => false) {
  const dpr = window.devicePixelRatio || 1;
  const pxW = Math.round(fullW * dpr);
  const r = { x: Math.round(rect.x * dpr), y: Math.round(rect.y * dpr), w: Math.max(1, Math.round(rect.w * dpr)), h: Math.max(1, Math.round(rect.h * dpr)) };
  const key = `R|${page.src}|${page.index}|${page.rotate}|${pxW}|${r.x},${r.y},${r.w},${r.h}|${layerKey(page.src)}`;
  const hit = cache.get(key);
  if (hit) return Promise.resolve(hit.v);
  if (pending.has(key)) return pending.get(key);
  const p = new Promise((resolve, reject) => {
    queue.push({
      key, prio, resolve, reject,
      job: async () => {
        if (isCancelled()) throw Object.assign(new Error('cancelled'), { cancelled: true });
        const pdf = await openPdf(page.src);
        const pg = await pdf.getPage(page.index + 1);
        const rot = (pg.rotate + page.rotate) % 360;
        const base = pg.getViewport({ scale: 1, rotation: rot });
        const vp = pg.getViewport({ scale: pxW / base.width, rotation: rot });
        const canvas = new OffscreenCanvas(r.w, r.h);
        const ctx = canvas.getContext('2d', { alpha: false });
        ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, r.w, r.h);
        const lv = layerView.get(page.src);
        await pg.render({
          canvasContext: ctx, canvas, viewport: vp, transform: [1, 0, 0, 1, -r.x, -r.y], background: '#ffffff',
          ...(lv ? { optionalContentConfigPromise: occFor(pdf, lv) } : {}),
        }).promise;
        keepHot(page.src, page.index, pg);
        const bmp = canvas.transferToImageBitmap();
        cache.set(key, bmp, bmp.width * bmp.height * 4);
        return bmp;
      },
    });
    pump();
  }).finally(() => pending.delete(key));
  pending.set(key, p);
  return p;
}

async function drawSynthetic(page, pxW) {
  const rot = page.rotate % 180 !== 0;
  const w = rot ? page.h : page.w, h = rot ? page.w : page.h;
  const k = pxW / w;
  const c = new OffscreenCanvas(Math.round(w * k), Math.round(h * k));
  const ctx = c.getContext('2d');
  ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, c.width, c.height);
  if (page.kind === 'separator') {
    ctx.fillStyle = '#2F6BFF';
    ctx.fillRect(c.width * 0.07, c.height / 2 - 2 * k, c.width * 0.86, 3 * k);
    ctx.fillStyle = '#141A23';
    ctx.font = `600 ${Math.max(8, 26 * k)}px "Segoe UI", Arial`;
    ctx.textAlign = 'center';
    ctx.fillText(page.title || 'Раздел', c.width / 2, c.height / 2 - 18 * k, c.width * 0.86);
  }
  return c.transferToImageBitmap();
}
