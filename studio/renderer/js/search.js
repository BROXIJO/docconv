// Поиск по документу (текст и распознанный текст сканов), переход по результатам, счётчики на
// миниатюрах, действия со всеми найденными: выделить, скрыть (сокрытие), заменить.
import { icon } from './icons.js';
import { MultiEditCmd, editId } from './model.js';
import { h, ocrLang, plural, toast, withBusy } from './ui.js';

const PRESETS = [['email', 'Электронная почта'], ['phone', 'Телефоны'], ['card', 'Номера карт'], ['inn', 'ИНН'], ['snils', 'СНИЛС'], ['passport', 'Паспорт (серия и номер)']];

export class SearchPanel {
  constructor(app) {
    this.app = app;
    this.hits = [];
    this.byUid = new Map();
    this.current = null;
    this.idx = -1;
    this.rev = 0;
    this.opts = { case: false, whole: false, regex: false };
    this.presets = [];
    this.needOcr = [];
    this.build();
  }
  build() {
    const tg = (key, ic, tip) => {
      const b = h('button', { class: 'icon-btn tg', title: tip, html: icon(ic, 16), 'aria-pressed': 'false',
        onclick: () => { this.opts[key] = !this.opts[key]; b.classList.toggle('on', this.opts[key]); b.setAttribute('aria-pressed', String(this.opts[key])); this.schedule(0); } });
      return b;
    };
    this.input = h('input', { type: 'search', placeholder: 'Найти в документе', spellcheck: 'false', 'aria-label': 'Найти',
      oninput: () => { this.presets = []; this.syncPresets(); this.schedule(); },
      onkeydown: e => {
        if (e.key === 'Enter') { e.preventDefault(); this.go(e.shiftKey ? -1 : 1); }
        if (e.key === 'Escape') { e.preventDefault(); this.close(); }
        if ((e.ctrlKey || e.metaKey) && ['h', 'р'].includes(e.key.toLowerCase())) { e.preventDefault(); this.toggleReplace(true); }
        if ((e.ctrlKey || e.metaKey) && ['f', 'а'].includes(e.key.toLowerCase())) { e.preventDefault(); this.input.select(); }
      } });
    this.countEl = h('span', { class: 'scount' });
    this.repl = h('input', { type: 'text', placeholder: 'Заменить на', spellcheck: 'false', 'aria-label': 'Заменить на',
      onkeydown: e => { if (e.key === 'Enter') { e.preventDefault(); this.replaceAll(); } if (e.key === 'Escape') this.close(); } });
    this.presetBox = h('div', { class: 'presets' }, ...PRESETS.map(([k, t]) => h('label', { class: 'check' },
      h('input', { type: 'checkbox', 'data-p': k, onchange: () => this.onPresets() }), t)));
    this.menu = h('div', { class: 'menu smenu' },
      h('button', { onclick: () => this.highlightAll(), html: icon('highlight', 16) + '<span>Выделить все маркером</span>' }),
      h('button', { onclick: () => this.redactAll(), html: icon('redact', 16) + '<span>Скрыть все найденные…</span>' }),
      h('button', { onclick: () => this.toggleReplace(true), html: icon('replace', 16) + '<span>Заменить…</span>' }),
      h('div', { class: 'menu-sep' }), h('div', { class: 'menu-title' }, 'Найти персональные данные'), this.presetBox);
    this.info = h('div', { class: 'sinfo' });
    this.replRow = h('div', { class: 'srow repl' }, this.repl,
      h('button', { class: 'btn', onclick: () => this.replaceAll() }, 'Заменить все'),
      h('span', { class: 'hint' }, 'Строка набирается шрифтом документа на прежнем месте'));
    this.el = h('div', { class: 'searchbar', role: 'search' },
      h('div', { class: 'srow' },
        h('span', { class: 'sic', html: icon('search', 16) }), this.input,
        tg('case', 'case', 'С учётом регистра'), tg('whole', 'wholeword', 'Слово целиком'), tg('regex', 'regex', 'Регулярное выражение'),
        this.countEl,
        h('button', { class: 'icon-btn', title: 'Предыдущее (Shift+Enter)', html: icon('up', 16), onclick: () => this.go(-1) }),
        h('button', { class: 'icon-btn', title: 'Следующее (Enter)', html: icon('down', 16), onclick: () => this.go(1) }),
        h('div', { class: 'dropdown' }, h('button', { class: 'icon-btn', title: 'Действия с найденным', html: icon('chevron-down', 16), onclick: e => e.currentTarget.parentElement.classList.toggle('open') }), this.menu),
        h('button', { class: 'icon-btn', title: 'Закрыть (Esc)', html: icon('x', 16), onclick: () => this.close() })),
      this.replRow, this.info);
    document.querySelector('#center').append(this.el);
  }

  get doc() { return this.app.active; }
  get isOpen() { return this.el.classList.contains('show'); }
  open(replace = false) {
    this.el.classList.add('show');
    this.toggleReplace(replace);
    const sel = window.getSelection()?.toString().trim();
    if (sel && sel.length < 80 && !sel.includes('\n')) this.input.value = sel;
    this.input.focus(); this.input.select();
    if (this.input.value) this.schedule(0);
  }
  close() {
    this.el.classList.remove('show');
    this.clear();
    this.app.viewer.el.focus();
  }
  toggleReplace(on) { this.replRow.classList.toggle('show', on); if (on) setTimeout(() => (this.input.value ? this.repl : this.input).focus(), 0); this.closeMenu(); }
  closeMenu() { this.menu.parentElement.classList.remove('open'); }
  clear() {
    this.hits = []; this.byUid = new Map(); this.current = null; this.idx = -1; this.needOcr = [];
    this.countEl.textContent = ''; this.info.replaceChildren(); this.rev++;
    this.refresh();
  }
  refresh() { this.app.viewer.refreshOverlays(); this.app.thumbs.render(); }
  hitsFor(uid) { return this.byUid.get(uid); }
  countFor(uid) { return this.byUid.get(uid)?.reduce((a, x) => a + 1, 0) || 0; }

  onPresets() {
    this.presets = [...this.presetBox.querySelectorAll('input:checked')].map(i => i.dataset.p);
    if (this.presets.length) this.input.value = '';
    this.schedule(0);
  }
  syncPresets() { for (const i of this.presetBox.querySelectorAll('input')) i.checked = this.presets.includes(i.dataset.p); }
  schedule(ms = 260) { clearTimeout(this._t); this._t = setTimeout(() => this.run(), ms); }

  query() { return { query: this.input.value, regex: this.opts.regex, case: this.opts.case, whole: this.opts.whole, presets: this.presets }; }
  async run(ocr = 'cache') {
    const d = this.doc;
    if (!d || (!this.input.value.trim() && !this.presets.length)) { this.clear(); return; }
    const pages = d.pages.slice();
    const seq = (this._seq = (this._seq || 0) + 1);
    const t0 = performance.now();
    let r;
    try {
      const call = () => window.host.core('search', { pages: pages.map(p => p.kind === 'pdf' ? { kind: 'pdf', src: p.src, index: p.index } : { kind: p.kind }), ...this.query(), ocr, lang: ocrLang() });
      r = ocr === 'run' ? await withBusy('Распознавание текста', 'Сканы без текстового слоя', call, { cancel: true }) : await call();
    } catch (e) {
      if (seq !== this._seq) return;
      this.countEl.textContent = '';
      this.info.replaceChildren(h('span', { class: 'warn-text' }, /отменен/i.test(e.message) ? 'Распознавание отменено.' : e.message));
      return;
    }
    if (seq !== this._seq) return;                    // пока искали, запрос изменился
    this.lastMs = Math.round(performance.now() - t0);
    this.hits = r.hits.map(x => ({ ...x, uid: pages[x.i].uid }));
    this.byUid = new Map();
    for (const x of this.hits) { if (!this.byUid.has(x.uid)) this.byUid.set(x.uid, []); this.byUid.get(x.uid).push(x); }
    this.needOcr = r.need_ocr.map(i => pages[i].uid);
    this.rev++;
    // первое попадание — с текущей страницы и дальше
    const cur = d.indexOf(this.app.viewer.currentUid);
    const order = new Map(d.pages.map((p, i) => [p.uid, i]));
    this.hits.sort((a, b) => order.get(a.uid) - order.get(b.uid) || a.rects[0][1] - b.rects[0][1] || a.rects[0][0] - b.rects[0][0]);
    const first = this.hits.findIndex(x => order.get(x.uid) >= cur);
    this.idx = -1;
    this.info.replaceChildren(...this.infoLine(r));
    if (this.hits.length) this.goto(first >= 0 ? first : 0, false); else { this.current = null; this.countEl.textContent = 'нет'; this.refresh(); }
  }
  infoLine(r) {
    const out = [];
    if (r.truncated) out.push(h('span', { class: 'warn-text' }, 'Показаны первые 20 000 совпадений. '));
    if (r.ocr_pages) out.push(h('span', { class: 'muted' }, `С учётом распознанного текста на ${r.ocr_pages} ${plural(r.ocr_pages, 'странице', 'страницах', 'страницах')}. `));
    if (this.needOcr.length) {
      out.push(h('span', {}, `${this.needOcr.length} ${plural(this.needOcr.length, 'страница', 'страницы', 'страниц')} — сканы без текста. `),
        h('button', { class: 'link', onclick: () => this.recognize() }, 'Распознать и искать в них'));
    }
    return out;
  }
  async recognize() {
    const ok = await this.app.recognize(this.needOcr);
    if (ok !== false) this.run();
  }
  goto(i, smooth = true) {
    if (!this.hits.length) return;
    this.idx = (i + this.hits.length) % this.hits.length;
    this.current = this.hits[this.idx];
    this.countEl.textContent = `${this.idx + 1} из ${this.hits.length}`;
    this.rev++;
    this.app.viewer.scrollToRect(this.current.uid, this.current.rects[0], smooth);
    this.app.thumbs.scrollToUid(this.current.uid);
    this.refresh();
  }
  go(dir) { if (this.hits.length) this.goto(this.idx + dir); else this.run(); }

  // ------------------------------------------------------------ действия со всеми найденными
  perPage(fn, label) {
    const d = this.doc; if (!d || !this.hits.length) return 0;
    const next = new Map();
    for (const [uid, list] of this.byUid) {
      const p = d.pages.find(x => x.uid === uid); if (!p) continue;
      next.set(uid, [...(p.edits || []), fn(list.flatMap(x => x.rects))]);
    }
    d.run(new MultiEditCmd(d, next, label));
    return next.size;
  }
  highlightAll() {
    this.closeMenu();
    const df = this.app.editor.defaults.highlight;
    const n = this.perPage(rects => ({ id: editId(), type: 'highlight', rects, ...df }), `Выделено найденное: ${this.hits.length}`);
    if (n) toast(`Выделено ${this.hits.length} ${plural(this.hits.length, 'совпадение', 'совпадения', 'совпадений')} на ${n} ${plural(n, 'странице', 'страницах', 'страницах')}`, 'ok');
  }
  async redactAll() {
    this.closeMenu();
    if (!this.hits.length) return toast('Сначала найдите, что скрыть.', 'warn');
    const n = this.hits.length;
    const ok = await this.app.confirmRedact(`Пометить к сокрытию ${n} ${plural(n, 'совпадение', 'совпадения', 'совпадений')}? Проверьте пометки на страницах: при сохранении всё под ними будет удалено из файла безвозвратно.`);
    if (!ok) return;
    const pages = this.perPage(rects => ({ id: editId(), type: 'redact', rects: rects.map(r => [r[0] - 0.6, r[1] - 0.6, r[2] + 0.6, r[3] + 0.6]), fill: '#000000' }), `Помечено к сокрытию: ${n}`);
    toast(`Помечено к сокрытию: ${n} на ${pages} ${plural(pages, 'странице', 'страницах', 'страницах')}. Сокрытие выполнится при сохранении.`, 'ok', 6000);
  }
  async replaceAll() {
    const d = this.doc;
    if (!d || !this.input.value.trim()) return toast('Введите, что заменить.', 'warn');
    const pages = d.pages.slice();
    try {
      const r = await withBusy('Замена', 'Поиск строк', () => window.host.core('replace_plan', { pages: d.spec(pages), query: this.input.value, repl: this.repl.value, regex: this.opts.regex, case: this.opts.case, whole: this.opts.whole }));
      if (!r.count) return toast('Совпадений в тексте страниц нет. Сканы без текстового слоя заменой не правятся.', 'warn', 5000);
      const next = new Map();
      for (const pg of r.pages) {
        const p = pages[pg.i], old = new Map((p.edits || []).map(e => [e.id, e]));
        // поля только для интерфейса (превью, цвет фона) сохраняем из прежних правок
        next.set(p.uid, pg.edits.map(e => old.has(e.id) ? { ...old.get(e.id), ...e } : { ...e, id: editId(), bg: '#ffffff' }));
      }
      d.run(new MultiEditCmd(d, next, `Замена: ${r.count}`));
      toast(`Заменено: ${r.count} на ${next.size} ${plural(next.size, 'странице', 'страницах', 'страницах')}`, 'ok', 5000, { label: 'Отменить', run: () => this.app.undo() });
      this.run();
    } catch (e) { toast(`Замена не удалась: ${e.message}`, 'error', 7000); }
  }
}
