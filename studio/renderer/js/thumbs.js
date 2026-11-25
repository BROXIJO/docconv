// Панель миниатюр: виртуальная сетка, ленивая отрисовка с кэшем, плавное перетаскивание
// одной или нескольких страниц (соседи раздвигаются, место вставки подсвечено), перенос
// в другой открытый документ через его вкладку, приём файлов из проводника.
import { cached, layerKey, pause, renderPage, resume } from './pdf.js';
import { clonePage, insertCmd, moveCmd } from './model.js';
import { h } from './ui.js';
import { paintEdits } from './edits.js';

export const THUMB_W = 128, BOX_H = 172, LABEL_H = 26, GAP_X = 18, GAP_Y = 10, PAD = 14;
const CELL_W = THUMB_W + GAP_X, CELL_H = BOX_H + LABEL_H + GAP_Y;

export function fitBox(page, maxW = THUMB_W, maxH = BOX_H) {
  const rot = (page.rotate || 0) % 180 !== 0;
  const w = rot ? page.h : page.w, hh = rot ? page.w : page.h;
  const k = Math.min(maxW / w, maxH / hh);
  return { w: Math.max(8, Math.round(w * k)), h: Math.max(8, Math.round(hh * k)) };
}

export class ThumbPanel {
  constructor(scrollEl, app) {
    this.app = app;
    this.el = scrollEl;
    this.inner = h('div', { class: 'thumbs-inner' });
    this.gap = h('div', { class: 'drop-gap' });
    this.inner.append(this.gap);
    this.el.append(this.inner);
    this.cells = new Map();
    this.pool = [];
    this.doc = null;
    this.cols = 1;
    this.offsetX = PAD;
    this.drag = null;
    this.extSlot = null;
    this.anchor = null;
    this.stats = { painted: 0 };
    this._raf = 0;
    this.el.addEventListener('scroll', () => this.onScroll(), { passive: true });
    // раскладка — в следующем кадре: иначе ResizeObserver сообщает о «зацикливании»
    new ResizeObserver(() => requestAnimationFrame(() => this.layout())).observe(this.el);
    this.inner.addEventListener('pointerdown', e => this.onPointerDown(e));
    this.inner.addEventListener('contextmenu', e => {                  // правая кнопка — меню страниц
      const c = e.target.closest('.thumb');
      if (!c || !this.doc) return;
      e.preventDefault();
      this.app.contextPage(c.dataset.uid, e.clientX, e.clientY);
    });
    this.inner.addEventListener('dblclick', e => {
      const c = e.target.closest('.thumb'); if (c) this.app.viewer.scrollToUid(c.dataset.uid, true);
    });
    // файлы из проводника
    this.el.addEventListener('dragover', e => {
      if (!this.doc || ![...e.dataTransfer.types].includes('Files')) return;
      e.preventDefault(); e.stopPropagation();
      e.dataTransfer.dropEffect = 'copy';
      const s = this.slotAt(e.clientX, e.clientY, this.doc.pages.length);
      if (s !== this.extSlot) { this.extSlot = s; this.render(); }
    });
    this.el.addEventListener('dragleave', e => {
      if (!this.el.contains(e.relatedTarget)) { this.extSlot = null; this.render(); }
    });
    this.el.addEventListener('drop', e => {
      if (!this.doc) return;
      e.preventDefault(); e.stopPropagation();
      const slot = this.extSlot ?? this.doc.pages.length;
      this.extSlot = null; this.render();
      const paths = [...e.dataTransfer.files].map(f => window.host.pathFor(f)).filter(Boolean);
      if (paths.length) this.app.importInto(this.doc, paths, slot);
    });
  }

  setDoc(doc) {
    if (this.doc) this.doc.thumbScroll = this.el.scrollTop;
    for (const [uid] of this.cells) this.recycle(uid);
    this.doc = doc;
    this.layout();
    this.el.scrollTop = doc?.thumbScroll || 0;
    this.render();
  }

  // ------------------------------------------------------------ раскладка
  layout() {
    const w = this.el.clientWidth;
    this.cols = Math.max(1, Math.floor((w - 2 * PAD + GAP_X) / CELL_W));
    this.offsetX = Math.max(PAD, Math.round((w - (this.cols * CELL_W - GAP_X)) / 2));
    this.render(true);
  }
  pos(i) {
    const row = Math.floor(i / this.cols), col = i % this.cols;
    return { x: this.offsetX + col * CELL_W, y: PAD + row * CELL_H };
  }
  /** Отображаемый порядок: при перетаскивании — без перетаскиваемых и с «зазором» под вставку. */
  displayList() {
    const pages = this.doc ? this.doc.pages : [];
    if (this.drag && this.drag.targetDoc === this.doc) {
      const set = this.drag.srcDoc === this.doc ? this.drag.uidSet : null;
      const reduced = set ? pages.filter(p => !set.has(p.uid)) : pages;
      return { items: reduced, gap: this.drag.slot };
    }
    return { items: pages, gap: this.extSlot };
  }
  slotAt(clientX, clientY, n) {
    const r = this.el.getBoundingClientRect();
    const x = clientX - r.left, y = clientY - r.top + this.el.scrollTop;
    let slot;
    if (this.cols === 1) {
      slot = Math.floor((y - PAD - BOX_H / 2) / CELL_H) + 1;
    } else {
      const row = Math.max(0, Math.floor((y - PAD) / CELL_H));
      const col = Math.max(0, Math.min(this.cols, Math.floor((x - this.offsetX - THUMB_W / 2) / CELL_W) + 1));
      slot = row * this.cols + col;
    }
    return Math.max(0, Math.min(n, slot));
  }

  // ------------------------------------------------------------ отрисовка видимого
  schedule() {
    if (this._raf) return;
    this._raf = requestAnimationFrame(() => { this._raf = 0; this.render(); });
  }
  render(force = false) {
    if (!this.doc) { this.inner.style.height = '0px'; return; }
    const { items, gap } = this.displayList();
    const total = items.length + (gap !== null && gap !== undefined ? 1 : 0);
    const rows = Math.ceil(total / this.cols);
    this.inner.style.height = `${PAD * 2 + rows * CELL_H}px`;
    const top = this.el.scrollTop, hgt = this.el.clientHeight;
    const r0 = Math.max(0, Math.floor((top - hgt * 0.5) / CELL_H));
    const r1 = Math.ceil((top + hgt * 1.5) / CELL_H);
    const i0 = r0 * this.cols, i1 = Math.min(total, (r1 + 1) * this.cols);
    const visible = new Set();
    const numbers = this.drag ? null : this.doc.pages;            // номер страницы — по документу
    for (let d = i0; d < i1; d++) {
      if (gap !== null && gap !== undefined && d === gap) continue;
      const k = gap !== null && gap !== undefined && d > gap ? d - 1 : d;
      const page = items[k];
      if (!page) continue;
      visible.add(page.uid);
      const cell = this.cellFor(page);
      const { x, y } = this.pos(d);
      const tr = `translate(${x}px, ${y}px)`;
      if (cell.style.transform !== tr) cell.style.transform = tr;
      const num = numbers ? k + 1 : d + 1;
      if (cell._num !== num) { cell._num = num; cell.querySelector('.thumb-num').textContent = num; }
      const hc = this.app.search?.countFor(page.uid) || 0;          // найдено на странице
      if (cell._hits !== hc) { cell._hits = hc; const b = cell.querySelector('.thumb-hits'); b.textContent = hc > 99 ? '99+' : hc || ''; b.classList.toggle('show', hc > 0); }
      cell.classList.toggle('edited', !!page.edits?.some(e => e.type !== 'ocr'));   // подсветка изменённых страниц
      const sel = this.doc.selection.has(page.uid);
      cell.classList.toggle('selected', sel);
      cell.classList.toggle('current', this.app.viewer?.currentUid === page.uid);
      this.paint(cell, page, d);
    }
    for (const uid of [...this.cells.keys()]) if (!visible.has(uid)) this.recycle(uid);
    if (gap !== null && gap !== undefined) {
      const { x, y } = this.pos(gap);
      this.gap.style.transform = `translate(${x}px, ${y}px)`;
      this.gap.classList.add('show');
    } else this.gap.classList.remove('show');
  }
  cellFor(page) {
    let cell = this.cells.get(page.uid);
    if (cell) return cell;
    cell = this.pool.pop() || this.makeCell();
    cell.dataset.uid = page.uid;
    cell._key = null; cell._num = null; cell._hits = -1;
    cell.classList.add('fresh');                         // новая ячейка не «едет» из угла
    requestAnimationFrame(() => requestAnimationFrame(() => cell.classList.remove('fresh')));
    this.inner.append(cell);
    this.cells.set(page.uid, cell);
    return cell;
  }
  makeCell() {
    const canvas = h('canvas', { class: 'thumb-canvas' });
    return h('div', { class: 'thumb' }, h('div', { class: 'thumb-frame' }, canvas), h('div', { class: 'thumb-num' }), h('div', { class: 'thumb-hits', title: 'Найдено на странице' }));
  }
  recycle(uid) {
    const cell = this.cells.get(uid);
    if (!cell) return;
    this.cells.delete(uid);
    cell.remove();
    cell.dataset.uid = '';
    if (this.pool.length < 200) this.pool.push(cell);
  }
  paint(cell, page, d) {
    const box = fitBox(page);
    const key = `${page.kind}|${page.src || ''}|${page.index ?? ''}|${page.rotate}|${page.title || ''}|${page.ev || 0}|${layerKey(page.src)}`;
    if (cell._key === key) return;
    cell._key = key;
    const frame = cell.firstChild, canvas = frame.firstChild;
    frame.style.width = `${box.w}px`; frame.style.height = `${box.h}px`;
    frame.style.marginTop = `${BOX_H - box.h}px`;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(box.w * dpr); canvas.height = Math.round(box.h * dpr);
    const draw = bmp => {
      if (cell._key !== key) return;
      const ctx = canvas.getContext('2d');
      ctx.drawImage(bmp, 0, 0, canvas.width, canvas.height);
      // правки страницы поверх (текст, фигуры, подписи); картинка догрузится — перерисуем
      if (page.edits?.length) paintEdits(ctx, page, canvas.width / ((page.rotate || 0) % 180 ? page.h : page.w), () => { cell._key = null; this.render(); });
      frame.classList.add('ready');
      this.stats.painted++;
    };
    frame.classList.remove('ready');
    const hit = cached(page, box.w);
    if (hit) return draw(hit);
    canvas.getContext('2d').clearRect(0, 0, canvas.width, canvas.height);
    const uid = page.uid;
    renderPage(page, box.w, 10 - Math.abs(d - this.firstVisible()) / 1000, () => !this.cells.has(uid) || cell._key !== key)
      .then(draw).catch(e => { if (!e.cancelled) console.warn('thumb', e.message); });
  }
  firstVisible() { return Math.floor(this.el.scrollTop / CELL_H) * this.cols; }

  onScroll() {
    // быстрая прокрутка: отрисовку миниатюр ставим на паузу (кадры важнее), догоняем после остановки
    const now = performance.now(), top = this.el.scrollTop;
    const v = this._lastT ? Math.abs(top - this._lastTop) / Math.max(1, now - this._lastT) : 0;
    this._lastT = now; this._lastTop = top;
    if (v > 3) pause();
    clearTimeout(this._resumeT);
    this._resumeT = setTimeout(() => { resume(); this.schedule(); }, 90);
    this.schedule();
  }

  scrollToUid(uid) {
    if (!this.doc) return;
    const i = this.doc.indexOf(uid); if (i < 0) return;
    const { y } = this.pos(i);
    if (y < this.el.scrollTop || y + CELL_H > this.el.scrollTop + this.el.clientHeight)
      this.el.scrollTo({ top: y - this.el.clientHeight / 2 + CELL_H / 2, behavior: 'smooth' });
  }

  // ------------------------------------------------------------ выделение и перетаскивание
  onPointerDown(e) {
    const cell = e.target.closest('.thumb');
    if (!cell || e.button !== 0 || !this.doc) return;
    e.preventDefault();
    this.el.focus({ preventScroll: true });
    const uid = cell.dataset.uid;
    const start = { x: e.clientX, y: e.clientY, uid, ctrl: e.ctrlKey || e.metaKey, shift: e.shiftKey };
    const doc = this.doc;
    // выделение на нажатии (как в проводнике): клик по невыделенной — выделить её
    if (!start.ctrl && !start.shift && !doc.selection.has(uid)) this.app.select(doc, [uid], uid);
    const move = ev => {
      if (!this.drag && Math.hypot(ev.clientX - start.x, ev.clientY - start.y) > 6) this.beginDrag(doc, uid, ev);
      if (this.drag) this.dragMove(ev);
    };
    const up = ev => {
      this.inner.removeEventListener('pointermove', move);
      this.inner.removeEventListener('pointerup', up);
      this.inner.removeEventListener('pointercancel', up);
      try { this.inner.releasePointerCapture(e.pointerId); } catch {}
      if (this.drag) return this.endDrag(ev);
      // щелчок без перетаскивания
      if (start.ctrl) this.app.toggleSelect(doc, uid);
      else if (start.shift) this.app.selectRange(doc, this.anchor || uid, uid);
      else this.app.select(doc, [uid], uid);
      if (!start.shift) this.anchor = uid;
      this.app.viewer.scrollToUid(uid, false);
    };
    this.inner.setPointerCapture(e.pointerId);
    this.inner.addEventListener('pointermove', move);
    this.inner.addEventListener('pointerup', up);
    this.inner.addEventListener('pointercancel', up);
  }

  beginDrag(doc, uid, ev) {
    const uids = doc.selection.has(uid) ? doc.pages.filter(p => doc.selection.has(p.uid)).map(p => p.uid) : [uid];
    const pages = uids.map(u => doc.pages[doc.indexOf(u)]);
    const ghost = h('div', { class: 'drag-ghost' });
    pages.slice(0, 3).forEach((p, k) => {
      const src = this.cells.get(p.uid)?.querySelector('canvas');
      const box = fitBox(p, 96, 128);
      const c = h('canvas', { class: 'ghost-page', width: box.w * 2, height: box.h * 2 });
      c.style.width = `${box.w}px`; c.style.height = `${box.h}px`;
      c.style.transform = `translate(${k * 6}px, ${k * 6}px) rotate(${(k - 1) * 3}deg)`;
      if (src && src.width) c.getContext('2d').drawImage(src, 0, 0, c.width, c.height);
      ghost.prepend(c);
    });
    if (pages.length > 1) ghost.append(h('div', { class: 'ghost-count' }, String(pages.length)));
    document.body.append(ghost);
    this.drag = { srcDoc: doc, targetDoc: doc, uids, uidSet: new Set(uids), pages, ghost, slot: doc.indexOf(uid),
      x: ev.clientX, y: ev.clientY, frames: [] };
    this.inner.classList.add('dragging');
    document.body.classList.add('is-dragging');
    this.dragMove(ev);
    this.autoScroll();
  }

  dragMove(ev) {
    const d = this.drag;
    d.x = ev.clientX; d.y = ev.clientY;    d.ghost.style.transform = `translate(${ev.clientX - 30}px, ${ev.clientY - 40}px)`;
    const r = this.el.getBoundingClientRect();
    const inside = ev.clientX >= r.left && ev.clientX <= r.right && ev.clientY >= r.top && ev.clientY <= r.bottom;
    d.inside = inside;
    // вкладка другого документа: задержка наведения — переключение
    this.app.dragOverTabs(ev.clientX, ev.clientY, this);
    if (inside) {
      const n = this.displayCountForSlot();
      const s = this.slotAt(ev.clientX, ev.clientY, n);
      if (s !== d.slot) { d.slot = s; this.render(); }
    }
  }
  displayCountForSlot() {
    const d = this.drag;
    return d.targetDoc === d.srcDoc ? this.doc.pages.length - d.uids.length : this.doc.pages.length;
  }
  autoScroll() {
    const step = () => {
      if (!this.drag) return;
      const r = this.el.getBoundingClientRect(), y = this.drag.y, edge = 48;
      let v = 0;
      if (y < r.top + edge && y > r.top - 40) v = -Math.ceil((r.top + edge - y) / 3);
      else if (y > r.bottom - edge && y < r.bottom + 40) v = Math.ceil((y - (r.bottom - edge)) / 3);
      if (v) { this.el.scrollTop += v; this.dragMove({ clientX: this.drag.x, clientY: this.drag.y }); }
      requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  endDrag(ev) {
    const d = this.drag;
    this.dragMove(ev);
    const target = d.targetDoc;
    const dropped = d.inside;    // позиция в документе: элемент, перед которым вставляем
    let cmd = null;
    if (dropped) {
      if (target === d.srcDoc) {
        const reduced = target.pages.filter(p => !d.uidSet.has(p.uid));
        const before = reduced[d.slot];
        const to = before ? target.indexOf(before.uid) : target.pages.length;
        const c = moveCmd(target, d.uids, to);
        if (c.after.some((p, k) => p !== target.pages[k])) cmd = c;      // бросили на то же место — не шаг истории
      } else {
        const copies = d.pages.map(clonePage);
        cmd = insertCmd(target, d.slot, copies, `Копирование ${copies.length} стр. из «${d.srcDoc.title}»`);
      }
    }
    // анимация «приземления»: ячейки появляются там, где был призрак, и едут на место
    const gx = d.x, gy = d.y;
    d.ghost.classList.add(dropped ? 'drop' : 'cancel');
    setTimeout(() => d.ghost.remove(), 180);
    this.drag = null;
    this.inner.classList.remove('dragging');
    document.body.classList.remove('is-dragging');
    this.app.dragEnded();
    if (cmd) {
      target.run(cmd);
      const r = this.el.getBoundingClientRect();
      for (const p of (target === d.srcDoc ? d.pages : cmd.after.filter(x => cmd.select.includes(x.uid)))) {
        const cell = this.cells.get(p.uid);
        if (!cell) continue;
        const final = cell.style.transform;
        cell.classList.add('fresh');
        cell.style.transform = `translate(${gx - r.left - 30}px, ${gy - r.top + this.el.scrollTop - 40}px)`;
        requestAnimationFrame(() => requestAnimationFrame(() => { cell.classList.remove('fresh'); cell.style.transform = final; }));
      }
    } else this.render();
  }

  cancelDrag() {
    if (!this.drag) return;
    this.drag.inside = false;
    this.endDrag({ clientX: this.drag.x, clientY: this.drag.y });
  }

  /** Экранные координаты центра ячейки страницы (для автоматических тестов). */
  cellCenter(uid) {
    const i = this.doc.indexOf(uid);
    const { x, y } = this.pos(i);
    const r = this.el.getBoundingClientRect();
    return { x: r.left + x + THUMB_W / 2, y: r.top + y - this.el.scrollTop + BOX_H / 2 };
  }
}
