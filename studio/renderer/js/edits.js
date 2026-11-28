// Правка содержимого страниц: инструменты, слой правок поверх страницы (SVG), выделение,
// перемещение и изменение размера, панель свойств, правка существующего текста, подписи.
// Координаты правок — пункты PDF видимой страницы исходного файла (верх-лево), поворот редактора
// применяется к слою целиком. Раскладка текста совпадает с ядром (docconv/core/edits.py).
import { icon } from './icons.js';
import { EditCmd, MultiEditCmd, editId } from './model.js';
import { $, dialog, field, h, toast } from './ui.js';
import { tr } from './i18n.js';

export const LINE_K = 1.25, ASC_K = 0.9;
const NS = 'http://www.w3.org/2000/svg';
const COLORS = ['#141a23', '#e5372b', '#f08c00', '#ffd400', '#12a150', '#2f6bff', '#7b3fe4', '#ffffff'];
const FONTS = ['Arial', 'Times New Roman', 'Calibri', 'Cambria', 'Georgia', 'Verdana', 'Tahoma', 'Segoe UI', 'Courier New', 'Consolas', 'PT Sans', 'PT Serif', 'GOST Common'];
const SCRIPT_FONTS = ['Segoe Script', 'Segoe Print', 'Gabriola', 'Lucida Handwriting', 'Monotype Corsiva', 'Ink Free'];

export const TOOLS = [
  // [ключ, иконка, подсказка, клавиша]
  ['hand', 'hand', 'Рука — двигать лист, ничего не выбирая (или удерживать пробел)', 'M'],
  ['select', 'cursor', 'Выбор и перемещение объектов', 'V'],
  ['edittext', 'text-edit', 'Править текст документа', 'E'],
  ['text', 'textbox', 'Добавить текст', 'T'],
  ['image', 'image', 'Вставить изображение', 'I'],
  ['signature', 'signature', 'Подпись от руки / печать', 'G'],
  null,
  ['highlight', 'highlight', 'Выделить текст маркером', 'H'],
  ['underline', 'underline', 'Подчеркнуть текст', 'U'],
  ['strike', 'strike', 'Зачеркнуть текст', 'K'],
  ['note', 'note', 'Заметка (обсуждение)', 'N'],
  ['stamp', 'stamp-s', 'Штамп «Согласовано», «Отклонено»…', 'S'],
  ['callout', 'callout', 'Выноска', 'C'],
  null,
  ['rect', 'rect', 'Прямоугольник', 'R'],
  ['ellipse', 'ellipse', 'Эллипс', 'O'],
  ['line', 'line', 'Линия', 'L'],
  ['arrow', 'arrow', 'Стрелка', 'A'],
  ['ink', 'pen', 'Карандаш', 'P'],
  ['whiteout', 'whiteout', 'Замазка (закрасить область)', 'W'],
  null,
  ['redact', 'redact', 'Скрыть данные — безвозвратно удалить при сохранении', 'X'],
  ['field', 'field', 'Поле формы', 'F'],
  ['measure', 'ruler', 'Измерение: длина, периметр, площадь (по масштабу листа)', 'D'],
];
const RU_KEYS = { 'Ь': 'M', 'М': 'V', 'У': 'E', 'Е': 'T', 'Ш': 'I', 'П': 'G', 'Р': 'H', 'Г': 'U', 'Л': 'K', 'Т': 'N', 'К': 'R', 'Щ': 'O', 'Д': 'L', 'Ф': 'A', 'З': 'P', 'Ц': 'W', 'Ч': 'X', 'А': 'F', 'Ы': 'S', 'С': 'C', 'В': 'D' };
export const STAMPS = [['СОГЛАСОВАНО', '#12a150'], ['УТВЕРЖДАЮ', '#2f6bff'], ['ОТКЛОНЕНО', '#e5372b'], ['ЧЕРНОВИК', '#7a7f87'], ['КОПИЯ', '#7b3fe4'], ['ПОЛУЧЕНО', '#2f6bff']];
export const author = () => { let a = ''; try { a = localStorage.getItem('author') || ''; } catch { /* нет хранилища */ } return !a || a === 'Пользователь' ? tr('Пользователь') : a; };
const today = () => new Date().toLocaleDateString('ru-RU');

// ====================================================================== измерения (та же формула и запись, что в ядре)
const num = (v, n = 1) => v.toFixed(n).replace(/\B(?=(\d{3})+(?!\d))/g, ' ').replace('.', ',');
const U = s => tr(s);                                        // единицы — на языке интерфейса
const fmtLen = mm => mm >= 10000 ? `${num(mm / 1000, 3)} ${U('м')}` : `${num(mm)} ${U('мм')}`;
const fmtArea = mm2 => mm2 >= 1e6 ? `${num(mm2 / 1e6, 3)} ${U('м²')}` : `${num(mm2 / 100, 2)} ${U('см²')}`;
export function measureLabel(kind, pts, scale = 1) {
  const k = 25.4 / 72 * (scale || 1);
  const d = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
  if (kind === 'distance') return fmtLen(d(pts[0], pts[1]) * k);
  let per = 0, area = 0;
  for (let i = 0; i < pts.length; i++) { const a = pts[i], b = pts[(i + 1) % pts.length]; per += d(a, b); area += a[0] * b[1] - b[0] * a[1]; }
  per *= k;
  if (kind === 'perimeter') return `P = ${fmtLen(per)}`;
  return `S = ${fmtArea(Math.abs(area) / 2 * k * k)}; P = ${fmtLen(per)}`;
}
const STICKY = new Set(['ink', 'highlight', 'underline', 'strike', 'edittext', 'redact']);   // инструмент остаётся после действия
const LABELS = { text: 'Текст', textedit: 'Правка текста', image: 'Изображение', imgedit: 'Изображение документа', whiteout: 'Замазка', rect: 'Прямоугольник',
  ellipse: 'Эллипс', line: 'Линия', arrow: 'Стрелка', ink: 'Рисунок', highlight: 'Выделение', underline: 'Подчёркивание', strike: 'Зачёркивание', note: 'Заметка',
  redact: 'Сокрытие', field: 'Поле формы', formval: 'Значение поля', ocr: 'Текстовый слой OCR', stamp: 'Штамп', callout: 'Выноска', measure: 'Измерение' };
export const FIELD_TYPES = [['text', 'Текст'], ['date', 'Дата'], ['check', 'Флажок'], ['combo', 'Список'], ['signature', 'Подпись']];
const FIELD_SIZE = { text: [170, 18], date: [90, 18], check: [12, 12], combo: [150, 18], signature: [170, 50] };
// объекты, которые можно скрыть при печати и экспорте (видны только на экране и в PDF)
export const NOPRINT = new Set(['text', 'image', 'whiteout', 'rect', 'ellipse', 'line', 'arrow', 'ink', 'highlight', 'underline', 'strike', 'note', 'stamp', 'callout', 'measure']);
const ANNOTS = new Set(['note', 'stamp', 'callout', 'measure', 'rect', 'ellipse', 'line', 'arrow', 'ink', 'highlight', 'underline', 'strike']);
const NEEDS_OBJECTS =['edittext', 'select', 'highlight', 'underline', 'strike', 'redact'];
const DEFAULTS = {
  text: { font: 'Arial', size: 12, color: '#141a23', bold: false, italic: false, align: 0, opacity: 1 },
  textedit: {},
  rect: { stroke: '#e5372b', fill: null, width: 2, opacity: 1 },
  ellipse: { stroke: '#e5372b', fill: null, width: 2, opacity: 1 },
  line: { stroke: '#e5372b', width: 2, opacity: 1 },
  arrow: { stroke: '#e5372b', width: 2, opacity: 1 },
  ink: { stroke: '#2f6bff', width: 2, opacity: 1 },
  highlight: { color: '#ffd400', opacity: 0.45 },
  underline: { color: '#12a150', opacity: 1 },
  strike: { color: '#e5372b', opacity: 1 },
  note: { color: '#ffc400' },
  whiteout: { fill: '#ffffff' },
  image: { opacity: 1 },
  redact: { fill: '#000000' },
  field: { ftype: 'text', size: 0, required: false, multiline: false },
  stamp: { text: 'СОГЛАСОВАНО', color: '#12a150', withDate: true },
  callout: { color: '#e5372b', size: 10 },
  measure: { kind: 'distance', color: '#2f6bff' },
};
const PROPS = {   // какие свойства показывать
  text: ['color', 'font', 'size', 'style', 'align', 'opacity'], textedit: ['color', 'font', 'size', 'style'],
  rect: ['stroke', 'fill', 'width', 'opacity'], ellipse: ['stroke', 'fill', 'width', 'opacity'],
  line: ['stroke', 'width', 'opacity'], arrow: ['stroke', 'width', 'opacity'], ink: ['stroke', 'width', 'opacity'],
  highlight: ['color', 'opacity'], underline: ['color', 'opacity'], strike: ['color', 'opacity'], note: ['color'],
  whiteout: ['fill'], image: ['opacity'], imgedit: [], redact: ['fill'], field: ['field'],
  stamp: ['stamp'], callout: ['color'], measure: ['measure'],
};

// ====================================================================== геометрия
/** Матрица «страница → экран (пункты)» для поворота редактора. */
export function rotMatrix(page) {
  const { w, h: hh } = page, r = ((page.rotate || 0) % 360 + 360) % 360;
  return r === 90 ? new DOMMatrix([0, 1, -1, 0, hh, 0]) : r === 180 ? new DOMMatrix([-1, 0, 0, -1, w, hh])
    : r === 270 ? new DOMMatrix([0, -1, 1, 0, 0, w]) : new DOMMatrix();
}
const norm = r => [Math.min(r[0], r[2]), Math.min(r[1], r[3]), Math.max(r[0], r[2]), Math.max(r[1], r[3])];
export function bbox(e) {
  if (e.type === 'callout') { const r = norm(e.rect), p = e.point; return [Math.min(r[0], p[0]), Math.min(r[1], p[1]), Math.max(r[2], p[0]), Math.max(r[3], p[1])]; }
  if (e.rect && e.type !== 'imgedit') return e.type === 'note' ? [e.rect[0], e.rect[1], e.rect[0] + 20, e.rect[1] + 20] : norm(e.rect);
  if (e.type === 'imgedit') return e.rect ? norm(e.rect) : norm(e.from);
  const pts = e.points || e.paths?.flat() || e.rects?.flatMap(r => [[r[0], r[1]], [r[2], r[3]]]) || [];
  const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}
function moved(e, dx, dy) {
  const r = a => [a[0] + dx, a[1] + dy, a[2] + dx, a[3] + dy];
  const p = a => [a[0] + dx, a[1] + dy];
  const o = { ...e };
  if (e.type === 'imgedit') { if (e.rect) o.rect = r(e.rect); return o; }
  if (e.rect) o.rect = r(e.rect);
  if (e.origin) o.origin = p(e.origin);
  if (e.point) o.point = p(e.point);
  if (e.points) o.points = e.points.map(p);
  if (e.paths) o.paths = e.paths.map(path => path.map(p));
  if (e.rects) o.rects = e.rects.map(r);
  return o;
}
function resized(e, handle, x, y, keepRatio) {
  if (e.type === 'callout') {                          // выноска: остриё или рамка текста
    if (handle === 'pt') return { ...e, point: [x, y] };
    let [x0, y0, x1, y1] = norm(e.rect);
    if (handle.includes('w')) x0 = Math.min(x, x1 - 20); if (handle.includes('e')) x1 = Math.max(x, x0 + 20);
    if (handle.includes('n')) y0 = Math.min(y, y1 - 10); if (handle.includes('s')) y1 = Math.max(y, y0 + 10);
    return { ...e, rect: [x0, y0, x1, y1] };
  }
  if (e.type === 'line' || e.type === 'arrow' || (e.type === 'measure' && e.kind === 'distance')) {
    const pts = e.points.map(p => p.slice()); pts[handle === 'p0' ? 0 : 1] = [x, y];
    return { ...e, points: pts };
  }
  let [x0, y0, x1, y1] = bbox(e);
  if (handle.includes('w')) x0 = Math.min(x, x1 - 4); if (handle.includes('e')) x1 = Math.max(x, x0 + 4);
  if (handle.includes('n')) y0 = Math.min(y, y1 - 4); if (handle.includes('s')) y1 = Math.max(y, y0 + 4);
  if (keepRatio) {
    const [a0, b0, a1, b1] = bbox(e), k = (a1 - a0) / (b1 - b0);
    if (handle.length === 2) { const hh = (x1 - x0) / k; if (handle.includes('n')) y0 = y1 - hh; else y1 = y0 + hh; }
  }
  const rect = [x0, y0, x1, y1];
  if (e.type === 'imgedit') return { ...e, rect };
  if (e.type === 'redact') return { ...e, rects: [rect] };
  if (e.type === 'ink') {          // масштабирование рисунка
    const [a0, b0, a1, b1] = bbox(e), sx = (x1 - x0) / Math.max(1, a1 - a0), sy = (y1 - y0) / Math.max(1, b1 - b0);
    return { ...e, paths: e.paths.map(path => path.map(([px, py]) => [x0 + (px - a0) * sx, y0 + (py - b0) * sy])) };
  }
  return { ...e, rect };
}

// ====================================================================== текст
const measureCtx = document.createElement('canvas').getContext('2d');
export function fontCss(e, size = e.size) { return `${e.italic ? 'italic ' : ''}${e.bold ? '700 ' : '400 '}${size}px "${e.font || 'Arial'}"`; }
// Ширины знаков — из того же файла шрифта, что использует ядро при сборке PDF (браузер на Windows
// даёт ширины с погрешностью ~0,5 % и округляет их на мелком кегле). Пока таблица не загружена —
// измерение браузером крупным кеглем.
const metrics = new Map();
let metricsListener = null;
export function onMetrics(fn) { metricsListener = fn; }
const mkey = e => `${e.font || 'Arial'}|${!!e.bold}|${!!e.italic}`;
export function ensureMetrics(e) {
  const k = mkey(e);
  if (metrics.has(k) || !window.host) return;
  metrics.set(k, null);
  window.host.core('font_metrics', { family: e.font || 'Arial', bold: !!e.bold, italic: !!e.italic })
    .then(r => { metrics.set(k, { adv: new Map(Object.entries(r.adv).map(([c, v]) => [+c, v])), def: r.default }); metricsListener?.(); })
    .catch(() => {});
}
export function metricsReady(e) { return !!metrics.get(mkey(e)); }
/** Знаки вне таблицы шрифта (иероглифы, тайский, символы…): ширины — из ядра, по тому же запасному шрифту,
 *  которым знак будет набран в PDF; после ответа раскладка перерисовывается. */
function moreGlyphs(e, m, chars) {
  m.asked ||= new Set();
  const need = [...new Set(chars)].filter(c => !m.asked.has(c));
  if (!need.length || !window.host) return;
  need.forEach(c => m.asked.add(c));
  window.host.core('glyph_advances', { family: e.font || 'Arial', bold: !!e.bold, italic: !!e.italic, chars: need.join('') })
    .then(r => { for (const [cp, a] of Object.entries(r.adv)) m.adv.set(+cp, a); metricsListener?.(); })
    .catch(() => {});
}
export function textWidth(text, e, size = e.size) {
  const m = metrics.get(mkey(e));
  if (m) {
    let w = 0, miss = '';
    for (const ch of text) {
      const a = m.adv.get(ch.codePointAt(0));
      if (a === undefined) { miss += ch; measureCtx.font = fontCss(e, 1000); w += measureCtx.measureText(ch).width / 1000; }   // пока не пришло из ядра
      else w += a;
    }
    if (miss) moreGlyphs(e, m, miss);
    return w * size;
  }
  ensureMetrics(e);
  measureCtx.font = fontCss(e, 1000); measureCtx.fontKerning = 'none';
  return measureCtx.measureText(text).width * size / 1000;
}
/** Жадный перенос по словам — тот же алгоритм, что в ядре. */
export function wrapText(text, e, width) {
  const out = [];
  for (const para of (text || '').replace(/\r\n/g, '\n').split('\n')) {
    let cur = '';
    for (const w of para.split(' ')) {
      const cand = cur === '' ? w : `${cur} ${w}`;
      if (cur !== '' && textWidth(cand, e) > width + 0.01) { out.push(cur); cur = w; } else cur = cand;
    }
    out.push(cur);
  }
  return out;
}
function textLayout(e) {
  const [x0, y0, x1] = e.rect, size = e.size || 12, align = e.align || 0;
  return wrapText(e.text, e, x1 - x0).map((ln, i) => {
    const w = textWidth(ln, e);
    return { text: ln, x: align === 0 ? x0 : align === 1 ? x0 + (x1 - x0 - w) / 2 : x1 - w, y: y0 + ASC_K * size + i * LINE_K * size, w };
  });
}
export function validDate(v) {
  const m = /^(\d{2})\.(\d{2})\.(\d{4})$/.exec(v);
  if (!m) return false;
  const d = new Date(+m[3], +m[2] - 1, +m[1]);
  return d.getDate() === +m[1] && d.getMonth() === +m[2] - 1;
}

// ====================================================================== оформление (общая с ядром раскладка)
const MM = 72 / 25.4;
/** Строки оформления страницы i из total: колонтитулы и водяной знак (см. docconv/core/marks.py). */
export function marksItems(m, W, H, i, total, title) {
  if (!m) return [];
  const skip = +m.skip_first || 0, start = m.start ?? 1;
  if (i < skip || (m.pages === 'odd' && i % 2) || (m.pages === 'even' && !(i % 2))) return [];
  const b = m.bates || {};
  const ctx = { n: start + i - skip, N: total - skip + start - 1, date: new Date().toLocaleDateString('ru-RU'), file: title || '',
    bates: `${b.prefix || ''}${String((+b.start || 1) + i - skip).padStart(+b.digits || 6, '0')}${b.suffix || ''}` };
  const fill = t => t.replace(/\{(n|N|bates|date|file)\}/g, (_, key) => ctx[key]);
  const out = [];
  const f = { font: m.font || 'Arial', bold: false, italic: false };
  const size = +m.size || 10, color = m.color || '#333333', margin = (m.margin ?? 12) * MM;
  for (const [key, base] of [['header', margin + size * 0.8], ['footer', H - margin]]) {
    for (const slot of ['left', 'center', 'right']) {
      const tpl = (m[key]?.[slot] || '').trim();
      if (!tpl) continue;
      const text = fill(tpl), w = textWidth(text, f, size);
      out.push({ text, x: slot === 'left' ? margin : slot === 'center' ? (W - w) / 2 : W - margin - w, y: base, size, f, color, opacity: 1, w, kind: key });
    }
  }
  const wm = m.watermark || {};
  if ((wm.text || '').trim()) {
    const text = fill(wm.text.trim()), wf = { font: wm.font || 'Arial', bold: wm.bold ?? true, italic: false };
    const angle = +(wm.angle ?? 45);
    let sz = +wm.size || 0;
    if (sz <= 0) sz = Math.min((Math.abs(angle) > 1 ? Math.hypot(W, H) : W) * 0.7 / Math.max(1e-6, textWidth(text, wf, 1)), H * 0.25);
    const tw = textWidth(text, wf, sz);
    out.push({ text, x: W / 2 - tw / 2, y: H / 2 + sz * 0.35, size: sz, f: wf, color: wm.color || '#c0392b', opacity: wm.opacity ?? 0.18, angle, cx: W / 2, cy: H / 2, w: tw, kind: 'watermark' });
  }
  return out;
}

function textHeight(e) { const n = Math.max(1, wrapText(e.text, e, e.rect[2] - e.rect[0]).length); return ASC_K * e.size + (n - 1) * LINE_K * e.size + 0.35 * e.size; }

// ====================================================================== SVG-отрисовка правки
function s(tag, attrs = {}, ...kids) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== undefined && v !== null && v !== false) el.setAttribute(k, v);
  for (const c of kids) if (c) el.append(c);
  return el;
}
function arrowHead(e) {
  const [[ax, ay], [bx, by]] = e.points, w = e.width || 2;
  const ang = Math.atan2(by - ay, bx - ax), len = Math.max(8, w * 4.5);
  const p = a => `${bx - len * Math.cos(ang + a)},${by - len * Math.sin(ang + a)}`;
  return `${p(0.5)} ${bx},${by} ${p(-0.5)}`;
}
export function svgEdit(e, opts = {}) {
  const g = s('g', { 'data-id': e.id, class: `ed ed-${e.type}${e.noprint && NOPRINT.has(e.type) ? ' noprint' : ''}`, opacity: e.opacity != null && e.opacity < 1 && e.type !== 'highlight' ? e.opacity : null });
  const r = e.rect ? norm(e.rect) : null;
  switch (e.type) {
    case 'text':
      for (const ln of textLayout(e)) if (ln.text) g.append(s('text', { x: ln.x, y: ln.y, textLength: metricsReady(e) && ln.w > 0 ? ln.w : null, lengthAdjust: 'spacing', style: `font:${fontCss(e)};font-kerning:none;white-space:pre;text-rendering:geometricPrecision`, fill: e.color || '#000' }, document.createTextNode(ln.text)));
      if (!e.text) g.append(s('rect', { x: r[0], y: r[1], width: r[2] - r[0], height: r[3] - r[1], class: 'empty-box' }));
      break;
    case 'textedit': {
      const [x0, y0, x1, y1] = e.rect;
      g.append(s('rect', { x: x0 - 0.6, y: y0 - 0.3, width: x1 - x0 + 1.2, height: y1 - y0 + 0.6, fill: e.bg || '#fff' }));
      if (e.text) g.append(s('text', { x: e.origin[0], y: e.origin[1], textLength: metricsReady(e) ? textWidth(e.text, e) : null, lengthAdjust: 'spacing', style: `font:${fontCss(e)};font-kerning:none;white-space:pre;text-rendering:geometricPrecision`, fill: e.color || '#000' }, document.createTextNode(e.text)));
      break;
    }
    case 'image':
      g.append(s('image', { href: e.data, x: r[0], y: r[1], width: r[2] - r[0], height: r[3] - r[1], preserveAspectRatio: 'none' }));
      break;
    case 'imgedit': {
      const f = e.from;
      g.append(s('rect', { x: f[0], y: f[1], width: f[2] - f[0], height: f[3] - f[1], fill: e.bg || '#fff' }));
      if (e.rect && e.preview) g.append(s('image', { href: e.preview, x: r[0], y: r[1], width: r[2] - r[0], height: r[3] - r[1], preserveAspectRatio: 'none' }));
      break;
    }
    case 'whiteout':
      g.append(s('rect', { x: r[0], y: r[1], width: r[2] - r[0], height: r[3] - r[1], fill: e.fill || '#fff' }));
      break;
    case 'rect':
      g.append(s('rect', { x: r[0], y: r[1], width: r[2] - r[0], height: r[3] - r[1], fill: e.fill || 'none', stroke: e.stroke, 'stroke-width': e.width }));
      break;
    case 'ellipse':
      g.append(s('ellipse', { cx: (r[0] + r[2]) / 2, cy: (r[1] + r[3]) / 2, rx: (r[2] - r[0]) / 2, ry: (r[3] - r[1]) / 2, fill: e.fill || 'none', stroke: e.stroke, 'stroke-width': e.width }));
      break;
    case 'line': case 'arrow': {
      const [[ax, ay], [bx, by]] = e.points;
      g.append(s('line', { x1: ax, y1: ay, x2: bx, y2: by, stroke: e.stroke, 'stroke-width': e.width, 'stroke-linecap': 'round' }));
      if (e.type === 'arrow') g.append(s('polyline', { points: arrowHead(e), fill: 'none', stroke: e.stroke, 'stroke-width': e.width, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }));
      break;
    }
    case 'ink':
      for (const path of e.paths) g.append(s('path', { d: 'M' + path.map(p => `${p[0].toFixed(2)},${p[1].toFixed(2)}`).join('L'), fill: 'none', stroke: e.stroke, 'stroke-width': e.width, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }));
      break;
    case 'highlight':
      for (const q of e.rects) g.append(s('rect', { x: q[0], y: q[1], width: q[2] - q[0], height: q[3] - q[1], fill: e.color, 'fill-opacity': e.opacity ?? 0.45, style: 'mix-blend-mode:multiply' }));
      break;
    case 'underline': case 'strike':
      for (const q of e.rects) {
        const y = e.type === 'underline' ? q[3] - (q[3] - q[1]) * 0.07 : (q[1] + q[3]) / 2;
        g.append(s('line', { x1: q[0], y1: y, x2: q[2], y2: y, stroke: e.color, 'stroke-width': Math.max(0.8, (q[3] - q[1]) * 0.07) }));
      }
      break;
    case 'note': {
      const [x, y] = e.rect;
      g.append(s('path', { d: `M${x + 2},${y + 1}h16a2,2 0 0 1 2,2v10a2,2 0 0 1 -2,2h-8l-5,4v-4h-3a2,2 0 0 1 -2,-2v-10a2,2 0 0 1 2,-2z`, fill: e.color || '#ffc400', stroke: '#8a6a00', 'stroke-width': 0.8 }),
        s('path', { d: `M${x + 5},${y + 6}h10M${x + 5},${y + 10}h7`, stroke: '#5a4500', 'stroke-width': 1.1 }),
        s('title', {}, document.createTextNode([e.text || 'Заметка', ...(e.replies || []).map(r => `${r.author}: ${r.text}`)].join('\n'))));
      if (e.replies?.length) g.append(s('circle', { cx: x + 19, cy: y + 2, r: 5, class: 'note-count' }), s('text', { x: x + 19, y: y + 4.3, class: 'note-count-t', 'text-anchor': 'middle' }, document.createTextNode(String(e.replies.length))));
      break;
    }
    case 'stamp': {                                  // тот же рисунок, что в ядре (extra.stamp_pixmap)
      const [x0, y0, x1, y1] = r, w = x1 - x0, hh = y1 - y0, bw = Math.max(1.2, Math.min(w, hh) * 0.045), col = e.color || '#12a150';
      const rad = Math.min(w, hh) * 0.12;
      g.append(s('rect', { x: x0 + bw, y: y0 + bw, width: w - 2 * bw, height: hh - 2 * bw, rx: rad, fill: 'none', stroke: col, 'stroke-width': bw }),
        s('rect', { x: x0 + bw * 2.6, y: y0 + bw * 2.6, width: w - bw * 5.2, height: hh - bw * 5.2, rx: rad * 0.8, fill: 'none', stroke: col, 'stroke-width': bw * 0.45 }));
      const f = { font: 'Arial', bold: true }, t = e.text || '', date = e.date || '';
      const size = Math.min(hh * (date ? 0.46 : 0.56), (w - bw * 8) / Math.max(1e-6, textWidth(t, f, 1)));
      const y = y0 + hh / 2 + size * 0.36 - (date ? hh * 0.1 : 0);
      g.append(s('text', { x: x0 + (w - textWidth(t, f, size)) / 2, y, fill: col, style: `font:${fontCss(f, size)}` }, document.createTextNode(t)));
      if (date) {
        const fr = { font: 'Arial' }, ds = Math.min(hh * 0.18, (w - bw * 8) / Math.max(1e-6, textWidth(date, fr, 1)));
        g.append(s('text', { x: x0 + (w - textWidth(date, fr, ds)) / 2, y: y1 - bw * 4, fill: col, style: `font:${fontCss(fr, ds)}` }, document.createTextNode(date)));
      }
      break;
    }
    case 'callout': {
      const [x0, y0, x1, y1] = r, col = e.color || '#e5372b', [px, py] = e.point, size = e.size || 10;
      const kx = Math.abs(px - x0) < Math.abs(px - x1) ? x0 : x1, ky = (y0 + y1) / 2;
      const ang = Math.atan2(py - ky, px - kx), al = 7;
      g.append(s('line', { x1: kx, y1: ky, x2: px, y2: py, stroke: col, 'stroke-width': 1 }),
        s('polyline', { points: `${px - al * Math.cos(ang - 0.45)},${py - al * Math.sin(ang - 0.45)} ${px},${py} ${px - al * Math.cos(ang + 0.45)},${py - al * Math.sin(ang + 0.45)}`, fill: 'none', stroke: col, 'stroke-width': 1 }),
        s('rect', { x: x0, y: y0, width: x1 - x0, height: y1 - y0, fill: '#fff', stroke: col, 'stroke-width': 1 }));
      (e.text || '').split('\n').forEach((ln, i) => g.append(s('text', { x: x0 + 3, y: y0 + 3 + size * (0.9 + i * 1.2), fill: col, style: `font:${size}px Arial;white-space:pre` }, document.createTextNode(ln))));
      break;
    }
    case 'measure': {
      const col = e.color || '#2f6bff', pts = e.points, label = measureLabel(e.kind, pts, e.scale || 1);
      if (e.kind === 'distance') {
        const [[ax, ay], [bx, by]] = pts, ang = Math.atan2(by - ay, bx - ax), t = 4;
        const tick = (x, y) => `M${x - t * Math.sin(ang)},${y + t * Math.cos(ang)}L${x + t * Math.sin(ang)},${y - t * Math.cos(ang)}`;
        g.append(s('path', { d: `M${ax},${ay}L${bx},${by}${tick(ax, ay)}${tick(bx, by)}`, stroke: col, 'stroke-width': 1, fill: 'none' }));
      } else g.append(s('polygon', { points: pts.map(p => p.join(',')).join(' '), stroke: col, 'stroke-width': 1, fill: col, 'fill-opacity': 0.15 }));
      const cx = e.kind === 'distance' ? (pts[0][0] + pts[1][0]) / 2 : pts.reduce((a, p) => a + p[0], 0) / pts.length;
      const cy = e.kind === 'distance' ? (pts[0][1] + pts[1][1]) / 2 : pts.reduce((a, p) => a + p[1], 0) / pts.length;
      const fs = e.size || 9, tw = textWidth(label, { font: 'Arial' }, fs);
      g.append(s('rect', { x: cx - tw / 2 - 3, y: cy - fs - 4, width: tw + 6, height: fs + 2, fill: '#fff', 'fill-opacity': 0.9, rx: 1.5 }),
        s('text', { x: cx - tw / 2, y: cy - 4.5, fill: col, class: 'measure-label', style: `font:${fs}px Arial` }, document.createTextNode(label)));
      break;
    }
    case 'redact':                                   // помечено к сокрытию: удаляется при сохранении
      for (const q of e.rects || [e.rect]) {
        const [x0, y0, x1, y1] = norm(q);
        g.append(s('rect', { x: x0, y: y0, width: x1 - x0, height: y1 - y0, class: 'redact-mark', fill: e.fill || '#000' }));
      }
      g.append(s('title', {}, document.createTextNode('Будет безвозвратно удалено при сохранении')));
      break;
    case 'field': {
      const [x0, y0, x1, y1] = r;
      g.append(s('rect', { x: x0, y: y0, width: x1 - x0, height: y1 - y0, class: `field-box ft-${e.ftype}`, rx: e.ftype === 'check' ? 1.5 : 1 }));
      const fs = Math.min(9, Math.max(4, (y1 - y0) * 0.55));
      const label = e.ftype === 'check' ? (e.value ? '✓' : '') : e.ftype === 'signature' ? '✍ Подпись' : e.ftype === 'date' ? (e.value || 'дд.мм.гггг') : (e.value || e.name || 'Поле');
      if (label) g.append(s('text', { x: e.ftype === 'check' ? x0 + (x1 - x0) / 2 : x0 + 2, y: (y0 + y1) / 2 + fs * 0.35, class: `field-label${e.value ? ' val' : ''}`, 'text-anchor': e.ftype === 'check' ? 'middle' : null, style: `font-size:${fs}px` }, document.createTextNode(label)));
      if (e.ftype === 'combo') g.append(s('path', { d: `M${x1 - 9},${(y0 + y1) / 2 - 1.5}l3,3l3,-3`, class: 'field-caret' }));
      if (e.required) g.append(s('text', { x: x1 - 2, y: y0 + 6, class: 'field-req', 'text-anchor': 'end' }, document.createTextNode('*')));
      break;
    }
  }
  if (opts.hit) {
    const b = bbox(e), pad = 3;
    g.append(s('rect', { x: b[0] - pad, y: b[1] - pad, width: b[2] - b[0] + 2 * pad, height: b[3] - b[1] + 2 * pad, class: 'hit' }));
  }
  return g;
}

// ====================================================================== отрисовка на холсте (миниатюры)
const imgCache = new Map();
function imageFor(data, onload) {
  let im = imgCache.get(data);
  if (!im) { im = new Image(); im.onload = onload; im.src = data; imgCache.set(data, im); }
  return im.complete && im.naturalWidth ? im : null;
}
export function paintEdits(ctx, page, scale, onImage) {
  if (!page.edits?.length) return;
  ctx.save();
  const m = rotMatrix(page);
  ctx.setTransform(new DOMMatrix().scale(scale).multiply(m));
  for (const e of page.edits) {
    ctx.globalAlpha = e.type === 'highlight' ? (e.opacity ?? 0.45) : (e.opacity ?? 1);
    const r = e.rect ? norm(e.rect) : null;
    const strokeOf = (c, w) => { ctx.strokeStyle = c; ctx.lineWidth = w; ctx.lineCap = 'round'; ctx.lineJoin = 'round'; };
    switch (e.type) {
      case 'text': ctx.fillStyle = e.color; ctx.font = fontCss(e); for (const ln of textLayout(e)) ctx.fillText(ln.text, ln.x, ln.y); break;
      case 'textedit': ctx.fillStyle = e.bg || '#fff'; ctx.fillRect(e.rect[0] - 0.6, e.rect[1] - 0.3, e.rect[2] - e.rect[0] + 1.2, e.rect[3] - e.rect[1] + 0.6);
        ctx.fillStyle = e.color; ctx.font = fontCss(e); ctx.fillText(e.text || '', e.origin[0], e.origin[1]); break;
      case 'image': { const im = imageFor(e.data, onImage); if (im) ctx.drawImage(im, r[0], r[1], r[2] - r[0], r[3] - r[1]); break; }
      case 'imgedit': { ctx.fillStyle = e.bg || '#fff'; const f = e.from; ctx.fillRect(f[0], f[1], f[2] - f[0], f[3] - f[1]);
        if (e.rect && e.preview) { const im = imageFor(e.preview, onImage); if (im) ctx.drawImage(im, r[0], r[1], r[2] - r[0], r[3] - r[1]); } break; }
      case 'whiteout': ctx.fillStyle = e.fill || '#fff'; ctx.fillRect(r[0], r[1], r[2] - r[0], r[3] - r[1]); break;
      case 'rect': if (e.fill) { ctx.fillStyle = e.fill; ctx.fillRect(r[0], r[1], r[2] - r[0], r[3] - r[1]); } strokeOf(e.stroke, e.width); ctx.strokeRect(r[0], r[1], r[2] - r[0], r[3] - r[1]); break;
      case 'ellipse': ctx.beginPath(); ctx.ellipse((r[0] + r[2]) / 2, (r[1] + r[3]) / 2, (r[2] - r[0]) / 2, (r[3] - r[1]) / 2, 0, 0, 7);
        if (e.fill) { ctx.fillStyle = e.fill; ctx.fill(); } strokeOf(e.stroke, e.width); ctx.stroke(); break;
      case 'line': case 'arrow': strokeOf(e.stroke, e.width); ctx.beginPath(); ctx.moveTo(...e.points[0]); ctx.lineTo(...e.points[1]); ctx.stroke();
        if (e.type === 'arrow') { ctx.beginPath(); arrowHead(e).split(' ').forEach((p, i) => ctx[i ? 'lineTo' : 'moveTo'](...p.split(',').map(Number))); ctx.stroke(); } break;
      case 'ink': strokeOf(e.stroke, e.width); for (const path of e.paths) { ctx.beginPath(); path.forEach((p, i) => ctx[i ? 'lineTo' : 'moveTo'](...p)); ctx.stroke(); } break;
      case 'highlight': ctx.fillStyle = e.color; ctx.globalCompositeOperation = 'multiply'; for (const q of e.rects) ctx.fillRect(q[0], q[1], q[2] - q[0], q[3] - q[1]); ctx.globalCompositeOperation = 'source-over'; break;
      case 'underline': case 'strike': for (const q of e.rects) { const y = e.type === 'underline' ? q[3] - (q[3] - q[1]) * 0.07 : (q[1] + q[3]) / 2; strokeOf(e.color, Math.max(0.8, (q[3] - q[1]) * 0.07)); ctx.beginPath(); ctx.moveTo(q[0], y); ctx.lineTo(q[2], y); ctx.stroke(); } break;
      case 'note': ctx.fillStyle = e.color || '#ffc400'; ctx.fillRect(e.rect[0] + 1, e.rect[1] + 1, 18, 14); break;
      case 'redact': ctx.fillStyle = e.fill || '#000'; for (const q of e.rects || [e.rect]) { const [a, b, c, d] = norm(q); ctx.fillRect(a, b, c - a, d - b); } break;
      case 'stamp': ctx.strokeStyle = e.color || '#12a150'; ctx.lineWidth = 2; ctx.strokeRect(r[0], r[1], r[2] - r[0], r[3] - r[1]);
        ctx.fillStyle = e.color || '#12a150'; ctx.font = `700 ${(r[3] - r[1]) * 0.4}px Arial`; ctx.textAlign = 'center'; ctx.fillText(e.text || '', (r[0] + r[2]) / 2, (r[1] + r[3]) / 2 + (r[3] - r[1]) * 0.14, r[2] - r[0] - 6); ctx.textAlign = 'start'; break;
      case 'callout': ctx.strokeStyle = e.color || '#e5372b'; ctx.lineWidth = 1; ctx.fillStyle = '#fff'; ctx.fillRect(r[0], r[1], r[2] - r[0], r[3] - r[1]); ctx.strokeRect(r[0], r[1], r[2] - r[0], r[3] - r[1]);
        ctx.beginPath(); ctx.moveTo(r[0], (r[1] + r[3]) / 2); ctx.lineTo(...e.point); ctx.stroke(); break;
      case 'measure': ctx.strokeStyle = e.color || '#2f6bff'; ctx.lineWidth = 1; ctx.beginPath(); e.points.forEach((p, i) => ctx[i ? 'lineTo' : 'moveTo'](...p)); if (e.kind !== 'distance') ctx.closePath(); ctx.stroke(); break;
      case 'field': ctx.fillStyle = '#e4ecff'; ctx.strokeStyle = '#6f8ccc'; ctx.lineWidth = 0.8; ctx.fillRect(r[0], r[1], r[2] - r[0], r[3] - r[1]); ctx.strokeRect(r[0], r[1], r[2] - r[0], r[3] - r[1]); break;
    }
  }
  ctx.restore();
}

// ====================================================================== образцы и файлы изображений
async function loadImageFile(path) {
  // метафайлы WMF/EMF и TIFF Chromium не открывает — их рисует ядро (средствами Windows / Pillow)
  if (/\.(wmf|emf|tiff?)$/i.test(path)) {
    const { data } = await window.host.core('raster_file', { path });
    const bin = atob(data.slice(data.indexOf(',') + 1)), buf = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
    return createImageBitmap(new Blob([buf], { type: 'image/png' }));
  }
  const blob = await (await fetch(window.host.docUrl(path))).blob();
  return createImageBitmap(blob);
}
function bitmapToData(bmp, maxSide = 2400) {
  const k = Math.min(1, maxSide / Math.max(bmp.width, bmp.height));
  const c = document.createElement('canvas'); c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
  const ctx = c.getContext('2d'); ctx.drawImage(bmp, 0, 0, c.width, c.height);
  const px = ctx.getImageData(0, 0, c.width, c.height).data;
  let alpha = false; for (let i = 3; i < px.length; i += 4 * 97) if (px[i] < 250) { alpha = true; break; }
  return { data: alpha ? c.toDataURL('image/png') : c.toDataURL('image/jpeg', 0.92), w: c.width, h: c.height };
}
/** Белый фон скана подписи/печати → прозрачный, обрезка по содержимому. */
function cleanSignature(canvas, threshold = 215) {
  const ctx = canvas.getContext('2d');
  const img = ctx.getImageData(0, 0, canvas.width, canvas.height), d = img.data;
  let x0 = canvas.width, y0 = canvas.height, x1 = -1, y1 = -1;
  for (let y = 0; y < canvas.height; y++) for (let x = 0; x < canvas.width; x++) {
    const i = (y * canvas.width + x) * 4;
    const l = Math.max(d[i], d[i + 1], d[i + 2]) * 0.5 + Math.min(d[i], d[i + 1], d[i + 2]) * 0.5;
    const sat = Math.max(d[i], d[i + 1], d[i + 2]) - Math.min(d[i], d[i + 1], d[i + 2]);
    let a = d[i + 3];
    if (sat < 60) a = Math.round(a * Math.max(0, Math.min(1, (threshold + 25 - l) / 50)));   // светлое и серое — прозрачно
    d[i + 3] = a;
    if (a > 24) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
  }
  if (x1 < 0) return null;
  ctx.putImageData(img, 0, 0);
  const pad = 4, out = document.createElement('canvas');
  out.width = x1 - x0 + 1 + 2 * pad; out.height = y1 - y0 + 1 + 2 * pad;
  out.getContext('2d').drawImage(canvas, x0 - pad, y0 - pad, out.width, out.height, 0, 0, out.width, out.height);
  return { data: out.toDataURL('image/png'), w: out.width, h: out.height };
}

// ====================================================================== редактор
export class Editor {
  constructor(app) {
    this.app = app;
    this.tool = 'select';
    this.sel = null;                 // {uid, id} — выделенная правка
    this.multi = new Set();          // несколько выделенных правок того же листа (id), если их больше одной
    this.hoverObj = null;
    this.objects = new Map();        // src|index → данные page_objects
    this.fieldsRev = 0;              // меняется, когда загружены поля формы файлов
    try { this.defaults = { ...DEFAULTS, ...JSON.parse(localStorage.getItem('edit-defaults') || '{}') }; } catch { this.defaults = { ...DEFAULTS }; }
    this.fonts = FONTS;
    this.buildPalette();
    this.buildProps();
    onMetrics(() => {                                   // точные ширины знаков пришли — перерисовать текст
      this.app.viewer.refreshOverlays();
      for (const c of this.app.thumbs.cells.values()) c._key = null;
      this.app.thumbs.render();
    });
    ensureMetrics(this.defaults.text);
    const v = app.viewer.el;
    v.addEventListener('pointerdown', e => this.onDown(e));
    v.addEventListener('pointermove', e => this.onMove(e));
    v.addEventListener('pointerup', e => this.onUp(e));
    v.addEventListener('dblclick', e => this.onDbl(e));
    v.addEventListener('contextmenu', e => this.onContext(e));
    // пробел (удерживать) — временная «рука», как в Acrobat и графических редакторах
    addEventListener('keydown', e => {
      if (e.code !== 'Space' || e.ctrlKey || e.altKey || e.target.closest?.('input, textarea, select, [contenteditable], .modal-back, .cmdk-back')) return;
      e.preventDefault();
      if (!this.spaceDown) { this.spaceDown = true; document.body.classList.add('space-pan'); }
    });
    addEventListener('keyup', e => { if (e.code === 'Space' && this.spaceDown) { this.spaceDown = false; document.body.classList.remove('space-pan'); } });
    addEventListener('blur', () => { this.spaceDown = false; document.body.classList.remove('space-pan'); });
    window.host.core('fonts_available', { families: [...FONTS, ...SCRIPT_FONTS] }).then(r => {
      this.fonts = FONTS.filter(f => r[f]); this.scriptFonts = SCRIPT_FONTS.filter(f => r[f]);
    }).catch(() => { this.scriptFonts = SCRIPT_FONTS; });
  }
  get doc() { return this.app.active; }
  saveDefaults() { try { localStorage.setItem('edit-defaults', JSON.stringify(this.defaults)); } catch {} }

  // ------------------------------------------------------------ палитра инструментов
  buildPalette() {
    this.palette = h('div', { class: 'palette', role: 'toolbar', 'aria-label': 'Инструменты правки' });
    for (const t of TOOLS) {
      if (!t) { this.palette.append(h('span', { class: 'psep' })); continue; }
      const [key, ic, tip, hot] = t;
      this.palette.append(h('button', { class: 'ptool', 'data-tool': key, title: `${tip} (${hot})`, html: icon(ic, 19), onclick: () => this.setTool(key) }));
    }
    $('#center').append(this.palette);
    this.syncPalette();
  }
  syncPalette() {
    for (const b of this.palette.querySelectorAll('.ptool')) b.classList.toggle('on', b.dataset.tool === this.tool);
    document.body.dataset.tool = this.tool;
  }
  async setTool(t) {
    this.finishText();
    if (t === 'image') return this.insertImage();
    if (t === 'signature') return this.signatureDialog();
    this.tool = t;
    if (t !== 'select') this.select(null);
    this.syncPalette();
    this.syncProps();
    if (NEEDS_OBJECTS.includes(t)) this.loadVisibleObjects();
    this.app.viewer.render();
    const tip = { hand: 'Рука: перетаскивайте лист мышью — ничего не выбирается. V — вернуться к выбору.', select: 'Выбор: щёлкните объект, чтобы выделить; перетаскивайте, чтобы переместить. Пробел — временно рука.',
      edittext: 'Щёлкните по строке текста, чтобы изменить её. Enter — готово, Esc — отмена.', text: 'Щёлкните на странице или растяните рамку для текста.',
      highlight: 'Протяните по тексту, чтобы выделить его.', underline: 'Протяните по тексту.', strike: 'Протяните по тексту.', ink: 'Рисуйте мышью или пером. Esc — закончить.',
      note: 'Щёлкните, где поставить заметку.', whiteout: 'Растяните прямоугольник поверх того, что нужно закрасить.',
      redact: 'Протяните по тексту или растяните рамку над областью. При сохранении всё под ней удалится из файла безвозвратно.',
      field: 'Растяните рамку поля или щёлкните на странице. Тип поля — на панели справа.' }[t];
    if (tip) this.app.status(tip);
  }

  // ------------------------------------------------------------ объекты исходной страницы (текст, слова, картинки)
  objKey(page) { return `${page.src}|${page.index}`; }
  objectsFor(page) {
    if (page.kind !== 'pdf') return null;
    const k = this.objKey(page);
    const o = this.objects.get(k);
    if (o && !o.then) return o;
    if (!o) {
      const p = window.host.core('page_objects', { src: page.src, index: page.index })
        .then(r => { this.objects.set(k, r); this.app.viewer.refreshOverlays(); return r; })
        .catch(e => { this.objects.delete(k); console.warn('page_objects', e.message); });
      this.objects.set(k, p);
    }
    return null;
  }
  loadVisibleObjects() { for (const n of this.app.viewer.nodes.values()) { const p = this.doc?.pages.find(x => x.uid === n.dataset.uid); if (p) this.objectsFor(p); } }
  async objectsReady(page) { this.objectsFor(page); const o = this.objects.get(this.objKey(page)); return o?.then ? await o : o; }

  // ------------------------------------------------------------ слой правок на странице просмотра
  /** Вызывается просмотром для каждой видимой страницы. */
  decorate(n, page, o) {
    const k = o.w / ((page.rotate || 0) % 180 ? page.h : page.w);       // экранных пикселей на пункт
    const objs = NEEDS_OBJECTS.includes(this.tool) ? this.objectsFor(page) : null;
    const search = this.app.search, doc = this.doc;
    const key = `${page.uid}|${page.ev || 0}|${this.pending?.uid === page.uid ? this.pending.e.id : ''}|${o.w}|${page.rotate}|${this.tool}|${this.sel?.uid === page.uid ? this.sel.id : ''}|${objs ? 1 : 0}|${this.editing?.uid === page.uid ? this.editing.id : ''}|${search?.rev || 0}|${doc?.marksRev || 0}|${doc?.pages.length}|${this.fieldsRev}`;
    let svg = n.querySelector('svg.ov'), html = n.querySelector('.ovh');
    if (!svg) { svg = s('svg', { class: 'ov' }); html = h('div', { class: 'ovh' }); n.append(svg, html); }
    this.formLayer(n, page, k);
    if (n._ovKey === key) return;
    n._ovKey = key;
    const tf = rotMatrix(page);
    const css = `matrix(${tf.a},${tf.b},${tf.c},${tf.d},${tf.e * k},${tf.f * k})`;
    for (const el of [svg, html]) { el.style.width = `${page.w * k}px`; el.style.height = `${page.h * k}px`; el.style.transform = css; }
    svg.setAttribute('viewBox', `0 0 ${page.w} ${page.h}`);
    svg.replaceChildren();
    n._k = k;
    const hit = this.tool === 'select';
    const edits = [...(page.edits || []), ...(this.pending?.uid === page.uid ? [this.pending.e] : [])];
    const layer = s('g', { class: 'edits' });
    for (const e of edits) {
      if (this.editing && this.editing.uid === page.uid && this.editing.id === e.id) continue;   // правится в поле ввода
      if (e.type === 'formval' || e.type === 'ocr') continue;              // видны через поля ввода / не видны вовсе
      layer.append(svgEdit(e, { hit }));
    }
    svg.append(layer);
    const hits = search?.hitsFor(page.uid);
    if (hits?.length) {
      const g = s('g', { class: 'search-hits' });
      for (const hh of hits) for (const q of hh.rects) g.append(s('rect', { x: q[0] - 0.8, y: q[1] - 0.6, width: q[2] - q[0] + 1.6, height: q[3] - q[1] + 1.2, rx: 1.2, class: `shit${hh === search.current ? ' cur' : ''}` }));
      svg.append(g);
    }
    // объекты документа (картинки, строки) — под правками: щелчок по вашему объекту выделяет его, а не
    // картинку документа под ним (раньше подсвечивалось одно, а выбиралось другое)
    if (objs) svg.insertBefore(this.objectLayer(page, objs, edits), layer);
    if (this.sel?.uid === page.uid) {
      if (this.multi.size > 1) { for (const e of edits) if (this.multi.has(e.id)) svg.append(this.selectionUi(e, k, false)); }
      else { const e = edits.find(x => x.id === this.sel.id); if (e) svg.append(this.selectionUi(e, k)); }
    }
    svg.append(s('g', { class: 'draft' }));
    this.marksLayer(n, page, o);
  }

  // ------------------------------------------------------------ оформление (колонтитулы, водяной знак) поверх страницы
  /** Та же раскладка, что в ядре (docconv/core/marks.py) — в системе видимой страницы. */
  marksLayer(n, page, o) {
    const d = this.doc, m = d?.marks;
    let svg = n.querySelector('svg.ovm');
    if (!m) { svg?.remove(); return; }
    if (!svg) { svg = s('svg', { class: 'ovm' }); n.append(svg); }
    const rot = (page.rotate || 0) % 180;
    const W = rot ? page.h : page.w, H = rot ? page.w : page.h;
    svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
    svg.style.width = `${o.w}px`; svg.style.height = `${o.h}px`;
    svg.replaceChildren(...marksItems(m, W, H, d.indexOf(page.uid), d.pages.length, d.title).map(it => {
      const t = s('text', { x: it.x, y: it.y, fill: it.color, 'fill-opacity': it.opacity, textLength: it.w, lengthAdjust: 'spacing',
        transform: it.angle ? `rotate(${-it.angle} ${it.cx} ${it.cy})` : null, style: `font:${fontCss(it.f, it.size)};white-space:pre`, class: `mark-${it.kind}` }, document.createTextNode(it.text));
      return t;
    }));
  }

  // ------------------------------------------------------------ поля формы: заполнение прямо на странице
  /** Поля формы исходного файла — поля ввода поверх страницы (значения — правки formval). */
  formLayer(n, page, k) {
    const html = n.querySelector('.ovh');
    const fields = page.kind === 'pdf' ? this.app.fieldsOf?.(page) : null;
    let box = html?.querySelector('.forms');
    if (!fields?.length) { box?.remove(); n._formKey = null; return; }
    if (!html) return;                                  // слой появится при отрисовке — следующий вызов
    const fkey = `${page.uid}|${k}|${this.fieldsRev}`;
    const vals = new Map((page.edits || []).filter(e => e.type === 'formval').map(e => [e.xref, e.value]));
    if (n._formKey !== fkey || !box) {
      box?.remove();
      box = h('div', { class: 'forms' });
      html.prepend(box);
      n._formKey = fkey;
      for (const f of fields) {
        const [x0, y0, x1, y1] = f.rect;
        const st = `left:${x0 * k}px;top:${y0 * k}px;width:${(x1 - x0) * k}px;height:${(y1 - y0) * k}px;font-size:${Math.max(7, Math.min(f.size || (y1 - y0) * 0.62, 14)) * k}px`;
        let el;
        const commit = v => this.setFieldValue(page.uid, f, v);
        if (f.type === 'check' || f.type === 'radio') {
          el = h('input', { type: 'checkbox', class: `ff ff-check${f.type === 'radio' ? ' radio' : ''}`, title: f.label || f.name, onchange: ev => commit(ev.target.checked) });
        } else if (f.type === 'combo' || f.type === 'list') {
          el = h('select', { class: 'ff', title: f.label || f.name, onchange: ev => commit(ev.target.value) }, ...(f.options || []).map(op => h('option', { value: op }, op)));
        } else if (f.type === 'signature') {
          el = h('button', { class: `ff ff-sig${f.signed ? ' signed' : ''}`, title: f.signed ? 'Поле уже подписано' : 'Подписать в этом поле', disabled: f.signed || null,
            onclick: () => this.app.signField?.(page, f) }, f.signed ? '✓ Подписано' : '✍ Подписать');
        } else if (f.type === 'text' || f.type === 'date') {
          el = h(f.multiline ? 'textarea' : 'input', { type: 'text', class: `ff${f.type === 'date' ? ' ff-date' : ''}`, title: f.label || f.name, maxlength: f.maxlen || null,
            placeholder: f.type === 'date' ? 'дд.мм.гггг' : '', spellcheck: 'false',
            onchange: ev => {
              const v = ev.target.value.trim();
              if (f.type === 'date' && v && !validDate(v)) { ev.target.classList.add('bad'); toast('Дата — в виде дд.мм.гггг, например 05.03.2026.', 'warn'); return; }
              ev.target.classList.remove('bad'); commit(ev.target.value);
            } });
        } else continue;
        el.dataset.fx = f.xref;
        if (f.readonly) el.disabled = true;
        if (f.required) el.classList.add('req');
        el.style.cssText = st;
        box.append(el);
      }
    }
    for (const el of box.children) {                    // значения — из правок (после отмены и повтора)
      const f = fields.find(x => String(x.xref) === el.dataset.fx);
      if (!f || f.type === 'signature' || document.activeElement === el) continue;
      const v = vals.has(f.xref) ? vals.get(f.xref) : f.value;
      if (el.type === 'checkbox') el.checked = !!v; else if (el.value !== String(v ?? '')) el.value = v ?? '';
    }
  }
  setFieldValue(uid, f, value) {
    const p = this.pageOf(uid); if (!p) return;
    const cur = (p.edits || []).find(e => e.type === 'formval' && e.xref === f.xref);
    if (cur && cur.value === value) return;
    if (!cur && (f.value ?? '') === value) return;
    const e = { id: cur?.id || editId(), type: 'formval', xref: f.xref, name: f.name, value };
    const next = cur ? p.edits.map(x => x === cur ? e : x) : [...(p.edits || []), e];
    this.commit(uid, next, `Поле «${f.label || f.name}» заполнено`);
  }
  objectLayer(page, objs, edits) {
    const g = s('g', { class: 'objs' });
    if (this.tool === 'edittext') {
      const done = new Set(edits.filter(e => e.type === 'textedit').map(e => e.span));
      objs.spans.forEach((sp, i) => { if (!done.has(i)) g.append(s('rect', { class: 'span-hit', 'data-span': i, x: sp.bbox[0] - 1, y: sp.bbox[1] - 0.5, width: sp.bbox[2] - sp.bbox[0] + 2, height: sp.bbox[3] - sp.bbox[1] + 1 })); });
      for (const e of edits) if (e.type === 'textedit') g.append(s('rect', { class: 'span-hit edited', 'data-edit': e.id, x: e.rect[0] - 1, y: e.rect[1] - 0.5, width: Math.max(e.rect[2] - e.rect[0], textWidth(e.text, e)) + 2, height: e.rect[3] - e.rect[1] + 1 }));
    } else if (this.tool === 'select') {
      const gone = new Set(edits.filter(e => e.type === 'imgedit').map(e => e.xref));
      for (const im of objs.images) if (!gone.has(im.xref) && (im.bbox[2] - im.bbox[0]) * (im.bbox[3] - im.bbox[1]) < page.w * page.h * 0.5)   // крупные (рамка, фон скана) — только через меню
        g.append(s('rect', { class: 'obj-hit', 'data-xref': im.xref, x: im.bbox[0], y: im.bbox[1], width: im.bbox[2] - im.bbox[0], height: im.bbox[3] - im.bbox[1] }));
    }
    return g;
  }
  selectionUi(e, k, withHandles = true) {
    const g = s('g', { class: 'selui' });
    const b = bbox(e), hs = 9 / k, sw = 1.5 / k;
    g.append(s('rect', { x: b[0] - 2 / k, y: b[1] - 2 / k, width: b[2] - b[0] + 4 / k, height: b[3] - b[1] + 4 / k, class: 'sel-box', 'stroke-width': sw, 'stroke-dasharray': `${4 / k} ${3 / k}` }));
    const cr = e.type === 'callout' ? norm(e.rect) : null;
    const handles = e.type === 'line' || e.type === 'arrow' || (e.type === 'measure' && e.kind === 'distance') ? [['p0', ...e.points[0]], ['p1', ...e.points[1]]]
      : e.type === 'measure' ? []
      : cr ? [['nw', cr[0], cr[1]], ['ne', cr[2], cr[1]], ['se', cr[2], cr[3]], ['sw', cr[0], cr[3]], ['pt', ...e.point]]
      : ['highlight', 'underline', 'strike', 'note', 'textedit'].includes(e.type) || (e.type === 'redact' && e.rects?.length > 1) ? []
      : e.type === 'field' && e.ftype === 'check' ? [['se', b[2], b[3]]]
      : e.type === 'text' ? [['w', b[0], (b[1] + b[3]) / 2], ['e', b[2], (b[1] + b[3]) / 2]]
      : [['nw', b[0], b[1]], ['n', (b[0] + b[2]) / 2, b[1]], ['ne', b[2], b[1]], ['e', b[2], (b[1] + b[3]) / 2], ['se', b[2], b[3]], ['s', (b[0] + b[2]) / 2, b[3]], ['sw', b[0], b[3]], ['w', b[0], (b[1] + b[3]) / 2]];
    if (withHandles) for (const [name, x, y] of handles) g.append(s('rect', { class: `handle h-${name}`, 'data-handle': name, x: x - hs / 2, y: y - hs / 2, width: hs, height: hs, rx: 2 / k, 'stroke-width': sw }));
    return g;
  }

  // ------------------------------------------------------------ координаты
  hitPage(ev) {
    const n = ev.target.closest?.('.vpage');
    if (!n || !this.doc) return null;
    const page = this.doc.pages.find(p => p.uid === n.dataset.uid);
    return page ? { n, page } : null;
  }
  toPage(n, page, cx, cy) {
    const r = n.getBoundingClientRect(), k = n._k || (r.width / ((page.rotate || 0) % 180 ? page.h : page.w));
    const p = rotMatrix(page).inverse().transformPoint(new DOMPoint((cx - r.left) / k, (cy - r.top) / k));
    return [Math.max(0, Math.min(page.w, p.x)), Math.max(0, Math.min(page.h, p.y))];
  }
  /** Цвет фона вокруг области — с отрисованной страницы (для маски под заменённый текст). */
  sampleBg(n, page, rect) {
    const c = n.querySelector('canvas');
    if (!c || c.width < 4) return '#ffffff';
    const sc = c.width / (((page.rotate || 0) % 180 ? page.h : page.w));
    const m = new DOMMatrix().scale(sc).multiply(rotMatrix(page));
    const ctx = c.getContext('2d', { willReadFrequently: true });
    const [x0, y0, x1, y1] = rect, pts = [];
    for (let i = 0; i <= 8; i++) { const x = x0 + (x1 - x0) * i / 8; pts.push([x, y0 - 1.2], [x, y1 + 1.2]); }
    pts.push([x0 - 1.5, (y0 + y1) / 2], [x1 + 1.5, (y0 + y1) / 2]);
    const votes = new Map();
    for (const [x, y] of pts) {
      const q = m.transformPoint(new DOMPoint(x, y));
      if (q.x < 0 || q.y < 0 || q.x >= c.width || q.y >= c.height) continue;
      const d = ctx.getImageData(Math.floor(q.x), Math.floor(q.y), 1, 1).data;
      const key = '#' + [d[0], d[1], d[2]].map(v => Math.min(255, Math.round(v / 8) * 8).toString(16).padStart(2, '0')).join('');
      votes.set(key, (votes.get(key) || 0) + 1);
    }
    let best = '#ffffff', nb = 0;
    for (const [k, v] of votes) if (v > nb) { best = k; nb = v; }
    return best === '#f8f8f8' ? '#ffffff' : best;
  }
  /** Фрагмент отрисованной страницы (для превью перенесённой картинки документа). */
  cropPreview(n, page, rect) {
    const c = n.querySelector('canvas');
    const sc = c.width / (((page.rotate || 0) % 180 ? page.h : page.w));
    const [x0, y0, x1, y1] = rect, k = Math.min(4, 600 / Math.max(1, x1 - x0));
    const out = document.createElement('canvas'); out.width = Math.max(1, Math.round((x1 - x0) * k)); out.height = Math.max(1, Math.round((y1 - y0) * k));
    const ctx = out.getContext('2d');
    // экран → страница → фрагмент
    const toPage = new DOMMatrix().scale(sc).multiply(rotMatrix(page)).inverse();
    ctx.setTransform(new DOMMatrix().scale(k).translate(-x0, -y0).multiply(toPage));
    ctx.drawImage(c, 0, 0);
    return out.toDataURL('image/png');
  }

  // ------------------------------------------------------------ выделение и команды
  pageOf(uid) { return this.doc?.pages.find(p => p.uid === uid); }
  editOf(sel = this.sel) {
    if (!sel) return null;
    if (this.pending && this.pending.e.id === sel.id) return this.pending.e;
    return this.pageOf(sel.uid)?.edits?.find(e => e.id === sel.id);
  }
  select(sel) {
    if (this.pending && sel?.id !== this.pending.e.id) { const u = this.pending.uid; this.pending = null; const n = this.nodeOf(u); if (n) n._ovKey = null; }
    this.sel = sel;
    this.multi = new Set();
    this.syncProps();
    this.app.viewer.refreshOverlays();
    this.app.refresh?.();
  }

  // ------------------------------------------------------------ несколько объектов
  /** Выделенные правки (одна или несколько, все — на листе this.sel.uid). */
  selEdits() {
    if (!this.sel) return [];
    if (this.multi.size < 2) { const e = this.editOf(); return e ? [e] : []; }
    return (this.pageOf(this.sel.uid)?.edits || []).filter(e => this.multi.has(e.id));
  }
  selectMany(uid, ids) {
    ids = [...ids];
    if (!ids.length) return this.select(null);
    this.select({ uid, id: ids[0] });
    if (ids.length > 1) {
      this.multi = new Set(ids);
      this.app.viewer.refreshOverlays();
      this.app.status(`Выделено объектов: ${ids.length}. Shift+щелчок — добавить или убрать объект.`);
    }
  }
  toggleInSelection(uid, id) {
    if (!this.sel || this.sel.uid !== uid || this.pending) return this.selectMany(uid, [id]);
    const ids = new Set(this.multi.size > 1 ? this.multi : [this.sel.id]);
    if (ids.has(id)) ids.delete(id); else ids.add(id);
    this.selectMany(uid, ids);
  }
  selectAllOnPage(uid) {
    const p = this.pageOf(uid);
    const ids = (p?.edits || []).filter(e => e.type !== 'ocr' && (e.type !== 'imgedit' || e.rect)).map(e => e.id);
    if (ids.length) this.selectMany(uid, ids);
    return ids.length;
  }
  /** Изменить выделенные правки одним шагом истории; fn → новая правка или null (удалить). */
  updateMany(fn, label) {
    const list = this.selEdits(); if (!list.length) return;
    const p = this.pageOf(this.sel.uid), ids = new Set(list.map(e => e.id));
    const next = [];
    for (const e of p.edits) { if (!ids.has(e.id)) { next.push(e); continue; } const r = fn(e); if (r) next.push(r); }
    const keep = this.multi;
    this.commit(p.uid, next, label);
    this.multi = new Set([...keep].filter(id => next.some(e => e.id === id)));
    this.app.viewer.refreshOverlays();
  }
  /** «Не печатать и не экспортировать» для выделенных объектов (одним шагом истории). */
  setNoprint(on) {
    const list = this.selEdits().filter(e => NOPRINT.has(e.type));
    if (!list.length) return;
    this.updateMany(e => {
      if (!NOPRINT.has(e.type)) return e;
      const c = { ...e };
      if (on) c.noprint = true; else delete c.noprint;
      return c;
    }, on ? 'Скрыто при печати и экспорте' : 'Показано при печати и экспорте');
    this.syncProps();
    this.app.status(on ? 'Объект виден только на экране: при печати и экспорте его не будет' : 'Объект снова печатается и экспортируется');
  }
  /** Копирование выделенного. Картинка документа (подпись, печать из PDF) копируется как своя картинка
   *  с прозрачностью, правка строки документа — как текстовый блок: их можно вставить на другой лист. */
  async copySelection(cut = false) {
    const uid = this.sel?.uid, page = this.pageOf(uid);
    const src = this.selEdits().filter(e => !(cut && e.type === 'textedit'));
    if (!src.length || !page) return false;
    const list = [];
    for (const e of src) {
      if (e.type === 'imgedit') {
        const r = e.rect || e.from;
        if (!r) continue;
        try {
          const im = await window.host.core('image_data', { src: page.src, index: page.index, xref: e.xref });
          list.push({ id: editId(), type: 'image', rect: norm(r), data: im.data, opacity: 1 });
        } catch { /* картинка не читается — пропускаем */ }
      } else if (e.type === 'textedit') {
        if (!e.text) continue;
        const w = textWidth(e.text, e);
        list.push({ id: editId(), type: 'text', text: e.text, font: e.font, size: e.size, color: e.color, bold: e.bold, italic: e.italic,
          rect: [e.origin[0], e.origin[1] - ASC_K * e.size, e.origin[0] + w + 2, e.origin[1] - ASC_K * e.size + LINE_K * e.size] });
      } else list.push({ ...e });
    }
    if (!list.length) return false;
    this.clip = list.length > 1 ? list : list[0];
    this.clipFrom = uid;                               // на другой лист — на то же место, на этот же — со сдвигом
    this.app.pageClip = null;
    if (cut) this.deleteSelection();
    else this.app.status(list.length > 1 ? `Скопировано объектов: ${list.length}` : 'Скопировано');
    return true;
  }
  deleteSelection() {
    if (this.multi.size < 2) return this.deleteSelectedOrObject();
    const n = this.multi.size;
    // картинка документа «удаляется» правкой без нового места, остальное — убирается из правок листа
    this.updateMany(e => e.type === 'imgedit' ? { ...e, rect: null } : null, `Удалено объектов: ${n}`);
    this.select(null);
    return true;
  }
  /** Вставка буфера (один объект или несколько). На другой лист — точно на то же место (подписи и штампы
   *  на одинаковых листах не съезжают); на тот же лист — со сдвигом, чтобы копия не легла поверх; с pt —
   *  так, чтобы группа начиналась в этой точке. */
  pasteClip(uid, { pt = null } = {}) {
    const items = (Array.isArray(this.clip) ? this.clip : this.clip ? [this.clip] : []).filter(e => e.type !== 'imgedit');
    const p = this.pageOf(uid);
    if (!items.length || !p) return false;
    let dx = 0, dy = 0;
    if (pt) { const b = items.map(bbox); dx = pt[0] - Math.min(...b.map(r => r[0])); dy = pt[1] - Math.min(...b.map(r => r[1])); }
    else if (uid === this.clipFrom) { dx = 10; dy = 10; }
    const added = items.map(e => ({ ...moved(e, dx, dy), id: editId() }));
    this.tool = 'select'; this.syncPalette();
    this.commit(uid, [...(p.edits || []), ...added], added.length > 1 ? `Вставлено объектов: ${added.length}` : 'Вставлено');
    this.selectMany(uid, added.map(e => e.id));
    if (!pt) {
      if (dx || dy) this.clip = Array.isArray(this.clip) ? this.clip.map(e => moved(e, dx, dy)) : moved(this.clip, dx, dy);
      this.clipFrom = uid;                             // следующая вставка на этот лист — со сдвигом
    }
    return true;
  }
  commit(uid, edits, label, sel) {
    const d = this.doc;
    d.run(new EditCmd(d, uid, edits, label));
    if (sel !== undefined) this.sel = sel;
    this.syncProps();
    this.app.status(label);
  }
  add(uid, e, label) {
    const p = this.pageOf(uid);
    if (!e.author && ANNOTS.has(e.type)) e.author = author();          // автор комментария (Параметры)
    // рисование маркером/карандашом идёт подряд — новая правка не выделяется, чтобы не мешать следующей
    this.commit(uid, [...(p.edits || []), e], label || `Добавлено: ${LABELS[e.type].toLowerCase()}`, STICKY.has(this.tool) && this.tool !== 'edittext' ? null : { uid, id: e.id });
    if (!STICKY.has(this.tool)) { this.tool = 'select'; this.syncPalette(); }
    this.app.viewer.refreshOverlays();
  }
  replace(uid, e, label) {
    if (this.pending && this.pending.e.id === e.id) { this.pending = null; this.add(uid, e, label); return; }
    const p = this.pageOf(uid);
    this.commit(uid, p.edits.map(x => x.id === e.id ? e : x), label);
  }
  removeSelected() {
    if (this.pending) { this.select(null); return true; }
    const e = this.editOf(); if (!e) return false;
    const p = this.pageOf(this.sel.uid);
    this.commit(p.uid, p.edits.filter(x => x.id !== e.id), `Удалено: ${LABELS[e.type].toLowerCase()}`, null);
    return true;
  }
  duplicateSelected() {
    if (this.multi.size > 1) {
      const list = this.selEdits().filter(e => !['imgedit', 'textedit'].includes(e.type)), uid = this.sel.uid, p = this.pageOf(uid);
      const added = list.map(e => ({ ...moved(e, 12, 12), id: editId() }));
      if (!added.length) return;
      this.commit(uid, [...p.edits, ...added], `Копия: ${added.length} объектов`);
      this.selectMany(uid, added.map(e => e.id));
      return;
    }
    const e = this.editOf(); if (!e) return;
    const c = { ...moved(e, 12, 12), id: editId() };
    if (c.type === 'imgedit') return;
    this.add(this.sel.uid, c, `Копия: ${LABELS[e.type].toLowerCase()}`);
  }

  // ------------------------------------------------------------ мышь
  onDown(ev) {
    if ((ev.button === 0 && (this.tool === 'hand' || this.spaceDown)) || ev.button === 1) return this.startPan(ev);   // рука / средняя кнопка
    if (ev.button !== 0) return;
    if (ev.target.closest('.text-editor, .note-editor, .forms')) return;     // поля ввода формы работают сами
    const hp = this.hitPage(ev);
    if (!hp) { if (this.tool === 'select' && this.sel) this.select(null); return; }
    const { n, page } = hp;
    const [x, y] = this.toPage(n, page, ev.clientX, ev.clientY);
    if (this.editing) { this.finishText(); }
    const t = this.tool;
    const start = (kind, extra) => { this.drag = { kind, n, page, x0: x, y0: y, ...extra }; this.app.viewer.el.setPointerCapture(ev.pointerId); ev.preventDefault(); };
    if (this.pickRect) { start('pick'); return; }
    if (t === 'select') {
      const hd = ev.target.closest('[data-handle]');
      if (hd && this.sel?.uid === page.uid && this.multi.size < 2) return start('resize', { handle: hd.dataset.handle, orig: this.editOf() });
      const ed = ev.target.closest('.ed[data-id]');
      if (ed) {
        const e = this.editOf({ uid: page.uid, id: ed.dataset.id });
        if (!e) return;
        if (ev.shiftKey || ev.ctrlKey) { this.toggleInSelection(page.uid, e.id); ev.preventDefault(); return; }   // добавить / убрать из выделения
        if (this.multi.size > 1 && this.multi.has(e.id) && this.sel?.uid === page.uid) return start('multimove', { origs: this.selEdits() });
        if (this.sel?.id !== e.id) this.select({ uid: page.uid, id: e.id });
        return start('move', { orig: e });
      }
      const ob = ev.target.closest('[data-xref]');
      if (ob) {
        const im = this.objects.get(this.objKey(page)).images.find(i => String(i.xref) === ob.dataset.xref);
        const e = { id: editId(), type: 'imgedit', xref: im.xref, from: im.bbox, rect: im.bbox.slice(), bg: this.sampleBg(n, page, im.bbox), preview: this.cropPreview(n, page, im.bbox) };
        return start('objmove', { orig: e });
      }
      if (this.sel && !ev.shiftKey) this.select(null);
      // рамка выделения по пустому месту (без захвата мыши: щелчок по листу по-прежнему выбирает страницу)
      this.drag = { kind: 'band', n, page, x0: x, y0: y, add: ev.shiftKey };
      return;
    }
    if (t === 'edittext') {
      const sp = ev.target.closest('[data-span]'), ed = ev.target.closest('[data-edit]');
      if (sp) this.editSpan(n, page, +sp.dataset.span);
      else if (ed) this.openTextEditor(n, page, page.edits.find(e => e.id === ed.dataset.edit));
      ev.preventDefault();
      return;
    }
    if (t === 'stamp') {
      const df = this.defaults.stamp;
      this.add(page.uid, { id: editId(), type: 'stamp', rect: [x - 80, y - 28, x + 80, y + 28], text: tr(df.text), color: df.color, date: df.withDate ? today() : '' });
      ev.preventDefault();
      return;
    }
    if (t === 'callout') return start('callout');
    if (t === 'measure' && this.defaults.measure.kind !== 'distance') {          // многоугольник: щелчки по вершинам
      if (this.poly && this.poly.uid === page.uid) this.poly.points.push([x, y]);
      else this.poly = { uid: page.uid, n, page, points: [[x, y]] };
      this.drawPoly(x, y);
      ev.preventDefault();
      return;
    }
    if (t === 'measure') return start('shape');
    if (t === 'note') {
      const e = { id: editId(), type: 'note', rect: [x - 4, y - 18, x + 16, y + 2], text: '', ...this.defaults.note };
      this.noteEditor(page.uid, null, e);                 // в документ — по «Сохранить» (один шаг истории)
      ev.preventDefault();
      return;
    }
    if (['highlight', 'underline', 'strike', 'redact'].includes(t)) {
      const objs = this.objects.get(this.objKey(page));
      const words = objs && !objs.then ? objs.words : [];
      const w0 = this.wordAt(words, x, y);
      // сокрытие: начали на слове — по словам, иначе — прямоугольная область
      if (t === 'redact' && w0 < 0) return start('shape');
      return start('markup', { words, w0 });
    }
    if (t === 'ink') return start('ink', { path: [[x, y]] });
    if (['text', 'rect', 'ellipse', 'line', 'arrow', 'whiteout', 'field'].includes(t)) return start('shape');
  }
  // ------------------------------------------------------------ рука: перетаскивание листа
  startPan(ev) {
    const v = this.app.viewer.el;
    this.pan = { x: ev.clientX, y: ev.clientY, l: v.scrollLeft, t: v.scrollTop, id: ev.pointerId };
    v.setPointerCapture(ev.pointerId);
    document.body.classList.add('panning');
    ev.preventDefault();
  }
  onMove(ev) {
    if (this.pan) { const v = this.app.viewer.el; v.scrollLeft = this.pan.l - (ev.clientX - this.pan.x); v.scrollTop = this.pan.t - (ev.clientY - this.pan.y); return; }
    if (this.poly && !this.drag) { const p = this.poly; const [x, y] = this.toPage(p.n, p.page, ev.clientX, ev.clientY); this.drawPoly(x, y); return; }
    const d = this.drag;
    if (!d) return;
    let [x, y] = this.toPage(d.n, d.page, ev.clientX, ev.clientY);
    const draft = d.n.querySelector('svg.ov g.draft');
    const k = d.n._k;
    d.moved = d.moved || Math.hypot(x - d.x0, y - d.y0) * k > 3;
    if (d.kind === 'callout') {
      const r = [x, y - 17, x + 150, y + 17];
      draft.replaceChildren(svgEdit({ type: 'callout', rect: r, point: [d.x0, d.y0], text: 'Выноска', ...this.defaults.callout }));
      d.rect = r;
      return;
    }
    if (d.kind === 'band') {
      if (!d.moved) return;
      d.rect = norm([d.x0, d.y0, x, y]);
      draft.replaceChildren(svgEdit({ type: 'rect', rect: d.rect, stroke: '#2f6bff', width: 1 / k, fill: '#2f6bff14' }));
      return;
    }
    if (d.kind === 'multimove') {
      if (!d.moved) return;
      let dx = x - d.x0, dy = y - d.y0;
      if (ev.shiftKey) { if (Math.abs(dx) > Math.abs(dy)) dy = 0; else dx = 0; }
      d.dx = dx; d.dy = dy;
      for (const o of d.origs) d.n.querySelector(`.ed[data-id="${o.id}"]`)?.setAttribute('transform', `translate(${dx},${dy})`);
      d.n.querySelectorAll('.selui').forEach(g => g.setAttribute('transform', `translate(${dx},${dy})`));
      return;
    }
    if (d.kind === 'move' || d.kind === 'objmove') {
      if (!d.moved) return;
      let dx = x - d.x0, dy = y - d.y0;
      if (ev.shiftKey) { if (Math.abs(dx) > Math.abs(dy)) dy = 0; else dx = 0; }
      if (!ev.altKey && this.snapOn) {                   // привязка к краям и центрам других объектов, листа и сетке
        const sn = this.snapBox(d.page, bbox(d.orig), dx, dy, k, d.orig.id);
        dx = sn.dx; dy = sn.dy;
        this.drawGuides(d.n, d.page, sn.guides);
      }
      d.cur = moved(d.orig, dx, dy);
      if (d.kind === 'move') { const g = d.n.querySelector(`.ed[data-id="${d.orig.id}"]`); if (g) g.setAttribute('transform', `translate(${dx},${dy})`); d.n.querySelector('.selui')?.setAttribute('transform', `translate(${dx},${dy})`); }
      else draft.replaceChildren(svgEdit(d.cur));
      return;
    }
    if (d.kind === 'resize') {
      if (!ev.altKey && this.snapOn) { const sn = this.snapPoint(d.page, x, y, k, d.orig.id); x = sn.x; y = sn.y; this.drawGuides(d.n, d.page, sn.guides); }
      d.cur = resized(d.orig, d.handle, x, y, ev.shiftKey || d.orig.type === 'image' || d.orig.type === 'imgedit');
      if (d.cur.type === 'text') d.cur.rect[3] = d.cur.rect[1] + textHeight(d.cur);
      const g = d.n.querySelector(`.ed[data-id="${d.orig.id}"]`);
      g?.replaceWith(svgEdit(d.cur));
      d.n.querySelector('.selui')?.replaceWith(this.selectionUi(d.cur, k));
      return;
    }
    if (d.kind === 'ink') {
      const last = d.path[d.path.length - 1];
      if (Math.hypot(x - last[0], y - last[1]) * k < 1.5) return;
      d.path.push([x, y]);
      draft.replaceChildren(svgEdit({ type: 'ink', paths: [d.path], ...this.defaults.ink }));
      return;
    }
    if (d.kind === 'markup') {
      d.rects = d.words.length && d.w0 >= 0 ? this.wordRange(d.words, d.w0, this.wordAt(d.words, x, y, true)) : [norm([d.x0, d.y0, x, y])];
      draft.replaceChildren(svgEdit({ type: this.tool, rects: d.rects, ...this.defaults[this.tool] }));
      return;
    }
    if (d.kind === 'shape' || d.kind === 'pick') {
      if (!ev.altKey && this.snapOn && d.kind === 'shape') { const sn = this.snapPoint(d.page, x, y, k, null); x = sn.x; y = sn.y; this.drawGuides(d.n, d.page, sn.guides); }
      if (this.tool === 'measure') {
        d.x1 = x; d.y1 = y;
        draft.replaceChildren(svgEdit({ type: 'measure', kind: 'distance', points: [[d.x0, d.y0], [x, y]], scale: this.doc.scale || 1, ...this.defaults.measure, kind: 'distance' }));
        return;
      }
      let r = norm([d.x0, d.y0, x, y]);
      if (ev.shiftKey && ['rect', 'ellipse'].includes(this.tool)) { const m = Math.max(r[2] - r[0], r[3] - r[1]); r = [d.x0, d.y0, d.x0 + Math.sign(x - d.x0 || 1) * m, d.y0 + Math.sign(y - d.y0 || 1) * m]; r = norm(r); }
      d.rect = r; d.x1 = x; d.y1 = y;
      const t = d.kind === 'pick' ? 'rect' : this.tool;
      const e = t === 'line' || t === 'arrow' ? { type: t, points: [[d.x0, d.y0], [x, y]], ...this.defaults[t] }
        : t === 'text' ? { type: 'rect', rect: r, stroke: '#2f6bff', width: 1 / k, fill: null }
        : d.kind === 'pick' ? { type: 'rect', rect: r, stroke: '#2f6bff', width: 1.5 / k, fill: '#2f6bff22' } : { type: t, rect: r, ...this.defaults[t] };
      draft.replaceChildren(svgEdit(e));
    }
  }
  onUp(ev) {
    if (this.pan) { try { this.app.viewer.el.releasePointerCapture(this.pan.id); } catch {} this.pan = null; document.body.classList.remove('panning'); return; }
    const d = this.drag;
    if (!d) return;
    this.drag = null;
    try { this.app.viewer.el.releasePointerCapture(ev.pointerId); } catch {}
    d.n.querySelector('svg.ov g.draft')?.replaceChildren();
    d.n.querySelector('svg.ov g.guides')?.remove();
    const page = this.pageOf(d.page.uid);
    if (d.kind === 'callout') {
      const r = d.moved ? d.rect : [d.x0 + 40, d.y0 - 57, d.x0 + 190, d.y0 - 23];
      const e = { id: editId(), type: 'callout', point: [d.x0, d.y0], rect: r, text: '', ...this.defaults.callout };
      this.calloutEditor(page.uid, null, e);              // в документ — с текстом (один шаг истории)
      return;
    }
    if (d.kind === 'shape' && this.tool === 'measure') {
      if (!d.moved) return;
      this.add(page.uid, { id: editId(), type: 'measure', kind: 'distance', points: [[d.x0, d.y0], [d.x1, d.y1]], scale: this.doc.scale || 1, color: this.defaults.measure.color }, 'Измерение длины');
      return;
    }
    if (d.kind === 'band') {
      if (!d.moved || !d.rect) return;
      const r = d.rect, hit = b => b[0] < r[2] && r[0] < b[2] && b[1] < r[3] && r[1] < b[3];
      const ids = (page.edits || []).filter(e => { if (e.type === 'ocr' || (e.type === 'imgedit' && !e.rect)) return false; try { return hit(bbox(e)); } catch { return false; } }).map(e => e.id);
      const prev = d.add && this.sel?.uid === page.uid ? (this.multi.size > 1 ? [...this.multi] : [this.sel.id]) : [];
      this.selectMany(page.uid, [...new Set([...prev, ...ids])]);
      return;
    }
    if (d.kind === 'multimove') {
      if (d.moved && (d.dx || d.dy)) this.updateMany(e => moved(e, d.dx, d.dy), `Перемещение объектов: ${d.origs.length}`);
      else this.app.viewer.refreshOverlays();
      return;
    }
    if (d.kind === 'move') { if (d.moved && d.cur) this.replace(page.uid, d.cur, `Перемещение: ${LABELS[d.cur.type].toLowerCase()}`); else this.app.viewer.refreshOverlays(); return; }
    if (d.kind === 'resize') { if (d.cur) this.replace(page.uid, d.cur, `Размер: ${LABELS[d.cur.type].toLowerCase()}`); return; }
    if (d.kind === 'objmove') {
      if (d.moved && d.cur) { this.tool = 'select'; this.add(page.uid, d.cur, 'Перемещение изображения документа'); }
      else { this.pending = { uid: page.uid, e: d.orig }; this.select({ uid: page.uid, id: d.orig.id }); }   // щелчок — только выделить (в историю не пишется)
      return;
    }
    if (d.kind === 'ink') { if (d.path.length > 1) this.add(page.uid, { id: editId(), type: 'ink', paths: [d.path], ...this.defaults.ink }); return; }
    if (d.kind === 'markup') {
      const pad = this.tool === 'redact' ? 0.6 : 0;         // сокрытие — с небольшим запасом вокруг знаков
      if (d.rects?.length) this.add(page.uid, { id: editId(), type: this.tool, rects: d.rects.map(r => [r[0] - pad, r[1] - pad, r[2] + pad, r[3] + pad]), ...this.defaults[this.tool] });
      return;
    }
    if (d.kind === 'pick') { const r = d.rect && (d.rect[2] - d.rect[0] > 20) ? d.rect : null; const f = this.pickRect; this.pickRect = null; this.app.viewer.el.classList.remove('picking'); f({ uid: page.uid, rect: r }); return; }
    if (d.kind === 'shape') {
      const t = this.tool, small = !d.moved;
      const x = d.x0, y = d.y0;
      let e;
      if (t === 'text') {
        const df = this.defaults.text;
        const rect = small ? [x, y - df.size * 0.9, Math.min(page.w - 10, x + 220), y] : d.rect;
        e = { id: editId(), type: 'text', text: '', ...df, rect };
        e.rect[3] = e.rect[1] + textHeight(e);
        this.tool = 'select'; this.syncPalette();
        this.openTextEditor(d.n, page, e, true);           // в документ — после ввода текста (один шаг истории)
        return;
      }
      if (t === 'redact') {
        if (small) return;                                    // щелчок без рамки — ничего не скрываем
        e = { id: editId(), type: 'redact', rects: [d.rect], ...this.defaults.redact };
      } else if (t === 'field') {
        const df = this.defaults.field, [fw, fh] = FIELD_SIZE[df.ftype] || FIELD_SIZE.text;
        const rect = small ? [x, y - fh / 2, Math.min(page.w - 4, x + fw), y + fh / 2] : d.rect;
        const same = (page.edits || []).filter(z => z.type === 'field' && z.ftype === df.ftype).length;
        e = { id: editId(), type: 'field', rect, ...df, name: `${FIELD_TYPES.find(z => z[0] === df.ftype)[1]}${same ? ` ${same + 1}` : ''}`,
          ...(df.ftype === 'combo' ? { options: ['Вариант 1', 'Вариант 2'] } : {}) };
      } else if (t === 'line' || t === 'arrow') e = { id: editId(), type: t, points: small ? [[x, y], [x + 120, y]] : [[d.x0, d.y0], [d.x1, d.y1]], ...this.defaults[t] };
      else e = { id: editId(), type: t, rect: small ? [x, y, x + 120, y + 70] : d.rect, ...this.defaults[t] };
      this.add(page.uid, e);
    }
  }
  onDbl(ev) {
    if (this.poly) { this.finishPoly(); return; }
    const hp = this.hitPage(ev);
    if (!hp || this.tool !== 'select') return;
    const ed = ev.target.closest('.ed[data-id]');
    if (!ed) return;
    const e = hp.page.edits.find(z => z.id === ed.dataset.id);
    if (e?.type === 'text' || e?.type === 'textedit') this.openTextEditor(hp.n, hp.page, e);
    if (e?.type === 'note') this.noteEditor(hp.page.uid, e.id);
    if (e?.type === 'callout') this.calloutEditor(hp.page.uid, e.id);
    if (e?.type === 'stamp') this.setTool('select');
  }

  // ------------------------------------------------------------ периметр и площадь: вершины щелчками
  drawPoly(x, y) {
    const p = this.poly, draft = p.n.querySelector('svg.ov g.draft'); if (!draft) return;
    const pts = [...p.points, [x, y]];
    const kind = this.defaults.measure.kind;
    draft.replaceChildren(pts.length > 2 ? svgEdit({ type: 'measure', kind, points: pts, scale: this.doc.scale || 1, color: this.defaults.measure.color })
      : s('polyline', { points: pts.map(q => q.join(',')).join(' '), stroke: this.defaults.measure.color, 'stroke-width': 1, fill: 'none' }));
  }
  finishPoly() {
    const p = this.poly; this.poly = null;
    if (!p) return;
    p.n.querySelector('svg.ov g.draft')?.replaceChildren();
    // двойной щелчок добавляет совпадающие вершины — убрать
    const pts = p.points.filter((q, i, a) => i === 0 || Math.hypot(q[0] - a[i - 1][0], q[1] - a[i - 1][1]) > 1.5);
    if (pts.length < 3) return this.app.status('Нужно не меньше трёх вершин.');
    const kind = this.defaults.measure.kind;
    this.add(p.uid, { id: editId(), type: 'measure', kind, points: pts, scale: this.doc.scale || 1, color: this.defaults.measure.color }, kind === 'area' ? 'Измерение площади' : 'Измерение периметра');
  }

  // ------------------------------------------------------------ привязка (направляющие)
  get snapOn() { try { return localStorage.getItem('snap') !== '0'; } catch { return true; } }
  get gridMm() { try { return +(localStorage.getItem('grid') || 0); } catch { return 0; } }
  snapTargets(page, skipId) {
    const xs = [0, page.w / 2, page.w], ys = [0, page.h / 2, page.h];
    for (const e of page.edits || []) {
      if (e.id === skipId || ['formval', 'ocr', 'textedit'].includes(e.type)) continue;
      const b = bbox(e); if (!b.every(Number.isFinite)) continue;
      xs.push(b[0], (b[0] + b[2]) / 2, b[2]); ys.push(b[1], (b[1] + b[3]) / 2, b[3]);
    }
    return { xs, ys };
  }
  snapAxis(vals, targets, thr, grid) {
    let best = null;
    for (const v of vals) for (const t of targets) { const d = t - v; if (Math.abs(d) <= thr && (!best || Math.abs(d) < Math.abs(best.d))) best = { d, t }; }
    if (!best && grid) for (const v of vals) { const t = Math.round(v / grid) * grid, d = t - v; if (Math.abs(d) <= thr && (!best || Math.abs(d) < Math.abs(best.d))) best = { d, t, grid: true }; }
    return best;
  }
  snapBox(page, b, dx, dy, k, skipId) {
    const { xs, ys } = this.snapTargets(page, skipId), thr = 6 / k, grid = this.gridMm * 72 / 25.4;
    const sx = this.snapAxis([b[0] + dx, (b[0] + b[2]) / 2 + dx, b[2] + dx], xs, thr, grid);
    const sy = this.snapAxis([b[1] + dy, (b[1] + b[3]) / 2 + dy, b[3] + dy], ys, thr, grid);
    const guides = [];
    if (sx) { dx += sx.d; if (!sx.grid) guides.push(['v', sx.t]); }
    if (sy) { dy += sy.d; if (!sy.grid) guides.push(['h', sy.t]); }
    return { dx, dy, guides };
  }
  snapPoint(page, x, y, k, skipId) {
    const { xs, ys } = this.snapTargets(page, skipId), thr = 6 / k, grid = this.gridMm * 72 / 25.4;
    const sx = this.snapAxis([x], xs, thr, grid), sy = this.snapAxis([y], ys, thr, grid), guides = [];
    if (sx) { x += sx.d; if (!sx.grid) guides.push(['v', sx.t]); }
    if (sy) { y += sy.d; if (!sy.grid) guides.push(['h', sy.t]); }
    return { x, y, guides };
  }
  drawGuides(n, page, guides) {
    const svg = n.querySelector('svg.ov'); if (!svg) return;
    let g = svg.querySelector('g.guides');
    if (!g) { g = s('g', { class: 'guides' }); svg.append(g); }
    g.replaceChildren(...guides.map(([o, v]) => o === 'v' ? s('line', { x1: v, y1: 0, x2: v, y2: page.h, class: 'guide' }) : s('line', { x1: 0, y1: v, x2: page.w, y2: v, class: 'guide' })));
  }
  nodeOf(uid) { return this.app.viewer.nodes.get(uid); }
  /** Правая кнопка в просмотре: объект правки — его меню, иначе — меню страницы (и «вставить сюда»). */
  onContext(ev) {
    if (ev.target.closest('.text-editor, .forms, input, textarea')) return;           // своё меню у полей ввода
    const hp = this.hitPage(ev);
    if (!hp) return;
    ev.preventDefault();
    if (this.poly) { this.finishPoly(); return; }
    const ed = ev.target.closest('.ed[data-id]');
    if (ed && this.tool === 'select') return this.app.contextObject(hp.page.uid, ed.dataset.id, ev.clientX, ev.clientY);
    const pt = this.toPage(hp.n, hp.page, ev.clientX, ev.clientY);
    this.app.contextViewer(hp.page.uid, pt, ev.clientX, ev.clientY);
  }

  // ------------------------------------------------------------ слова для разметки текста
  wordAt(words, x, y, nearest = false) {
    let best = -1, bd = Infinity;
    words.forEach((w, i) => {
      const dx = x < w[0] ? w[0] - x : x > w[2] ? x - w[2] : 0, dy = y < w[1] ? w[1] - y : y > w[3] ? y - w[3] : 0;
      const dd = dx + dy * 3;
      if (dd < bd) { bd = dd; best = i; }
    });
    return nearest || bd < 6 ? best : -1;
  }
  wordRange(words, a, b) {
    if (b < 0) b = a;
    const [i, j] = a < b ? [a, b] : [b, a];
    const lines = new Map();
    for (let k = i; k <= j; k++) {
      const w = words[k], key = w[5];
      const r = lines.get(key);
      lines.set(key, r ? [Math.min(r[0], w[0]), Math.min(r[1], w[1]), Math.max(r[2], w[2]), Math.max(r[3], w[3])] : w.slice(0, 4));
    }
    return [...lines.values()];
  }

  // ------------------------------------------------------------ правка текста
  async editSpan(n, page, i) {
    const objs = await this.objectsReady(page);
    const sp = objs.spans[i];
    const e = { id: editId(), type: 'textedit', span: i, rect: sp.bbox, origin: sp.origin, text: sp.text, orig: sp.text,
      font: sp.font, size: sp.size, orig_size: sp.size, color: sp.color, bold: sp.bold, italic: sp.italic, bg: this.sampleBg(n, page, sp.bbox) };
    if (!sp.exact) toast(`Шрифт «${sp.pdf_font}» не установлен — будет использован ${sp.font} с близкими метриками.`, 'warn', 5000);
    this.openTextEditor(n, page, e, true);
  }
  openTextEditor(n, page, e, isNew = false) {
    this.finishText();
    const k = n._k;
    const html = n.querySelector('.ovh');
    const size = e.size || 12;
    measureCtx.font = fontCss(e, 100);
    const m = measureCtx.measureText('Hgjy');
    const asc = m.fontBoundingBoxAscent / 100, desc = m.fontBoundingBoxDescent / 100;
    const base = (LINE_K - asc - desc) / 2 + asc;                 // положение базовой линии в строке CSS (в кеглях)
    const box = h('div', { class: `text-editor ${e.type}`, contenteditable: 'plaintext-only', spellcheck: 'false' });
    box.textContent = e.text || '';
    const st = box.style;
    st.font = fontCss(e, size * k); st.lineHeight = String(LINE_K); st.color = e.color || '#000'; st.fontKerning = 'none';
    if (e.type === 'textedit') {
      st.left = `${e.origin[0] * k}px`; st.top = `${(e.origin[1] - base * size) * k}px`;
      st.minWidth = `${(e.rect[2] - e.rect[0]) * k}px`; st.whiteSpace = 'pre'; st.background = e.bg || '#fff';
    } else {
      st.left = `${e.rect[0] * k}px`; st.top = `${(e.rect[1] + (ASC_K - base) * size) * k}px`;
      st.width = `${(e.rect[2] - e.rect[0]) * k}px`; st.textAlign = ['left', 'center', 'right'][e.align || 0];
    }
    html.append(box);
    this.editing = { uid: page.uid, id: e.id, el: box, e, isNew };
    n._ovKey = null; this.app.viewer.refreshOverlays();
    box.focus();
    const sel = window.getSelection(); sel.selectAllChildren(box); if (e.type === 'text' && !e.text) sel.collapseToEnd();
    box.addEventListener('keydown', ev => {
      ev.stopPropagation();
      // Esc: правку строки документа — отменить; в текстовом блоке — закончить ввод и сохранить набранное
      // (раньше Esc стирал только что набранный текст — выглядело так, будто текст «не добавляется»)
      if (ev.key === 'Escape') { ev.preventDefault(); this.finishText(e.type === 'textedit'); }
      if (ev.key === 'Enter' && (e.type === 'textedit' || ev.ctrlKey)) { ev.preventDefault(); this.finishText(); }
    });
    box.addEventListener('blur', () => setTimeout(() => { if (this.editing?.el === box) this.finishText(); }, 0));
  }
  finishText(cancel = false) {
    const ed = this.editing;
    if (!ed) return;
    this.editing = null;
    const text = ed.el.innerText.replace(/\n$/, '').replace(/ /g, ' ');
    ed.el.remove();
    const page = this.pageOf(ed.uid);
    const exists = page?.edits?.some(x => x.id === ed.id);
    if (cancel || !page) {
      if (exists && ed.e.type === 'text' && !ed.e.text) this.commit(ed.uid, page.edits.filter(x => x.id !== ed.id), 'Пустой текст удалён', null);
      this.app.viewer.refreshOverlays();
      return;
    }
    if (ed.e.type === 'textedit') {
      if (text === ed.e.text && !(!exists && text !== ed.e.orig)) { if (!exists) { this.app.viewer.refreshOverlays(); return; } }
      const e = { ...ed.e, text };
      if (exists) this.replace(ed.uid, e, 'Правка текста');
      else { if (text === ed.e.orig) { this.app.viewer.refreshOverlays(); return; } this.commit(ed.uid, [...(page.edits || []), e], 'Правка текста', { uid: ed.uid, id: e.id }); }
    } else {
      if (!text.trim()) { if (exists) this.commit(ed.uid, page.edits.filter(x => x.id !== ed.id), 'Пустой текст удалён', null); this.app.viewer.refreshOverlays(); return; }
      if (text === ed.e.text && exists) { this.app.viewer.refreshOverlays(); return; }
      const e = { ...ed.e, text };
      e.rect = [...e.rect]; e.rect[3] = e.rect[1] + textHeight(e);
      if (exists) this.replace(ed.uid, e, 'Текст изменён'); else this.add(ed.uid, e, 'Добавлен текст');
    }
    this.app.viewer.refreshOverlays();
  }
  /** Заметка с веткой обсуждения: текст, ответы (автор, дата), новый ответ. */
  async noteEditor(uid, id, draft = null) {
    const e = draft || this.editOf({ uid, id }); if (!e) return;
    const fmt = d => { try { return new Date(d).toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }); } catch { return ''; } };
    const ta = h('textarea', { rows: e.replies?.length ? 3 : 5, placeholder: 'Текст заметки' }); ta.value = e.text || '';
    let replies = [...(e.replies || [])];
    const list = h('div', { class: 'thread' });
    const draw = () => list.replaceChildren(...replies.map((r, i) => h('div', { class: 'reply' },
      h('div', { class: 'reply-head' }, h('b', {}, r.author), h('span', { class: 'muted' }, fmt(r.date)),
        h('button', { class: 'icon-btn', title: 'Удалить ответ', html: icon('x', 12), onclick: () => { replies = replies.filter((_, j) => j !== i); draw(); } })),
      h('div', {}, r.text))));
    draw();
    const rep = h('textarea', { rows: 2, placeholder: `Ответить как «${author()}»…`, class: 'reply-input' });
    const body = h('div', { class: 'note-dlg' }, h('div', { class: 'muted small' }, `${e.author || author()}${e.date ? ' · ' + fmt(e.date) : ''}`), ta,
      h('div', {}, h('div', { class: 'thread-title' }, 'Обсуждение'), list, rep));
    const r = await dialog({ title: 'Заметка', wide: true, body, ok: 'Сохранить', onOk: () => {
      const add = rep.value.trim();
      return { text: ta.value, replies: add ? [...replies, { author: author(), text: add, date: new Date().toISOString() }] : replies };
    } });
    if (!r) return;
    if (draft) {
      if (!r.text.trim() && !r.replies.length) return;
      this.tool = 'note';
      return this.add(uid, { ...e, text: r.text, replies: r.replies, date: new Date().toISOString() }, 'Добавлена заметка');
    }
    if (r.text === e.text && JSON.stringify(r.replies) === JSON.stringify(e.replies || [])) return;
    this.replace(uid, { ...e, text: r.text, replies: r.replies, date: e.date || new Date().toISOString() }, r.replies.length > (e.replies || []).length ? 'Ответ в обсуждении' : 'Текст заметки');
  }
  async calloutEditor(uid, id, draft = null) {
    const e = draft || this.editOf({ uid, id }); if (!e) return;
    const ta = h('textarea', { rows: 3, placeholder: 'Текст выноски' }); ta.value = e.text || '';
    const r = await dialog({ title: 'Выноска', body: field('Текст', ta), ok: 'Готово', onOk: () => ({ text: ta.value }) });
    if (!r || !r.text.trim()) return;                      // новая выноска без текста — не добавляется
    const size = e.size || 10, lines = r.text.split('\n');
    const w = Math.max(60, ...lines.map(l => textWidth(l, { font: 'Arial' }, size))) + 8, hh = lines.length * size * 1.2 + 7;
    const [x0, y0] = norm(e.rect);
    const next = { ...e, text: r.text, rect: [x0, y0, x0 + w, y0 + hh] };
    if (draft) { this.tool = 'callout'; this.add(uid, next, 'Добавлена выноска'); } else this.replace(uid, next, 'Текст выноски');
  }

  // ------------------------------------------------------------ изображения и подписи
  currentTarget() {
    const v = this.app.viewer, uid = v.currentUid;
    const page = this.pageOf(uid);
    return page ? { page, uid } : null;
  }
  placeImage(data, w, h_, label, extra = {}) {
    const t = this.currentTarget(); if (!t) return;
    const { page } = t;
    const maxW = page.w * (extra.sig ? 0.32 : 0.5), maxH = page.h * 0.4;
    const k = Math.min(maxW / w, maxH / h_, extra.sig ? 10 : 1.5);
    const W = w * k, H = h_ * k;
    const x = (page.w - W) / 2, y = extra.sig ? page.h * 0.72 - H / 2 : (page.h - H) / 2;
    this.tool = 'select'; this.syncPalette();
    this.add(page.uid, { id: editId(), type: 'image', rect: [x, y, x + W, y + H], data, opacity: 1, ...extra }, label);
    this.app.status('Перетащите изображение на место; углы рамки меняют размер с сохранением пропорций.');
  }
  async insertImage() {
    const paths = this.app.testHooks?.imagePath ? [this.app.testHooks.imagePath] : await window.host.openDialog({ title: 'Вставить изображение', filters: [{ name: 'Изображения', extensions: ['png', 'jpg', 'jpeg', 'bmp', 'gif', 'webp', 'tif', 'tiff', 'wmf', 'emf'] }] });
    if (!paths.length) return;
    try {
      const bmp = await loadImageFile(paths[0]);
      const r = bitmapToData(bmp);
      this.placeImage(r.data, r.w, r.h, 'Вставлено изображение');
    } catch (e) { toast(`Не удалось загрузить изображение: ${e.message}`, 'error'); }
  }
  savedSignatures() { try { return JSON.parse(localStorage.getItem('signatures') || '[]'); } catch { return []; } }
  storeSignature(sig) {
    const list = [sig, ...this.savedSignatures().filter(x => x.data !== sig.data)].slice(0, 6);
    try { localStorage.setItem('signatures', JSON.stringify(list)); } catch {}
  }
  async signatureDialog() {
    const saved = this.savedSignatures();
    const tabs = h('div', { class: 'seg' });
    const pane = h('div', { class: 'sig-pane' });
    let mode = saved.length ? 'saved' : 'draw', result = null, color = '#1a2a6c';
    // рисование
    const pad = h('canvas', { class: 'sig-pad', width: 1040, height: 360 });
    const pctx = pad.getContext('2d');
    let drawing = false, last = null, strokes = 0;
    const pos = ev => { const r = pad.getBoundingClientRect(); return [(ev.clientX - r.left) * pad.width / r.width, (ev.clientY - r.top) * pad.height / r.height, ev.pressure || 0.5]; };
    pad.addEventListener('pointerdown', ev => { drawing = true; last = pos(ev); pad.setPointerCapture(ev.pointerId); strokes++; });
    pad.addEventListener('pointermove', ev => {
      if (!drawing) return;
      const p = pos(ev);
      pctx.strokeStyle = color; pctx.lineCap = 'round'; pctx.lineJoin = 'round';
      pctx.lineWidth = 3 + 4 * (ev.pointerType === 'pen' ? p[2] : 0.5);
      pctx.beginPath(); pctx.moveTo(last[0], last[1]); pctx.quadraticCurveTo(last[0], last[1], (last[0] + p[0]) / 2, (last[1] + p[1]) / 2); pctx.lineTo(p[0], p[1]); pctx.stroke();
      last = p;
    });
    pad.addEventListener('pointerup', () => { drawing = false; });
    const clear = () => { pctx.clearRect(0, 0, pad.width, pad.height); strokes = 0; };
    const colorRow = h('div', { class: 'row swatches' }, ...['#1a2a6c', '#141a23', '#0b5bd3'].map(c => h('button', { class: 'swatch', style: `background:${c}`, title: c, onclick: () => { color = c; } })),
      h('span', { class: 'grow' }), h('button', { class: 'btn', onclick: clear }, 'Очистить'));
    // ввод с клавиатуры
    const nameInp = h('input', { type: 'text', placeholder: 'Ваше имя', value: localStorage.getItem('sig-name') || '' });
    const fontSel = h('select', {}, ...(this.scriptFonts?.length ? this.scriptFonts : ['Segoe Script']).map(f => h('option', { value: f }, f)));
    const typePrev = h('div', { class: 'sig-type-prev' });
    const syncType = () => { typePrev.textContent = nameInp.value || 'Подпись'; typePrev.style.fontFamily = `"${fontSel.value}"`; };
    nameInp.oninput = syncType; fontSel.onchange = syncType; syncType();
    // изображение
    let imgResult = null;
    const imgPrev = h('div', { class: 'sig-img-prev muted' }, 'Скан подписи или печати: белый фон станет прозрачным');
    const pickImg = h('button', { class: 'btn', onclick: async () => {
      const p = await window.host.openDialog({ title: 'Скан подписи или печати', filters: [{ name: 'Изображения', extensions: ['png', 'jpg', 'jpeg', 'bmp', 'tif', 'tiff', 'webp', 'wmf', 'emf'] }] });
      if (!p.length) return;
      const bmp = await loadImageFile(p[0]);
      const c = document.createElement('canvas'); const kk = Math.min(1, 1600 / Math.max(bmp.width, bmp.height));
      c.width = Math.round(bmp.width * kk); c.height = Math.round(bmp.height * kk); c.getContext('2d').drawImage(bmp, 0, 0, c.width, c.height);
      imgResult = cleanSignature(c);
      imgPrev.replaceChildren(imgResult ? h('img', { src: imgResult.data }) : 'Изображение пустое');
    } }, 'Выбрать файл…');
    const savedList = h('div', { class: 'sig-saved' }, ...saved.map((sg, i) => h('button', { class: 'sig-card', onclick: ev => { pane.querySelectorAll('.sig-card').forEach(b => b.classList.remove('on')); ev.currentTarget.classList.add('on'); result = sg; } },
      h('img', { src: sg.data }), h('span', { class: 'icon-btn', title: 'Удалить образец', html: icon('x', 12), onclick: ev2 => { ev2.stopPropagation(); const l = this.savedSignatures().filter((_, j) => j !== i); localStorage.setItem('signatures', JSON.stringify(l)); ev2.currentTarget.parentElement.remove(); } }))));
    const views = { saved: savedList, draw: h('div', {}, pad, colorRow), type: h('div', {}, h('div', { class: 'row' }, nameInp, fontSel), typePrev), image: h('div', {}, pickImg, imgPrev) };
    const names = [['saved', 'Сохранённые'], ['draw', 'Нарисовать'], ['type', 'Напечатать'], ['image', 'Из файла']].filter(([k]) => k !== 'saved' || saved.length);
    const show = m => { mode = m; tabs.querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset.m === m)); pane.replaceChildren(views[m]); };
    for (const [k, t] of names) tabs.append(h('button', { 'data-m': k, onclick: () => show(k) }, t));
    show(mode);
    const keep = h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: true }), 'Запомнить для следующих документов');
    const r = await dialog({ title: 'Подпись', wide: true, ok: 'Поставить', body: h('div', {}, tabs, pane, keep), onOk: () => {
      if (mode === 'saved') return result || (toast('Выберите подпись.', 'warn'), false);
      if (mode === 'draw') { if (!strokes) return toast('Нарисуйте подпись.', 'warn'), false; const c = document.createElement('canvas'); c.width = pad.width; c.height = pad.height; c.getContext('2d').drawImage(pad, 0, 0); return cleanSignature(c, 250) || false; }
      if (mode === 'type') {
        if (!nameInp.value.trim()) return toast('Введите имя.', 'warn'), false;
        localStorage.setItem('sig-name', nameInp.value.trim());
        const c = document.createElement('canvas'); c.width = 1400; c.height = 360;
        const x = c.getContext('2d'); x.fillStyle = color; x.font = `140px "${fontSel.value}"`; x.textBaseline = 'middle'; x.fillText(nameInp.value.trim(), 30, 180, 1340);
        return cleanSignature(c, 250) || false;
      }
      return imgResult || (toast('Выберите файл.', 'warn'), false);
    } });
    if (!r) return;
    if (mode !== 'saved' && keep.querySelector('input').checked) this.storeSignature({ data: r.data, w: r.w, h: r.h });
    this.placeImage(r.data, r.w, r.h, 'Подпись поставлена', { sig: true });
  }

  /** Выбор рамки на странице (для видимой цифровой подписи). */
  pickArea(message) {
    this.finishText(); this.select(null);
    this.app.status(message);
    this.app.viewer.el.classList.add('picking');
    toast(message, 'info', 6000);
    return new Promise(res => { this.pickRect = res; });
  }
  cancelPick() { if (this.pickRect) { const f = this.pickRect; this.pickRect = null; this.app.viewer.el.classList.remove('picking'); f(null); return true; } return false; }

  // ------------------------------------------------------------ панель свойств
  buildProps() {
    this.props = h('div', { class: 'props', role: 'region', 'aria-label': 'Свойства' });
    $('#center').append(this.props);
    this.syncProps();
  }
  propsContext() {
    const e = this.editOf();
    if (e) return { type: e.type, v: e, edit: e };
    if (PROPS[this.tool] && this.tool !== 'select') return { type: this.tool, v: this.defaults[this.tool] };
    return null;
  }
  syncProps() {
    const c = this.propsContext();
    this.props.classList.toggle('show', !!c);
    if (!c) { this.props.replaceChildren(); return; }
    const { type, v, edit } = c;
    const set = (patch, live = false) => {
      if (edit) {
        const cur = this.editOf(); if (!cur) return;
        let next = { ...cur, ...patch };
        if (next.type === 'text') { next.rect = [...next.rect]; next.rect[3] = next.rect[1] + textHeight(next); }
        if (live) { const n = this.nodeOf(this.sel.uid); n?.querySelector(`.ed[data-id="${cur.id}"]`)?.replaceWith(svgEdit(next)); return; }
        this.replace(this.sel.uid, next, `Свойства: ${LABELS[type].toLowerCase()}`);
      }
      if (!live && type !== 'textedit') {
        const keep = type === 'field' ? (patch.ftype ? { ftype: patch.ftype } : null) : patch;   // у поля по умолчанию — только тип
        if (keep) { this.defaults[type] = { ...this.defaults[type], ...keep }; this.saveDefaults(); }
      }
      if (!live) this.syncProps();
    };
    const swatches = (key, allowNone) => h('div', { class: 'swatches' },
      ...(allowNone ? [h('button', { class: `swatch none ${!v[key] ? 'on' : ''}`, title: 'Без заливки', html: icon('no-fill', 16), onclick: () => set({ [key]: null }) })] : []),
      ...COLORS.map(col => h('button', { class: `swatch ${String(v[key]).toLowerCase() === col ? 'on' : ''}`, style: `background:${col}`, title: col, onclick: () => set({ [key]: col }) })),
      h('label', { class: 'swatch custom', title: 'Другой цвет' }, h('input', { type: 'color', value: v[key] || '#000000', onchange: ev => set({ [key]: ev.target.value }) })));
    const range = (key, min, max, step, fmt, mul = 1) => {
      const out = h('span', { class: 'rv' }, fmt(v[key] ?? 1));
      const inp = h('input', { type: 'range', min, max, step, value: (v[key] ?? 1) * mul });
      inp.oninput = () => { out.textContent = fmt(+inp.value / mul); set({ [key]: +inp.value / mul }, true); };
      inp.onchange = () => set({ [key]: +inp.value / mul });
      return h('div', { class: 'range' }, inp, out);
    };
    const rows = [h('div', { class: 'props-head' }, h('b', {}, LABELS[type] || type), edit ? h('div', { class: 'row tight' },
      ['textedit', 'imgedit'].includes(type) ? null : h('button', { class: 'icon-btn', title: 'Дублировать (Ctrl+D)', html: icon('copy', 16), onclick: () => this.duplicateSelected() }),
      h('button', { class: 'icon-btn', title: type === 'textedit' ? 'Вернуть исходный текст' : type === 'imgedit' ? 'Вернуть изображение на место' : 'Удалить (Delete)', html: icon(type === 'textedit' || type === 'imgedit' ? 'undo' : 'trash', 16), onclick: () => this.removeSelected() })) : null)];
    const names = { color: type === 'note' ? 'Цвет' : ['highlight'].includes(type) ? 'Цвет маркера' : 'Цвет', stroke: 'Контур', fill: type === 'whiteout' ? 'Цвет замазки' : 'Заливка' };
    for (const p of PROPS[type] || []) {
      if (p === 'color' || p === 'stroke') rows.push(field(names[p], swatches(p)));
      else if (p === 'fill') rows.push(field(type === 'redact' ? 'Цвет закраски' : names.fill, swatches('fill', type !== 'whiteout' && type !== 'redact')));
      else if (p === 'field') rows.push(...this.fieldProps(v, set, !!edit));
      else if (p === 'stamp') rows.push(...this.stampProps(v, set, !!edit));
      else if (p === 'measure') rows.push(...this.measureProps(v, set, !!edit), field('Цвет', swatches('color')));
      else if (p === 'width') rows.push(field('Толщина линии', range('width', 0.5, 12, 0.5, x => `${String(x).replace('.', ',')} пт`)));
      else if (p === 'opacity') rows.push(field('Непрозрачность', range('opacity', 10, 100, 5, x => `${Math.round(x * 100)} %`, 100)));
      else if (p === 'font') {
        const fonts = this.fonts.includes(v.font) ? this.fonts : [v.font, ...this.fonts];
        rows.push(field('Шрифт', h('select', { onchange: ev => set({ font: ev.target.value }) }, ...fonts.map(f => h('option', { value: f, selected: f === v.font, style: `font-family:"${f}"` }, f)))));
      } else if (p === 'size') rows.push(field('Кегль, пт', h('input', { type: 'number', min: 4, max: 200, step: 0.5, value: v.size, onchange: ev => set({ size: Math.max(4, Math.min(200, +ev.target.value || 12)) }) })));
      else if (p === 'style') rows.push(h('div', { class: 'row tight' },
        h('button', { class: `tbtn ${v.bold ? 'on' : ''}`, title: 'Полужирный', html: icon('bold', 16), onclick: () => set({ bold: !v.bold }) }),
        h('button', { class: `tbtn ${v.italic ? 'on' : ''}`, title: 'Курсив', html: icon('italic', 16), onclick: () => set({ italic: !v.italic }) }),
        ...(PROPS[type].includes('align') ? [h('span', { class: 'psep v' }), ...['align-left', 'align-center', 'align-right'].map((ic, i) => h('button', { class: `tbtn ${(v.align || 0) === i ? 'on' : ''}`, title: ['По левому краю', 'По центру', 'По правому краю'][i], html: icon(ic, 16), onclick: () => set({ align: i }) }))] : [])));
    }
    if (type === 'redact') rows.push(h('p', { class: 'hint warn-text' }, 'При сохранении текст, изображения и графика под областью будут удалены из файла безвозвратно; файл проверяется после записи.'));
    if (type === 'textedit' && edit) rows.push(h('p', { class: 'hint' }, `Было: «${edit.orig}»`));
    if ((type === 'image' || type === 'imgedit') && edit && (type === 'image' || edit.rect)) rows.push(h('button', { class: 'btn wide', onclick: () => this.app.editImage?.(), html: icon('image', 16) + '<span>Повернуть, обрезать, заменить…</span>' }));
    if (type === 'imgedit') rows.push(h('p', { class: 'hint' }, 'Изображение из документа: перетащите или растяните; кнопка выше вернёт его на место. Delete — удалить из документа.'));
    if (edit && NOPRINT.has(type)) rows.push(h('label', { class: 'check', title: 'Объект виден в программе и в сохранённом PDF, но не печатается и не попадает в Word, Excel и изображения страниц' },
      h('input', { type: 'checkbox', checked: edit.noprint || null, onchange: ev => this.setNoprint(ev.target.checked) }), 'Не печатать и не экспортировать'));
    this.props.replaceChildren(...rows);
  }

  stampProps(v, set, isEdit) {
    const grid = h('div', { class: 'stamp-grid' }, ...STAMPS.map(([t, c]) => h('button', { class: `stamp-btn ${v.text === t || v.text === tr(t) ? 'on' : ''}`, style: `color:${c};border-color:${c}`, onclick: () => set({ text: tr(t), color: c }) }, t)));
    const custom = h('input', { type: 'text', value: STAMPS.some(([t]) => t === v.text || tr(t) === v.text) ? '' : v.text || '', placeholder: 'Свой текст штампа', onchange: ev => { const t = ev.target.value.trim().toUpperCase(); if (t) set({ text: t }); } });
    const dateOn = isEdit ? !!v.date : v.withDate !== false;
    const date = h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: dateOn || null, onchange: ev => set(isEdit ? { date: ev.target.checked ? today() : '' } : { withDate: ev.target.checked }) }), 'с датой');
    return [grid, custom, date, isEdit ? null : h('p', { class: 'hint' }, 'Щёлкните на странице, куда поставить штамп.')];
  }
  measureProps(v, set, isEdit) {
    const d = this.doc, scale = d?.scale || 1;
    const out = [];
    if (!isEdit) out.push(field('Что измерять', h('select', { onchange: ev => set({ kind: ev.target.value }) }, ...[['distance', 'Длина'], ['perimeter', 'Периметр'], ['area', 'Площадь и периметр']].map(([k, t]) => h('option', { value: k, selected: v.kind === k }, t)))));
    else out.push(h('div', { class: 'measure-val' }, measureLabel(v.kind, v.points, v.scale || 1)));
    const inp = h('input', { type: 'number', min: 1, max: 100000, step: 1, value: scale, onchange: ev => this.setScale(Math.max(1, +ev.target.value || 1)) });
    out.push(field('Масштаб листа', h('div', { class: 'row tight' }, h('span', {}, '1 :'), inp)),
      h('button', { class: 'btn wide', onclick: () => this.app.detectScale?.(), html: icon('search', 16) + '<span>Определить по штампу</span>' }));
    if (!isEdit && v.kind !== 'distance') out.push(h('p', { class: 'hint' }, 'Щёлкайте по вершинам; двойной щелчок или Enter — готово, Esc — отмена.'));
    return out;
  }
  /** Масштаб документа: пересчитать все измерения одним шагом. */
  setScale(scale) {
    const d = this.doc; if (!d) return;
    d.scale = scale;
    const next = new Map();
    for (const p of d.pages) if (p.edits?.some(e => e.type === 'measure' && e.scale !== scale)) next.set(p.uid, p.edits.map(e => e.type === 'measure' ? { ...e, scale } : e));
    if (next.size) d.run(new MultiEditCmd(d, next, `Масштаб 1:${scale}`));
    this.syncProps(); this.app.viewer.refreshOverlays();
    this.app.status(`Масштаб листа 1:${scale}`);
  }

  /** Свойства поля формы: тип, имя, варианты, значение по умолчанию, обязательность. */
  fieldProps(v, set, isEdit) {
    const ft = v.ftype || 'text';
    const rows = [field('Тип поля', h('select', { onchange: ev => {
      const nt = ev.target.value, patch = { ftype: nt };
      if (isEdit) {                                          // флажок — квадратный, подпись — выше
        const [w, hh] = FIELD_SIZE[nt], r = v.rect;
        if (nt === 'check' || ft === 'check' || nt === 'signature') patch.rect = [r[0], r[1], r[0] + (nt === 'check' ? hh : Math.max(w, r[2] - r[0])), r[1] + hh];
        if (nt === 'combo' && !v.options?.length) patch.options = ['Вариант 1', 'Вариант 2'];
        if (nt === 'check') patch.value = false; else if (typeof v.value === 'boolean') patch.value = '';
      }
      set(patch);
    } }, ...FIELD_TYPES.map(([k, t]) => h('option', { value: k, selected: k === ft }, t))))];
    if (!isEdit) {
      rows.push(h('button', { class: 'btn wide', onclick: () => this.app.detectFields?.(), html: icon('field', 16) + '<span>Найти поля автоматически</span>' }),
        h('p', { class: 'hint' }, 'Ищет подчёркивания «____», линии для подписи, пустые клетки и квадратики-флажки рядом с подписями.'));
      return rows;
    }
    rows.push(field('Имя поля', h('input', { type: 'text', value: v.name || '', onchange: ev => set({ name: ev.target.value.trim() || v.name }) })));
    if (ft === 'combo') rows.push(field('Варианты (по одному в строке)', h('textarea', { rows: 4, onchange: ev => set({ options: ev.target.value.split('\n').map(x => x.trim()).filter(Boolean) }) }, (v.options || []).join('\n'))));
    if (ft === 'check') rows.push(h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: !!v.value || null, onchange: ev => set({ value: ev.target.checked }) }), 'Отмечен по умолчанию'));
    else if (ft === 'combo') rows.push(field('Значение', h('select', { onchange: ev => set({ value: ev.target.value }) }, ...(v.options || []).map(o => h('option', { value: o, selected: o === v.value }, o)))));
    else if (ft !== 'signature') rows.push(field(ft === 'date' ? 'Дата по умолчанию' : 'Текст по умолчанию', h('input', { type: 'text', value: v.value || '', placeholder: ft === 'date' ? 'дд.мм.гггг' : '',
      onchange: ev => { const x = ev.target.value.trim(); if (ft === 'date' && x && !validDate(x)) return toast('Дата — в виде дд.мм.гггг.', 'warn'); set({ value: x }); } })));
    if (ft === 'text') rows.push(h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: !!v.multiline || null, onchange: ev => set({ multiline: ev.target.checked }) }), 'Несколько строк'));
    rows.push(h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: !!v.required || null, onchange: ev => set({ required: ev.target.checked }) }), 'Обязательное'));
    if (ft !== 'check' && ft !== 'signature') rows.push(field('Кегль, пт (0 — авто)', h('input', { type: 'number', min: 0, max: 48, step: 1, value: v.size || 0, onchange: ev => set({ size: Math.max(0, Math.min(48, +ev.target.value || 0)) }) })));
    return rows;
  }

  // ------------------------------------------------------------ для контекстного меню
  labelOf(e) { return e.type === 'stamp' ? `Штамп «${e.text}»` : LABELS[e.type] || e.type; }
  editObject(uid, e) {
    const n = this.nodeOf(uid), p = this.pageOf(uid);
    if (e.type === 'note') return this.noteEditor(uid, e.id);
    if (e.type === 'callout') return this.calloutEditor(uid, e.id);
    if (n && (e.type === 'text' || e.type === 'textedit')) { this.setTool('select'); this.openTextEditor(n, p, e); }
  }
  /** Вставить скопированный объект так, чтобы его левый верхний угол оказался в точке pt. */
  pasteAt(uid, pt) { return this.pasteClip(uid, { pt }); }
  quickAdd(uid, kind, [x, y]) {
    this.tool = kind; this.syncPalette();
    if (kind === 'stamp') {
      const df = this.defaults.stamp;
      this.add(uid, { id: editId(), type: 'stamp', rect: [x - 80, y - 28, x + 80, y + 28], text: tr(df.text), color: df.color, date: df.withDate ? today() : '' });
    } else if (kind === 'note') {
      const e = { id: editId(), type: 'note', rect: [x - 4, y - 18, x + 16, y + 2], text: '', ...this.defaults.note };
      this.noteEditor(uid, null, e);
    } else if (kind === 'text') {
      const df = this.defaults.text, p = this.pageOf(uid);
      const e = { id: editId(), type: 'text', text: '', ...df, rect: [x, y, Math.min(p.w - 10, x + 220), y + df.size] };
      e.rect[3] = e.rect[1] + textHeight(e);
      const n = this.nodeOf(uid);
      if (n) this.openTextEditor(n, p, e, true);
    }
    this.tool = 'select'; this.syncPalette();
  }

  /** Удаление выделенной картинки документа: правка imgedit без нового места. */
  deleteSelectedOrObject() {
    const e = this.editOf();
    if (!e) return false;
    if (this.pending && e === this.pending.e) { this.pending = null; this.add(this.sel.uid, { ...e, rect: null }, 'Удалено изображение документа'); return true; }
    if (e.type === 'imgedit' && e.rect) { this.replace(this.sel.uid, { ...e, rect: null }, 'Удалено изображение документа'); return true; }
    return this.removeSelected();
  }

  // ------------------------------------------------------------ клавиатура (раньше общих сочетаний)
  onKey(e) {
    if (e.target.closest('input, textarea, select, .modal-back, [contenteditable]')) return false;
    const k = e.key, ctrl = e.ctrlKey || e.metaKey;
    if (this.poly && (k === 'Enter' || k === 'Escape')) {
      if (k === 'Enter') this.finishPoly(); else { this.poly.n.querySelector('svg.ov g.draft')?.replaceChildren(); this.poly = null; }
      return true;
    }
    if (k === 'Escape') { if (this.cancelPick()) return true; if (this.sel) { this.select(null); return true; } if (this.tool !== 'select') { this.setTool('select'); return true; } return false; }
    if (this.sel) {
      if (k === 'Delete' || k === 'Backspace') { this.deleteSelection(); return true; }
      if (ctrl && !e.shiftKey && ['d', 'в'].includes(k.toLowerCase())) { this.duplicateSelected(); return true; }
      if (ctrl && !e.shiftKey && ['c', 'с'].includes(k.toLowerCase())) { this.copySelection(); return true; }
      if (ctrl && !e.shiftKey && ['x', 'ч'].includes(k.toLowerCase())) { this.copySelection(true); return true; }
      if (k.startsWith('Arrow') && !ctrl) {
        const st = e.shiftKey ? 10 : 1, dx = k === 'ArrowLeft' ? -st : k === 'ArrowRight' ? st : 0, dy = k === 'ArrowUp' ? -st : k === 'ArrowDown' ? st : 0;
        if (this.multi.size > 1) { this.updateMany(x => ['textedit', 'highlight', 'underline', 'strike'].includes(x.type) ? x : moved(x, dx, dy), 'Сдвиг'); return true; }
        const cur = this.editOf();
        if (cur && !['textedit', 'highlight', 'underline', 'strike'].includes(cur.type)) this.replace(this.sel.uid, moved(cur, dx, dy), 'Сдвиг');
        return true;
      }
      if (k === 'Enter' || k === 'F2') { const cur = this.editOf(), n = this.nodeOf(this.sel.uid); if (n && (cur?.type === 'text' || cur?.type === 'textedit')) { this.openTextEditor(n, this.pageOf(this.sel.uid), cur); return true; } }
    }
    if (ctrl && ['v', 'м'].includes(k.toLowerCase()) && this.clip && (Array.isArray(this.clip) || this.clip.type !== 'imgedit')) {
      const t = this.currentTarget(); if (!t) return false;
      return this.pasteClip(t.uid);
    }
    // Ctrl+A с инструментом «Выбор» — все объекты текущего листа (без выбора инструмента — все страницы, как раньше)
    if (ctrl && !e.shiftKey && ['a', 'ф'].includes(k.toLowerCase()) && this.tool === 'select' && this.doc && !document.activeElement?.closest?.('#side')) {
      const t = this.currentTarget();
      if (t && this.selectAllOnPage(t.uid)) return true;
    }
    if (!ctrl && !e.altKey && k.length === 1 && this.doc) {
      const t = TOOLS.find(x => x && x[3] === k.toUpperCase() || x && x[3] === RU_KEYS[k.toUpperCase()]);
      if (t) { this.setTool(t[0]); return true; }
    }
    return false;
  }
}
