// Этап 4: палитра команд (Ctrl+K), режимы просмотра (чтение, презентация, две страницы, фокус),
// лупа, автосохранение и восстановление, чтение вслух, параметры и настройка панели, слои,
// правка изображений, очистка сканов, комментарии, звуки, справка по клавишам.
import { TOOLS, author, paintEdits } from './edits.js';
import { icon } from './icons.js';
import { LayersCmd, pageRef, replaceAllCmd } from './model.js';
import { renderPage } from './pdf.js';
import { $, OCR_LANGS, dialog, field, h, ocrLang, plural, toast, withBusy } from './ui.js';
import { LANGS, lang, setLang, tr } from './i18n.js';

const host = window.host;
const ls = { get: (k, d = null) => { try { const v = localStorage.getItem(k); return v === null ? d : v; } catch { return d; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch {} } };

// ====================================================================== звуки (по желанию, выключены по умолчанию)
let actx = null;
export function sound(kind = 'tick') {
  if (ls.get('sounds') !== '1') return;
  try {
    actx ||= new AudioContext();
    const o = actx.createOscillator(), g = actx.createGain(), t = actx.currentTime;
    const f = { tick: [880, 0.04], ok: [660, 0.12], del: [330, 0.08], undo: [520, 0.05] }[kind] || [700, 0.05];
    o.frequency.setValueAtTime(f[0], t); if (kind === 'ok') o.frequency.linearRampToValueAtTime(990, t + f[1]);
    g.gain.setValueAtTime(0.07, t); g.gain.exponentialRampToValueAtTime(0.0001, t + f[1]);
    o.connect(g).connect(actx.destination); o.start(t); o.stop(t + f[1] + 0.02);
  } catch {}
}

// ====================================================================== палитра команд
export function commands(app) {
  const d = () => app.active, ed = app.editor;
  // can() — доступна ли команда сейчас; why — почему нет (палитра показывает недоступные серыми)
  const C = (id, label, run, opt = {}) => ({ id, label, run, icon: opt.icon || 'cursor', hot: opt.hot || '', need: opt.need ?? 'doc', kw: opt.kw || '', can: opt.can, why: opt.why || '' });
  const list = [
    C('open', 'Открыть файлы', () => app.openDialog(), { icon: 'open', hot: 'Ctrl+O', need: null }),
    C('save', 'Сохранить', () => app.save(), { icon: 'save', hot: 'Ctrl+S' }),
    C('saveas', 'Сохранить как…', () => app.saveAs(), { icon: 'save', hot: 'Ctrl+Shift+S' }),
    C('merge', 'Объединить: добавить файлы', () => app.addFilesDialog(), { icon: 'merge', hot: 'Ctrl+Shift+I' }),
    C('export-dwg', 'Экспорт в AutoCAD (DWG)…', () => app.exportAs('dwg'), { icon: 'cad', kw: 'автокад чертёж dwg cad' }),
    C('export-dxf', 'Экспорт в AutoCAD DXF…', () => app.exportAs('dxf'), { icon: 'cad', kw: 'автокад чертёж dxf cad' }),
    C('print', 'Печать…', () => app.print(), { icon: 'print', hot: 'Ctrl+P', kw: 'принтер распечатать print' }),
    C('print-sel', 'Печать выделенных страниц…', () => app.print(app.selectedUids()), { icon: 'print', kw: 'принтер распечатать print' }),
    C('merge-new', 'Объединить несколько файлов в новый документ…', () => app.mergeFilesDialog(), { icon: 'merge', need: null, kw: 'склеить собрать один pdf merge combine' }),
    C('undo', 'Отменить', () => app.undo(), { icon: 'undo', hot: 'Ctrl+Z', can: () => d()?.history.canUndo, why: 'Нечего отменять' }),
    C('redo', 'Повторить', () => app.redo(), { icon: 'redo', hot: 'Ctrl+Y', can: () => d()?.history.canRedo, why: 'Нечего повторять' }),
    C('rotr', 'Повернуть страницы по часовой', () => app.rotate(90), { icon: 'rotate-r', hot: 'Ctrl+Shift++' }),
    C('rotl', 'Повернуть страницы против часовой', () => app.rotate(-90), { icon: 'rotate-l', hot: 'Ctrl+Shift+−' }),
    C('dup', 'Дублировать страницы', () => app.duplicate(), { icon: 'copy', hot: 'Ctrl+D' }),
    C('del', 'Удалить страницы', () => app.remove(), { icon: 'trash', hot: 'Delete' }),
    C('blank', 'Вставить пустую страницу', () => app.insertBlank(), { icon: 'page-plus', hot: 'Ctrl+Shift+N' }),
    C('sep', 'Вставить разделитель раздела', () => app.insertSeparator(), { icon: 'divider' }),
    C('toc', 'Страница «Содержание»', () => app.insertToc(), { icon: 'toc', kw: 'оглавление закладки' }),
    C('extract', 'Извлечь страницы', () => app.extract(), { icon: 'extract' }),
    C('split', 'Разбить документ', () => app.splitDialog(), { icon: 'split' }),
    C('docx', 'Экспорт в Word (DOCX)', () => app.exportAs('docx'), { icon: 'word', kw: 'конвертировать' }),
    C('xlsx', 'Экспорт в Excel (XLSX)', () => app.exportAs('xlsx'), { icon: 'excel', kw: 'конвертировать' }),
    C('sign', 'Цифровая подпись сертификатом', () => app.signDigital(), { icon: 'certificate', kw: 'pfx p12 эцп' }),
    C('find', 'Найти', () => app.search.open(), { icon: 'search', hot: 'Ctrl+F' }),
    C('replace', 'Найти и заменить', () => app.search.open(true), { icon: 'replace', hot: 'Ctrl+H' }),
    C('ocr', 'Распознать текст сканов (OCR)', () => app.recognize(null), { icon: 'ocr' }),
    C('clean', 'Выпрямить и очистить сканы', () => cleanScanDialog(app), { icon: 'sparkle', kw: 'перекос пятна поля' }),
    C('fields', 'Найти поля формы', () => app.detectFields(), { icon: 'field' }),
    C('marks', 'Водяной знак, колонтитулы, номера', () => app.tools.marksDialog(app), { icon: 'stamp', kw: 'bates' }),
    C('compare', 'Сравнить версии', () => app.tools.compareDialog(app), { icon: 'compare' }),
    C('optimize', 'Уменьшить размер файла', () => app.tools.optimizeDialog(app), { icon: 'compress', kw: 'сжать' }),
    C('batch', 'Пакетная обработка', () => app.tools.batchDialog(app), { icon: 'batch', need: null }),
    C('layers', 'Слои документа', () => layersPanel(app), { icon: 'layers' }),
    C('comments', 'Комментарии и обсуждения', () => commentsPanel(app), { icon: 'note', hot: 'Ctrl+Shift+C' }),
    C('read', 'Режим чтения', () => modes.reading(app), { icon: 'reading', hot: 'Ctrl+Shift+H' }),
    C('present', 'Презентация', () => modes.present(app), { icon: 'present', hot: 'Ctrl+L' }),
    C('spread', 'Две страницы рядом', () => modes.spread(app), { icon: 'twopage', hot: 'Ctrl+Shift+2' }),
    C('focus', 'Режим «фокус»', () => modes.focus(app), { icon: 'focus', hot: 'Ctrl+Shift+F' }),
    C('magnifier', 'Лупа', () => modes.magnifier(app), { icon: 'magnifier', hot: 'Z' }),
    C('changes', 'Подсветить изменения', () => modes.changes(app), { icon: 'sparkle' }),
    C('tts', 'Читать страницу вслух', () => speech.toggle(app), { icon: 'speaker', hot: 'Ctrl+Shift+Y' }),
    C('dictate', 'Диктовка текста голосом', () => dictation(app), { icon: 'mic' }),
    C('theme', 'Сменить тему', () => app.toggleTheme(), { icon: 'moon', hot: 'Ctrl+Shift+L', need: null }),
    C('zoomfit', 'Масштаб по ширине', () => { app.viewer.fitWidth(); app.status(`Масштаб по ширине: ${Math.round(app.viewer.zoom * 100)} %`); }, { icon: 'fit', hot: 'Ctrl+1' }),
    C('settings', 'Параметры', () => settingsDialog(app), { icon: 'settings', hot: 'Ctrl+,', need: null }),
    C('help', 'Сочетания клавиш', () => helpDialog(app), { icon: 'info', hot: 'F1', need: null }),
  ];
  for (const t of TOOLS) if (t) list.push(C(`tool-${t[0]}`, `Инструмент: ${t[2]}`, () => ed.setTool(t[0]), { icon: t[1], hot: t[3] }));
  return list;
}
export class CommandPalette {
  constructor(app) { this.app = app; }
  get isOpen() { return !!this.el; }
  open() {
    if (this.el) return this.close();
    const all = commands(this.app).filter(c => !c.need || this.app.active);
    const recent = JSON.parse(ls.get('cmd-recent', '[]'));
    const input = h('input', { type: 'text', placeholder: 'Команда или действие…', spellcheck: 'false', 'aria-label': 'Команда' });
    const list = h('div', { class: 'cmdk-list', role: 'listbox' });
    let items = [], sel = 0;
    const score = (c, q) => {
      if (!q) return 1 + (recent.includes(c.id) ? 10 - recent.indexOf(c.id) : 0);
      const t = `${c.label} ${tr(c.label)} ${c.kw}`.toLowerCase(), words = q.toLowerCase().split(/\s+/).filter(Boolean);
      let s = 0;
      for (const w of words) { const i = t.indexOf(w); if (i < 0) return 0; s += i === 0 ? 3 : t[i - 1] === ' ' ? 2 : 1; }
      return s + (recent.includes(c.id) ? 1 : 0);
    };
    const draw = () => {
      const q = input.value.trim();
      items = all.map(c => [c, score(c, q)]).filter(x => x[1] > 0).sort((a, b) => b[1] - a[1]).map(x => x[0]).slice(0, 14);
      sel = Math.min(sel, Math.max(0, items.length - 1));
      list.replaceChildren(...(items.length ? items.map((c, i) => h('button', { class: `cmdk-item ${i === sel ? 'on' : ''}${c.can && !c.can() ? ' off' : ''}`, title: c.can && !c.can() ? c.why : '', role: 'option', onmousemove: () => { if (sel !== i) { sel = i; draw(); } }, onclick: () => this.run(c) },
        h('span', { class: 'cmdk-ic', html: icon(c.icon, 17) }), h('span', { class: 'cmdk-label' }, c.label), c.hot ? h('kbd', {}, c.hot) : null)) : [h('div', { class: 'cmdk-empty muted' }, 'Ничего не найдено')]));
    };
    input.addEventListener('input', () => { sel = 0; draw(); });
    input.addEventListener('keydown', e => {
      if (e.key === 'ArrowDown') { sel = (sel + 1) % Math.max(1, items.length); draw(); e.preventDefault(); }
      else if (e.key === 'ArrowUp') { sel = (sel - 1 + items.length) % Math.max(1, items.length); draw(); e.preventDefault(); }
      else if (e.key === 'Enter') { if (items[sel]) this.run(items[sel]); e.preventDefault(); }
      else if (e.key === 'Escape') { this.close(); e.preventDefault(); }
      e.stopPropagation();
    });
    this.el = h('div', { class: 'cmdk-back', onmousedown: e => { if (e.target === this.el) this.close(); } },
      h('div', { class: 'cmdk' }, h('div', { class: 'cmdk-head', html: icon('search', 18) }, input), list,
        h('div', { class: 'cmdk-foot muted' }, '↑↓ — выбор · Enter — выполнить · Esc — закрыть')));
    document.body.append(this.el);
    draw();
    requestAnimationFrame(() => { this.el?.classList.add('in'); input.focus(); });
    this.input = input;
  }
  close() { const el = this.el; this.el = null; if (el) { el.classList.remove('in'); setTimeout(() => el.remove(), 140); } }
  run(c) {
    if (c.can && !c.can()) { toast(c.why, 'info', 2500); return; }
    this.close();
    const recent = [c.id, ...JSON.parse(ls.get('cmd-recent', '[]')).filter(x => x !== c.id)].slice(0, 8);
    ls.set('cmd-recent', JSON.stringify(recent));
    setTimeout(() => c.run(), 0);
  }
}

// ====================================================================== режимы просмотра
export const modes = {
  reading(app, on = !document.body.classList.contains('reading')) {
    document.body.classList.toggle('reading', on);
    if (on) toast('Режим чтения: панели скрыты. Esc — выход.', 'info', 3000);
    requestAnimationFrame(() => app.viewer.fit ? app.viewer.fitWidth() : app.viewer.layout());
  },
  spread(app, on = !app.viewer.spread) {
    app.viewer.spread = on;
    app.viewer.fit ? app.viewer.fitWidth() : app.viewer.layout();
    app.status(on ? 'Две страницы рядом' : 'Одна страница в ряд');
  },
  focus(app, on = !document.body.classList.contains('focus-mode')) {
    document.body.classList.toggle('focus-mode', on);
    app.status(on ? 'Режим «фокус»: остальные страницы затемнены' : 'Режим «фокус» выключен');
  },
  changes(app, on = !document.body.classList.contains('show-changes')) {
    document.body.classList.toggle('show-changes', on);
    app.status(on ? 'Изменения подсвечены (на миниатюрах — отметка у изменённых страниц)' : 'Подсветка изменений выключена');
  },
  magnifier(app, on = !app.lens) {
    if (!on) { app.lens?.destroy(); app.lens = null; app.status('Лупа выключена'); return; }
    app.lens = new Lens(app); app.status('Лупа: наведите на страницу. Z — выключить, колесо с Shift — увеличение.');
  },
  present(app) { if (app.active) app.presentation = new Presentation(app); },
};

/** Лупа: круг с увеличенным фрагментом (чёткая отрисовка страницы в 2,5 раза крупнее). */
class Lens {
  constructor(app) {
    this.app = app; this.k = 2.5;
    this.canvas = h('canvas', { width: 240 * devicePixelRatio, height: 240 * devicePixelRatio });
    this.el = h('div', { class: 'lens' }, this.canvas);
    document.body.append(this.el);
    this.onMove = e => this.move(e);
    this.onWheel = e => { if (!e.shiftKey) return; e.preventDefault(); this.k = Math.max(1.5, Math.min(6, this.k * (e.deltaY < 0 ? 1.15 : 1 / 1.15))); this.move(e); };
    app.viewer.el.addEventListener('pointermove', this.onMove);
    app.viewer.el.addEventListener('pointerleave', () => this.el.classList.remove('show'));
    app.viewer.el.addEventListener('wheel', this.onWheel, { passive: false });
  }
  destroy() { this.app.viewer.el.removeEventListener('pointermove', this.onMove); this.app.viewer.el.removeEventListener('wheel', this.onWheel); this.el.remove(); }
  move(e) {
    const n = e.target.closest?.('.vpage');
    if (!n) { this.el.classList.remove('show'); return; }
    const page = this.app.active?.pages.find(p => p.uid === n.dataset.uid); if (!page) return;
    const r = n.getBoundingClientRect(), S = 240;
    this.el.style.transform = `translate(${e.clientX - S / 2}px, ${e.clientY - S / 2}px)`;
    this.el.classList.add('show');
    const fx = (e.clientX - r.left) / r.width, fy = (e.clientY - r.top) / r.height;
    this.last = { page, fx, fy, w: r.width, h: r.height };
    const draw = src => {
      const c = this.canvas, ctx = c.getContext('2d'), dpr = devicePixelRatio;
      const sw = src.width / (r.width * this.k / S), sh = src.height / (r.height * this.k / S);
      ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, c.width, c.height);
      ctx.drawImage(src, fx * src.width - sw / 2, fy * src.height - sh / 2, sw, sh, 0, 0, S * dpr, S * dpr);
    };
    draw(n.querySelector('canvas'));
    const want = Math.min(4000, r.width * this.k);
    renderPage(page, want, 30).then(bmp => { if (this.last?.page === page) draw(bmp); }).catch(() => {});
  }
}

/** Презентация: страница на весь экран, листание клавишами и щелчком, анимация переворота. */
class Presentation {
  constructor(app) {
    this.app = app; this.doc = app.active;
    this.i = Math.max(0, this.doc.indexOf(app.viewer.currentUid));
    this.stage = h('div', { class: 'present-stage' });
    this.counter = h('div', { class: 'present-count' });
    this.el = h('div', { class: 'present', tabindex: '-1', onclick: e => this.go(e.clientX < innerWidth * 0.25 ? -1 : 1), onkeydown: e => this.key(e) }, this.stage, this.counter);
    document.body.append(this.el);
    // Esc в полноэкранном режиме обрабатывает сам браузер (выход из полного экрана) — закрываемся по событию
    this.onFs = () => { if (!document.fullscreenElement && this.wasFs) this.close(); };
    document.addEventListener('fullscreenchange', this.onFs);
    document.documentElement.requestFullscreen?.().then(() => { this.wasFs = true; }).catch(() => {});
    this.el.focus();
    this.show(0);
  }
  key(e) {
    const k = e.key;
    e.stopPropagation(); e.preventDefault();
    if (k === 'Escape') return this.close();
    if (['ArrowRight', 'ArrowDown', 'PageDown', ' ', 'Enter'].includes(k)) return this.go(e.shiftKey && k === ' ' ? -1 : 1);
    if (['ArrowLeft', 'ArrowUp', 'PageUp', 'Backspace'].includes(k)) return this.go(-1);
    if (k === 'Home') { this.i = 0; this.show(0); }
    if (k === 'End') { this.i = this.doc.pages.length - 1; this.show(0); }
  }
  go(dir) {
    const j = this.i + dir;
    if (j < 0 || j >= this.doc.pages.length) return;
    this.i = j; this.show(dir);
  }
  async show(dir) {
    const page = this.doc.pages[this.i];
    const rot = (page.rotate || 0) % 180, pw = rot ? page.h : page.w, ph = rot ? page.w : page.h;
    const k = Math.min(innerWidth / pw, innerHeight / ph) * 0.98;
    const W = Math.round(pw * k), H = Math.round(ph * k);
    const c = h('canvas', { class: `present-page ${dir > 0 ? 'in-next' : dir < 0 ? 'in-prev' : 'in-first'}`, width: Math.round(W * devicePixelRatio), height: Math.round(H * devicePixelRatio) });
    c.style.width = `${W}px`; c.style.height = `${H}px`;
    const old = this.stage.querySelector('.present-page:not(.out)');
    if (old) { old.classList.add('out', dir > 0 ? 'out-next' : 'out-prev'); setTimeout(() => old.remove(), 520); }
    this.stage.append(c);
    this.counter.textContent = `${this.i + 1} / ${this.doc.pages.length}`;
    try {
      const bmp = await renderPage(page, W, 40);
      const ctx = c.getContext('2d'); ctx.drawImage(bmp, 0, 0, c.width, c.height);
      paintEdits(ctx, page, c.width / page.w, () => {});
    } catch {}
    this.app.viewer.scrollToUid(page.uid, false);
  }
  close() {
    if (!this.el.isConnected) return;
    document.removeEventListener('fullscreenchange', this.onFs);
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    this.el.remove(); this.app.presentation = null; this.app.viewer.el.focus();
  }
}

// ====================================================================== автосохранение и восстановление
export class AutoSave {
  constructor(app) {
    this.app = app;
    this.timer = setInterval(() => this.tick(), Math.max(15, +ls.get('autosave', '60')) * 1000);
  }
  snapshot(d) {
    return { id: d.id, title: d.title, path: d.path, sourceName: d.sourceName, pages: d.pages.map(p => ({ ...p, ev: undefined })),
      toc: d.toc, marks: d.marks, layers: d.layers, scale: d.scale };
  }
  async tick(force = false) {
    if (ls.get('autosave', '60') === '0' && !force) return 0;
    let n = 0;
    for (const d of this.app.docs) {
      if (!d.history.dirty) continue;
      if (!force && d._autosaved === d.history.counter) continue;
      try { await host.core('autosave_write', { key: d.id, data: this.snapshot(d) }); d._autosaved = d.history.counter; n++; } catch (e) { console.warn('autosave', e.message); }
    }
    if (n) this.app.status(`Автосохранение: ${n} ${plural(n, 'документ', 'документа', 'документов')}`);
    return n;
  }
  forget(d) { d._autosaved = null; host.core('autosave_remove', { key: d.id }).catch(() => {}); }
  /** При запуске: остались снимки после сбоя — предложить восстановить. */
  async recover(auto = false) {
    let items;
    try { items = (await host.core('autosave_list', {})).items; } catch { return []; }
    if (!items.length) return [];
    const fmt = t => new Date(t * 1000).toLocaleString('ru-RU');
    const boxes = items.map(it => h('label', { class: 'check rec-item' }, h('input', { type: 'checkbox', checked: !it.missing.length || null, disabled: it.missing.length ? true : null, 'data-key': it.key }),
      h('span', {}, h('b', {}, it.title), ` — ${it.pages} ${plural(it.pages, 'страница', 'страницы', 'страниц')}, ${fmt(it.saved)}`, it.missing.length ? h('span', { class: 'warn-text' }, ' (исходный файл не найден)') : null)));
    const r = auto ? items.filter(i => !i.missing.length).map(i => i.key) : await dialog({ title: 'Восстановление после сбоя', wide: true, ok: 'Восстановить', cancel: 'Удалить снимки',
      body: h('div', {}, h('p', {}, 'Программа была закрыта, не сохранив изменения. Найдены автоматически сохранённые копии:'), ...boxes),
      onOk: () => boxes.map(b => b.querySelector('input')).filter(i => i.checked).map(i => i.dataset.key) });
    const restored = [];
    for (const it of items) {
      if (r && r.includes(it.key)) {
        try {
          const s = await host.core('autosave_read', { key: it.key });
          const d = this.app.restoreDoc(s);
          restored.push(d);
        } catch (e) { toast(`Не удалось восстановить «${it.title}»: ${e.message}`, 'error'); }
      }
      await host.core('autosave_remove', { key: it.key }).catch(() => {});
    }
    if (restored.length) toast(`Восстановлено: ${restored.map(d => `«${d.title}»`).join(', ')}. Сохраните документы.`, 'ok', 7000);
    return restored;
  }
}

// ====================================================================== чтение вслух и диктовка
export const speech = {
  playing: false,
  voice() {
    const vs = speechSynthesis.getVoices();
    const want = ls.get('voice');
    return vs.find(v => v.name === want) || vs.find(v => /ru/i.test(v.lang) && /Irina/i.test(v.name)) || vs.find(v => /ru/i.test(v.lang)) || null;
  },
  async toggle(app) { if (this.playing) return this.stop(); return this.read(app); },
  async read(app, uid = app.viewer.currentUid) {
    const d = app.active, page = d?.pages.find(p => p.uid === uid);
    if (!page) return;
    if (page.kind !== 'pdf') return this.next(app, uid);
    const { text } = await host.core('page_plain', { src: page.src, index: page.index });
    this.stop(true);
    this.playing = true; this.uid = uid;
    this.bar(app, d.indexOf(uid));
    if (!text.trim()) { toast('На странице нет текста. Для скана сначала распознайте текст (OCR).', 'warn'); return this.stop(); }
    const parts = text.split('\n').filter(s => s.trim());
    const v = this.voice();
    if (!v) toast('Русский голос не найден — будет использован голос по умолчанию.', 'warn');
    parts.forEach((t, i) => {
      const u = new SpeechSynthesisUtterance(t);
      if (v) { u.voice = v; u.lang = v.lang; } else u.lang = 'ru-RU';
      u.rate = +ls.get('tts-rate', '1');
      if (i === parts.length - 1) u.onend = () => { if (this.playing && this.uid === uid) (ls.get('tts-continue', '1') === '1' ? this.next(app, uid) : this.stop()); };
      speechSynthesis.speak(u);
    });
    this.lastText = text;
  },
  next(app, uid) {
    const d = app.active, i = d.indexOf(uid);
    if (i < 0 || i + 1 >= d.pages.length) return this.stop();
    const nu = d.pages[i + 1].uid;
    app.viewer.scrollToUid(nu, true);
    this.read(app, nu);
  },
  pause() { if (speechSynthesis.paused) speechSynthesis.resume(); else speechSynthesis.pause(); this.sync(); },
  stop(keepBar = false) { this.playing = false; speechSynthesis.cancel(); if (!keepBar) { this.el?.remove(); this.el = null; } },
  sync() { const b = this.el?.querySelector('.tts-pause'); if (b) b.innerHTML = icon(speechSynthesis.paused ? 'play' : 'pause', 16); },
  bar(app, i) {
    if (!this.el) {
      this.label = h('span', {});
      this.el = h('div', { class: 'tts-bar' }, h('span', { html: icon('speaker', 16) }), this.label,
        h('button', { class: 'icon-btn tts-pause', title: 'Пауза', html: icon('pause', 16), onclick: () => this.pause() }),
        h('button', { class: 'icon-btn', title: 'Остановить', html: icon('x', 16), onclick: () => this.stop() }));
      $('#center').append(this.el);
    }
    this.label.textContent = `Чтение вслух: стр. ${i + 1}`;
    this.sync();
  },
};

/** Диктовка: офлайн-распознавание русской речи (Vosk) — если установлено. */
export async function dictation(app) {
  let st;
  try { st = await host.core('dictation_status', {}); } catch { st = { available: false }; }
  if (!st.available) {
    return dialog({ title: 'Диктовка', cancel: null, ok: 'Понятно', body: h('div', {},
      h('p', {}, 'Распознавание русской речи в Windows не установлено. Для диктовки без интернета нужен бесплатный движок Vosk с русской моделью (около 45 МБ).'),
      h('p', { class: 'muted' }, st.reason || 'Компонент ещё не загружен.')) });
  }
  return toggleDictation(app);
}
let dict = null;
/** Микрофон → PCM 16 кГц → ядро (Vosk) → текст в поле ввода, текстовый блок или заметку под курсором. */
async function toggleDictation(app) {
  if (dict) return dict.stop();
  const target = document.activeElement?.matches?.('input[type=text], textarea, [contenteditable]') ? document.activeElement : null;
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } }); }
  catch (e) { return toast(`Микрофон недоступен: ${e.message}`, 'error', 6000); }
  await host.core('dictation_start', { rate: 16000 });
  const ctx = new AudioContext(), src = ctx.createMediaStreamSource(stream), proc = ctx.createScriptProcessor(4096, 1, 1);
  const ratio = ctx.sampleRate / 16000;
  let buf = [], busy = false;
  const label = h('span', {}, 'Говорите…');
  const bar = h('div', { class: 'tts-bar dict' }, h('span', { class: 'rec-dot' }), label, h('button', { class: 'icon-btn', title: 'Остановить', html: icon('x', 16), onclick: () => dict?.stop() }));
  $('#center').append(bar);
  const insert = text => {
    if (!text) return;
    const t = target && document.contains(target) ? target : null;
    if (t?.isContentEditable) { t.focus(); document.execCommand('insertText', false, (t.textContent && !/\s$/.test(t.textContent) ? ' ' : '') + text); }
    else if (t) { const s = t.selectionStart ?? t.value.length; const pre = t.value.slice(0, s); t.value = pre + (pre && !/\s$/.test(pre) ? ' ' : '') + text + t.value.slice(t.selectionEnd ?? s); t.dispatchEvent(new Event('input', { bubbles: true })); }
    else { navigator.clipboard?.writeText(text).catch(() => {}); toast(`Распознано (скопировано): «${text}»`, 'info', 6000); }
  };
  const flush = async () => {
    if (busy || !buf.length) return;
    busy = true;
    const n = buf.reduce((a, b) => a + b.length, 0), pcm = new Int16Array(n);
    let o = 0; for (const b of buf) { pcm.set(b, o); o += b.length; } buf = [];
    let bin = ''; const u8 = new Uint8Array(pcm.buffer); for (let i = 0; i < u8.length; i += 0x8000) bin += String.fromCharCode(...u8.subarray(i, i + 0x8000));
    try { const r = await host.core('dictation_feed', { pcm: btoa(bin) }); if (r.text) insert(r.text); label.textContent = r.partial || 'Говорите…'; } catch {}
    busy = false;
  };
  proc.onaudioprocess = ev => {
    const x = ev.inputBuffer.getChannelData(0), out = new Int16Array(Math.floor(x.length / ratio));
    for (let i = 0; i < out.length; i++) out[i] = Math.max(-1, Math.min(1, x[Math.floor(i * ratio)])) * 0x7fff;
    buf.push(out);
  };
  src.connect(proc); proc.connect(ctx.destination);
  const timer = setInterval(flush, 300);
  dict = { stop: async () => { clearInterval(timer); proc.disconnect(); src.disconnect(); stream.getTracks().forEach(t => t.stop()); ctx.close(); await flush(); const r = await host.core('dictation_stop', {}); insert(r.text); bar.remove(); dict = null; } };
}

// ====================================================================== параметры и панель инструментов
export function toolbarGroups() {
  const groups = [];
  let cur = null;
  for (const el of $('#toolbar').children) {
    if (el.classList.contains('sep') || el.classList.contains('spacer')) { cur = null; continue; }
    if (!cur) { cur = { idx: groups.length, els: [] }; groups.push(cur); }
    cur.els.push(el);
  }
  for (const g of groups) { g.title = g.els.map(e => e.title || e.querySelector('button')?.title || e.querySelector('button span')?.textContent || e.textContent).filter(Boolean).map(t => t.replace(/\s*\(.*$/, '')).join(', '); g.els.forEach(e => { e.dataset.group = g.idx; }); }
  return groups;
}
export function applyToolbar() {
  const hidden = new Set(JSON.parse(ls.get('toolbar-hidden', '[]')));
  for (const g of toolbarGroups()) g.els.forEach(e => e.classList.toggle('tb-hidden', hidden.has(g.idx)));
}
export async function settingsDialog(app) {
  const name = h('input', { type: 'text', value: author() });
  const snap = h('input', { type: 'checkbox', checked: ls.get('snap') !== '0' || null });
  const grid = h('select', {}, ...[['0', 'нет'], ['5', '5 мм'], ['10', '10 мм']].map(([v, t]) => h('option', { value: v, selected: ls.get('grid', '0') === v || null }, t)));
  const auto = h('select', {}, ...[['30', 'каждые 30 с'], ['60', 'каждую минуту'], ['300', 'каждые 5 минут'], ['0', 'выключено']].map(([v, t]) => h('option', { value: v, selected: ls.get('autosave', '60') === v || null }, t)));
  const snd = h('input', { type: 'checkbox', checked: ls.get('sounds') === '1' || null });
  const ocrNow = new Set(ocrLang().split('+'));
  const ocr = OCR_LANGS.map(([v, t]) => h('label', { class: 'check', translate: 'no' }, h('input', { type: 'checkbox', checked: ocrNow.has(v) || null, 'data-l': v }), t));
  const lng = h('select', { translate: 'no' }, ...LANGS.map(([v, t]) => h('option', { value: v, selected: v === lang || null }, t)));
  const voices = speechSynthesis.getVoices().filter(v => /^(ru|en|pt|es|it)/i.test(v.lang));
  const voice = h('select', {}, ...voices.map(v => h('option', { value: v.name, selected: (speech.voice()?.name === v.name) || null }, `${v.name} (${v.lang})`)));
  const rate = h('input', { type: 'range', min: 0.6, max: 1.8, step: 0.1, value: ls.get('tts-rate', '1') });
  const groups = toolbarGroups(), hidden = new Set(JSON.parse(ls.get('toolbar-hidden', '[]')));
  const tb = groups.map(g => h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: !hidden.has(g.idx) || null, 'data-g': g.idx }), g.title.slice(0, 70)));
  const r = await dialog({ title: 'Параметры', wide: true, ok: 'Сохранить', body: h('div', { class: 'settings' },
    h('h3', {}, 'Общие'), h('div', { class: 'row' }, field('Язык интерфейса', lng), field('Ваше имя (автор комментариев и штампов)', name)),
    h('div', { class: 'row' }, field('Автосохранение', auto), h('label', { class: 'check' }, snd, 'Звуки действий')),
    h('h3', {}, 'Правка'), h('label', { class: 'check' }, snap, 'Привязка к краям и центрам объектов и листа (Alt — временно отключить)'), field('Сетка привязки', grid),
    h('h3', {}, 'Распознавание текста (OCR)'), h('p', { class: 'hint' }, 'Языки сканов: чем меньше отмечено, тем быстрее и точнее.'), h('div', { class: 'ocr-langs' }, ...ocr),
    h('h3', {}, 'Чтение вслух'), h('div', { class: 'row' }, field('Голос', voice), field('Скорость', rate)),
    h('h3', {}, 'Панель инструментов'), h('div', { class: 'tb-groups' }, ...tb)),
    onOk: () => true });
  if (!r) return;
  ls.set('author', name.value.trim() || tr('Пользователь'));
  ls.set('snap', snap.checked ? '1' : '0'); ls.set('grid', grid.value); ls.set('sounds', snd.checked ? '1' : '0');
  if (ls.get('autosave', '60') !== auto.value) { ls.set('autosave', auto.value); clearInterval(app.autosave.timer); app.autosave = new AutoSave(app); }
  if (voice.value) ls.set('voice', voice.value); ls.set('tts-rate', rate.value);
  ls.set('toolbar-hidden', JSON.stringify(tb.map(l => l.querySelector('input')).filter(i => !i.checked).map(i => +i.dataset.g)));
  const ocrSel = ocr.map(l => l.querySelector('input')).filter(i => i.checked).map(i => i.dataset.l);
  if (ocrSel.length) ls.set('ocr-lang', ocrSel.join('+'));
  if (lng.value !== lang) setLang(lng.value);
  applyToolbar();
  app.viewer.refreshOverlays();
  toast('Параметры сохранены', 'ok');
}
export function helpDialog(app) {
  const rows = commands(app).filter(c => c.hot).map(c => h('tr', {}, h('td', {}, h('kbd', {}, c.hot)), h('td', {}, c.label.replace(/^Инструмент: /, ''))));
  return dialog({ title: 'Сочетания клавиш', wide: true, cancel: null, ok: 'Закрыть', body: h('div', { class: 'help' },
    h('p', { class: 'muted' }, 'Ctrl+K — найти любую команду по названию. Клавиши инструментов работают и в русской раскладке.'),
    h('table', { class: 'keys' }, h('tbody', {}, ...rows))) });
}

// ====================================================================== слои
export async function layersPanel(app) {
  const d = app.active; if (!d) return;
  const defs = app.layerDefs(d);
  if (!defs.length) return toast('В документе нет слоёв.', 'info');
  const state = structuredClone(d.layers || {});
  for (const l of defs) state[l.name] ||= { on: l.on, locked: l.locked };
  let hl = app.layerHighlight || null;
  const rows = h('div', { class: 'layers' });
  const apply = (label) => { d.run(new LayersCmd(d, structuredClone(state), label)); app.applyLayers(d, hl); draw(); };
  const draw = () => rows.replaceChildren(...defs.map(l => {
    const s = state[l.name];
    return h('div', { class: `layer ${s.on ? '' : 'off'} ${hl === l.name ? 'hl' : ''}` },
      h('button', { class: 'icon-btn', title: s.on ? 'Скрыть слой' : 'Показать слой', html: icon(s.on ? 'eye' : 'eye-off', 16), onclick: () => { if (s.locked) return toast('Слой заблокирован.', 'warn'); s.on = !s.on; apply(`Слой «${l.name}» ${s.on ? 'показан' : 'скрыт'}`); } }),
      h('span', { class: 'layer-name' }, l.name),
      h('button', { class: `icon-btn ${hl === l.name ? 'on' : ''}`, title: 'Подсветить только этот слой', html: icon('sparkle', 16), onclick: () => { hl = hl === l.name ? null : l.name; app.layerHighlight = hl; app.applyLayers(d, hl); draw(); } }),
      h('button', { class: `icon-btn ${s.locked ? 'on' : ''}`, title: s.locked ? 'Разблокировать' : 'Заблокировать (видимость не меняется)', html: icon('lock', 16), onclick: () => { s.locked = !s.locked; apply(`Слой «${l.name}» ${s.locked ? 'заблокирован' : 'разблокирован'}`); } }));
  }));
  draw();
  await dialog({ title: `Слои (${defs.length})`, cancel: null, ok: 'Готово', body: h('div', {}, rows, h('p', { class: 'hint' }, 'Видимость и блокировка сохраняются в файле. Подсветка — только для просмотра.')) });
  app.layerHighlight = null; app.applyLayers(d, null);
}

// ====================================================================== комментарии
export function commentsPanel(app, on = !app.commentsEl) {
  app.commentsEl?.remove(); app.commentsEl = null;
  if (!on || !app.active) return;
  const d = app.active;
  const el = h('aside', { class: 'comments' });
  const draw = () => {
    const items = [];
    d.pages.forEach((p, i) => (p.edits || []).filter(e => e.type === 'note' || e.type === 'callout' || e.type === 'stamp').forEach(e => items.push({ p, i, e })));
    el.replaceChildren(h('div', { class: 'comments-head' }, h('b', {}, `Комментарии (${items.length})`), h('button', { class: 'icon-btn', html: icon('x', 16), title: 'Закрыть', onclick: () => commentsPanel(app, false) })),
      ...(items.length ? items.map(({ p, i, e }) => h('button', { class: 'comment', onclick: () => { app.viewer.scrollToRect(p.uid, e.rect || e.points?.[0]?.concat(e.points[0]) || [0, 0, 1, 1]); app.editor.select({ uid: p.uid, id: e.id }); if (e.type === 'note') app.editor.noteEditor(p.uid, e.id); } },
        h('div', { class: 'comment-head' }, h('b', {}, e.author || author()), h('span', { class: 'muted' }, `стр. ${i + 1}`)),
        h('div', { class: 'comment-text' }, e.type === 'stamp' ? `Штамп «${e.text}»` : e.text || '—'),
        e.replies?.length ? h('div', { class: 'muted small' }, `${e.replies.length} ${plural(e.replies.length, 'ответ', 'ответа', 'ответов')}: последний — ${e.replies.at(-1).author}`) : null))
        : [h('p', { class: 'muted', style: 'padding:12px' }, 'Комментариев нет. Заметка — N, выноска — C, штамп — S.')]));
  };
  draw();
  app.commentsEl = el; el._draw = draw;
  $('#main').append(el);
  document.body.classList.add('has-comments');
}

// ====================================================================== правка изображения
/** Поворот, кадрирование и замена изображения (вставленного или изображения самого документа). */
export async function editImage(app) {
  const ed = app.editor, e = ed.editOf(); if (!e || !['image', 'imgedit'].includes(e.type)) return;
  const uid = ed.sel.uid, page = ed.pageOf(uid);
  let data = e.data;
  if (!data && e.type === 'imgedit') data = (await host.core('image_data', { src: page.src, index: page.index, xref: e.xref })).data;
  let img = await loadImg(data);
  let rect = [...(e.rect || e.from)];
  const view = h('canvas', { class: 'imgedit-canvas' });
  let crop = null, dragFrom = null;
  const redraw = () => {
    const k = Math.min(560 / img.width, 360 / img.height, 1.5);
    view.width = Math.round(img.width * k); view.height = Math.round(img.height * k); view._k = k;
    const c = view.getContext('2d');
    c.clearRect(0, 0, view.width, view.height); c.drawImage(img, 0, 0, view.width, view.height);
    if (crop) { c.fillStyle = 'rgba(0,0,0,.45)'; c.fillRect(0, 0, view.width, view.height); c.drawImage(img, crop[0], crop[1], crop[2], crop[3], crop[0] * k, crop[1] * k, crop[2] * k, crop[3] * k); c.strokeStyle = '#2f6bff'; c.lineWidth = 2; c.strokeRect(crop[0] * k, crop[1] * k, crop[2] * k, crop[3] * k); }
  };
  const pos = ev => { const b = view.getBoundingClientRect(); return [Math.max(0, Math.min(img.width, (ev.clientX - b.left) / view._k)), Math.max(0, Math.min(img.height, (ev.clientY - b.top) / view._k))]; };
  view.addEventListener('pointerdown', ev => { dragFrom = pos(ev); view.setPointerCapture(ev.pointerId); });
  view.addEventListener('pointermove', ev => { if (!dragFrom) return; const p = pos(ev); crop = [Math.min(p[0], dragFrom[0]), Math.min(p[1], dragFrom[1]), Math.abs(p[0] - dragFrom[0]), Math.abs(p[1] - dragFrom[1])]; redraw(); });
  view.addEventListener('pointerup', () => { dragFrom = null; if (crop && (crop[2] < 4 || crop[3] < 4)) crop = null; redraw(); });
  const toCanvas = (w, hgt, fn) => { const c = document.createElement('canvas'); c.width = w; c.height = hgt; fn(c.getContext('2d')); return c; };
  const rotate = async dir => {
    const c = toCanvas(img.height, img.width, x => { x.translate(img.height / 2, img.width / 2); x.rotate(dir * Math.PI / 2); x.drawImage(img, -img.width / 2, -img.height / 2); });
    img = await loadImg(c.toDataURL('image/png'));
    const [x0, y0, x1, y1] = rect, cx = (x0 + x1) / 2, cy = (y0 + y1) / 2, w = x1 - x0, hh = y1 - y0;
    rect = [cx - hh / 2, cy - w / 2, cx + hh / 2, cy + w / 2]; crop = null; redraw();
  };
  const applyCrop = async () => {
    if (!crop) return toast('Выделите мышью область, которую оставить.', 'info');
    const [cx, cy, cw, ch] = crop.map(Math.round);
    const kx = (rect[2] - rect[0]) / img.width, ky = (rect[3] - rect[1]) / img.height;
    rect = [rect[0] + cx * kx, rect[1] + cy * ky, rect[0] + (cx + cw) * kx, rect[1] + (cy + ch) * ky];
    img = await loadImg(toCanvas(cw, ch, x => x.drawImage(img, cx, cy, cw, ch, 0, 0, cw, ch)).toDataURL('image/png'));
    crop = null; redraw();
  };
  const replace = async () => {
    const p = await host.openDialog({ title: 'Заменить изображение', filters: [{ name: 'Изображения', extensions: ['png', 'jpg', 'jpeg', 'bmp', 'gif', 'webp', 'tif', 'tiff'] }] });
    if (!p.length) return;
    const blob = await (await fetch(host.docUrl(p[0]))).blob();
    img = await loadImg(URL.createObjectURL(blob));
    const [x0, y0, x1] = rect, w = x1 - x0;
    rect = [x0, y0, x1, y0 + w * img.height / img.width]; crop = null; redraw();
  };
  redraw();
  const r = await dialog({ title: 'Изображение', wide: true, ok: 'Применить', body: h('div', { class: 'imgedit' },
    h('div', { class: 'row' }, h('button', { class: 'btn', onclick: () => rotate(-1), html: icon('rotate-l', 16) + '<span>Влево</span>' }), h('button', { class: 'btn', onclick: () => rotate(1), html: icon('rotate-r', 16) + '<span>Вправо</span>' }),
      h('button', { class: 'btn', onclick: applyCrop, html: icon('crop', 16) + '<span>Обрезать по выделению</span>' }), h('button', { class: 'btn', onclick: replace, html: icon('image', 16) + '<span>Заменить файлом…</span>' })),
    h('div', { class: 'imgedit-view' }, view), h('p', { class: 'hint' }, 'Протяните мышью по картинке, чтобы выбрать область для обрезки.')),
    onOk: () => true });
  if (!r) return;
  const out = toCanvas(img.width, img.height, x => x.drawImage(img, 0, 0));
  const px = out.getContext('2d').getImageData(0, 0, out.width, out.height).data;
  let alpha = false; for (let i = 3; i < px.length; i += 4 * 61) if (px[i] < 250) { alpha = true; break; }
  const nd = alpha ? out.toDataURL('image/png') : out.toDataURL('image/jpeg', 0.92);
  const next = e.type === 'imgedit' ? { ...e, data: nd, preview: nd, rect } : { ...e, data: nd, rect };
  ed.replace(uid, next, 'Изображение изменено');
  return next;
}
function loadImg(src) { return new Promise((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = () => rej(new Error('изображение не читается')); i.src = src; }); }

// ====================================================================== очистка сканов
export async function cleanScanDialog(app) {
  const d = app.active; if (!d) return;
  const sel = app.selectedUids();
  const scope = h('select', {}, h('option', { value: 'sel' }, `Выделенные страницы (${sel.length})`), h('option', { value: 'all', selected: sel.length < 2 || null }, `Все страницы (${d.pages.length})`));
  const ds = h('input', { type: 'checkbox', checked: true }), sp = h('input', { type: 'checkbox', checked: true }), cr = h('input', { type: 'checkbox', checked: true });
  const r = await dialog({ title: 'Выпрямить и очистить сканы', ok: 'Очистить', body: h('div', {},
    field('Страницы', scope), h('label', { class: 'check' }, ds, 'Выпрямить перекос'), h('label', { class: 'check' }, sp, 'Убрать пятна и пыль'),
    h('label', { class: 'check' }, cr, 'Обрезать тёмные края и лишние поля (лист станет меньше)'),
    h('p', { class: 'hint' }, 'Страницы заменяются очищенными изображениями; правки на этих страницах сбрасываются. Отменяется одним шагом (Ctrl+Z).')),
    onOk: () => ({ scope: scope.value, deskew: ds.checked, despeckle: sp.checked, crop: cr.checked }) });
  if (!r) return;
  const pages = d.pages.filter(p => p.kind === 'pdf' && (r.scope === 'all' || d.selection.has(p.uid)));
  if (!pages.length) return toast('Нет страниц PDF для очистки.', 'warn');
  let res;
  try {
    res = await withBusy('Очистка сканов', `${pages.length} стр.`, () => host.core('clean_scan', { pages: pages.map(p => ({ src: p.src, index: p.index })), deskew: r.deskew, despeckle: r.despeckle, crop: r.crop }), { cancel: true });
  } catch (e) { return toast(/отменен/i.test(e.message) ? 'Очистка отменена.' : `Не удалось: ${e.message}`, 'error', 7000); }
  const map = new Map(pages.map((p, i) => [p.uid, { ...pageRef(res.path, i, res.sizes[i][0], res.sizes[i][1]), rotate: p.rotate }]));
  d.run(replaceAllCmd(d, d.pages.map(p => map.get(p.uid) || p), `Очистка сканов: ${pages.length} стр.`));
  const sk = res.pages.filter(p => Math.abs(p.skew) > 0.05).length, specks = res.pages.reduce((a, p) => a + p.specks, 0);
  toast(`Готово за ${String(res.seconds).replace('.', ',')} с: выпрямлено ${sk}, убрано точек пыли: ${specks}.`, 'ok', 6000, { label: 'Отменить', run: () => app.undo() });
  return res;
}
