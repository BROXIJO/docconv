// Проверки исправлений 2.0.2: выбор объектов поверх картинок документа, инструмент «Рука» и пробел,
// недоступные команды палитры, правка текста на разных языках.
const sleep = ms => new Promise(r => setTimeout(r, ms));
const frame = () => new Promise(r => requestAnimationFrame(r));
async function until(cond, timeout = 15000) {
  const t = performance.now();
  while (!cond()) { if (performance.now() - t > timeout) throw new Error('timeout ' + cond); await frame(); }
}
const core = (m, p) => window.host.core(m, p);
const $ = s => document.querySelector(s);

export async function runFixes(app, { D, TMP, root, check, mouse, drag: drag0, click, report }) {
  const S = report.scenarios.fixes = {};
  const ed = app.editor;
  const drag = async (...a) => { await drag0(...a); await sleep(90); };
  const key = (code, mods = []) => mouse([{ type: 'keyDown', keyCode: code, modifiers: mods }, { type: 'keyUp', keyCode: code, modifiers: mods }, { wait: 60 }]);
  const keys = async t => { const ev = []; for (const ch of t) ev.push({ type: 'char', keyCode: ch }, { wait: 6 }); await mouse(ev); };
  const nodeOf = (doc, i) => app.viewer.nodes.get(doc.pages[i].uid);
  const P = (doc, i, x, y) => { const n = nodeOf(doc, i), r = n.getBoundingClientRect(); return { x: r.left + x * n._k, y: r.top + y * n._k }; };
  const at = async (doc, i, y) => { const n = nodeOf(doc, i), v = app.viewer.el; v.scrollTop = Math.max(0, app.viewer.offsets[i].y + y * n._k - v.clientHeight / 2); await sleep(200); };
  const focusViewer = async () => { const r = app.viewer.el.getBoundingClientRect(); await click({ x: r.left + 6, y: r.top + 120 }); await sleep(40); };
  const open = async path => { const [d] = await app.openPaths([path]); await until(() => [...app.viewer.nodes.values()].some(n => n._key)); app.viewer.fitWidth(); app.viewer.el.scrollTop = 0; await sleep(350); return d; };
  localStorage.setItem('snap', '0');

  // ---------------------------------------------------------------- выбор объекта поверх картинки документа
  {
    const doc = await open(`${root}\\out\\core\\stage3\\fixtures\\redact.pdf`);
    await at(doc, 0, 280);
    await focusViewer(); await key('R');
    await drag(P(doc, 0, 365, 215), P(doc, 0, 435, 285));
    const rc = doc.pages[0].edits.at(-1);
    await key('Escape'); await sleep(100);
    await until(() => { const o = ed.objects.get(`${doc.pages[0].src}|0`); return o && !o.then; });
    await sleep(200);
    const c = P(doc, 0, 400, 250);
    const top = document.elementFromPoint(c.x, c.y);
    S.top_at_rect = top?.closest('.ed')?.dataset.id === rc.id ? 'rect' : top?.className?.baseVal || top?.tagName;
    await click(c); await sleep(150);
    check('щелчок по прямоугольнику поверх печати выделяет прямоугольник', ed.sel?.id === rc.id && !ed.pending, `под курсором: ${S.top_at_rect}`);
    await click(P(doc, 0, 480, 330)); await sleep(150);
    check('щелчок по печати мимо прямоугольника — печать документа', ed.editOf()?.type === 'imgedit');
    await key('Escape');
    // ---------------------------------------------------------------- рука
    await focusViewer(); await key('M');
    check('клавиша M — инструмент «Рука»', ed.tool === 'hand' && document.body.dataset.tool === 'hand');
    const v = app.viewer.el, t0 = v.scrollTop, n0 = doc.pages[0].edits.length;
    await drag(P(doc, 0, 300, 500), P(doc, 0, 300, 380));
    check('рука: лист сдвигается, ничего не выделяется и не добавляется', v.scrollTop > t0 + 40 && !ed.sel && doc.pages[0].edits.length === n0 && !ed.pending, `прокрутка ${Math.round(v.scrollTop - t0)} px`);
    await key('V');
    await mouse([{ type: 'keyDown', keyCode: 'Space' }, { wait: 60 }]);
    const t1 = v.scrollTop;
    await drag(P(doc, 0, 300, 380), P(doc, 0, 300, 480));
    await mouse([{ type: 'keyUp', keyCode: 'Space' }, { wait: 60 }]);
    check('пробел — временная рука, инструмент остаётся «Выбор»', v.scrollTop < t1 - 40 && ed.tool === 'select' && !ed.sel, `прокрутка ${Math.round(v.scrollTop - t1)} px`);
    // ---------------------------------------------------------------- недоступная команда в палитре
    while (doc.history.canUndo) doc.history.undo();
    await key('K', ['control']); await sleep(200);
    await keys('Отменить'); await sleep(150);
    const it = document.querySelector('.cmdk-item.on');
    check('палитра: недоступная команда видна серой с причиной', it?.classList.contains('off') && /Нечего/.test(it.title), it?.title);
    await key('Escape');
    doc.history.markClean(); await app.closeDoc(doc);
  }

  // ---------------------------------------------------------------- языки: правка строк и новый текст
  {
    const doc = await open(`${root}\\out\\core\\langs\\langs.pdf`);
    const o = await ed.objectsReady(doc.pages[0]);
    const want = [['en', 'Hello'], ['pt', 'Olá'], ['es', 'Año'], ['it', 'Città'], ['de', 'Größe'], ['el', 'Ελληνικά'], ['zh', '中文'], ['ja', '日本語']];
    const found = want.filter(([, w]) => o.spans.some(s => s.text.includes(w)));
    check('языки: строки на разных языках распознаны для правки', found.length === want.length, found.map(x => x[0]).join(','));
    const edits = [];
    for (const [lang, w] of want) {
      const sp = o.spans.find(s => s.text.includes(w));
      if (!sp) continue;
      edits.push({ id: `te_${lang}`, type: 'textedit', span: o.spans.indexOf(sp), rect: sp.bbox, origin: sp.origin, text: sp.text + ' ✓ ' + { en: 'edited', pt: 'editado ção', es: 'editado ñ', it: 'modificato è', de: 'geändert ß', el: 'αλλαγή', zh: '已编辑', ja: '編集済み' }[lang],
        orig: sp.text, font: sp.font, size: sp.size, orig_size: sp.size, color: sp.color, bold: sp.bold, italic: sp.italic });
    }
    edits.push({ id: 'tb', type: 'text', rect: [60, 600, 520, 700], text: 'Português: ação, coração. Español: niño, señor. Italiano: perché. 中文测试 Ελληνικά', font: 'Arial', size: 12, color: '#000000' });
    doc.pages = [{ ...doc.pages[0], edits }];
    const out = `${TMP}\\langs_edited.pdf`;
    await app.writePdf(doc, out);
    const res = await core('page_objects', { src: out, index: 0 });
    const all = res.spans.map(s => s.text).join(' | ');
    const miss = edits.filter(e => !all.includes(e.text.split(' ✓ ').pop()) && !(e.type === 'text' && /ação.*niño.*perché.*中文测试.*Ελληνικά/.test(all.replace(/ \| /g, ' '))));
    S.langs = all.slice(0, 600);
    check('языки: правки строк и новый текст сохранены с правильными знаками (вкл. китайский, японский, греческий)', !miss.length, miss.map(e => e.id).join(',') || 'все');
    const s = await core('search', { pages: [{ kind: 'pdf', src: out, index: 0 }], query: 'coração', ocr: 'no' });
    const s2 = await core('search', { pages: [{ kind: 'pdf', src: out, index: 0 }], query: '已编辑', ocr: 'no' });
    check('языки: поиск по португальскому и китайскому тексту', s.count === 2 && s2.count === 1, `${s.count}/${s2.count}`);
    doc.history.markClean(); await app.closeDoc(doc);
  }
  // ---------------------------------------------------------------- язык интерфейса
  {
    const I = await import('./i18n.js');
    const doc = await open(`${root}\\out\\core\\stage3\\fixtures\\redact.pdf`);
    const st = I.stats();
    S.i18n = st;
    const SKIP = '.vpage, .tab-title, .layer-name, .comment-text, .comment-head b, .note-dlg, [translate="no"], textarea, [contenteditable="true"], .ed-text';
    const leftovers = root => {
      const out = [], it = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      for (let n = it.nextNode(); n; n = it.nextNode()) if (/[А-Яа-яЁё]/.test(n.nodeValue) && !n.parentElement.closest(SKIP) && n.parentElement.offsetParent !== null) out.push(n.nodeValue.trim());
      for (const el of root.querySelectorAll('[title]')) if (/[А-Яа-яЁё]/.test(el.title) && !/^[A-Z]:/.test(el.title) && !el.closest(SKIP)) out.push('title: ' + el.title);
      return out;
    };
    const undoTitle = () => document.querySelector('[data-act="undo"]')?.title;
    const want = { en: 'Undo (Ctrl+Z)', pt: 'Desfazer (Ctrl+Z)', es: 'Deshacer (Ctrl+Z)', it: 'Annulla (Ctrl+Z)' };
    for (const l of ['en', 'pt', 'es', 'it']) {
      I.setLang(l); await sleep(120);
      const left = [...leftovers($('#topbar')), ...leftovers($('#toolbar')), ...leftovers($('#statusbar')), ...leftovers($('#side'))];
      check(`язык ${l}: панели и строка состояния без русских надписей`, undoTitle() === want[l] && !left.length, `${undoTitle()} · ${left.slice(0, 5).join(' | ')}`);
    }
    I.setLang('en'); await sleep(100);
    S.status_en = $('#statusbar').textContent;
    await focusViewer(); await key('K', ['control']); await sleep(200);
    await keys('Rotate pages'); await sleep(150);
    const it = document.querySelector('.cmdk-item.on .cmdk-label');
    check('язык en: палитра находит команду по-английски и показывает её по-английски', /^Rotate pages/.test(it?.textContent || ''), it?.textContent);
    await key('Escape');
    document.querySelector('[data-act="settings"]').click(); await sleep(400);
    const modal = document.querySelector('.modal');
    const left = modal ? leftovers(modal) : ['нет окна'];
    check('язык en: окно «Параметры» переведено полностью', modal && !left.length, left.slice(0, 6).join(' | '));
    await window.host.test.shot('i18n_en_settings.png');
    await key('Escape'); await sleep(250);
    // уведомление по шаблону со склонением: «Deleted 1 page»
    const n0 = doc.pages.length;
    I.setLang('ru'); await sleep(100);
    check('язык ru: возврат к русскому без перезапуска', undoTitle() === 'Отменить (Ctrl+Z)', undoTitle());
    I.setLang('en');
    check('язык: перевод шаблонов и склонений', I.tr('Удалено 1 страница') === 'Deleted 1 page' && I.tr('Удалено 5 страниц') === 'Deleted 5 pages'
      && I.tr('Сохранено: 3 страниц, 1,2 МБ за 0,4 с') === 'Saved: 3 pages, 1,2 MB in 0,4 s', I.tr('Сохранено: 3 страниц, 1,2 МБ за 0,4 с'));
    I.setLang('ru'); await sleep(80);
    S.pages_after = doc.pages.length === n0;
    doc.history.markClean(); await app.closeDoc(doc);
  }
  localStorage.setItem('snap', '1');
}
