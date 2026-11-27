// Язык интерфейса: русский (исходный) и переводы — английский, португальский, испанский, итальянский.
// Код интерфейса пишет строки по-русски; здесь они подменяются на лету: наблюдатель за DOM переводит
// текст узлов и подписи (title, placeholder, aria-label). Содержимое документов, имена файлов
// и введённый пользователем текст не трогаются (страницы, поля ввода, элементы с translate="no").
import A from './i18n_a.js';
import B, { WORDS } from './i18n_b.js';
import C from './i18n_c.js';
import D, { TEMPL as D2 } from './i18n_d.js';

export const LANGS = [['ru', 'Русский'], ['en', 'English'], ['pt', 'Português'], ['es', 'Español'], ['it', 'Italiano']];
const COL = { en: 1, pt: 2, es: 3, it: 4 };
const CYR = /[А-Яа-яЁё]/;

function initial() {
  try {
    const s = localStorage.getItem('lang');
    if (s && (s === 'ru' || COL[s])) return s;
  } catch { /* хранилище недоступно */ }
  const n = (navigator.language || 'ru').slice(0, 2).toLowerCase();
  return n === 'ru' || n === 'uk' || n === 'be' || n === 'kk' ? 'ru' : COL[n] ? n : 'en';
}
export let lang = initial();

// ------------------------------------------------------------------ словари
const dict = new Map(), words = new Map(), templ = [];
const esc = s => s.replace(/[.*+?^$()|[\]\\{}]/g, '\\$&');
for (const src of [A, B, C, D, D2]) {
  for (const line of src.split('\n')) {
    const cols = line.split('|');
    if (cols.length !== 5) continue;
    const ru = cols[0];
    if (ru.includes('{}')) {
      const re = new RegExp('^' + ru.split('{}').map(esc).join('([\\s\\S]*?)') + '$');
      // «свободные» подстановки — имена и сообщения: после кавычек, двоеточия, тире, скобки или в начале
      const free = ru.split('{}').slice(0, -1).map(before => before === '' || /([«“"(]|:\s|—\s|·\s)$/.test(before));
      templ.push({ re, cols, free, fixed: ru.replace(/\{\}/g, '').length });
    } else dict.set(ru, cols);
  }
}
templ.sort((a, b) => b.fixed - a.fixed);                       // сначала самые подробные шаблоны
for (const line of WORDS.split('\n')) {
  const [ru, ...tr] = line.split('|');
  if (!ru || tr.length !== 4) continue;
  ru.split(',').forEach((w, i) => words.set(w, { many: i > 0, tr }));
}

const cache = new Map();
/** Перевод строки интерфейса на текущий язык (для русского — как есть). */
export function tr(s) {
  if (lang === 'ru' || !s || !CYR.test(s)) return s;
  let r = cache.get(s);
  if (r !== undefined) return r;
  r = translate(s, 0);
  if (cache.size > 5000) cache.clear();
  cache.set(s, r);
  return r;
}

function translate(s, depth) {
  const m = /^(\s*)([\s\S]*?)(\s*)$/.exec(s), body = m[2];
  const t = exact(body) ?? (depth < 3 ? pattern(body, depth) ?? pieces(body, depth) : null);
  return t == null ? s : m[1] + t + m[3];
}

function exact(s) {
  const c = dict.get(s);
  if (c) return c[COL[lang]];
  const w = word(s);
  if (w) return w;
  const nw = /^(\d[\d\s]*) (\S+)$/.exec(s);                  // «5 страниц», «1 страница»
  if (nw && words.has(nw[2])) return `${nw[1]} ${word(nw[2], +nw[1].replace(/\s/g, ''))}`;
  const low = s[0] && s[0] !== s[0].toUpperCase();          // «текст» → по «Текст»
  if (low) {
    const u = dict.get(s[0].toUpperCase() + s.slice(1));
    if (u) { const x = u[COL[lang]]; return x[0].toLowerCase() + x.slice(1); }
  }
  return null;
}

// слово, подставленное plural(): форма по числу n (если известно) или по самому русскому слову
function word(s, n) {
  const w = words.get(s);
  if (!w) return null;
  const many = n == null ? w.many : n !== 1;
  return w.tr[COL[lang] - 1].split(',')[many ? 1 : 0];
}

function pattern(s, depth) {
  for (const { re, cols, free } of templ) {
    const m = re.exec(s);
    if (!m) continue;
    // подстановка — число, имя, сообщение или переводимое слово; если «закрытая» подстановка (не после «, :,
    // — или скобки) осталась русской, шаблон не подходит: «Убрать из списка» — это не «{} из {}»
    let bad = false;
    const parts = m.slice(1).map((g = '', i) => {
      if (words.has(g) && /^\d+$/.test(m[i] ?? '')) return word(g, +m[i]);   // число и слово к нему
      if (!CYR.test(g)) return g;
      const t = translate(g, depth + 1);
      if (CYR.test(t) && !free[i]) bad = true;
      return t;
    });
    if (bad) continue;
    return cols[COL[lang]].replace(/\{(\d)\}/g, (_, i) => parts[+i - 1] ?? '');
  }
  return null;
}

// составная строка («Сохранено: … · Отчёт: …», несколько предложений) — по частям
function pieces(s, depth) {
  const parts = s.split(/(\s·\s|\s—\s|:\s|\n|(?<=[.!?])\s+)/);
  if (parts.length < 2) return null;
  let hit = false;
  const out = parts.map((p, i) => {
    if (i % 2 || !CYR.test(p)) return p;
    const t = exact(p.trim()) ?? pattern(p.trim(), depth + 1);
    if (t == null) return p;
    hit = true;
    return p.replace(p.trim(), t);
  });
  return hit ? out.join('') : null;
}

// ------------------------------------------------------------------ перевод DOM
const SKIP = '.vpage, .tab-title, .layer-name, .comment-text, .comment-head b, .note-dlg, [translate="no"], textarea, [contenteditable="true"], .ed-text';
const ATTRS = ['title', 'placeholder', 'aria-label'];
const texts = new WeakMap(), attrs = new WeakMap();

function skip(el) { return !el || el.closest(SKIP); }

function doText(n) {
  const v = n.nodeValue, st = texts.get(n);
  if (st && v === st.out) return;
  if (!CYR.test(v) && !st) return;
  if (skip(n.parentElement)) return;
  const out = tr(v);
  texts.set(n, { src: v, out });
  if (out !== v) n.nodeValue = out;
}
function doAttr(el, a) {
  const v = el.getAttribute(a);
  if (v == null) return;
  let m = attrs.get(el);
  const st = m?.[a];
  if (st && v === st.out) return;
  if (!CYR.test(v) && !st) return;
  if (skip(el)) return;
  const out = tr(v);
  (m ||= (attrs.set(el, {}), attrs.get(el)))[a] = { src: v, out };
  if (out !== v) el.setAttribute(a, out);
}
function walk(root) {
  if (root.nodeType === 3) return doText(root);
  if (root.nodeType !== 1 || root.closest?.(SKIP)) return;
  for (const a of ATTRS) if (root.hasAttribute(a)) doAttr(root, a);
  const it = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
    acceptNode: n => n.nodeType === 1 && n.matches(SKIP) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT });
  for (let n = it.nextNode(); n; n = it.nextNode()) {
    if (n.nodeType === 3) doText(n);
    else for (const a of ATTRS) if (n.hasAttribute(a)) doAttr(n, a);
  }
}

let observer = null;
// ядро пишет отчёты, имена полей, единицы и оглавление на том же языке
const coreLang = () => window.host?.core?.('set_lang', { lang }).catch(() => {});
/** Запуск перевода интерфейса (один раз, до построения окна). */
export function startI18n() {
  document.documentElement.lang = lang;
  try {                                                         // системные окна выбора файлов
    window.host?.setTranslator?.(s => tr(s));
  } catch { /* старый preload */ }
  coreLang();
  if (lang !== 'ru') walk(document.body);
  observer = new MutationObserver(recs => {
    if (lang === 'ru') return;
    for (const r of recs) {
      if (r.type === 'childList') r.addedNodes.forEach(walk);
      else if (r.type === 'characterData') doText(r.target);
      else if (r.type === 'attributes') doAttr(r.target, r.attributeName);
    }
  });
  observer.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS });
}

/** Смена языка без перезапуска: все переведённые строки пересчитываются от русского исходника. */
export function setLang(l) {
  if (l !== 'ru' && !COL[l]) return;
  lang = l;
  cache.clear();
  try { localStorage.setItem('lang', l); } catch { /* нет хранилища */ }
  document.documentElement.lang = l;
  coreLang();
  const it =document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
  for (let n = it.nextNode(); n; n = it.nextNode()) {
    if (n.nodeType === 3) {
      const st = texts.get(n);
      if (st && n.nodeValue === st.out) n.nodeValue = st.src;    // вернуть исходник и перевести заново
      texts.delete(n);
    } else {
      const m = attrs.get(n);
      if (m) for (const [a, st] of Object.entries(m)) if (n.getAttribute(a) === st.out) n.setAttribute(a, st.src);
      attrs.delete(n);
    }
  }
  if (l !== 'ru') walk(document.body);
}

/** Склонение по числу: в русском — три формы, в остальных языках — «одна» или «много». */
export function pluralForm(n, one, few, many) {
  if (lang !== 'ru') return Math.abs(n) === 1 ? one : many;
  const m10 = n % 10, m100 = n % 100;
  return m10 === 1 && m100 !== 11 ? one : m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? few : many;
}

/** Для проверок: сколько строк в словаре и шаблонов. */
export const stats = () => ({ strings: dict.size, templates: templ.length, words: words.size });
