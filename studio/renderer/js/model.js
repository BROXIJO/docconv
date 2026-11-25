// Модель документа: страницы — ссылки на страницы исходных файлов; все изменения — команды
// (паттерн Command) с отменой и повтором, история до 500 шагов.

let seq = 0;
export const uid = () => `p${Date.now().toString(36)}${(++seq).toString(36)}`;
export const A4 = { w: 595.28, h: 841.89 };

export function pageRef(src, index, w, h, extra = {}) {
  return { uid: uid(), kind: 'pdf', src, index, rotate: 0, w, h, ...extra };
}
export function blankPage(w = A4.w, h = A4.h) { return { uid: uid(), kind: 'blank', w, h, rotate: 0 }; }
export function separatorPage(title, w = A4.w, h = A4.h) { return { uid: uid(), kind: 'separator', title, w, h, rotate: 0 }; }
export function clonePage(p) { return { ...p, uid: uid() }; }

// --------------------------------------------------------------- история
export class History {
  constructor(limit = 500) { this.limit = limit; this.undoStack = []; this.redoStack = []; this.listeners = new Set(); this.cleanAt = 0; this.counter = 0; }
  exec(cmd) {
    cmd.do();
    this.undoStack.push(cmd);
    if (this.undoStack.length > this.limit) this.undoStack.shift();
    this.redoStack.length = 0;
    this.counter++;
    this.emit(cmd);
  }
  undo() { const c = this.undoStack.pop(); if (!c) return null; c.undo(); this.redoStack.push(c); this.counter--; this.emit(c); return c; }
  redo() { const c = this.redoStack.pop(); if (!c) return null; c.do(); this.undoStack.push(c); this.counter++; this.emit(c); return c; }
  get canUndo() { return this.undoStack.length > 0; }
  get canRedo() { return this.redoStack.length > 0; }
  get dirty() { return this.counter !== this.cleanAt; }
  markClean() { this.cleanAt = this.counter; this.emit(null); }
  on(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }
  emit(c) { for (const fn of this.listeners) fn(c); }
}

// --------------------------------------------------------------- документ
export class Doc {
  constructor({ title, path = null }) {
    this.id = uid();
    this.title = title;
    this.path = path;                 // путь сохранения (PDF)
    this.pages = [];
    this.toc = [];                    // закладки [{level, title, uid}]
    this.marks = null;                // оформление при сохранении (MarksCmd)
    this.history = new History(500);
    this.selection = new Set();
    this.listeners = new Set();
    this.history.on(c => this.changed(c));
  }
  on(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }
  changed(cmd) { for (const fn of this.listeners) fn(cmd); }
  indexOf(uid) { return this.pages.findIndex(p => p.uid === uid); }
  selected() { return this.pages.filter(p => this.selection.has(p.uid)); }
  run(cmd) { this.history.exec(cmd); return cmd; }
  // спецификация для Python-ядра
  spec(pages = this.pages) {
    return pages.map(p => {
      const s = p.kind === 'pdf'
        ? { kind: 'pdf', src: p.src, index: p.index, rotate: p.rotate }
        : { kind: p.kind, width: p.w, height: p.h, title: p.title || '', rotate: p.rotate };
      if (p.edits?.length) s.edits = p.edits.map(specEdit);
      return s;
    });
  }
}

// --------------------------------------------------------------- правки содержимого страниц
let EV = 0;
/** Поля только для интерфейса (превью картинки, цвет фона) в ядро не передаются. */
function specEdit(e) { const { preview, bg, ...rest } = e; return rest; }

/** Правки одной страницы: страница заменяется новым объектом (неизменяемость), поиск — по uid,
 *  поэтому команда корректна после перестановок и поворотов при любом порядке отмены. */
export class EditCmd {
  constructor(doc, uid, next, label) { this.doc = doc; this.uid = uid; this.next = next; this.prev = null; this.label = label; this.toast = false; }
  set(edits) { this.doc.pages = this.doc.pages.map(p => p.uid === this.uid ? { ...p, edits, ev: ++EV } : p); }
  do() { if (this.prev === null) this.prev = this.doc.pages.find(p => p.uid === this.uid)?.edits || []; this.set(this.next); }
  undo() { this.set(this.prev); }
}
export const editId = () => `e${Date.now().toString(36)}${(++seq).toString(36)}`;

/** Правки многих страниц одним шагом истории (заменить все, скрыть все найденные, OCR, поля формы).
 *  next: Map uid → новый список правок. */
export class MultiEditCmd {
  constructor(doc, next, label) { this.doc = doc; this.next = next; this.prev = null; this.label = label; }
  set(map) { this.doc.pages = this.doc.pages.map(p => map.has(p.uid) ? { ...p, edits: map.get(p.uid), ev: ++EV } : p); }
  do() {
    if (!this.prev) { this.prev = new Map(); for (const p of this.doc.pages) if (this.next.has(p.uid)) this.prev.set(p.uid, p.edits || []); }
    this.set(this.next);
  }
  undo() { this.set(this.prev); }
}

/** Видимость и блокировка слоёв (OCG) документа: {имя: {on, locked}}. */
export class LayersCmd {
  constructor(doc, layers, label) { this.doc = doc; this.next = layers; this.prev = doc.layers || null; this.label = label; this.toast = false; }
  do() { this.doc.layers = this.next; }
  undo() { this.doc.layers = this.prev; }
}

/** Оформление документа при сохранении (водяной знак, колонтитулы, номера, Bates). */
export class MarksCmd {
  constructor(doc, marks, label) { this.doc = doc; this.next = marks; this.prev = doc.marks || null; this.label = label; }
  do() { this.doc.marks = this.next; this.doc.marksRev = (this.doc.marksRev || 0) + 1; }
  undo() { this.doc.marks = this.prev; this.doc.marksRev = (this.doc.marksRev || 0) + 1; }
}

// --------------------------------------------------------------- команды
class ReorderCmd {
  // общий случай: «было» и «стало» — массивы ссылок на объекты страниц (без копирования содержимого)
  constructor(doc, label, after, select) { this.doc = doc; this.label = label; this.before = doc.pages; this.after = after; this.select = select; }
  do() { this.doc.pages = this.after; if (this.select) this.doc.selection = new Set(this.select); }
  undo() { this.doc.pages = this.before; if (this.select) this.doc.selection = new Set(this.select); }
}

export function moveCmd(doc, uids, toIndex) {
  // toIndex — позиция вставки в исходном массиве (до удаления перемещаемых)
  const set = new Set(uids);
  const moving = doc.pages.filter(p => set.has(p.uid));
  const before = doc.pages.slice(0, toIndex).filter(p => !set.has(p.uid));
  const after = doc.pages.slice(toIndex).filter(p => !set.has(p.uid));
  const n = moving.length;
  return new ReorderCmd(doc, n > 1 ? `Перемещение ${n} страниц` : 'Перемещение страницы', [...before, ...moving, ...after], uids);
}

export function insertCmd(doc, index, pages, label = 'Вставка страниц') {
  const arr = doc.pages.slice();
  arr.splice(Math.max(0, Math.min(index, arr.length)), 0, ...pages);
  return new ReorderCmd(doc, label, arr, pages.map(p => p.uid));
}

export function deleteCmd(doc, uids) {
  const set = new Set(uids);
  return new ReorderCmd(doc, uids.length > 1 ? `Удаление ${uids.length} страниц` : 'Удаление страницы',
    doc.pages.filter(p => !set.has(p.uid)), []);
}

export function duplicateCmd(doc, uids) {
  const set = new Set(uids);
  const out = [], sel = [];
  for (const p of doc.pages) {
    out.push(p);
    if (set.has(p.uid)) { const c = clonePage(p); out.push(c); sel.push(c.uid); }
  }
  return new ReorderCmd(doc, 'Дублирование', out, sel);
}

export function replaceAllCmd(doc, pages, label) { return new ReorderCmd(doc, label, pages, []); }

export class RotateCmd {
  constructor(doc, uids, delta) { this.doc = doc; this.uids = uids; this.delta = delta; this.label = delta > 0 ? 'Поворот по часовой' : 'Поворот против часовой'; }
  apply(d) {
    const set = new Set(this.uids);
    // объект страницы заменяется новым (неизменяемость): старые снимки в истории не портятся
    this.doc.pages = this.doc.pages.map(p => set.has(p.uid) ? { ...p, rotate: ((p.rotate + d) % 360 + 360) % 360 } : p);
  }
  do() { this.apply(this.delta); }
  undo() { this.apply(-this.delta); }
}
