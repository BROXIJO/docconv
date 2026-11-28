// Просмотр страниц: непрерывная вертикальная прокрутка, виртуализация, плавный масштаб.
import { rotMatrix } from './edits.js';
import { cached, layerKey, pause, renderPage, renderRegion, renderState, resume } from './pdf.js';
import { fitBox } from './thumbs.js';
import { h } from './ui.js';

const GAP = 18, PAD = 24, PT = 96 / 72;          // 100 % = натуральный размер листа
// Изображение всего листа — не больше MAX_SIDE точек по длинной стороне. Сильнее увеличенный лист
// (чертёж A0 на 400 % — это 18000 точек) дорисовывается чётко только в видимой части (слой .vdetail).
const MAX_SIDE = 4096;

export class Viewer {
  constructor(el, app) {
    this.app = app;
    this.el = el;
    this.inner = h('div', { class: 'viewer-inner' });
    this.el.append(this.inner);
    this.doc = null;
    this.zoom = 1;
    this.fit = true;
    this.offsets = [];
    this.nodes = new Map();
    this.pool = [];
    this.currentUid = null;
    this._raf = 0;
    this.el.addEventListener('scroll', () => this.onScroll(), { passive: true });
    this.el.addEventListener('wheel', e => {
      if (!e.ctrlKey) return;
      e.preventDefault();
      this.zoomBy(e.deltaY < 0 ? 1.12 : 1 / 1.12, e.clientX, e.clientY);
    }, { passive: false });
    new ResizeObserver(() => requestAnimationFrame(() => { if (this.fit) this.fitWidth(); else this.layout(); })).observe(this.el);
    this.el.addEventListener('click', e => {
      if (this.app.editor?.tool === 'hand' || this.app.editor?.spaceDown) return;     // рука ничего не выбирает
      const n = e.target.closest('.vpage');
      if (n && this.doc) this.app.select(this.doc, [n.dataset.uid], n.dataset.uid, { fromViewer: true });
    });
  }

  setDoc(doc) {
    if (this.doc) { this.doc.viewState = { scroll: this.el.scrollTop, zoom: this.zoom, fit: this.fit }; }
    for (const uid of [...this.nodes.keys()]) this.recycle(uid);
    this.doc = doc;
    const vs = doc?.viewState;
    this.fit = vs ? vs.fit : true;
    this.zoom = vs ? vs.zoom : 1;
    if (this.fit) this.fitWidth(); else this.layout();
    if (vs) this.el.scrollTop = vs.scroll;
    this.render();
  }

  size(page) {
    const rot = (page.rotate || 0) % 180 !== 0;
    const w = (rot ? page.h : page.w) * PT * this.zoom, hh = (rot ? page.w : page.h) * PT * this.zoom;
    return { w: Math.round(w), h: Math.round(hh) };
  }
  layout() {
    if (!this.doc) { this.inner.style.height = '0'; return; }
    const pages = this.doc.pages;
    this.offsets = new Array(pages.length);
    let y = PAD, maxW = 0;
    // режим «две страницы»: пары рядом (как разворот); иначе — одна под другой
    const step = this.spread ? 2 : 1;
    for (let i = 0; i < pages.length; i += step) {
      const a = this.size(pages[i]), b = this.spread && pages[i + 1] ? this.size(pages[i + 1]) : null;
      const rowW = b ? a.w + GAP + b.w : a.w, rowH = Math.max(a.h, b?.h || 0);
      this.offsets[i] = { y, ...a, x: 0, rowW };
      if (b) this.offsets[i + 1] = { y, ...b, x: a.w + GAP, rowW };
      y += rowH + GAP;
      maxW = Math.max(maxW, rowW);
    }
    this.inner.style.height = `${y + PAD}px`;
    this.inner.style.width = `${Math.max(this.el.clientWidth, maxW + 2 * PAD)}px`;
    for (const n of this.nodes.values()) n._key = null;
    this.render();
    this.app.onZoom?.(this.zoom);
  }
  fitWidth() {
    if (!this.doc || !this.doc.pages.length) return;
    const vw = p => ((p.rotate || 0) % 180 ? p.h : p.w) * PT;
    const ps = this.doc.pages.slice(0, 200);
    const maxW = Math.max(...ps.map((p, i) => this.spread ? (i % 2 ? 0 : vw(p) + (ps[i + 1] ? vw(ps[i + 1]) : 0)) : vw(p)));
    if (!this.el.clientWidth) { this.fit = true; return; }     // просмотр скрыт — подгонка при появлении (ResizeObserver)
    this.zoom = Math.max(0.1, (this.el.clientWidth - 2 * PAD - 12 - (this.spread ? GAP : 0)) / maxW);
    this.fit = true;
    this.layout();
  }
  setZoom(z, anchorX, anchorY) {
    z = Math.max(0.1, Math.min(8, z));
    const r = this.el.getBoundingClientRect();
    const ax = anchorX ?? r.left + r.width / 2, ay = anchorY ?? r.top + r.height / 2;
    // точка документа под курсором остаётся под курсором
    const docX = (this.el.scrollLeft + ax - r.left) / this.zoom, docY = (this.el.scrollTop + ay - r.top) / this.zoom;
    this.zoom = z; this.fit = false;
    pause();
    this.layout();
    this.el.scrollLeft = docX * z - (ax - r.left);
    this.el.scrollTop = docY * z - (ay - r.top);
    clearTimeout(this._zt);
    this._zt = setTimeout(() => { resume(); this.render(); }, 140);   // чёткая перерисовка после остановки
  }
  zoomBy(f, x, y) { this.setZoom(this.zoom * f, x, y); }

  findIndex(y) {
    let lo = 0, hi = this.offsets.length - 1;
    while (lo < hi) { const m = (lo + hi + 1) >> 1; if (this.offsets[m].y <= y) lo = m; else hi = m - 1; }
    return lo;
  }
  schedule() { if (!this._raf) this._raf = requestAnimationFrame(() => { this._raf = 0; this.render(); }); }
  onScroll() {
    const now = performance.now(), top = this.el.scrollTop;
    const v = this._t ? Math.abs(top - this._top) / Math.max(1, now - this._t) : 0;
    this._t = now; this._top = top;
    if (v > 4) pause();
    clearTimeout(this._rt);
    this._rt = setTimeout(() => { resume(); this.schedule(); }, 90);
    this.schedule();
  }
  render() {
    if (!this.doc || !this.offsets.length) return;
    const top = this.el.scrollTop, bottom = top + this.el.clientHeight;
    let i0 = this.findIndex(Math.max(0, top - this.el.clientHeight * 0.5));
    if (this.spread && i0 % 2) i0--;                                  // разворот — с левой страницы
    const i1 = Math.min(this.doc.pages.length - 1, this.findIndex(bottom + this.el.clientHeight * 0.5) + (this.spread ? 1 : 0));
    const visible = new Set();
    const innerW = parseFloat(this.inner.style.width) || this.el.clientWidth;
    for (let i = i0; i <= i1; i++) {
      const page = this.doc.pages[i];
      const o = this.offsets[i];
      visible.add(page.uid);
      const n = this.nodeFor(page);
      n.style.transform = `translate(${Math.round((innerW - o.rowW) / 2) + o.x}px, ${o.y}px)`;
      n.style.width = `${o.w}px`; n.style.height = `${o.h}px`;
      n.classList.toggle('selected', this.doc.selection.has(page.uid));
      this.paint(n, page, o, i);
      this.app.editor?.decorate(n, page, o);
    }
    for (const uid of [...this.nodes.keys()]) if (!visible.has(uid)) this.recycle(uid);
    // текущая страница — та, что в середине окна
    const mid = this.findIndex(top + this.el.clientHeight / 2);
    const cur = this.doc.pages[mid]?.uid;
    if (cur !== this.currentUid) { this.currentUid = cur; this.app.onCurrentPage?.(mid, cur); }
    for (const [uid, n] of this.nodes) n.classList.toggle('current', uid === this.currentUid);   // режим «фокус»
  }
  nodeFor(page) {
    let n = this.nodes.get(page.uid);
    if (n) return n;
    n = this.pool.pop() || h('div', { class: 'vpage' }, h('canvas'), h('canvas', { class: 'vdetail' }));
    n.dataset.uid = page.uid; n._key = null; n._painted = null; n._ovKey = null; n._det = null; n._detWant = null;
    n.children[1].style.display = 'none';
    this.inner.append(n);
    this.nodes.set(page.uid, n);
    return n;
  }
  recycle(uid) {
    const n = this.nodes.get(uid); if (!n) return;
    this.nodes.delete(uid); n.remove(); if (this.pool.length < 30) this.pool.push(n);
  }
  paint(n, page, o, i) {
    const dpr = window.devicePixelRatio || 1;
    const k = Math.min(1, MAX_SIDE / (Math.max(o.w, o.h) * dpr));         // < 1 — лист крупнее предела
    const bw = Math.round(o.w * k);
    this.detail(n, page, o, k < 1);
    const key = `${page.kind}|${page.src || ''}|${page.index ?? ''}|${page.rotate}|${page.title || ''}|${bw}|${layerKey(page.src)}`;
    if (n._key === key) return;
    const canvas = n.firstChild;
    const draw = (bmp, final) => {
      if (n.dataset.uid !== page.uid) return;
      // холст — по размеру изображения (растягивается стилем на весь лист)
      if (canvas.width !== bmp.width || canvas.height !== bmp.height) { canvas.width = bmp.width; canvas.height = bmp.height; }
      canvas.getContext('2d').drawImage(bmp, 0, 0, canvas.width, canvas.height);
      if (final) n._key = key;
    };
    // мгновенно: миниатюра растянутая (если есть) — затем чёткая отрисовка
    // если на холсте уже есть изображение (смена масштаба) — оно растягивается само, пока идёт чёткая отрисовка
    const fresh = n._painted !== page.uid;
    if (fresh) {
      const thumb = cached(page, fitBox(page).w);
      if (thumb) draw(thumb, false); else { canvas.width = 1; canvas.height = 1; }
      n._painted = page.uid;
    }
    const hit = cached(page, bw);
    if (hit) return draw(hit, true);
    const uid = page.uid;
    renderPage(page, bw, 20 - Math.abs(i - this.findIndex(this.el.scrollTop)) / 100,
      () => this.nodes.get(uid) !== n || n.dataset.uid !== uid)
      .then(b => draw(b, true)).catch(e => { if (!e.cancelled) console.warn('page', e.message); });
  }
  /** Чёткая видимая часть крупно увеличенного листа: рисуется с запасом вокруг окна; пока идёт масштаб,
   *  прежняя часть растягивается вместе с листом, новая — после остановки. */
  detail(n, page, o, need) {
    const det = n.children[1];
    if (!need || page.kind !== 'pdf') { if (n._det || n._detWant) { n._det = null; n._detWant = null; det.style.display = 'none'; } return; }
    const pageKey = `${page.src}|${page.index}|${page.rotate}|${layerKey(page.src)}`;
    const d0 = n._det;
    if (d0 && d0.pageKey !== pageKey) { n._det = null; det.style.display = 'none'; }
    else if (d0 && d0.ow !== o.w) {                               // масштаб сменился: растянуть прежнюю часть
      const f = o.w / d0.ow;
      Object.assign(det.style, { left: `${d0.r.x * f}px`, top: `${d0.r.y * f}px`, width: `${d0.r.w * f}px`, height: `${d0.r.h * f}px` });
    }
    if (renderState.paused) return;                              // идёт прокрутка/масштаб — после остановки
    const innerW = parseFloat(this.inner.style.width) || this.el.clientWidth;
    const px = Math.round((innerW - o.rowW) / 2) + o.x, py = o.y;
    const vw = this.el.clientWidth, vh = this.el.clientHeight;
    const vx0 = Math.max(0, this.el.scrollLeft - px), vy0 = Math.max(0, this.el.scrollTop - py);
    const vx1 = Math.min(o.w, this.el.scrollLeft + vw - px), vy1 = Math.min(o.h, this.el.scrollTop + vh - py);
    if (vx1 <= vx0 || vy1 <= vy0) return;
    const d = n._det;
    if (d && d.ow === o.w && d.r.x <= vx0 && d.r.y <= vy0 && d.r.x + d.r.w >= vx1 && d.r.y + d.r.h >= vy1) return;
    const G = 64, mx = vw * 0.35, my = vh * 0.35;                // запас вокруг окна; шаг 64 — повторные попадания в кэш
    const x0 = Math.max(0, Math.floor((vx0 - mx) / G) * G), y0 = Math.max(0, Math.floor((vy0 - my) / G) * G);
    const x1 = Math.min(o.w, Math.ceil((vx1 + mx) / G) * G), y1 = Math.min(o.h, Math.ceil((vy1 + my) / G) * G);
    const r = { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
    const want = `${pageKey}|${o.w}|${r.x},${r.y},${r.w},${r.h}`;
    if (n._detWant === want) return;
    n._detWant = want;
    const uid = page.uid;
    renderRegion(page, o.w, r, 60, () => n.dataset.uid !== uid || n._detWant !== want)
      .then(bmp => {
        if (n.dataset.uid !== uid || n._detWant !== want) return;
        if (det.width !== bmp.width || det.height !== bmp.height) { det.width = bmp.width; det.height = bmp.height; }
        det.getContext('2d').drawImage(bmp, 0, 0);
        Object.assign(det.style, { display: 'block', left: `${r.x}px`, top: `${r.y}px`, width: `${r.w}px`, height: `${r.h}px` });
        n._det = { pageKey, ow: o.w, r };
        this.app.onDetail?.(page.uid, r);
      })
      .catch(e => { if (n._detWant === want) n._detWant = null; if (!e.cancelled) console.warn('detail', e.message); });
  }
  /** Перерисовать слои правок видимых страниц (без перерисовки самих страниц). */
  refreshOverlays() {
    for (const n of this.nodes.values()) n._ovKey = null;
    this.render();
  }
  /** Прокрутить так, чтобы область страницы (пункты, система исходной страницы) была видна. */
  scrollToRect(uid, rect, smooth = true) {
    if (!this.doc) return;
    const i = this.doc.indexOf(uid);
    if (i < 0 || !this.offsets[i]) return;
    const page = this.doc.pages[i], o = this.offsets[i];
    const k = o.w / ((page.rotate || 0) % 180 ? page.h : page.w);
    const m = rotMatrix(page);
    const a = m.transformPoint(new DOMPoint(rect[0], rect[1])), b = m.transformPoint(new DOMPoint(rect[2], rect[3]));
    const y0 = o.y + Math.min(a.y, b.y) * k, y1 = o.y + Math.max(a.y, b.y) * k;
    const innerW = parseFloat(this.inner.style.width) || this.el.clientWidth;
    const x0 = Math.round((innerW - o.rowW) / 2) + o.x + Math.min(a.x, b.x) * k;
    const top = this.el.scrollTop, h = this.el.clientHeight;
    const opts = { behavior: smooth ? 'smooth' : 'auto' };
    if (y0 < top + 40 || y1 > top + h - 40) opts.top = Math.max(0, y0 - h * 0.35);
    if (x0 < this.el.scrollLeft || x0 > this.el.scrollLeft + this.el.clientWidth - 60) opts.left = Math.max(0, x0 - 60);
    if (opts.top !== undefined || opts.left !== undefined) this.el.scrollTo(opts);
  }
  scrollToUid(uid, smooth = true) {
    if (!this.doc) return;
    const i = this.doc.indexOf(uid);
    if (i < 0 || !this.offsets[i]) return;
    const o = this.offsets[i];
    const inView = o.y >= this.el.scrollTop && o.y + Math.min(o.h, 200) <= this.el.scrollTop + this.el.clientHeight;
    if (!inView || smooth) this.el.scrollTo({ top: o.y - PAD, behavior: smooth ? 'smooth' : 'auto' });
  }
}
