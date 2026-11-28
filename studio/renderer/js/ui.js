// Общие элементы интерфейса: уведомления, окна-диалоги, индикатор хода операции.
import { icon } from './icons.js';
import { lang, pluralForm } from './i18n.js';

export const $ = (sel, root = document) => root.querySelector(sel);
export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === 'class') el.className = v;
    else if (k === 'html') el.innerHTML = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (v !== undefined && v !== null && v !== false) el.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined) el.append(c.nodeType ? c : document.createTextNode(c));
  return el;
}

// ------------------------------------------------------------------ уведомления
export function toast(text, kind = 'info', ms = 3600, action = null) {
  // всё, кроме «готово», — в журнал «Ошибки» вместе с открытым документом
  if (kind !== 'ok') try { const d = window.__dcDoc?.(); window.host?.errLog?.(`[${{ error: 'ошибка', warn: 'замечание' }[kind] || 'сообщение'}]${d ? ` «${d}»:` : ''} ${text}`); } catch { /* журнал не обязателен */ }
  const box = $('#toasts');
  const ic = { ok: 'check-circle', warn: 'alert', error: 'alert' }[kind] || 'info';
  const el = h('div', { class: `toast ${kind}` }, h('span', { class: 'toast-ic', html: icon(ic, 18) }), h('span', {}, text));
  if (action) el.append(h('button', { class: 'link', onclick: () => { action.run(); el.remove(); } }, action.label));
  box.append(el);
  requestAnimationFrame(() => el.classList.add('in'));
  setTimeout(() => { el.classList.remove('in'); setTimeout(() => el.remove(), 250); }, ms);
}

// ------------------------------------------------------------------ диалоги
export function dialog({ title, body, ok = 'OK', cancel = 'Отмена', wide = false, onOk }) {
  return new Promise(resolve => {
    const back = h('div', { class: 'modal-back' });
    // затухающее окно не должно перехватывать мышь (следующее действие пользователя — сразу по странице)
    const close = v => { back.classList.remove('in'); back.style.pointerEvents = 'none'; setTimeout(() => back.remove(), 180); resolve(v); };
    const okBtn = h('button', { class: 'btn primary', onclick: async () => {
      const v = onOk ? await onOk() : true;
      if (v !== false && v !== undefined) close(v);
    } }, ok);
    const card = h('div', { class: `modal ${wide ? 'wide' : ''}`, role: 'dialog' },
      h('div', { class: 'modal-head' }, h('h2', {}, title), h('button', { class: 'icon-btn', title: 'Закрыть (Esc)', html: icon('x', 16), onclick: () => close(null) })),
      h('div', { class: 'modal-body' }, body),
      h('div', { class: 'modal-foot' }, cancel ? h('button', { class: 'btn', onclick: () => close(null) }, cancel) : null, okBtn));
    back.append(card);
    back.addEventListener('keydown', e => {
      if (e.key === 'Escape') { e.stopPropagation(); close(null); }
      if (e.key === 'Enter' && e.target.tagName !== 'TEXTAREA') { e.preventDefault(); okBtn.click(); }
    });
    document.body.append(back);
    requestAnimationFrame(() => { back.classList.add('in'); (card.querySelector('input,select,textarea') || okBtn).focus(); });
  });
}

export function field(label, input, hint) {
  return h('label', { class: 'field' }, h('span', { class: 'field-label' }, label), input, hint ? h('span', { class: 'hint' }, hint) : null);
}

export async function prompt(title, label, value = '') {
  const inp = h('input', { type: 'text', value });
  return dialog({ title, body: field(label, inp), ok: 'Готово', onOk: () => inp.value.trim() || false });
}

export async function confirm(title, text, ok = 'Да', cancel = 'Отмена') {
  return dialog({ title, body: h('p', {}, text), ok, cancel });
}

// ------------------------------------------------------------------ ход длительной операции
export const busy = {
  count: 0,
  start(title, text = '', cancel = false) {
    this.count++;
    $('#busy-title').textContent = title;
    $('#busy-text').textContent = text;
    $('#busy-bar').style.width = '0%';
    const c = $('#busy-cancel');
    if (c) {
      c.style.display = cancel ? '' : 'none'; c.disabled = false; c.textContent = 'Отмена';
      // ядро прерывает длительную операцию на ближайшем шаге (страница, файл)
      c.onclick = () => { c.disabled = true; c.textContent = 'Отмена…'; window.host.core('cancel', {}).catch(() => {}); };
    }
    $('#busy').classList.add('in');
  },
  progress(done, total, text) {
    if (total) $('#busy-bar').style.width = `${Math.round(100 * done / total)}%`;
    if (text) $('#busy-text').textContent = `${text}${total ? ` · ${done} из ${total}` : ''}`;
  },
  stop() { this.count = Math.max(0, this.count - 1); if (!this.count) $('#busy').classList.remove('in'); },
};

export async function withBusy(title, text, fn, opts = {}) {
  busy.start(title, text, !!opts.cancel);
  try { return await fn(); } finally { busy.stop(); }
}

export function fmtSize(b) {
  if (b < 1024) return `${b} Б`;
  if (b < 2 ** 20) return `${(b / 1024).toFixed(0)} КБ`;
  return `${(b / 2 ** 20).toFixed(1).replace('.', ',')} МБ`;
}

// языки распознавания сканов (модели Tesseract): выбор в «Параметрах», по умолчанию — по языку интерфейса
export const OCR_LANGS = [['rus', 'Русский'], ['eng', 'English'], ['por', 'Português'], ['spa', 'Español'], ['ita', 'Italiano'], ['deu', 'Deutsch'], ['fra', 'Français']];
export function ocrLang() {
  let v = '';
  try { v = localStorage.getItem('ocr-lang') || ''; } catch { /* нет хранилища */ }
  return v || { en: 'eng', pt: 'por+eng', es: 'spa+eng', it: 'ita+eng' }[lang] || 'rus+eng';
}

export function plural(n, one, few, many) {
  return pluralForm(n, one, few, many);
}
