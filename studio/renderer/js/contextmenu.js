// Контекстное меню (правая кнопка мыши): страницы (миниатюры и просмотр), объекты правки, вкладки.
// Буфер обмена страниц: копировать / вырезать / вставить — в том числе в другой открытый документ.
import { NOPRINT, paintEdits } from './edits.js';
import { icon } from './icons.js';
import { EditCmd, clonePage, insertCmd, moveCmd, editId } from './model.js';
import { renderPage } from './pdf.js';
import { h, plural, toast } from './ui.js';
import * as F from './features.js';

let open = null;
/** items: {label, icon, hot, run, disabled, danger} | '-' (разделитель) | {title}. */
export function showMenu(x, y, items) {
  closeMenu();
  const list = items.filter((it, i, a) => it !== '-' || (i > 0 && a[i - 1] !== '-' && i < a.length - 1));
  const el = h('div', { class: 'ctx', role: 'menu', tabindex: '-1' }, ...list.map(it => {
    if (it === '-') return h('div', { class: 'ctx-sep' });
    if (it.title) return h('div', { class: 'ctx-title' }, it.title);
    return h('button', { class: `ctx-item${it.danger ? ' danger' : ''}`, role: 'menuitem', disabled: it.disabled || null,
      onclick: () => { closeMenu(); setTimeout(() => it.run(), 0); } },
    h('span', { class: 'ctx-ic', html: icon(it.icon || 'cursor', 16) }), h('span', { class: 'ctx-label' }, it.label), it.hot ? h('kbd', {}, it.hot) : null);
  }));
  document.body.append(el);
  const r = el.getBoundingClientRect();
  el.style.left = `${Math.max(4, Math.min(x, innerWidth - r.width - 6))}px`;
  el.style.top = `${Math.max(4, Math.min(y, innerHeight - r.height - 6))}px`;
  el.addEventListener('keydown', e => {
    const btns = [...el.querySelectorAll('.ctx-item:not([disabled])')];
    const i = btns.indexOf(document.activeElement);
    if (e.key === 'ArrowDown') { btns[(i + 1) % btns.length]?.focus(); e.preventDefault(); }
    if (e.key === 'ArrowUp') { btns[(i - 1 + btns.length) % btns.length]?.focus(); e.preventDefault(); }
    if (e.key === 'Escape') { closeMenu(); e.preventDefault(); }
    e.stopPropagation();
  });
  requestAnimationFrame(() => { el.classList.add('in'); el.focus(); });
  open = el;
  return el;
}
export function closeMenu() { open?.remove(); open = null; }
addEventListener('pointerdown', e => { if (open && !e.target.closest('.ctx')) closeMenu(); }, true);
addEventListener('blur', closeMenu);
addEventListener('resize', closeMenu);

// ====================================================================== буфер обмена страниц
export function copyPages(app, cut = false) {
  const d = app.active, uids = app.selectedUids();
  if (!d || !uids.length) return;
  const pages = d.pages.filter(p => d.selection.has(p.uid));
  app.pageClip = { pages: pages.map(p => ({ ...p })), from: d.title };
  app.editor.clip = null;                                       // в буфере — страницы, а не объект правки
  if (cut) {
    if (uids.length === d.pages.length) return toast('Нельзя вырезать все страницы документа.', 'warn');
    app.remove();
  }
  app.status(`${cut ? 'Вырезано' : 'Скопировано'}: ${pages.length} ${plural(pages.length, 'страница', 'страницы', 'страниц')}`);
}
export function pastePages(app, index = null) {
  const d = app.active, c = app.pageClip;
  if (!d || !c?.pages.length) return false;
  const pages = c.pages.map(clonePage);
  d.run(insertCmd(d, index ?? app.insertIndex(), pages, `Вставка: ${pages.length} ${plural(pages.length, 'страница', 'страницы', 'страниц')}`));
  app.thumbs.scrollToUid(pages[0].uid);
  return true;
}

/** Страница с правками — картинкой в буфер обмена Windows (вставляется в Word, мессенджер, Paint). */
export async function copyPageImage(app, page) {
  const w = 1600;
  const bmp = await renderPage(page, w / (window.devicePixelRatio || 1), 40);
  const c = document.createElement('canvas'); c.width = bmp.width; c.height = bmp.height;
  const ctx = c.getContext('2d'); ctx.drawImage(bmp, 0, 0);
  paintEdits(ctx, page, c.width / ((page.rotate || 0) % 180 ? page.h : page.w), () => {});
  const blob = await new Promise(r => c.toBlob(r, 'image/png'));
  await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]);
  app.status('Изображение страницы скопировано в буфер обмена');
  return { w: c.width, h: c.height };
}

// ====================================================================== меню страниц
export function pageMenu(app, uid, x, y, extra = []) {
  const d = app.active; if (!d) return;
  if (!d.selection.has(uid)) app.select(d, [uid], uid);
  const sel = d.pages.filter(p => d.selection.has(p.uid));
  const n = sel.length, one = n === 1, page = sel[0], idx = d.indexOf(page.uid);
  const pdfPages = sel.filter(p => p.kind === 'pdf');
  const mm = v => Math.round(v * 25.4 / 72);
  return showMenu(x, y, [
    { title: one ? `Страница ${idx + 1} · ${mm(page.w)}×${mm(page.h)} мм` : `Выделено страниц: ${n}` },
    ...extra, ...(extra.length ? ['-'] : []),
    { label: one ? 'Копировать страницу' : 'Копировать страницы', icon: 'copy', hot: 'Ctrl+C', run: () => copyPages(app) },
    { label: 'Вырезать', icon: 'split', hot: 'Ctrl+X', run: () => copyPages(app, true), disabled: n === d.pages.length },
    { label: app.pageClip ? `Вставить после (${app.pageClip.pages.length} стр.)` : 'Вставить после', icon: 'page-plus', hot: 'Ctrl+V', run: () => pastePages(app, d.indexOf(sel.at(-1).uid) + 1), disabled: !app.pageClip },
    { label: 'Дублировать', icon: 'copy', hot: 'Ctrl+D', run: () => app.duplicate() },
    '-',
    { label: 'Повернуть по часовой', icon: 'rotate-r', hot: 'Ctrl+Shift++', run: () => app.rotate(90) },
    { label: 'Повернуть против часовой', icon: 'rotate-l', hot: 'Ctrl+Shift+−', run: () => app.rotate(-90) },
    { label: 'Переместить в начало', icon: 'up', run: () => d.run(moveCmd(d, sel.map(p => p.uid), 0)), disabled: idx === 0 && one },
    { label: 'Переместить в конец', icon: 'down', run: () => d.run(moveCmd(d, sel.map(p => p.uid), d.pages.length)) },
    '-',
    { label: 'Вставить пустую страницу после', icon: 'page-plus', run: () => app.insertBlank() },
    { label: 'Вставить файлы после…', icon: 'merge', run: async () => { const p = await window.host.openDialog({ title: 'Вставить файлы' }); if (p.length) app.importInto(d, p, d.indexOf(sel.at(-1).uid) + 1); } },
    { label: 'Разделитель раздела перед', icon: 'divider', run: () => app.insertSeparator() },
    '-',
    { label: one ? 'Сохранить страницу в PDF…' : 'Извлечь страницы в PDF…', icon: 'extract', run: () => app.extract() },
    { label: 'Экспорт в Word…', icon: 'word', run: () => app.exportAs('docx', sel) },
    { label: 'Экспорт в Excel…', icon: 'excel', run: () => app.exportAs('xlsx', sel) },
    { label: 'Экспорт в AutoCAD (DWG)…', icon: 'cad', run: () => app.exportAs('dwg', sel) },
    { label: one ? 'Печать страницы…' : 'Печать выделенных страниц…', icon: 'print', run: () => app.print(sel.map(p => p.uid)) },
    { label: one ? 'Сохранить как изображение…' : 'Сохранить как изображения…', icon: 'image', run: () => app.exportImages(sel) },
    { label: 'Копировать как изображение', icon: 'image', run: () => copyPageImage(app, page), disabled: !one },
    '-',
    { label: 'Распознать текст (OCR)', icon: 'ocr', run: () => app.recognize(pdfPages.map(p => p.uid)), disabled: !pdfPages.length },
    { label: 'Выпрямить и очистить скан…', icon: 'sparkle', run: () => F.cleanScanDialog(app), disabled: !pdfPages.length },
    { label: 'Найти поля формы', icon: 'field', run: () => app.detectFields(pdfPages.map(p => p.uid)), disabled: !pdfPages.length },
    { label: 'Читать вслух', icon: 'speaker', run: () => F.speech.read(app, page.uid), disabled: !one || page.kind !== 'pdf' },
    '-',
    { label: one ? 'Удалить страницу' : `Удалить страницы (${n})`, icon: 'trash', hot: 'Delete', danger: true, run: () => app.remove(), disabled: n === d.pages.length },
  ]);
}

// ====================================================================== меню объекта правки
export function objectMenu(app, uid, id, x, y) {
  const ed = app.editor, d = app.active;
  // правый щелчок по объекту из группы — меню для всей группы
  const group = ed.multi.size > 1 && ed.sel?.uid === uid && ed.multi.has(id);
  if (group) return showMenu(x, y, [
    { title: `Выделено объектов: ${ed.multi.size}` },
    { label: 'Копировать', icon: 'copy', hot: 'Ctrl+C', run: () => ed.copySelection() },
    { label: 'Вырезать', icon: 'split', hot: 'Ctrl+X', run: () => ed.copySelection(true) },
    { label: 'Дублировать', icon: 'copy', hot: 'Ctrl+D', run: () => ed.duplicateSelected() },
    '-',
    { label: 'Не печатать и не экспортировать', icon: 'eye-off', run: () => ed.setNoprint(true) },
    { label: 'Печатать и экспортировать', icon: 'eye', run: () => ed.setNoprint(false) },
    '-',
    { label: 'Удалить', icon: 'trash', hot: 'Delete', danger: true, run: () => ed.deleteSelection() },
  ]);
  ed.select({ uid, id });
  const e = ed.editOf(); if (!e) return;
  const page = ed.pageOf(uid);
  const order = page.edits.filter(z => !['formval', 'ocr'].includes(z.type));
  const pos = order.findIndex(z => z.id === id);
  const reorder = (toFront) => {
    const rest = page.edits.filter(z => z.id !== id);
    d.run(new EditCmd(d, uid, toFront ? [...rest, e] : [e, ...rest], toFront ? 'На передний план' : 'На задний план'));
    app.viewer.refreshOverlays();
  };
  const editable = ['text', 'textedit', 'note', 'callout'].includes(e.type);
  return showMenu(x, y, [
    { title: e.type === 'textedit' ? 'Правка текста' : ed.labelOf(e) },
    editable ? { label: e.type === 'note' ? 'Открыть обсуждение' : 'Изменить текст', icon: 'text-edit', hot: 'Enter', run: () => ed.editObject(uid, e) } : null,
    ['image', 'imgedit'].includes(e.type) ? { label: 'Повернуть, обрезать, заменить…', icon: 'image', run: () => app.editImage() } : null,
    { label: 'Копировать', icon: 'copy', hot: 'Ctrl+C', run: () => ed.copySelection() },
    { label: 'Вырезать', icon: 'split', hot: 'Ctrl+X', run: () => ed.copySelection(true), disabled: e.type === 'textedit' },
    { label: 'Дублировать', icon: 'copy', hot: 'Ctrl+D', run: () => ed.duplicateSelected(), disabled: ['imgedit', 'textedit'].includes(e.type) },
    '-',
    NOPRINT.has(e.type) ? { label: e.noprint ? 'Печатать и экспортировать' : 'Не печатать и не экспортировать', icon: e.noprint ? 'eye' : 'eye-off', run: () => ed.setNoprint(!e.noprint) } : null,
    { label: 'На передний план', icon: 'up', run: () => reorder(true), disabled: pos === order.length - 1 },
    { label: 'На задний план', icon: 'down', run: () => reorder(false), disabled: pos === 0 },
    '-',
    { label: e.type === 'textedit' ? 'Вернуть исходный текст' : e.type === 'imgedit' ? 'Вернуть изображение на место' : 'Удалить',
      icon: e.type === 'textedit' || e.type === 'imgedit' ? 'undo' : 'trash', hot: 'Delete', danger: true, run: () => ed.removeSelected() },
  ].filter(Boolean));
}

/** Пустое место страницы в просмотре: действия со страницей и вставка объекта сюда. */
export function viewerMenu(app, uid, pt, x, y) {
  const ed = app.editor;
  const extra = [];
  if (ed.clip) extra.push({ label: 'Вставить объект сюда', icon: 'page-plus', hot: 'Ctrl+V', run: () => ed.pasteAt(uid, pt) });
  extra.push(
    { label: 'Текст здесь', icon: 'textbox', run: () => ed.quickAdd(uid, 'text', pt) },
    { label: 'Заметка здесь', icon: 'note', run: () => ed.quickAdd(uid, 'note', pt) },
    { label: 'Штамп здесь', icon: 'stamp-s', run: () => ed.quickAdd(uid, 'stamp', pt) });
  return pageMenu(app, uid, x, y, extra);
}

// ====================================================================== меню вкладки
export function tabMenu(app, doc, x, y) {
  return showMenu(x, y, [
    { title: doc.title },
    { label: 'Сохранить', icon: 'save', run: () => app.save(doc) },
    { label: 'Сохранить как…', icon: 'save', run: () => app.saveAs(doc) },
    { label: 'Показать в папке', icon: 'folder', run: () => window.host.showInFolder(doc.path), disabled: !doc.path },
    '-',
    { label: 'Закрыть', icon: 'x', hot: 'Ctrl+W', run: () => app.closeDoc(doc) },
    { label: 'Закрыть другие вкладки', icon: 'x', run: async () => { for (const o of app.docs.filter(z => z !== doc)) await app.closeDoc(o); }, disabled: app.docs.length < 2 },
  ]);
}
export { editId };
