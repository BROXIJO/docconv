// Приложение: вкладки документов, панель инструментов, операции со страницами, горячие клавиши.
import { icon } from './icons.js';
import { Doc, RotateCmd, blankPage, deleteCmd, duplicateCmd, insertCmd, pageRef, separatorPage } from './model.js';
import { Editor, rotMatrix } from './edits.js';
import { forget } from './pdf.js';
import { SearchPanel } from './search.js';
import { ThumbPanel } from './thumbs.js';
import * as tools from './tools.js';
import * as F from './features.js';
import * as CM from './contextmenu.js';
import { setLayerView } from './pdf.js';
import { LayersCmd } from './model.js';
import { $, busy, confirm, dialog, field, fmtSize, h, plural, prompt, toast, withBusy } from './ui.js';
import { Viewer } from './viewer.js';
import { startI18n } from './i18n.js';

const host = window.host;
const OPEN_FILTERS = [
  { name: 'Документы и изображения', extensions: ['pdf', 'docx', 'doc', 'xlsx', 'xls', 'odt', 'ods', 'rtf', 'pptx', 'png', 'jpg', 'jpeg', 'tif', 'tiff', 'bmp', 'gif', 'webp', 'dwg', 'dxf'] },
  { name: 'PDF', extensions: ['pdf'] }, { name: 'AutoCAD', extensions: ['dwg', 'dxf'] }, { name: 'Word', extensions: ['docx', 'doc'] }, { name: 'Excel', extensions: ['xlsx', 'xls'] },
  { name: 'Изображения', extensions: ['png', 'jpg', 'jpeg', 'tif', 'tiff', 'bmp', 'gif', 'webp'] },
];

class App {
  constructor() {
    this.docs = [];
    this.active = null;
    window.__dcDoc = () => this.active?.sourceName || this.active?.title || '';   // имя документа для журнала замечаний
    this.buildShell();
    this.thumbs = new ThumbPanel($('#thumbs-scroll'), this);
    this.viewer = new Viewer($('#viewer'), this);
    this.editor = new Editor(this);
    this.fieldsBySrc = new Map();                      // поля формы исходных файлов: путь → [[поля стр.1], …]
    this.search = new SearchPanel(this);
    this.tools = tools;
    this.layersBySrc = new Map();                      // слои файлов: путь → [{name, on, locked}]
    this.palette = new F.CommandPalette(this);
    this.autosave = new F.AutoSave(this);
    F.applyToolbar();
    this.bindKeys();
    this.bindDrop();
    host.onCoreEvent(ev => { if (ev.event === 'progress') busy.progress(ev.done, ev.total, ev.text); });
    host.onCloseRequest(() => this.requestClose());
    this.applyTheme(localStorage.getItem('theme') || 'light');
    this.refresh();
  }

  // ================================================================ оболочка
  buildShell() {
    const b = (ic, tip, fn, opts = {}) => {
      const el = h('button', { class: `tool ${opts.cls || ''}`, title: tip, 'data-act': opts.act || '', onclick: fn, html: icon(ic, 18) + (opts.label ? `<span>${opts.label}</span>` : '') });
      return el;
    };
    const sep = () => h('span', { class: 'sep' });
    this.tabsEl = h('div', { class: 'tabs', role: 'tablist' });
    const exportMenu = h('div', { class: 'menu' },
      h('button', { onclick: () => this.exportAs('docx'), html: icon('word', 18) + '<span>Word (.docx), фиксированная верстка</span>' }),
      h('button', { onclick: () => this.exportAs('xlsx'), html: icon('excel', 18) + '<span>Excel (.xlsx)</span>' }),
      h('button', { onclick: () => this.exportAs('dwg'), html: icon('cad', 18) + '<span>AutoCAD (.dwg) — каждая страница листом</span>' }),
      h('button', { onclick: () => this.exportAs('dxf'), html: icon('cad', 18) + '<span>AutoCAD DXF (.dxf)</span>' }),
      h('button', { onclick: () => this.saveAs(), html: icon('pdf', 18) + '<span>PDF…</span>' }));
    $('#topbar').append(
      h('div', { class: 'brand', html: icon('logo', 26) }),
      this.tabsEl,
      h('button', { class: 'tab-add', title: 'Открыть (Ctrl+O)', onclick: () => this.openDialog(), html: icon('plus', 16) }),
      h('div', { class: 'spacer' }),
      h('button', { class: 'cmdk-btn', title: 'Найти команду (Ctrl+K)', onclick: () => this.palette.open(), html: icon('search', 15) + '<span>Команды</span><kbd>Ctrl+K</kbd>' }),
      b('settings', 'Параметры (Ctrl+,)', () => F.settingsDialog(this), { act: 'settings' }),
      b('moon', 'Тема (Ctrl+Shift+L)', () => this.toggleTheme(), { act: 'theme' }),
      b('print', 'Печать (Ctrl+P)', () => this.print(), { act: 'doc' }),
      h('button', { class: 'btn', 'data-need': 'doc', onclick: () => this.save(), html: icon('save', 16) + '<span>Сохранить</span>', title: 'Сохранить PDF (Ctrl+S)' }),
      h('div', { class: 'dropdown' }, h('button', { class: 'btn primary', 'data-need': 'doc', onclick: e => e.currentTarget.parentElement.classList.toggle('open'), html: icon('download', 16) + '<span>Экспорт</span>' + icon('chevron-down', 14) }), exportMenu));
    document.addEventListener('click', e => { if (!e.target.closest('.dropdown')) document.querySelectorAll('.dropdown.open').forEach(d => d.classList.remove('open')); });
    $('#toolbar').append(
      b('open', 'Открыть (Ctrl+O)', () => this.openDialog(), { label: 'Открыть' }),
      b('merge', 'Объединить файлы (Ctrl+Shift+I): в открытый документ или сразу несколько файлов в новый', () => this.addFilesDialog(), { label: 'Объединить' }),
      sep(),
      b('undo', 'Отменить (Ctrl+Z)', () => this.undo(), { act: 'undo' }),
      b('redo', 'Повторить (Ctrl+Y)', () => this.redo(), { act: 'redo' }),
      sep(),
      b('rotate-l', 'Повернуть против часовой (Ctrl+Shift+−)', () => this.rotate(-90), { act: 'sel' }),
      b('rotate-r', 'Повернуть по часовой (Ctrl+Shift++)', () => this.rotate(90), { act: 'sel' }),
      b('copy', 'Дублировать (Ctrl+D)', () => this.duplicate(), { act: 'sel' }),
      b('trash', 'Удалить страницы (Delete)', () => this.remove(), { act: 'sel' }),
      sep(),
      b('page-plus', 'Пустая страница после выделенной (Ctrl+Shift+N)', () => this.insertBlank(), { act: 'doc' }),
      b('divider', 'Разделитель раздела', () => this.insertSeparator(), { act: 'doc' }),
      b('toc', 'Страница «Содержание» по закладкам', () => this.insertToc(), { act: 'doc' }),
      sep(),
      b('extract', 'Извлечь выделенные страницы в файл', () => this.extract(), { label: 'Извлечь', act: 'sel' }),
      b('split', 'Разбить документ на файлы', () => this.splitDialog(), { label: 'Разбить', act: 'doc' }),
      sep(),
      b('certificate', 'Цифровая подпись сертификатом (.pfx / .p12)', () => this.signDigital(), { label: 'Подписать', act: 'doc' }),
      h('span', { class: 'sig-chip', id: 'sig-chip', onclick: () => this.showSignatures() }),
      sep(),
      b('search', 'Найти и заменить (Ctrl+F)', () => this.search.open(), { act: 'doc', label: 'Найти' }),
      // панель прокручивается по горизонтали (и обрезает вложенное) — меню ставится поверх окна
      h('div', { class: 'dropdown' }, h('button', { class: 'tool', title: 'Инструменты', onclick: e => {
        const dd = e.currentTarget.parentElement, r = e.currentTarget.getBoundingClientRect(), m = dd.querySelector('.menu');
        m.style.left = `${Math.min(r.left, innerWidth - 340)}px`; m.style.top = `${r.bottom + 6}px`;
        dd.classList.toggle('open');
      },
        html: icon('tools', 18) + '<span>Инструменты</span>' + icon('chevron-down', 14) }), this.toolsMenu()),
      h('span', { class: 'doc-chip', id: 'doc-chip' }),
      h('button', { class: 'layers-chip', id: 'layers-chip', title: 'Слои документа', onclick: () => F.layersPanel(this) }),
      h('div', { class: 'spacer' }),
      h('div', { class: 'dropdown' }, h('button', { class: 'tool', title: 'Вид', 'data-act': 'doc', onclick: e => {
        const dd = e.currentTarget.parentElement, r = e.currentTarget.getBoundingClientRect(), m = dd.querySelector('.menu');
        m.style.left = `${Math.min(r.left, innerWidth - 340)}px`; m.style.top = `${r.bottom + 6}px`; dd.classList.toggle('open');
      }, html: icon('eye', 18) + '<span>Вид</span>' + icon('chevron-down', 14) }), this.viewMenu()),
      b('zoom-out', 'Уменьшить (Ctrl+−)', () => this.viewer.zoomBy(1 / 1.2), { act: 'doc' }),
      h('button', { class: 'tool zoom-label', id: 'zoom-label', title: 'Натуральный размер (Ctrl+0)', onclick: () => this.viewer.setZoom(1), 'data-act': 'doc' }, '100 %'),
      b('zoom-in', 'Увеличить (Ctrl+=)', () => this.viewer.zoomBy(1.2), { act: 'doc' }),
      b('fit', 'По ширине (Ctrl+1)', () => this.viewer.fitWidth(), { act: 'doc' }));
    // стартовый экран
    $('#welcome').append(
      h('div', { class: 'welcome-card' },
        h('h1', {}, 'DocConv Studio'),
        h('p', { class: 'muted' }, 'PDF, Word, Excel и изображения — это страницы: перетаскивайте, объединяйте, разбивайте. Экспорт в DOCX/XLSX с сохранением верстки.'),
        h('div', { class: 'dropzone', id: 'dropzone' },
          h('div', { class: 'badge', html: icon('upload', 30) }),
          h('h2', {}, 'Перетащите файлы сюда'),
          h('p', { class: 'muted' }, 'PDF, DOCX, XLSX, PNG, JPG, TIFF — несколько файлов откроются вкладками'),
          h('div', { class: 'welcome-actions' },
            h('button', { class: 'btn primary big', onclick: () => this.openDialog(), html: icon('open', 18) + '<span>Выбрать файлы</span>' }),
            h('button', { class: 'btn big', onclick: () => this.mergeFilesDialog(), html: icon('merge', 18) + '<span>Объединить файлы…</span>' })),
          h('span', { class: 'hint' }, 'Ctrl+O — открыть · Ctrl+Shift+I — объединить несколько файлов в один PDF'))));
  }

  toolsMenu() {
    const it = (ic, text, fn, need = 'doc', hot = '') => h('button', { 'data-need': need === 'doc' ? 'doc' : null, onclick: () => { document.querySelectorAll('.dropdown.open').forEach(x => x.classList.remove('open')); fn(); },
      html: icon(ic, 18) + `<span>${text}</span>` + (hot ? `<kbd>${hot}</kbd>` : '') });
    return h('div', { class: 'menu tools-menu' },
      it('replace', 'Найти и заменить', () => this.search.open(true), 'doc', 'Ctrl+H'),
      it('ocr', 'Распознать текст сканов (OCR)', () => this.recognize(this.selectedUids().length > 1 ? this.selectedUids() : null)),
      it('field', 'Найти поля формы на странице', () => this.detectFields()),
      it('redact', 'Скрыть персональные данные…', () => { this.search.open(); this.search.menu.parentElement.classList.add('open'); }),
      h('div', { class: 'menu-sep' }),
      it('stamp', 'Водяной знак, колонтитулы, номера…', () => tools.marksDialog(this)),
      it('compare', 'Сравнить версии…', () => tools.compareDialog(this)),
      it('compress', 'Уменьшить размер файла…', () => tools.optimizeDialog(this)),
      h('div', { class: 'menu-sep' }),
      it('batch', 'Пакетная обработка файлов…', () => tools.batchDialog(this), 'none'));
  }
  viewMenu() {
    const it = (ic, text, fn, hot = '') => h('button', { onclick: () => { document.querySelectorAll('.dropdown.open').forEach(x => x.classList.remove('open')); fn(); },
      html: icon(ic, 18) + `<span>${text}</span>` + (hot ? `<kbd>${hot}</kbd>` : '') });
    return h('div', { class: 'menu tools-menu' },
      it('twopage', 'Две страницы рядом', () => F.modes.spread(this), 'Ctrl+Shift+2'),
      it('reading', 'Режим чтения', () => F.modes.reading(this), 'Ctrl+Shift+H'),
      it('present', 'Презентация', () => F.modes.present(this), 'Ctrl+L'),
      it('focus', 'Режим «фокус»', () => F.modes.focus(this), 'Ctrl+Shift+F'),
      it('magnifier', 'Лупа', () => F.modes.magnifier(this), 'Z'),
      it('sparkle', 'Подсветить изменения', () => F.modes.changes(this)),
      h('div', { class: 'menu-sep' }),
      it('note', 'Комментарии и обсуждения', () => F.commentsPanel(this), 'Ctrl+Shift+C'),
      it('layers', 'Слои', () => F.layersPanel(this)),
      it('speaker', 'Читать страницу вслух', () => F.speech.toggle(this), 'Ctrl+Shift+Y'),
      it('mic', 'Диктовка текста', () => F.dictation(this)),
      h('div', { class: 'menu-sep' }),
      it('info', 'Сочетания клавиш', () => F.helpDialog(this), 'F1'));
  }
  editImage() { return F.editImage(this); }
  contextPage(uid, x, y) { return CM.pageMenu(this, uid, x, y); }
  contextObject(uid, id, x, y) { return CM.objectMenu(this, uid, id, x, y); }
  contextViewer(uid, pt, x, y) { return CM.viewerMenu(this, uid, pt, x, y); }
  /** Масштаб листа по надписи в штампе текущей страницы. */
  async detectScale() {
    const page = this.active?.pages.find(p => p.uid === this.viewer.currentUid);
    if (page?.kind !== 'pdf') return;
    const r = await host.core('detect_scale', { src: page.src, index: page.index });
    if (!r.scale) return toast('Масштаб на листе не найден — введите его вручную.', 'warn');
    this.editor.setScale(r.scale);
    toast(`Масштаб по штампу: ${r.text}${r.confident ? '' : ' (проверьте)'}`, 'ok');
    return r;
  }
  // ---- слои
  async loadLayers(path) {
    if (!path || this.layersBySrc.has(path)) return;
    this.layersBySrc.set(path, []);
    try { const r = await host.core('layers', { path }); this.layersBySrc.set(path, r.layers); if (r.layers.length) this.refresh(); } catch {}
  }
  layerDefs(d) {
    const out = new Map();
    for (const s of new Set(d.pages.map(p => p.src).filter(Boolean))) for (const l of this.layersBySrc.get(s) || []) if (!out.has(l.name)) out.set(l.name, l);
    return [...out.values()];
  }
  applyLayers(d, highlight = null) {
    const st = d.layers ? Object.fromEntries(Object.entries(d.layers).map(([k, v]) => [k, v.on])) : null;
    for (const s of new Set(d.pages.map(p => p.src).filter(Boolean))) if ((this.layersBySrc.get(s) || []).length) setLayerView(s, st, highlight);
    for (const n of this.viewer.nodes.values()) n._key = null;
    for (const c of this.thumbs.cells.values()) c._key = null;
    this.viewer.render(); this.thumbs.render();
  }
  /** Документ из снимка автосохранения (после сбоя). */
  restoreDoc(s) {
    const doc = new Doc({ title: s.title, path: s.path });
    doc.sourceName = s.sourceName; doc.pages = s.pages; doc.toc = s.toc || []; doc.marks = s.marks || null; doc.layers = s.layers || null; doc.scale = s.scale || 1;
    doc.selection = new Set(doc.pages.length ? [doc.pages[0].uid] : []);
    doc.history.counter = 1;                            // есть несохранённые изменения
    this.addDoc(doc);
    for (const p of new Set(doc.pages.map(x => x.src).filter(Boolean))) { this.loadFields(p, false); this.loadLayers(p); }
    if (doc.layers) this.applyLayers(doc);
    return doc;
  }
  recognize(uids) { return tools.recognize(this, uids); }
  detectFields(uids) { return tools.detectFields(this, uids); }
  confirmRedact(text) { return confirm('Сокрытие данных', text, 'Пометить', 'Отмена'); }
  fieldsOf(page) { return this.fieldsBySrc.get(page.src)?.[page.index]; }
  /** Поля формы файла (AcroForm) — для заполнения на странице. */
  async loadFields(path, announce = true) {
    if (!path || this.fieldsBySrc.has(path)) return;
    this.fieldsBySrc.set(path, null);
    try {
      const r = await host.core('form_fields', { path });
      if (!r.count) return;
      this.fieldsBySrc.set(path, r.pages);
      this.editor.fieldsRev++;
      this.viewer.refreshOverlays();
      const fillable = r.pages.flat().filter(f => f.type !== 'signature' && !f.readonly).length;
      if (announce && fillable) toast(`В документе ${fillable} ${plural(fillable, 'поле', 'поля', 'полей')} формы — заполняйте прямо на странице. Значения сохранятся в PDF.`, 'info', 6000);
    } catch (e) { console.warn('form_fields', e.message); }
  }

  // ================================================================ вкладки
  renderTabs() {
    this.tabsEl.replaceChildren(...this.docs.map(d => {
      const t = h('div', { class: `tab ${d === this.active ? 'active' : ''}`, role: 'tab', 'data-id': d.id, title: d.path || d.title,
        onclick: e => { if (!e.target.closest('.tab-x')) this.activate(d); },
        onauxclick: e => { if (e.button === 1) this.closeDoc(d); }, oncontextmenu: e => { e.preventDefault(); CM.tabMenu(this, d, e.clientX, e.clientY); } },
        h('span', { class: 'tab-ic', html: icon('file', 15) }),
        h('span', { class: 'tab-title' }, d.title),
        d.history.dirty ? h('span', { class: 'dot', title: 'Есть несохранённые изменения' }) : null,
        h('button', { class: 'tab-x', title: 'Закрыть (Ctrl+W)', html: icon('x', 13), onclick: () => this.closeDoc(d) }));
      return t;
    }));
  }
  activate(doc) {
    if (!doc || doc === this.active) return;
    this.editor?.finishText();
    this.editor?.select(null);
    this.active = doc;
    this.thumbs.setDoc(doc);
    this.viewer.setDoc(doc);
    if (this.search?.isOpen) this.search.run(); else this.search?.clear();
    this.refresh();
  }
  addDoc(doc) {
    this.docs.push(doc);
    doc.on(cmd => {
      if (doc === this.active && this.editor.sel && !this.editor.editOf()) { this.editor.sel = null; this.editor.syncProps(); }   // правка исчезла (отмена)
      else if (doc === this.active) this.editor.syncProps();
      this.viewer.doc === doc && this.viewer.layout();
      this.thumbs.doc === doc && this.thumbs.render();
      this.refresh();
      if (cmd && cmd.label && cmd.toast !== false && doc === this.active) this.status(cmd.label);
      if (cmd instanceof LayersCmd) this.applyLayers(doc, this.layerHighlight);
      if (doc === this.active) this.commentsEl?._draw();
    });
    this.activate(doc);
  }
  async closeDoc(doc) {
    if (doc.history.dirty) {
      const r = await dialog({ title: 'Несохранённые изменения', body: h('p', {}, `Сохранить изменения в «${doc.title}»?`), ok: 'Сохранить', cancel: 'Не сохранять' });
      if (r) { if (!await this.save(doc)) return; }
    }
    const i = this.docs.indexOf(doc);
    this.docs.splice(i, 1);
    this.autosave.forget(doc);
    // активный документ не обнуляется до переключения: иначе обновление интерфейса на миг прячет
    // просмотр, и подгонка по ширине считает ширину окна нулевой (масштаб 10 %)
    if (this.active === doc && this.docs.length) this.activate(this.docs[Math.min(i, this.docs.length - 1)]);
    if (!this.docs.length) { this.active = null; this.thumbs.setDoc(null); this.viewer.setDoc(null); this.search.clear(); }
    this.refresh();
  }

  // ================================================================ состояние кнопок и строка состояния
  refresh() {
    const d = this.active;
    document.body.classList.toggle('has-doc', !!d);
    const sel = d ? d.selection.size : 0;
    for (const el of document.querySelectorAll('[data-act]')) {
      const a = el.dataset.act;
      el.disabled = a === 'doc' ? !d : a === 'sel' ? !sel : a === 'undo' ? !d?.history.canUndo : a === 'redo' ? !d?.history.canRedo : false;
    }
    for (const el of document.querySelectorAll('[data-need="doc"]')) el.disabled = !d;
    this.renderTabs();
    $('#st-pages').textContent = d ? `${d.pages.length} ${plural(d.pages.length, 'страница', 'страницы', 'страниц')}` : '';
    $('#st-sel').textContent = sel ? `выделено: ${sel}` : '';
    $('#st-hist').textContent = d ? `шагов отмены: ${d.history.undoStack.length}/${d.history.limit}` : '';
    document.title = d ? `${d.title}${d.history.dirty ? ' •' : ''} — DocConv Studio` : 'DocConv Studio';
    $('#doc-count').textContent = d ? d.pages.length : '';
    const chip = $('#sig-chip'), sg = d?.signatures;
    if (chip) {
      chip.className = `sig-chip ${sg?.length ? (sg.every(x => x.intact) && !d.history.dirty ? 'ok' : 'bad') : ''}`;
      chip.innerHTML = sg?.length ? icon('lock', 14) + `<span>${sg.every(x => x.intact) ? (d.history.dirty ? 'Подпись слетит при сохранении' : `Подписано (${sg.length})`) : 'Подпись нарушена'}</span>` : '';
      chip.title = sg?.length ? 'Цифровые подписи документа — подробнее' : '';
    }
    const lc = $('#layers-chip');
    if (lc) {
      const n = d ? this.layerDefs(d).length : 0;
      lc.innerHTML = n ? icon('layers', 15) + `<span>Слои: ${n}</span>` : '';
      lc.style.display = n ? '' : 'none';
    }
    const dc = $('#doc-chip');
    if (dc) {
      const st = d ? tools.docStats(d) : { redact: 0 };
      const parts = [];
      if (st.redact) parts.push(icon('redact', 14) + `<span>К сокрытию: ${st.redact}</span>`);
      if (d?.marks) parts.push(icon('stamp', 14) + '<span>Оформление</span>');
      dc.innerHTML = parts.join('');
      dc.className = `doc-chip ${st.redact ? 'warn' : ''}`;
      dc.title = st.redact ? 'Помеченное будет удалено из файла при сохранении' : d?.marks ? 'Водяной знак и колонтитулы — изменить' : '';
      dc.onclick = () => { if (d?.marks && !st.redact) tools.marksDialog(this); };
    }
  }
  status(text) { $('#st-msg').textContent = text; clearTimeout(this._st); this._st = setTimeout(() => { $('#st-msg').textContent = ''; }, 4000); }
  onCurrentPage(i, uid) {
    $('#st-cur').textContent = this.active ? `стр. ${i + 1} из ${this.active.pages.length}` : '';
    this.thumbs.render();
  }
  onZoom(z) { const l = $('#zoom-label'); if (l) l.textContent = `${Math.round(z * 100)} %`; }

  // ================================================================ выделение
  select(doc, uids, focus, opts = {}) {
    doc.selection = new Set(uids);
    if (focus && !opts.fromViewer) this.thumbs.scrollToUid(focus);
    if (focus && opts.fromViewer) this.thumbs.scrollToUid(focus);
    this.thumbs.render(); this.viewer.render(); this.refresh();
  }
  toggleSelect(doc, uid) {
    doc.selection.has(uid) ? doc.selection.delete(uid) : doc.selection.add(uid);
    this.thumbs.render(); this.viewer.render(); this.refresh();
  }
  selectRange(doc, a, b) {
    const i = doc.indexOf(a), j = doc.indexOf(b);
    const [s, e] = i < j ? [i, j] : [j, i];
    this.select(doc, doc.pages.slice(s, e + 1).map(p => p.uid), b);
  }
  selectedUids() { const d = this.active; return d ? d.pages.filter(p => d.selection.has(p.uid)).map(p => p.uid) : []; }
  insertIndex() {
    const d = this.active;
    const sel = this.selectedUids();
    if (sel.length) return d.indexOf(sel[sel.length - 1]) + 1;
    const cur = this.viewer.currentUid ? d.indexOf(this.viewer.currentUid) : -1;
    return cur >= 0 ? cur + 1 : d.pages.length;
  }

  // ================================================================ открытие и импорт
  async openDialog() {
    const paths = await host.openDialog({ title: 'Открыть', filters: OPEN_FILTERS });
    if (paths.length) await this.openPaths(paths);
  }
  async importPages(path) {
    const r = await host.core('import', { path });
    const pages = r.sizes.map((s, i) => pageRef(r.path, i, s[0], s[1]));
    return { r, pages };
  }
  async openPaths(paths) {
    const opened = [];
    await withBusy('Открытие', paths.length > 1 ? `${paths.length} файлов` : paths[0].split(/[\\/]/).pop(), async () => {
      for (const p of paths) {
        try {
          const { r, pages } = await this.importPages(p);
          const name = p.split(/[\\/]/).pop();
          const doc = new Doc({ title: name.replace(/\.[^.]+$/, ''), path: r.converted ? null : p });
          doc.sourceName = name;
          doc.pages = pages;
          doc.toc = (r.toc || []).filter(e => pages[e[2]]).map(([level, title, idx]) => ({ level, title, uid: pages[idx].uid }));
          if (pages.length) doc.selection = new Set([pages[0].uid]);
          this.addDoc(doc);
          opened.push(doc);
          if (r.sigflags > 0) this.checkSignatures(doc, p);
          if (!r.converted) { this.loadFields(r.path); this.loadLayers(r.path); }
          if (r.converted) toast(`«${name}» открыт как страницы (преобразован в PDF). Сохранение — в новый PDF.`, 'info', 5000);
        } catch (e) {
          if (/ODA File Converter/.test(e.message)) this.ensureOda(true);
          else toast(`Не удалось открыть «${p.split(/[\\/]/).pop()}»: ${e.message}`, 'error', 7000);
        }
      }
    });
    return opened;
  }
  /** Печать: страницы со всеми правками (без объектов «не печатать») — в системное окно печати Windows. */
  async print(uids = null) {
    const d = this.active; if (!d) return;
    const list = uids ? d.pages.filter(p => uids.includes(p.uid)) : d.pages;
    if (!list.length) return;
    let job;
    try {
      job = await withBusy('Подготовка к печати', `${list.length} ${plural(list.length, 'страница', 'страницы', 'страниц')}`,
        () => host.core('print_pages', { pages: d.spec(list), dpi: list.length > 300 ? 150 : 200, marks: d.marks || null }), { cancel: true });
    } catch (e) { if (!e.cancelled) toast(`Не удалось подготовить печать: ${e.message}`, 'error', 7000); return; }
    if (!job) return;
    const r = await host.printPages({ dir: job.dir, pages: job.pages, title: d.title, toPdf: this.testHooks?.printToPdf || null });
    this.lastPrint = r;
    if (r.ok) this.status(r.pdf ? `Печать: ${r.pdf}` : `Отправлено на печать: ${list.length} ${plural(list.length, 'страница', 'страницы', 'страниц')}`);
    else if (r.reason && !/cancel/i.test(r.reason)) toast(`Печать не выполнена: ${r.reason}`, 'error', 6000);
  }
  /** Объединение сразу нескольких файлов в новый документ (без открытого документа): выбор, порядок, сборка. */
  async mergeFilesDialog(initial = null) {
    let files = initial || this.testHooks?.openFiles || await host.openDialog({ title: 'Объединить файлы', filters: OPEN_FILTERS });
    if (!files.length) return null;
    const list = h('div', { class: 'merge-list' });
    const name = p => p.split(/[\\/]/).pop();
    const draw = () => list.replaceChildren(...files.map((p, i) => h('div', { class: 'merge-row' },
      h('span', { class: 'merge-n' }, String(i + 1)), h('span', { class: 'merge-name', title: p, translate: 'no' }, name(p)),
      h('button', { class: 'icon-btn', title: 'Выше', disabled: i === 0 || null, html: icon('chevron-up', 15), onclick: () => { [files[i - 1], files[i]] = [files[i], files[i - 1]]; draw(); } }),
      h('button', { class: 'icon-btn', title: 'Ниже', disabled: i === files.length - 1 || null, html: icon('chevron-down', 15), onclick: () => { [files[i + 1], files[i]] = [files[i], files[i + 1]]; draw(); } }),
      h('button', { class: 'icon-btn', title: 'Убрать из списка', html: icon('x', 15), onclick: () => { files.splice(i, 1); draw(); } }))));
    draw();
    const more = h('button', { class: 'btn', onclick: async () => { const p = await host.openDialog({ title: 'Объединить файлы', filters: OPEN_FILTERS }); files.push(...p.filter(x => !files.includes(x))); draw(); } }, 'Добавить файлы…');
    const sortBtn = h('button', { class: 'btn', onclick: () => { files.sort((a, b) => name(a).localeCompare(name(b), undefined, { numeric: true })); draw(); } }, 'По имени');
    const ok = this.testHooks?.mergeOk ? true : await dialog({ title: 'Объединить файлы в один документ', wide: true, ok: 'Объединить',
      body: h('div', {}, h('p', { class: 'hint' }, 'Порядок файлов — порядок страниц в документе. Названия файлов станут закладками.'), list, h('div', { class: 'row' }, more, sortBtn)),
      onOk: () => files.length ? true : (toast('Выберите файлы.', 'warn'), false) });
    if (!ok || !files.length) return null;
    const doc = new Doc({ title: 'Объединённый документ', path: null });
    doc.pages = [];
    const toc = [];
    await withBusy('Объединение', `${files.length} ${plural(files.length, 'файл', 'файла', 'файлов')}`, async () => {
      for (const p of files) {
        try {
          const { r, pages } = await this.importPages(p);
          if (!pages.length) continue;
          doc.pages.push(...pages);
          toc.push({ level: 1, title: name(p).replace(/\.[^.]+$/, ''), uid: pages[0].uid });
          for (const [level, title, idx] of r.toc || []) if (pages[idx]) toc.push({ level: level + 1, title, uid: pages[idx].uid });
          if (!r.converted) { this.loadFields(r.path, false); this.loadLayers(r.path); }
        } catch (e) { toast(`«${name(p)}»: ${e.message}`, 'error', 7000); }
      }
    });
    if (!doc.pages.length) return null;
    doc.toc = toc;
    doc.selection = new Set([doc.pages[0].uid]);
    doc.history.cleanAt = -1;                          // новый документ ещё не сохранён
    this.addDoc(doc);
    toast(`Объединено: ${doc.pages.length} ${plural(doc.pages.length, 'страница', 'страницы', 'страниц')} из ${files.length} ${plural(files.length, 'файла', 'файлов', 'файлов')}. Сохраните документ (Ctrl+S).`, 'ok', 6000);
    return doc;
  }
  async addFilesDialog() {
    if (!this.active) return this.mergeFilesDialog();
    const paths = await host.openDialog({ title: 'Добавить файлы в документ', filters: OPEN_FILTERS });
    if (paths.length) await this.importInto(this.active, paths, this.insertIndex());
  }
  /** Объединение: страницы файлов вставляются в документ одним шагом истории. */
  async importInto(doc, paths, index) {
    const all = [], tocAdd = [];
    await withBusy('Объединение', `${paths.length} ${plural(paths.length, 'файл', 'файла', 'файлов')}`, async () => {
      for (const p of paths) {
        try {
          const { r, pages } = await this.importPages(p);
          all.push(...pages);
          if (!r.converted) { this.loadFields(r.path, false); this.loadLayers(r.path); }
          tocAdd.push({ level: 1, title: p.split(/[\\/]/).pop().replace(/\.[^.]+$/, ''), uid: pages[0]?.uid });
          for (const [level, title, idx] of r.toc || []) if (pages[idx]) tocAdd.push({ level: level + 1, title, uid: pages[idx].uid });
        } catch (e) { toast(`«${p.split(/[\\/]/).pop()}»: ${e.message}`, 'error', 7000); }
      }
    });
    if (!all.length) return;
    doc.toc.push(...tocAdd.filter(t => t.uid));
    doc.run(insertCmd(doc, index, all, `Объединение: +${all.length} ${plural(all.length, 'страница', 'страницы', 'страниц')}`));
    this.activate(doc);
    toast(`Добавлено ${all.length} ${plural(all.length, 'страница', 'страницы', 'страниц')} из ${paths.length} ${plural(paths.length, 'файла', 'файлов', 'файлов')}`, 'ok');
    this.thumbs.scrollToUid(all[0].uid);
  }
  bindDrop() {
    const zone = $('#dropzone');
    window.addEventListener('dragover', e => {
      if (![...e.dataTransfer.types].includes('Files')) return;
      e.preventDefault(); document.body.classList.add('drop-hot'); zone?.classList.add('hot');
    });
    window.addEventListener('dragleave', e => { if (!e.relatedTarget) { document.body.classList.remove('drop-hot'); zone?.classList.remove('hot'); } });
    window.addEventListener('drop', e => {
      e.preventDefault(); document.body.classList.remove('drop-hot'); zone?.classList.remove('hot');
      const paths = [...e.dataTransfer.files].map(f => host.pathFor(f)).filter(Boolean);
      if (paths.length) this.openPaths(paths);                      // вне панели миниатюр — новыми вкладками
    });
  }

  // ================================================================ перенос страниц между документами
  dragOverTabs(x, y, panel) {
    const el = document.elementFromPoint(x, y)?.closest('.tab');    for (const t of this.tabsEl.children) t.classList.toggle('drop-hover', t === el);
    const doc = el && this.docs.find(d => d.id === el.dataset.id);
    if (!doc || doc === panel.doc) { clearTimeout(this._tabT); this._tabDoc = null; return; }
    if (this._tabDoc !== doc) {
      this._tabDoc = doc;
      clearTimeout(this._tabT);
      this._tabT = setTimeout(() => {                               // задержали над вкладкой — открываем её
        if (!panel.drag) return;
        panel.drag.targetDoc = doc;
        panel.drag.slot = doc.pages.length;
        this.activate(doc);
        this.status(`Отпустите страницы в нужном месте документа «${doc.title}»`);
      }, 450);
    }
  }
  dragEnded() { clearTimeout(this._tabT); this._tabDoc = null; for (const t of this.tabsEl.children) t.classList.remove('drop-hover'); }

  // ================================================================ команды со страницами
  undo() { this.editor.finishText(); const c = this.active?.history.undo(); if (c) { this.status(`Отменено: ${c.label}`); F.sound('undo'); } else if (this.active) this.status('Нечего отменять'); }
  redo() { this.editor.finishText(); const c = this.active?.history.redo(); if (c) { this.status(`Повторено: ${c.label}`); F.sound('undo'); } else if (this.active) this.status('Нечего повторять'); }
  rotate(delta) { const u = this.selectedUids(); if (u.length) this.active.run(new RotateCmd(this.active, u, delta)); }
  duplicate() { const u = this.selectedUids(); if (u.length) this.active.run(duplicateCmd(this.active, u)); }
  remove() {
    const d = this.active, u = this.selectedUids();
    if (!u.length) return;
    if (u.length === d.pages.length) return toast('Нельзя удалить все страницы документа.', 'warn');
    const next = d.pages[Math.min(d.indexOf(u[u.length - 1]) + 1, d.pages.length - 1)];
    d.run(deleteCmd(d, u));
    if (next && !u.includes(next.uid)) this.select(d, [next.uid], next.uid);
    toast(`Удалено ${u.length} ${plural(u.length, 'страница', 'страницы', 'страниц')}`, 'info', 4000, { label: 'Вернуть', run: () => this.undo() });
  }
  async insertBlank() {
    const d = this.active;
    const ref = d.pages[Math.max(0, this.insertIndex() - 1)];
    const sel = h('select', {},
      h('option', { value: 'same' }, `Как соседняя (${Math.round(ref.w / 72 * 25.4)}×${Math.round(ref.h / 72 * 25.4)} мм)`),
      h('option', { value: 'a4' }, 'A4 книжная'), h('option', { value: 'a4l' }, 'A4 альбомная'),
      h('option', { value: 'a3l' }, 'A3 альбомная'));
    const cnt = h('input', { type: 'number', min: 1, max: 500, value: 1 });
    const r = await dialog({ title: 'Пустая страница', body: h('div', {}, field('Размер', sel), field('Количество', cnt)), ok: 'Вставить',
      onOk: () => ({ size: sel.value, n: Math.max(1, Math.min(500, +cnt.value || 1)) }) });
    if (!r) return;
    const sz = { same: [ref.w, ref.h], a4: [595.28, 841.89], a4l: [841.89, 595.28], a3l: [1190.55, 841.89] }[r.size];
    const pages = Array.from({ length: r.n }, () => blankPage(...sz));
    d.run(insertCmd(d, this.insertIndex(), pages, r.n > 1 ? `Пустые страницы: ${r.n}` : 'Пустая страница'));
  }
  async insertSeparator() {
    const d = this.active;
    const title = await prompt('Разделитель раздела', 'Название раздела', `Раздел ${d.toc.filter(t => t.level === 1).length + 1}`);
    if (!title) return;
    const sel = this.selectedUids();
    const at = sel.length ? d.indexOf(sel[0]) : this.insertIndex();
    const ref = d.pages[Math.max(0, Math.min(at, d.pages.length - 1))];
    const pg = separatorPage(title, ref?.w, ref?.h);
    d.toc.push({ level: 1, title, uid: pg.uid });
    d.run(insertCmd(d, at, [pg], `Разделитель «${title}»`));
  }
  tocSpec(doc, pages = doc.pages) {
    const idx = new Map(pages.map((p, i) => [p.uid, i]));
    return doc.toc.filter(t => idx.has(t.uid)).map(t => [t.level, t.title, idx.get(t.uid)]).sort((a, b) => a[2] - b[2]);
  }
  async insertToc() {
    const d = this.active;
    const body = d.pages.filter(p => !p.tocPage);
    const toc = this.tocSpec(d, body);
    if (!toc.length) return toast('В документе нет закладок. Добавьте разделители или объедините файлы — их названия станут закладками.', 'warn', 6000);
    const r = await withBusy('Содержание', 'Создание страницы по закладкам', () => host.core('toc_pages', { toc, width: body[0].w, height: body[0].h }));
    const pages = r.sizes.map((s, i) => pageRef(r.path, i, s[0], s[1], { tocPage: true }));
    d.run(insertCmd(d, 0, pages, 'Страница «Содержание»'));
    toast('Содержание добавлено. Ссылки на разделы расставятся при сохранении.', 'ok');
  }

  // ================================================================ сохранение, извлечение, разбиение, экспорт
  savePlan(doc, pages = doc.pages) {
    const hasToc = pages.some(p => p.tocPage);
    const body = hasToc ? pages.filter(p => !p.tocPage) : pages;
    return { pages: doc.spec(body), toc: this.tocSpec(doc, body), toc_page: hasToc, marks: doc.marks || null, title: doc.title, layers: doc.layers || null };
  }
  async save(doc = this.active) {
    if (!doc) return false;
    if (!doc.path) return this.saveAs(doc);
    return this.writePdf(doc, doc.path);
  }
  async saveAs(doc = this.active) {
    if (!doc) return false;
    const p = await host.saveDialog({ title: 'Сохранить PDF', defaultPath: (doc.path || doc.title) .replace(/\.[^.\\/]+$/, '') + '.pdf', filters: [{ name: 'PDF', extensions: ['pdf'] }] });
    if (!p) return false;
    return this.writePdf(doc, p);
  }
  async writePdf(doc, path) {
    this.editor.finishText();
    if (doc.signatures?.length && !await confirm('Цифровые подписи', 'Документ подписан. При сохранении файл собирается заново, и цифровые подписи перестанут действовать. Сохранить всё равно?', 'Сохранить', 'Отмена')) return false;
    const rd = this.testHooks?.redact || await tools.confirmRedactSave(doc);
    if (!rd.ok) return false;
    try {
      const r = await withBusy('Сохранение', path.split(/[\\/]/).pop(), () => host.core('assemble', { ...this.savePlan(doc), out: path, sanitize: rd.sanitize }));
      if (r.remap && Object.keys(r.remap).length) this.remapSources(r.remap);
      doc.path = path;
      doc.title = path.split(/[\\/]/).pop().replace(/\.pdf$/i, '');
      doc.signatures = null;
      doc.history.markClean();
      this.autosave.forget(doc);
      F.sound('ok');
      this.lastSave = r;
      if (r.redaction) {
        const rr = r.redaction;
        if (rr.ok) toast(`Сохранено. Сокрытие проверено: под ${rr.areas} ${plural(rr.areas, 'областью', 'областями', 'областями')} в файле ничего не осталось (удалено знаков: ${rr.chars}).`, 'ok', 8000);
        else toast(`Внимание: проверка сокрытия нашла остатки (${rr.leaks.map(l => `стр. ${l.page + 1}: ${l.kind}`).join(', ')}). Не передавайте файл, пока не исправите.`, 'error', 12000);
        await this.reloadFrom(doc, path);                // показать файл таким, каким он записан
      } else toast(`Сохранено: ${r.pages} ${plural(r.pages, 'страница', 'страницы', 'страниц')}, ${fmtSize(r.size)} за ${(r.seconds).toFixed(1).replace('.', ',')} с`, 'ok');
      this.refresh();
      return true;
    } catch (e) { toast(`Не удалось сохранить: ${e.message}`, 'error', 8000); return false; }
  }
  /** Заменить страницы документа страницами сохранённого файла (после сокрытия: в памяти не остаётся
   *  ни исходного содержимого, ни истории отмены, из которой его можно вернуть). */
  async reloadFrom(doc, path) {
    forget(path);
    const { r, pages } = await this.importPages(path);
    doc.pages = pages;
    doc.toc = (r.toc || []).filter(e => pages[e[2]]).map(([level, title, idx]) => ({ level, title, uid: pages[idx].uid }));
    doc.marks = null;
    doc.selection = new Set(pages.length ? [pages[0].uid] : []);
    const hst = doc.history; hst.undoStack = []; hst.redoStack = []; hst.counter = 0; hst.cleanAt = 0;
    this.fieldsBySrc.delete(path); this.loadFields(path, false);
    this.editor.objects.clear(); this.editor.select(null);
    hst.emit(null);
    this.thumbs.setDoc(doc); this.viewer.setDoc(doc);
  }
  /** Файл был перезаписан: ссылки на страницы (в документах и истории) — на снимок исходника. */
  remapSources(map) {
    for (const d of this.docs) {
      const arrays = [d.pages];
      for (const c of [...d.history.undoStack, ...d.history.redoStack]) { if (c.before) arrays.push(c.before); if (c.after) arrays.push(c.after); }
      for (const arr of arrays) for (const p of arr) if (p.src && map[p.src]) p.src = map[p.src];
    }
    for (const old of Object.keys(map)) forget(old);
  }
  async extract() {
    const d = this.active; if (!d) return;
    if (!this.selectedUids().length && this.viewer.currentUid) this.select(d, [this.viewer.currentUid], this.viewer.currentUid);   // ничего не выделено — текущая страница
    const u = this.selectedUids();
    if (!u.length) return;
    const pages = d.pages.filter(p => d.selection.has(p.uid));
    const p = await host.saveDialog({ title: 'Извлечь страницы', defaultPath: `${d.title}_стр${d.indexOf(u[0]) + 1}${u.length > 1 ? `-${d.indexOf(u[u.length - 1]) + 1}` : ''}.pdf`, filters: [{ name: 'PDF', extensions: ['pdf'] }] });
    if (!p) return;
    try {
      const r = await withBusy('Извлечение', `${u.length} стр.`, () => host.core('assemble', { ...this.savePlan(d, pages), out: p }));
      toast(`Извлечено ${r.pages} стр. в «${p.split(/[\\/]/).pop()}»`, 'ok', 5000, { label: 'Показать', run: () => host.showInFolder(p) });
    } catch (e) { toast(`Ошибка: ${e.message}`, 'error', 8000); }
  }
  async splitDialog() {
    const d = this.active;
    const modes = [
      ['range', 'По диапазонам', 'Например: 1-10, 15, 20-'], ['every', 'Каждые N страниц', 'Число страниц в части'],
      ['bookmarks', 'По закладкам', 'Уровень закладок (1 — разделы)'], ['text', 'По фразе', 'Новая часть с каждой страницы, где встречается фраза'],
      ['size', 'По размеру файла', 'Максимальный размер части, МБ'], ['pages', 'На отдельные страницы', '']];
    const sel = h('select', {}, ...modes.map(([v, t]) => h('option', { value: v }, t)));
    const param = h('input', { type: 'text', value: '1-' });
    const hint = h('span', { class: 'hint' }, modes[0][2]);
    const regex = h('label', { class: 'check' }, h('input', { type: 'checkbox' }), 'регулярное выражение');
    const defaults = { range: `1-${Math.ceil(d.pages.length / 2)}, ${Math.ceil(d.pages.length / 2) + 1}-`, every: '10', bookmarks: '1', text: 'Раздел', size: '10', pages: '' };
    const sync = () => {
      const m = modes.find(x => x[0] === sel.value);
      hint.textContent = m[2]; param.value = defaults[sel.value];
      param.disabled = sel.value === 'pages'; regex.style.display = sel.value === 'text' ? '' : 'none';
    };
    sel.onchange = sync; sync();
    const dir = (d.path || '').replace(/[\\/][^\\/]*$/, '');
    const out = h('input', { type: 'text', value: dir || '', placeholder: 'Папка для частей' });
    const pick = h('button', { class: 'btn', onclick: async () => { const p = await host.dirDialog({ title: 'Папка для частей' }); if (p) out.value = p; } }, 'Обзор…');
    const r = await dialog({ title: 'Разбить документ', ok: 'Разбить', body: h('div', {},
      field('Способ', sel), h('label', { class: 'field' }, param, hint), regex,
      field('Сохранить в папку', h('div', { class: 'row' }, out, pick))),
      onOk: () => {
        if (!out.value) { toast('Выберите папку для частей.', 'warn'); return false; }
        let p = param.value;
        if (sel.value === 'every' || sel.value === 'bookmarks') p = parseInt(p, 10);
        if (sel.value === 'size') p = parseFloat(String(p).replace(',', '.'));
        if (sel.value === 'text') p = { pattern: p, regex: regex.querySelector('input').checked };
        return { mode: sel.value, param: p, out_dir: out.value };
      } });
    if (!r) return;
    try {
      const res = await withBusy('Разбиение', 'Подготовка', () => host.core('split', { pages: d.spec(d.pages.filter(p => !p.tocPage)), mode: r.mode, param: r.param, out_dir: r.out_dir, base: d.title }));
      toast(`Готово: ${res.files.length} ${plural(res.files.length, 'файл', 'файла', 'файлов')} за ${res.seconds.toFixed(1).replace('.', ',')} с`, 'ok', 6000,
        { label: 'Открыть папку', run: () => host.showInFolder(res.files[0].path) });
      return res;
    } catch (e) { toast(`Не удалось разбить: ${e.message}`, 'error', 8000); }
  }
  /** Экспорт в Word/Excel — весь документ или выбранные страницы (pages). */
  async exportAs(format, pages = null) {
    const d = this.active; if (!d) return;
    document.querySelectorAll('.dropdown.open').forEach(x => x.classList.remove('open'));
    const list = (pages || d.pages).filter(x => !x.tocPage);
    const suffix = pages ? `_стр${d.indexOf(pages[0].uid) + 1}${pages.length > 1 ? `-${d.indexOf(pages.at(-1).uid) + 1}` : ''}` : '';
    const names = { docx: ['Экспорт в Word', 'Word'], xlsx: ['Экспорт в Excel', 'Excel'], dwg: ['Экспорт в AutoCAD (DWG)', 'AutoCAD DWG'], dxf: ['Экспорт в AutoCAD (DXF)', 'AutoCAD DXF'] }[format];
    if (format === 'dwg' && !(await this.ensureOda())) return;
    const p = this.testHooks?.saveAs || await host.saveDialog({ title: names[0], defaultPath: `${d.title}${suffix}.${format}`,
      filters: [{ name: names[1], extensions: [format] }] });
    if (!p) return;
    try {
      const r = await withBusy('Экспорт', `${list.length} ${plural(list.length, 'страница', 'страницы', 'страниц')}: анализ геометрии и сборка файла`,
        () => host.core('export', { pages: d.spec(list), out: p, format, marks: d.marks || null }));
      const warns = (r.issues || []).filter(i => i.level !== 'info').length;
      if (r.sheets) toast(`Чертёж сохранён: листов ${r.sheets}${r.images ? `, картинки — в папке «${r.images_dir.split(/[\\/]/).pop()}» рядом с файлом` : ''}`, 'ok', 8000, { label: 'Показать', run: () => host.showInFolder(p) });
      else toast(`Экспорт готов${warns ? `, замечаний: ${warns}` : ''}`, warns ? 'warn' : 'ok', 6000, { label: 'Показать', run: () => host.showInFolder(p) });
      this.lastExport = { path: p, ...r };
      return r;
    } catch (e) {
      if (/ODA File Converter/.test(e.message) && await this.ensureOda(true)) return this.exportAs(format, pages);
      toast(`Экспорт не удался: ${e.message}`, 'error', 8000);
    }
  }
  /** DWG читает и пишет бесплатный ODA File Converter (Open Design Alliance): его ставит сам пользователь
   *  с сайта разработчика. Без него DWG открываются встроенным LibreDWG, а сохраняются только в DXF. */
  async ensureOda(force = false) {
    const st = await host.core('cad_status', {}).catch(() => ({}));
    if (st.oda && !force) return true;
    const ok = this.testHooks?.odaAnswer ?? await confirm('ODA File Converter',
      'Для чертежей DWG нужен бесплатный ODA File Converter от Open Design Alliance (около 35 МБ). Скачать установщик с сайта opendesign.com и запустить его? После установки повторите действие. Без него чертёж можно сохранить в DXF — AutoCAD открывает его как обычный чертёж.',
      'Скачать и установить', 'Отмена');
    if (!ok) return false;
    try {
      const r = await withBusy('ODA File Converter', 'Загрузка установщика с opendesign.com', () => host.installOda());
      toast(r.ok ? 'Установщик ODA File Converter запущен. Когда установка закончится, повторите действие.' : `Не удалось скачать ODA File Converter: ${r.error}`, r.ok ? 'info' : 'error', 9000);
    } catch (e) { toast(`Не удалось скачать ODA File Converter: ${e.message}`, 'error', 8000); }
    return false;
  }
  /** Страницы — картинками PNG (одна — файлом, несколько — в папку). */
  async exportImages(pages) {
    const d = this.active; if (!d || !pages.length) return;
    const one = pages.length === 1;
    const out = this.testHooks?.saveAs || (one
      ? await host.saveDialog({ title: 'Сохранить страницу как изображение', defaultPath: `${d.title}_стр${d.indexOf(pages[0].uid) + 1}.png`, filters: [{ name: 'PNG', extensions: ['png'] }] })
      : await host.dirDialog({ title: 'Папка для изображений страниц' }));
    if (!out) return;
    try {
      const r = await withBusy('Изображения страниц', `${pages.length} стр.`, () => host.core('export_images', { pages: d.spec(pages), out, dpi: 200, base: d.title }), { cancel: true });
      toast(`Сохранено изображений: ${r.files.length}`, 'ok', 6000, { label: 'Показать', run: () => host.showInFolder(r.files[0]) });
      return r;
    } catch (e) { toast(`Не удалось: ${e.message}`, 'error', 7000); }
  }

  // ================================================================ цифровая подпись (.pfx / .p12, pyHanko)
  async checkSignatures(doc, path) {
    try {
      const r = await host.core('verify_signatures', { path });
      doc.signatures = r.signatures;
      this.refresh();
      if (r.signatures.length) {
        const ok = r.signatures.every(s => s.intact);
        toast(ok ? `Документ подписан: ${r.signatures.map(s => s.signer.replace(/^Common Name:\s*/, '')).join(', ')}. Подписи целы.` : 'Внимание: документ изменён после подписания — подпись нарушена.', ok ? 'ok' : 'error', 6000,
          { label: 'Подробнее', run: () => this.showSignatures(doc) });
      }
    } catch (e) { console.warn('verify', e.message); }
  }
  async showSignatures(doc = this.active) {
    const sg = doc?.signatures;
    if (!sg?.length) return;
    const fmt = t => t ? new Date(t).toLocaleString('ru') : '—';
    await dialog({ title: 'Цифровые подписи', wide: true, cancel: null, ok: 'Закрыть', body: h('div', { class: 'sig-list' }, ...sg.map(s => h('div', { class: `sig-item ${s.intact ? 'ok' : 'bad'}` },
      h('span', { class: 'sig-ic', html: icon(s.intact ? 'check-circle' : 'alert', 22) }),
      h('div', {}, h('b', {}, s.signer.replace(/^Common Name:\s*/, '')),
        h('div', { class: 'muted' }, `${s.field} · ${fmt(s.time)}`),
        h('div', {}, s.intact ? (s.coverage === 'ENTIRE_FILE' ? 'Документ не изменялся после подписания.' : 'Подпись цела; после неё в файл добавлены изменения (например, следующая подпись).') : 'Документ изменён после подписания — подпись недействительна.'),
        s.self_signed ? h('div', { class: 'hint' }, 'Сертификат самоподписанный: личность подписанта не подтверждена удостоверяющим центром.') : null))),
      doc.history.dirty ? h('p', { class: 'warn-text' }, 'В документе есть несохранённые изменения: при сохранении подписи перестанут действовать.') : null) });
  }
  async createCertificate() {
    const name = h('input', { type: 'text', placeholder: 'Фамилия Имя Отчество' });
    const org = h('input', { type: 'text', placeholder: 'необязательно' });
    const p1 = h('input', { type: 'password', autocomplete: 'new-password' }), p2 = h('input', { type: 'password', autocomplete: 'new-password' });
    const r = await dialog({ title: 'Создать свой сертификат', ok: 'Создать…', body: h('div', {},
      h('p', { class: 'muted' }, 'Самоподписанный сертификат RSA-2048 для подписи своих документов. Подпись будет криптографически надёжной, но личность не подтверждена удостоверяющим центром.'),
      field('Имя владельца', name), field('Электронная почта', org), field('Пароль', p1, 'Не меньше 6 символов; без него сертификатом нельзя воспользоваться'), field('Пароль ещё раз', p2)),
      onOk: () => {
        if (!name.value.trim()) return toast('Укажите имя.', 'warn'), false;
        if (p1.value.length < 6) return toast('Пароль слишком короткий.', 'warn'), false;
        if (p1.value !== p2.value) return toast('Пароли не совпадают.', 'warn'), false;
        return { name: name.value.trim(), email: org.value.trim(), password: p1.value };
      } });
    if (!r) return null;
    const out = await host.saveDialog({ title: 'Сохранить сертификат', defaultPath: `${r.name.replace(/[\\/:*?"<>|]+/g, '_')}.pfx`, filters: [{ name: 'Сертификат', extensions: ['pfx'] }] });
    if (!out) return null;
    try {
      await host.core('make_certificate', { out, name: r.name, password: r.password, email: r.email });
      toast('Сертификат создан. Храните файл и пароль в надёжном месте.', 'ok', 6000);
      return out;
    } catch (e) { toast(`Не удалось создать сертификат: ${e.message}`, 'error', 8000); return null; }
  }
  /** Щелчок по пустому полю подписи формы: цифровая подпись в этом поле. */
  signField(page, f) { return this.signDigital({ field: f.name, uid: page.uid }); }
  async signDigital(opts = {}) {
    const d = this.active; if (!d) return;
    this.editor.finishText();
    const pfx = h('input', { type: 'text', placeholder: 'Файл сертификата .pfx или .p12', value: localStorage.getItem('pfx-path') || '' });
    const info = h('div', { class: 'cert-info' });
    const pick = h('button', { class: 'btn', onclick: async () => { const p = await host.openDialog({ title: 'Сертификат', filters: [{ name: 'Сертификат', extensions: ['pfx', 'p12'] }] }); if (p.length) { pfx.value = p[0]; info.textContent = ''; } } }, 'Обзор…');
    const pw = h('input', { type: 'password', autocomplete: 'off', placeholder: 'Пароль сертификата' });
    const test = async () => {
      try {
        const c = await host.core('cert_info', { pfx: pfx.value, password: pw.value });
        info.className = 'cert-info ok';
        info.textContent = `${c.subject.replace(/^Common Name:\s*/, '')} · ${c.key} · действует до ${new Date(c.not_after).toLocaleDateString('ru')}${c.self_signed ? ' · самоподписанный' : ''}`;
        return c;
      } catch (e) { info.className = 'cert-info bad'; info.textContent = e.message.replace(/^.*?:\s*(?=Не удалось)/, ''); return null; }
    };
    const reason = h('input', { type: 'text', value: localStorage.getItem('sig-reason') || 'Согласовано' });
    const place = h('input', { type: 'text', value: localStorage.getItem('sig-place') || '' , placeholder: 'город (необязательно)' });
    const vis = opts.field ? h('p', { class: 'muted' }, `Подпись встанет в поле формы «${opts.field}».`)
      : h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: true }), 'Видимая подпись — рамка с именем и датой на странице');
    const mk = h('button', { class: 'link', onclick: async () => { const p = await this.createCertificate(); if (p) { pfx.value = p; info.textContent = 'Введите пароль нового сертификата'; } } }, 'Нет сертификата? Создать свой…');
    const r = await dialog({ title: 'Подписать документ', wide: true, ok: 'Далее', body: h('div', {},
      field('Сертификат', h('div', { class: 'row' }, pfx, pick)), field('Пароль', h('div', { class: 'row' }, pw, h('button', { class: 'btn', onclick: test }, 'Проверить'))), info,
      h('div', { class: 'row' }, field('Причина', reason), field('Место', place)), vis, mk,
      h('p', { class: 'hint' }, 'Подпись ставится на сохранённую копию документа со всеми правками. После подписания любое изменение файла сделает подпись недействительной.')),
      onOk: async () => {
        if (!pfx.value) return toast('Выберите файл сертификата.', 'warn'), false;
        const c = await test(); if (!c) return false;
        return { pfx: pfx.value, password: pw.value, reason: reason.value.trim(), location: place.value.trim(), visible: !opts.field && vis.querySelector('input').checked };
      } });
    if (!r) return;
    localStorage.setItem('pfx-path', r.pfx); localStorage.setItem('sig-reason', r.reason); localStorage.setItem('sig-place', r.location);
    let area = null;
    if (r.visible) {
      area = await this.editor.pickArea('Растяните рамку для подписи на странице. Esc — подписать без видимой рамки.');
      if (area && !area.rect) area = null;
    }
    const out = this.testHooks?.saveAs || await host.saveDialog({ title: 'Сохранить подписанный PDF', defaultPath: `${(d.path || d.title).replace(/\.pdf$/i, '')}_подписан.pdf`, filters: [{ name: 'PDF', extensions: ['pdf'] }] });
    if (!out) return;
    try {
      const res = await withBusy('Подписание', 'Сборка документа и подпись', async () => {
        const plan = this.savePlan(d);
        const a = await host.core('assemble', { ...plan, out });
        let page = 0, rect = null;
        const body = plan.toc_page ? d.pages.filter(p => !p.tocPage) : d.pages;
        if (opts.field) page = body.findIndex(p => p.uid === opts.uid) + (a.pages - plan.pages.length);
        if (area) {
          const pg = d.pages.find(p => p.uid === area.uid);
          page = body.findIndex(p => p.uid === area.uid) + (a.pages - plan.pages.length);
          const m = rotMatrix(pg), [x0, y0, x1, y1] = area.rect;
          const q = [m.transformPoint(new DOMPoint(x0, y0)), m.transformPoint(new DOMPoint(x1, y1))];
          rect = [Math.min(q[0].x, q[1].x), Math.min(q[0].y, q[1].y), Math.max(q[0].x, q[1].x), Math.max(q[0].y, q[1].y)];
        }
        return host.core('sign', { path: out, out, pfx: r.pfx, password: r.password, page, rect, reason: r.reason, location: r.location, field: opts.field || '' });
      });
      toast(`Документ подписан: ${res.signer}`, 'ok', 6000, { label: 'Показать', run: () => host.showInFolder(out) });
      await this.openPaths([out]);                     // откроется вкладкой, подписи проверятся при открытии
      return res;
    } catch (e) { toast(`Не удалось подписать: ${e.message}`, 'error', 9000); }
  }

  // ================================================================ клавиатура, тема, закрытие
  bindKeys() {
    window.addEventListener('keydown', e => {
      if (e.target.closest('input, textarea, select, .modal-back, [contenteditable]')) return;
      if (this.active && this.editor.onKey(e)) { e.preventDefault(); return; }
      const k = e.key, ctrl = e.ctrlKey || e.metaKey, d = this.active;
      const keys = [
        [ctrl && !e.shiftKey && ['k', 'л'].includes(k.toLowerCase()), () => this.palette.open()],
        [ctrl && !e.shiftKey && ['c', 'с'].includes(k.toLowerCase()) && d, () => CM.copyPages(this)],
        [ctrl && !e.shiftKey && ['x', 'ч'].includes(k.toLowerCase()) && d, () => CM.copyPages(this, true)],
        [ctrl && !e.shiftKey && ['v', 'м'].includes(k.toLowerCase()) && d && this.pageClip, () => CM.pastePages(this)],
        [ctrl && e.shiftKey && ['p', 'з'].includes(k.toLowerCase()), () => this.palette.open()],
        [ctrl && !e.shiftKey && ['l', 'д'].includes(k.toLowerCase()) && d, () => F.modes.present(this)],
        [ctrl && e.shiftKey && ['h', 'р'].includes(k.toLowerCase()) && d, () => F.modes.reading(this)],
        [ctrl && e.shiftKey && (k === '@' || k === '2' || e.code === 'Digit2') && d, () => F.modes.spread(this)],
        [ctrl && e.shiftKey && ['f', 'а'].includes(k.toLowerCase()) && d, () => F.modes.focus(this)],
        [ctrl && e.shiftKey && ['y', 'н'].includes(k.toLowerCase()) && d, () => F.speech.toggle(this)],
        [ctrl && e.shiftKey && ['c', 'с'].includes(k.toLowerCase()) && d, () => F.commentsPanel(this)],
        [ctrl && (k === ',' || k === 'б'), () => F.settingsDialog(this)],
        [k === 'F1', () => F.helpDialog(this)],
        [!ctrl && !e.altKey && ['z', 'я'].includes(k.toLowerCase()) && d, () => F.modes.magnifier(this)],
        [k === 'Escape' && document.body.classList.contains('reading'), () => F.modes.reading(this, false)],
        [ctrl && !e.shiftKey && (k.toLowerCase() === 'f' || k.toLowerCase() === 'а') && d, () => this.search.open()],
        [ctrl && !e.shiftKey && (k.toLowerCase() === 'h' || k.toLowerCase() === 'р') && d, () => this.search.open(true)],
        [k === 'F3' && d, () => this.search.go(e.shiftKey ? -1 : 1)],
        [ctrl && !e.shiftKey && k.toLowerCase() === 'o', () => this.openDialog()],
        [ctrl && !e.shiftKey && k.toLowerCase() === 's', () => this.save()],
        [ctrl && e.shiftKey && k.toLowerCase() === 's', () => this.saveAs()],
        [ctrl && !e.shiftKey && k.toLowerCase() === 'z', () => this.undo()],
        [ctrl && (k.toLowerCase() === 'y' || (e.shiftKey && k.toLowerCase() === 'z')), () => this.redo()],
        [ctrl && k.toLowerCase() === 'a' && d, () => this.select(d, d.pages.map(p => p.uid))],
        [ctrl && k.toLowerCase() === 'd' && d, () => this.duplicate()],
        [ctrl && k.toLowerCase() === 'w' && d, () => this.closeDoc(d)],
        [ctrl && k === 'Tab' && this.docs.length > 1, () => this.activate(this.docs[(this.docs.indexOf(d) + (e.shiftKey ? -1 : 1) + this.docs.length) % this.docs.length])],
        [ctrl && e.shiftKey && (k === '+' || k === '=') && d, () => this.rotate(90)],
        [ctrl && e.shiftKey && (k === '-' || k === '_') && d, () => this.rotate(-90)],
        [ctrl && e.shiftKey && k.toLowerCase() === 'n' && d, () => this.insertBlank()],
        [ctrl && e.shiftKey && (k.toLowerCase() === 'i' || k.toLowerCase() === 'ш'), () => this.addFilesDialog()],
        [ctrl && !e.shiftKey && (k.toLowerCase() === 'p' || k.toLowerCase() === 'з') && d, () => this.print()],
        [ctrl && e.shiftKey && k.toLowerCase() === 'l', () => this.toggleTheme()],
        [ctrl && !e.shiftKey && (k === '=' || k === '+') && d, () => this.viewer.zoomBy(1.2)],
        [ctrl && !e.shiftKey && k === '-' && d, () => this.viewer.zoomBy(1 / 1.2)],
        [ctrl && k === '0' && d, () => this.viewer.setZoom(1)],
        [ctrl && k === '1' && d, () => this.viewer.fitWidth()],
        [(k === 'Delete') && d, () => this.remove()],
        [k === 'Escape', () => { this.thumbs.cancelDrag(); }],
        [(k === 'ArrowDown' || k === 'ArrowRight' || k === 'PageDown') && d && !ctrl, () => this.step(1, e.shiftKey)],
        [(k === 'ArrowUp' || k === 'ArrowLeft' || k === 'PageUp') && d && !ctrl, () => this.step(-1, e.shiftKey)],
        [k === 'Home' && d, () => this.goTo(0)], [k === 'End' && d, () => this.goTo(d.pages.length - 1)],
      ];
      const hit = keys.find(([c]) => c);
      if (hit) { e.preventDefault(); hit[1](); }
    });
  }
  step(dir, extend) {
    const d = this.active;
    const cur = this.selectedUids().slice(-1)[0] || this.viewer.currentUid;
    const i = Math.max(0, Math.min(d.pages.length - 1, d.indexOf(cur) + dir));
    const uid = d.pages[i].uid;
    if (extend) this.selectRange(d, this.thumbs.anchor || cur, uid); else { this.select(d, [uid], uid); this.thumbs.anchor = uid; }
    this.viewer.scrollToUid(uid, false);
  }
  goTo(i) { const d = this.active; const uid = d.pages[i].uid; this.select(d, [uid], uid); this.viewer.scrollToUid(uid, false); }
  applyTheme(t) {
    document.documentElement.dataset.theme = t;
    localStorage.setItem('theme', t);
    const b = document.querySelector('[data-act="theme"]');
    if (b) b.innerHTML = icon(t === 'dark' ? 'sun' : 'moon', 18);
  }
  toggleTheme() { this.applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'); }
  async requestClose() {
    const dirty = this.docs.filter(d => d.history.dirty);
    if (dirty.length) {
      const r = await confirm('Несохранённые изменения', `Не сохранены: ${dirty.map(d => `«${d.title}»`).join(', ')}. Закрыть без сохранения?`, 'Закрыть', 'Отмена');
      if (!r) return;
    }
    host.closeConfirmed();
  }
}

startI18n();
window.app = new App();
const info = await host.info();
$("#st-ver").textContent = `v${info.version}`;            // версия — бледно в правом нижнем углу
if (info.test) import('./test.js').then(m => m.run(window.app));
else {
  await window.app.autosave.recover();                 // несохранённое после сбоя — предложить восстановить
  const files = await host.initialFiles();            // файлы, с которыми программу открыли из проводника
  if (files.length) window.app.openPaths(files);
  host.onOpenFiles(f => window.app.openPaths(f));
}
