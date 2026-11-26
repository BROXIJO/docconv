// Инструменты этапа 3: сравнение версий, оформление (водяной знак, колонтитулы, номера, Bates),
// распознавание текста (OCR), поиск полей формы, сжатие, пакетная обработка.
import { FIELD_TYPES } from './edits.js';
import { icon } from './icons.js';
import { MarksCmd, MultiEditCmd, editId } from './model.js';
import { renderPage } from './pdf.js';
import { dialog, field, fmtSize, h, ocrLang, plural, toast, withBusy } from './ui.js';

const host = window.host;
const cancelled = e => /отменен/i.test(e?.message || '');

// ====================================================================== OCR
/** Распознать страницы-сканы (uids или все) и добавить им невидимый текстовый слой (один шаг истории). */
export async function recognize(app, uids = null) {
  const d = app.active; if (!d) return false;
  const pages = d.pages.filter(p => p.kind === 'pdf' && (!uids || uids.includes(p.uid)) && !(p.edits || []).some(e => e.type === 'ocr'));
  if (!pages.length) { toast('Распознавать нечего: на выбранных страницах уже есть текст или текстовый слой.', 'info', 5000); return false; }
  let r;
  try {
    r = await withBusy('Распознавание текста (OCR)', `${pages.length} ${plural(pages.length, 'страница', 'страницы', 'страниц')}`,
      () => host.core('ocr_pages', { pages: pages.map(p => ({ kind: 'pdf', src: p.src, index: p.index })), lang: ocrLang() }), { cancel: true });
  } catch (e) { toast(cancelled(e) ? 'Распознавание отменено.' : `Не удалось распознать: ${e.message}`, cancelled(e) ? 'info' : 'error', 6000); return false; }
  if (!r.pages.length) { toast('Сканов без текста не найдено — у страниц уже есть текстовый слой.', 'info', 5000); return false; }
  const next = new Map();
  for (const i of r.pages) {
    const p = pages[i];
    next.set(p.uid, [...(p.edits || []), { id: editId(), type: 'ocr', src: p.src, index: p.index, lang: ocrLang() }]);
    app.editor.objects.delete(app.editor.objKey(p));             // слова для разметки — теперь из OCR
  }
  d.run(new MultiEditCmd(d, next, `Распознан текст: ${r.pages.length} стр.`));
  toast(`Распознано ${r.pages.length} ${plural(r.pages.length, 'страница', 'страницы', 'страниц')}, ${r.words} слов за ${r.seconds.toFixed(1).replace('.', ',')} с. Текст ищется и выделяется; в сохранённом PDF — невидимый текстовый слой.`, 'ok', 7000);
  return true;
}

// ====================================================================== поля формы
export async function detectFields(app, uids = null) {
  const d = app.active; if (!d) return;
  const pages = uids ? d.pages.filter(p => uids.includes(p.uid)) : [d.pages.find(p => p.uid === app.viewer.currentUid) || d.pages[0]];
  const next = new Map();
  let n = 0;
  await withBusy('Поиск полей формы', '', async () => {
    for (const p of pages) {
      if (p.kind !== 'pdf') continue;
      const r = await host.core('detect_fields', { src: p.src, index: p.index });
      if (!r.fields.length) continue;
      const have = (p.edits || []).filter(e => e.type === 'field').map(e => e.rect);
      const add = r.fields.filter(f => !have.some(q => Math.abs(q[0] - f.rect[0]) < 2 && Math.abs(q[1] - f.rect[1]) < 2))
        .map(f => ({ id: editId(), type: 'field', ftype: f.ftype, rect: f.rect, name: f.name || FIELD_TYPES.find(t => t[0] === f.ftype)[1], size: 0, required: false }));
      if (add.length) { next.set(p.uid, [...(p.edits || []), ...add]); n += add.length; }
    }
  });
  if (!n) return toast('Полей не найдено. Нарисуйте поля инструментом «Поле формы» (F).', 'info', 5000);
  d.run(new MultiEditCmd(d, next, `Найдено полей: ${n}`));
  app.editor.setTool('select');
  toast(`Найдено ${n} ${plural(n, 'поле', 'поля', 'полей')}. Проверьте их: лишние удалите (Delete), тип и имя — на панели справа.`, 'ok', 7000);
}

/** Сколько полей формы и пометок сокрытия в документе. */
export function docStats(d) {
  let redact = 0, fields = 0;
  for (const p of d.pages) for (const e of p.edits || []) { if (e.type === 'redact') redact += (e.rects || [e.rect]).length; if (e.type === 'field') fields++; }
  return { redact, fields };
}

// ====================================================================== оформление
const PRESETS = [
  ['', 'Свой вариант'],
  ['num-c', 'Номер страницы внизу по центру', { footer: { center: '{n}' } }],
  ['num-of', '«Стр. N из M» внизу справа', { footer: { right: 'Стр. {n} из {N}' } }],
  ['bates', 'Bates-номер внизу справа', { footer: { right: '{bates}' }, bates: { prefix: 'ДОК-', digits: 6, start: 1 } }],
  ['head', 'Имя файла сверху, дата и номер снизу', { header: { left: '{file}' }, footer: { left: '{date}', right: '{n} / {N}' } }],
];
export async function marksDialog(app) {
  const d = app.active; if (!d) return;
  const m = structuredClone(d.marks || { size: 10, margin: 12, header: {}, footer: {}, watermark: { text: '', opacity: 0.18, angle: 45, color: '#c0392b' }, bates: { prefix: '', digits: 6, start: 1 } });
  m.header ||= {}; m.footer ||= {}; m.watermark ||= { opacity: 0.18, angle: 45, color: '#c0392b' }; m.bates ||= { prefix: '', digits: 6, start: 1 };
  const inp = (obj, key, attrs = {}) => h('input', { type: 'text', value: obj[key] ?? '', ...attrs, oninput: ev => { obj[key] = attrs.type === 'number' ? +ev.target.value : ev.target.value; upd(); } });
  const slots = (key, title) => h('div', { class: 'hf-row' }, h('span', { class: 'hf-title' }, title),
    ...['left', 'center', 'right'].map(s => inp(m[key], s, { placeholder: { left: 'слева', center: 'по центру', right: 'справа' }[s] })));
  const preset = h('select', { onchange: ev => {
    const p = PRESETS.find(x => x[0] === ev.target.value); if (!p?.[2]) return;
    m.header = { ...(p[2].header || {}) }; m.footer = { ...(p[2].footer || {}) }; if (p[2].bates) m.bates = { ...p[2].bates };
    rebuild(); upd();
  } }, ...PRESETS.map(([k, t]) => h('option', { value: k }, t)));
  const wm = m.watermark;
  const op = h('input', { type: 'range', min: 5, max: 60, step: 1, value: Math.round((wm.opacity ?? 0.18) * 100), oninput: ev => { wm.opacity = +ev.target.value / 100; upd(); } });
  const ang = h('select', { onchange: ev => { wm.angle = +ev.target.value; upd(); } }, ...[[45, 'по диагонали'], [0, 'горизонтально'], [90, 'вертикально']].map(([v, t]) => h('option', { value: v, selected: +wm.angle === v || null }, t)));
  const col = h('input', { type: 'color', value: wm.color || '#c0392b', oninput: ev => { wm.color = ev.target.value; upd(); } });
  const behind = h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: wm.behind || null, onchange: ev => { wm.behind = ev.target.checked; upd(); } }), 'под содержимым страницы');
  const hfBox = h('div', {});
  const rebuild = () => hfBox.replaceChildren(slots('header', 'Верхний'), slots('footer', 'Нижний'));
  rebuild();
  const skip = h('input', { type: 'number', min: 0, max: 999, value: m.skip_first || 0, oninput: ev => { m.skip_first = +ev.target.value || 0; upd(); } });
  const start = h('input', { type: 'number', min: 0, max: 99999, value: m.start ?? 1, oninput: ev => { m.start = +ev.target.value || 0; upd(); } });
  const prev = h('div', { class: 'marks-prev' }, h('img', { alt: 'Предпросмотр' }));
  const cur = Math.max(0, d.indexOf(app.viewer.currentUid));
  let t = 0;
  const upd = () => {
    clearTimeout(t);
    t = setTimeout(async () => {
      const page = d.spec([d.pages[cur]])[0];
      try {
        const r = await host.core('preview_marks', { page, marks: clean(m), number: cur, total: d.pages.length, title: d.title, width: 520 });
        prev.firstChild.src = r.png;
      } catch (e) { console.warn('preview', e.message); }
    }, 220);
  };
  upd();
  const body = h('div', { class: 'marks-dlg' },
    h('div', { class: 'marks-form' },
      h('h3', {}, 'Водяной знак'),
      field('Текст', inp(wm, 'text', { placeholder: 'например, ЧЕРНОВИК или КОПИЯ' })),
      h('div', { class: 'row' }, field('Наклон', ang), field('Цвет', col)),
      field('Непрозрачность', op), behind,
      h('h3', {}, 'Колонтитулы и номера страниц'),
      field('Шаблон', preset), hfBox,
      h('p', { class: 'hint' }, 'Подстановки: {n} — номер страницы, {N} — всего, {bates} — Bates-номер, {date} — дата, {file} — имя документа.'),
      h('div', { class: 'row' }, field('Не оформлять первые, стр.', skip), field('Нумерация с', start),
        field('Кегль', inp(m, 'size', { type: 'number', min: 6, max: 24 })), field('Поле, мм', inp(m, 'margin', { type: 'number', min: 3, max: 40 }))),
      h('h3', {}, 'Bates-нумерация'),
      h('div', { class: 'row' }, field('Префикс', inp(m.bates, 'prefix', { placeholder: 'ДЕЛО-' })), field('Цифр', inp(m.bates, 'digits', { type: 'number', min: 1, max: 12 })),
        field('Первый номер', inp(m.bates, 'start', { type: 'number', min: 0 })))),
    h('div', {}, h('div', { class: 'muted small' }, `Страница ${cur + 1} из ${d.pages.length}`), prev));
  const r = await dialog({ title: 'Водяной знак, колонтитулы, номера', wide: true, ok: 'Применить', body, onOk: () => clean(m) });
  if (r === null || r === undefined) return;
  const empty = !r.watermark?.text && !['header', 'footer'].some(k => Object.values(r[k] || {}).some(Boolean));
  d.run(new MarksCmd(d, empty ? null : r, empty ? 'Оформление убрано' : 'Оформление страниц'));
  app.viewer.refreshOverlays();
  toast(empty ? 'Оформление убрано.' : 'Оформление показано на страницах и будет добавлено при сохранении.', 'ok');
}
function clean(m) {
  const out = structuredClone(m);
  for (const k of ['header', 'footer']) for (const s of ['left', 'center', 'right']) if (!out[k][s]?.trim()) delete out[k][s];
  if (!out.watermark?.text?.trim()) out.watermark = { ...out.watermark, text: '' };
  return out;
}

// ====================================================================== сжатие
export async function optimizeDialog(app) {
  const d = app.active; if (!d) return;
  const q = h('select', {}, h('option', { value: '200|85' }, 'Высокое качество (200 dpi)'), h('option', { value: '150|75', selected: true }, 'Сбалансированно (150 dpi)'), h('option', { value: '100|60' }, 'Максимальное сжатие (100 dpi)'));
  const lin = h('label', { class: 'check' }, h('input', { type: 'checkbox' }), 'Линеаризовать для быстрого открытия в браузере');
  const r = await dialog({ title: 'Уменьшить размер файла', ok: 'Сохранить копию…', body: h('div', {},
    h('p', { class: 'muted' }, 'Изображения пересжимаются до выбранного разрешения, шрифты урезаются до использованных знаков, повторяющиеся данные объединяются. Документ сохраняется копией со всеми правками.'),
    field('Изображения', q), lin), onOk: () => ({ q: q.value, lin: lin.querySelector('input').checked }) });
  if (!r) return;
  const out = app.testHooks?.saveAs || await host.saveDialog({ title: 'Сохранить сжатую копию', defaultPath: `${(d.path || d.title).replace(/\.pdf$/i, '')}_сжатый.pdf`, filters: [{ name: 'PDF', extensions: ['pdf'] }] });
  if (!out) return;
  const [dpi, quality] = r.q.split('|').map(Number);
  try {
    const plan = app.savePlan(d);
    const res = await withBusy('Сжатие', 'Сборка документа', () => host.core('optimize', { pages: plan.pages, toc: plan.toc, toc_page: plan.toc_page, marks: d.marks, out, dpi, quality, linearize: r.lin }), { cancel: true });
    const pct = Math.round(100 * (1 - res.after / Math.max(1, res.before)));
    toast(`Готово: ${fmtSize(res.before)} → ${fmtSize(res.after)}${pct > 0 ? ` (−${pct} %)` : ''}`, 'ok', 7000, { label: 'Показать', run: () => host.showInFolder(out) });
    return res;
  } catch (e) { toast(cancelled(e) ? 'Сжатие отменено.' : `Не удалось сжать: ${e.message}`, cancelled(e) ? 'info' : 'error', 8000); }
}

// ====================================================================== сравнение версий
export async function compareDialog(app) {
  const d = app.active; if (!d) return;
  const others = app.docs.filter(x => x !== d);
  let filePath = null;
  const sel = h('select', {}, ...others.map(x => h('option', { value: x.id }, `Вкладка «${x.title}»`)), h('option', { value: 'file' }, 'Файл на диске…'));
  const fileLbl = h('span', { class: 'muted' });
  const pickFile = async () => { const p = await host.openDialog({ title: 'Версия для сравнения', filters: [{ name: 'PDF', extensions: ['pdf'] }] }); if (p.length) { filePath = p[0]; fileLbl.textContent = p[0].split(/[\\/]/).pop(); } };
  sel.onchange = () => { if (sel.value === 'file' && !filePath) pickFile(); };
  const swap = h('label', { class: 'check' }, h('input', { type: 'checkbox' }), `«${d.title}» — старая версия (по умолчанию — новая)`);
  const tx = h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: true }), 'текст');
  const im = h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: true }), 'изображение (печати, подписи, линии, картинки)');
  const r = await dialog({ title: 'Сравнить версии', wide: true, ok: 'Сравнить', body: h('div', {},
    field('Сравнить текущий документ с', h('div', { class: 'row' }, sel, fileLbl)), swap, h('div', { class: 'row' }, h('span', {}, 'Искать отличия:'), tx, im),
    h('p', { class: 'hint' }, 'Страницы сопоставляются по содержимому: вставленная или удалённая страница не сдвигает сравнение остальных.')),
    onOk: () => {
      if (sel.value === 'file' && !filePath) { pickFile(); return false; }
      return { other: sel.value === 'file' ? { path: filePath, title: filePath.split(/[\\/]/).pop() } : { doc: others.find(x => x.id === sel.value) },
        swap: swap.querySelector('input').checked, text: tx.querySelector('input').checked, visual: im.querySelector('input').checked };
    } });
  if (!r) return;
  const cur = { pages: d.spec(d.pages), title: d.title };
  const oth = r.other.doc ? { pages: r.other.doc.spec(r.other.doc.pages), title: r.other.doc.title } : { path: r.other.path, title: r.other.title };
  const [A, B] = r.swap ? [cur, oth] : [oth, cur];
  try {
    const res = await withBusy('Сравнение', `${A.title} ↔ ${B.title}`, () => host.core('compare', { a: A.path || '', b: B.path || '', a_pages: A.pages || null, b_pages: B.pages || null, text: r.text, visual: r.visual }), { cancel: true });
    app.compareView = new CompareView(app, res, A.title, B.title);
    return res;
  } catch (e) { toast(cancelled(e) ? 'Сравнение отменено.' : `Не удалось сравнить: ${e.message}`, cancelled(e) ? 'info' : 'error', 8000); }
}

const KIND = { change: 'Изменено', delete: 'Удалено', insert: 'Добавлено', visual: 'Изображение', size: 'Размер листа' };
export class CompareView {
  constructor(app, res, ta, tb) {
    this.app = app; this.res = res; this.ta = ta; this.tb = tb;
    this.onlyChanged = res.summary.changed + res.summary.added + res.summary.removed > 0;
    this.build();
  }
  build() {
    const s = this.res.summary;
    const chip = (n, t, cls) => h('span', { class: `cmp-chip ${cls}` }, h('b', {}, String(n)), ` ${t}`);
    this.list = h('div', { class: 'cmp-list' });
    this.scroll = h('div', { class: 'cmp-scroll' });
    const only = h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: this.onlyChanged || null, onchange: ev => { this.onlyChanged = ev.target.checked; this.renderRows(); } }), 'только страницы с отличиями');
    this.el = h('div', { class: 'compare', role: 'dialog', 'aria-label': 'Сравнение версий', tabindex: '-1',
      onkeydown: e => { if (e.key === 'Escape') { e.stopPropagation(); this.close(); } } },
      h('div', { class: 'cmp-head' },
        h('span', { class: 'cmp-ic', html: icon('compare', 20) }),
        h('div', { class: 'cmp-titles' }, h('b', {}, 'Сравнение версий'), h('span', { class: 'muted' }, `было: ${this.ta} · стало: ${this.tb}`)),
        chip(s.changed, plural(s.changed, 'страница изменена', 'страницы изменены', 'страниц изменено'), 'ch'),
        chip(s.added, 'добавлено', 'add'), chip(s.removed, 'удалено', 'del'),
        h('span', { class: 'muted' }, `текст: ${s.text_changes}, изображение: ${s.visual_changes} · ${this.res.seconds.toFixed(1).replace('.', ',')} с`),
        h('div', { class: 'spacer' }), only,
        h('button', { class: 'btn', onclick: () => this.report(), html: icon('pdf', 16) + '<span>Отчёт PDF…</span>' }),
        h('button', { class: 'icon-btn', title: 'Закрыть (Esc)', html: icon('x', 18), onclick: () => this.close() })),
      h('div', { class: 'cmp-body' }, this.list, this.scroll),
      h('div', { class: 'cmp-legend' }, h('span', { class: 'lg del' }, 'удалено / было'), h('span', { class: 'lg ins' }, 'добавлено / стало'), h('span', { class: 'lg vis' }, 'изменение изображения')));
    document.body.append(this.el);
    this.io = new IntersectionObserver(es => { for (const e of es) if (e.isIntersecting) this.paintRow(e.target); }, { root: this.scroll, rootMargin: '600px 0px' });
    this.renderRows();
    requestAnimationFrame(() => { this.el.classList.add('in'); this.el.focus(); });
  }
  close() { this.io.disconnect(); this.el.remove(); if (this.app.compareView === this) this.app.compareView = null; }
  pairs() { return this.res.pairs.map((p, k) => ({ ...p, k })).filter(p => !this.onlyChanged || p.status !== 'same'); }
  renderRows() {
    this.io.disconnect();
    const W = Math.max(240, (this.scroll.clientWidth || 900) / 2 - 36);
    this.colW = W;
    const rows = [], items = [];
    for (const p of this.pairs()) {
      const size = (side, i) => i == null ? null : (side === 'a' ? this.res.sizes_a : this.res.sizes_b)[i];
      const sa = size('a', p.a), sb = size('b', p.b), ref = sa || sb;
      const H = W * ref[1] / ref[0];
      const box = (side, i, sz) => {
        if (i == null) return h('div', { class: 'cmp-page empty', style: `width:${W}px;height:${H}px` }, h('span', {}, side === 'a' ? 'страницы не было' : 'страница удалена'));
        const hh = W * sz[1] / sz[0];
        const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('viewBox', `0 0 ${sz[0]} ${sz[1]}`); svg.setAttribute('class', 'cmp-ov');
        const add = (rects, cls, ch) => { for (const q of rects) { const r = document.createElementNS('http://www.w3.org/2000/svg', 'rect'); r.setAttribute('x', q[0] - 1); r.setAttribute('y', q[1] - 1); r.setAttribute('width', q[2] - q[0] + 2); r.setAttribute('height', q[3] - q[1] + 2); r.setAttribute('rx', 1.5); r.setAttribute('class', cls); if (ch != null) r.dataset.ch = ch; svg.append(r); } };
        p.changes.forEach((c, ci) => { if (side === 'a') add(c.a, c.kind === 'visual' ? 'vis' : 'del', ci); else add(c.b, c.kind === 'visual' ? 'vis' : 'ins', ci); });
        return h('div', { class: 'cmp-page', style: `width:${W}px;height:${hh}px`, 'data-side': side, 'data-i': i }, h('canvas'), svg);
      };
      const label = `${p.a != null ? `стр. ${p.a + 1}` : '—'} → ${p.b != null ? `стр. ${p.b + 1}` : '—'}`;
      const st = { same: 'без изменений', changed: `${p.changes.length} ${plural(p.changes.length, 'отличие', 'отличия', 'отличий')}`, added: 'страница добавлена', removed: 'страница удалена' }[p.status];
      const row = h('div', { class: `cmp-row ${p.status}`, 'data-k': p.k }, h('div', { class: 'cmp-row-head' }, h('b', {}, label), h('span', { class: 'muted' }, st)),
        h('div', { class: 'cmp-pages' }, box('a', p.a, sa), box('b', p.b, sb)));
      rows.push(row);
      if (p.status === 'added' || p.status === 'removed') items.push(h('button', { class: `cmp-item ${p.status}`, onclick: () => this.focus(p.k, null) }, h('span', { class: 'ck' }, p.status === 'added' ? 'Страница добавлена' : 'Страница удалена'), h('span', { class: 'muted' }, label)));
      p.changes.forEach((c, ci) => items.push(h('button', { class: `cmp-item ${c.kind}`, onclick: () => this.focus(p.k, ci) },
        h('span', { class: 'ck' }, KIND[c.kind]), h('span', { class: 'muted' }, label),
        c.kind === 'visual' ? null : h('div', { class: 'ctext' }, c.old ? h('del', {}, c.old) : null, c.old && c.new ? ' → ' : null, c.new ? h('ins', {}, c.new) : null))));
    }
    this.scroll.replaceChildren(...(rows.length ? rows : [h('div', { class: 'cmp-none' }, h('span', { html: icon('check-circle', 28) }), h('p', {}, 'Отличий не найдено: документы совпадают.'))]));
    this.list.replaceChildren(h('div', { class: 'cmp-list-head' }, `Отличий: ${items.length}`), ...items);
    for (const r of rows) this.io.observe(r);
  }
  paintRow(row) {
    if (row._painted) return;
    row._painted = true;
    for (const box of row.querySelectorAll('.cmp-page[data-i]')) {
      const side = box.dataset.side, i = +box.dataset.i;
      const sz = (side === 'a' ? this.res.sizes_a : this.res.sizes_b)[i];
      const page = { kind: 'pdf', src: side === 'a' ? this.res.a : this.res.b, index: i, rotate: 0, w: sz[0], h: sz[1] };
      renderPage(page, this.colW, 5).then(bmp => {
        const c = box.querySelector('canvas'); c.width = bmp.width; c.height = bmp.height;
        c.getContext('2d').drawImage(bmp, 0, 0); box.classList.add('ready');
      }).catch(e => console.warn('compare page', e.message));
    }
  }
  focus(k, ci) {
    const row = this.scroll.querySelector(`.cmp-row[data-k="${k}"]`); if (!row) return;
    const target = ci == null ? row : row.querySelector(`rect[data-ch="${ci}"]`) || row;
    const rr = target.getBoundingClientRect(), sr = this.scroll.getBoundingClientRect();
    this.scroll.scrollTo({ top: this.scroll.scrollTop + rr.top - sr.top - this.scroll.clientHeight / 3, behavior: 'smooth' });
    for (const r of this.scroll.querySelectorAll('rect.flash')) r.classList.remove('flash');
    if (ci != null) for (const r of row.querySelectorAll(`rect[data-ch="${ci}"]`)) { r.classList.remove('flash'); void r.getBBox(); r.classList.add('flash'); }
    for (const b of this.list.querySelectorAll('.cmp-item.on')) b.classList.remove('on');
  }
  async report() {
    const out = this.app.testHooks?.saveAs || await host.saveDialog({ title: 'Отчёт о сравнении', defaultPath: `Сравнение — ${this.tb}.pdf`, filters: [{ name: 'PDF', extensions: ['pdf'] }] });
    if (!out) return;
    try {
      const r = await withBusy('Отчёт о сравнении', '', () => host.core('compare_report', { result: this.res, out, title_a: this.ta, title_b: this.tb }));
      toast(`Отчёт сохранён: ${r.pages} стр.`, 'ok', 6000, { label: 'Показать', run: () => host.showInFolder(out) });
      return r;
    } catch (e) { toast(`Не удалось сохранить отчёт: ${e.message}`, 'error', 8000); }
  }
}

// ====================================================================== пакетная обработка
export async function batchDialog(app) {
  let files = [];
  const list = h('div', { class: 'batch-files muted' }, 'Файлы не выбраны');
  const showFiles = () => { list.classList.toggle('muted', !files.length); list.replaceChildren(...(files.length ? [h('b', {}, `${files.length} ${plural(files.length, 'файл', 'файла', 'файлов')}: `), files.slice(0, 6).map(f => f.split(/[\\/]/).pop()).join(', ') + (files.length > 6 ? ' …' : '')] : ['Файлы не выбраны'])); };
  let folder = '';
  const rec = h('label', { class: 'check' }, h('input', { type: 'checkbox' }), 'с вложенными папками');
  const addFiles = async () => { const p = await host.openDialog({ title: 'Файлы для обработки', filters: [{ name: 'Документы', extensions: ['pdf', 'docx', 'doc', 'xlsx', 'xls', 'png', 'jpg', 'jpeg', 'tif', 'tiff', 'bmp'] }] }); if (p.length) { files = [...new Set([...files, ...p])]; folder = ''; showFiles(); } };
  const addFolder = async () => {
    const p = await host.dirDialog({ title: 'Папка с файлами' }); if (!p) return;
    folder = p;
    const r = await host.core('list_inputs', { folder: p, recursive: rec.querySelector('input').checked });
    files = r; showFiles();
    if (!out.value) out.value = p.replace(/[\\/]+$/, '') + '\\Обработано';
  };
  rec.querySelector('input').onchange = () => { if (folder) host.core('list_inputs', { folder, recursive: rec.querySelector('input').checked }).then(r => { files = r; showFiles(); }); };
  const act = (key, title, extra = null, on = false) => {
    const cb = h('input', { type: 'checkbox', checked: on || null, 'data-op': key });
    const row = h('div', { class: 'batch-act' }, h('label', { class: 'check' }, cb, h('b', {}, title)), extra ? h('div', { class: 'batch-extra' }, extra) : null);
    if (extra) { const sync = () => row.classList.toggle('off', !cb.checked); cb.addEventListener('change', sync); sync(); }
    return row;
  };
  const rotA = h('select', {}, h('option', { value: 90 }, 'по часовой'), h('option', { value: 270 }, 'против часовой'), h('option', { value: 180 }, 'на 180°'));
  const rotW = h('select', {}, h('option', { value: 'all' }, 'все страницы'), h('option', { value: 'landscape' }, 'альбомные'), h('option', { value: 'portrait' }, 'книжные'), h('option', { value: 'odd' }, 'нечётные'), h('option', { value: 'even' }, 'чётные'));
  const pres = [['phone', 'телефоны'], ['email', 'e-mail'], ['passport', 'паспорта'], ['snils', 'СНИЛС'], ['inn', 'ИНН'], ['card', 'карты']].map(([k, t]) => h('label', { class: 'check' }, h('input', { type: 'checkbox', 'data-p': k }), t));
  const phrase = h('input', { type: 'text', placeholder: 'и фраза (необязательно)' });
  const wmText = h('input', { type: 'text', placeholder: 'водяной знак (необязательно)' });
  const numSel = h('select', {}, h('option', { value: '' }, 'без номеров'), h('option', { value: 'Стр. {n} из {N}' }, 'Стр. N из M'), h('option', { value: '{n}' }, 'номер страницы'), h('option', { value: '{bates}' }, 'Bates'));
  const bPrefix = h('input', { type: 'text', placeholder: 'префикс Bates', value: 'ДОК-' });
  const bStart = h('input', { type: 'number', min: 0, value: 1, title: 'первый номер Bates' });
  const qSel = h('select', {}, h('option', { value: '150|75' }, '150 dpi'), h('option', { value: '100|60' }, '100 dpi'), h('option', { value: '200|85' }, '200 dpi'));
  const fmt = h('select', {}, h('option', { value: 'pdf' }, 'PDF'), h('option', { value: 'docx' }, 'Word (DOCX)'), h('option', { value: 'xlsx' }, 'Excel (XLSX)'));
  const out = h('input', { type: 'text', placeholder: 'Папка для результатов' });
  const suffix = h('input', { type: 'text', value: '_обр', style: 'width:90px' });
  const acts = h('div', { class: 'batch-acts' },
    act('rotate', 'Повернуть', h('div', { class: 'row' }, rotA, rotW)),
    act('ocr', 'Распознать текст сканов (OCR)'),
    act('redact', 'Скрыть персональные данные', h('div', {}, h('div', { class: 'row wrap' }, ...pres), phrase)),
    act('marks', 'Оформить', h('div', { class: 'row wrap' }, wmText, numSel, bPrefix, bStart)),
    act('optimize', 'Сжать', qSel),
    act('convert', 'Сохранить как', fmt, true));
  const r = await dialog({ title: 'Пакетная обработка', wide: true, ok: 'Запустить', body: h('div', { class: 'batch-dlg' },
    h('div', { class: 'row' }, h('button', { class: 'btn', onclick: addFiles, html: icon('file', 16) + '<span>Файлы…</span>' }), h('button', { class: 'btn', onclick: addFolder, html: icon('folder', 16) + '<span>Папка…</span>' }), rec),
    list, h('h3', {}, 'Действия (по порядку)'), acts,
    field('Результаты — в папку', h('div', { class: 'row' }, out, h('button', { class: 'btn', onclick: async () => { const p = await host.dirDialog({ title: 'Папка для результатов' }); if (p) out.value = p; } }, 'Обзор…'))),
    field('Суффикс к имени файла', suffix),
    h('p', { class: 'hint' }, 'Исходные файлы не меняются. Ошибка в одном файле не останавливает остальные; по окончании — отчёт CSV (открывается в Excel). Bates-нумерация продолжается из файла в файл.')),
    onOk: () => {
      if (!files.length) return toast('Выберите файлы или папку.', 'warn'), false;
      if (!out.value.trim()) return toast('Укажите папку для результатов.', 'warn'), false;
      const on = k => acts.querySelector(`[data-op="${k}"]`).checked;
      const actions = [];
      if (on('rotate')) actions.push({ op: 'rotate', angle: +rotA.value, which: rotW.value });
      if (on('ocr')) actions.push({ op: 'ocr', lang: ocrLang() });
      if (on('redact')) {
        const presets = pres.map(l => l.querySelector('input')).filter(i => i.checked).map(i => i.dataset.p);
        if (!presets.length && !phrase.value.trim()) return toast('Отметьте, какие данные скрыть.', 'warn'), false;
        actions.push({ op: 'redact', query: phrase.value.trim(), presets });
      }
      if (on('marks')) {
        const m = { size: 9, margin: 10, footer: numSel.value ? { right: numSel.value } : {}, watermark: { text: wmText.value.trim(), opacity: 0.18, angle: 45 } };
        if (numSel.value === '{bates}') m.bates = { prefix: bPrefix.value, digits: 6, start: +bStart.value || 1 };
        if (!m.watermark.text && !numSel.value) return toast('Для оформления укажите водяной знак или номера.', 'warn'), false;
        actions.push({ op: 'marks', marks: m });
      }
      if (on('optimize')) { const [dpi, quality] = qSel.value.split('|').map(Number); actions.push({ op: 'optimize', dpi, quality }); }
      if (on('convert')) actions.push({ op: 'convert', format: fmt.value });
      if (!actions.length || (actions.length === 1 && actions[0].op === 'convert' && actions[0].format === 'pdf')) return toast('Выберите хотя бы одно действие.', 'warn'), false;
      return { actions, out_dir: out.value.trim(), suffix: suffix.value };
    } });
  if (!r) return;
  return runBatch(app, { ...r, inputs: files });
}
export async function runBatch(app, params) {
  let res;
  try {
    res = await withBusy('Пакетная обработка', `${params.inputs.length} ${plural(params.inputs.length, 'файл', 'файла', 'файлов')}`, () => host.core('batch', params), { cancel: true });
  } catch (e) { toast(cancelled(e) ? 'Обработка остановлена. Готовые файлы остались в папке результатов.' : `Ошибка: ${e.message}`, cancelled(e) ? 'info' : 'error', 8000); return null; }
  const rows = res.items.map(it => h('tr', { class: it.ok ? '' : 'bad' },
    h('td', {}, it.src.split(/[\\/]/).pop()), h('td', {}, it.ok ? 'готово' : it.error), h('td', { class: 'num' }, it.pages || ''),
    h('td', { class: 'num' }, it.ok ? `${fmtSize(it.size_in)} → ${fmtSize(it.size_out)}` : ''), h('td', { class: 'num' }, `${String(it.seconds).replace('.', ',')} с`), h('td', { class: 'muted' }, it.notes.join('; '))));
  const dlg = dialog({ title: res.failed ? `Готово с ошибками: ${res.ok} из ${res.items.length}` : `Готово: ${res.ok} ${plural(res.ok, 'файл', 'файла', 'файлов')}`, wide: true, cancel: null, ok: 'Закрыть',
    body: h('div', {}, h('div', { class: 'batch-table' }, h('table', {}, h('thead', {}, h('tr', {}, ...['Файл', 'Статус', 'Стр.', 'Размер', 'Время', 'Примечания'].map(t => h('th', {}, t)))), h('tbody', {}, ...rows))),
      h('div', { class: 'row' }, h('button', { class: 'btn', onclick: () => host.showInFolder(res.report) }, 'Открыть папку с результатами'), h('span', { class: 'muted' }, `Отчёт: ${res.report.split(/[\\/]/).pop()} · ${String(res.seconds).replace('.', ',')} с`))) });
  app.lastBatch = res;
  if (!app.testHooks) await dlg;
  return res;
}

// ====================================================================== предупреждение о сокрытии
export async function confirmRedactSave(d) {
  const st = docStats(d);
  if (!st.redact) return { ok: true, sanitize: null };
  const meta = h('input', { type: 'checkbox', checked: true });
  const r = await dialog({ title: 'Сокрытие данных', ok: 'Скрыть и сохранить', body: h('div', {},
    h('p', {}, `Помечено к сокрытию: ${st.redact} ${plural(st.redact, 'область', 'области', 'областей')}. Текст, изображения и графика под ними будут удалены из файла безвозвратно — восстановить их из сохранённого файла будет нельзя.`),
    h('label', { class: 'check' }, meta, 'Удалить и скрытые данные: метаданные (автор, название), вложения, сценарии'),
    h('p', { class: 'hint' }, 'После записи файл автоматически проверяется: под областями не должно остаться знаков текста, пикселей изображений и комментариев.')),
    onOk: () => ({ sanitize: meta.checked ? { metadata: true, attachments: true, javascript: true } : null }) });
  return r ? { ok: true, sanitize: r.sanitize } : { ok: false };
}
