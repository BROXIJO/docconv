// Автоматический сценарий замеров (запуск: electron . --test-scenario=отчёт.json).
// Действия выполняются так же, как у пользователя: настоящие события мыши через основной процесс.
import { RotateCmd } from './model.js';
import { runEdits } from './test_edits.js';

const sleep = ms => new Promise(r => setTimeout(r, ms));
const frame = () => new Promise(r => requestAnimationFrame(r));
async function until(cond, timeout = 30000) {
  const t = performance.now();
  while (!cond()) { if (performance.now() - t > timeout) throw new Error('timeout ' + cond); await frame(); }
  return Math.round(performance.now() - t);
}
function stats(deltas) {
  if (!deltas.length) return null;
  const s = [...deltas].sort((a, b) => a - b);
  const mean = deltas.reduce((a, b) => a + b, 0) / deltas.length;
  return { frames: deltas.length, fps: +(1000 / mean).toFixed(1), p95_ms: +s[Math.floor(s.length * 0.95)].toFixed(1),
    max_ms: +s[s.length - 1].toFixed(1), long_over_33ms: deltas.filter(d => d > 33.4).length };
}
/** Анимация длительностью ms: на каждом кадре step(доля 0..1); возвращает статистику кадров. */
async function animate(ms, step) {
  const deltas = []; const t0 = performance.now(); let last = t0;
  while (true) {
    await frame();
    const now = performance.now();
    deltas.push(now - last); last = now;
    const k = Math.min(1, (now - t0) / ms);
    step(k);
    if (k >= 1) break;
  }
  return stats(deltas.slice(1));
}
async function framesDuring(promise) {
  const deltas = []; let done = false, last = performance.now();
  promise.finally(() => { done = true; });
  while (!done) { await frame(); const n = performance.now(); deltas.push(n - last); last = n; }
  return stats(deltas.slice(1));
}
const visibleReady = app => {
  const cells = [...app.thumbs.cells.values()];
  const r = app.thumbs.el.getBoundingClientRect();
  const vis = cells.filter(c => { const b = c.getBoundingClientRect(); return b.bottom > r.top && b.top < r.bottom; });
  return vis.length > 0 && vis.every(c => c.querySelector('.thumb-frame').classList.contains('ready'));
};
const viewerReady = app => [...app.viewer.nodes.values()].some(n => n._key);

export async function run(app) {
  const info = await window.host.info();
  const D = `${info.root}\\tests\\pages`;
  const TMP = `${info.root}\\out\\studio\\tmp`;
  // проверки написаны для русского интерфейса; выбранный пользователем язык вернётся в конце
  const I18N = await import('./i18n.js'), prevLang = localStorage.getItem('lang');
  if (I18N.lang !== 'ru') I18N.setLang('ru');
  // языки OCR — по умолчанию (rus+eng); выбор пользователя вернётся в конце
  const prevOcr = localStorage.getItem('ocr-lang');
  localStorage.removeItem('ocr-lang');
  const report = { started: new Date().toISOString(), screen: { w: innerWidth, h: innerHeight, dpr: devicePixelRatio }, scenarios: {}, checks: [] };
  const check = (name, ok, extra = '') => { report.checks.push({ name, ok: !!ok, extra }); console.log((ok ? 'OK   ' : 'FAIL ') + name + ' ' + extra); };
  const mouse = evs => window.host.test.mouse(evs);
  const drag = async (from, to, mods = [], steps = 18) => {
    const ev = [{ type: 'mouseMove', x: Math.round(from.x), y: Math.round(from.y) },
      { type: 'mouseDown', x: Math.round(from.x), y: Math.round(from.y), button: 'left', clickCount: 1, modifiers: mods }];
    for (let k = 1; k <= steps; k++) {
      const x = from.x + (to.x - from.x) * k / steps, y = from.y + (to.y - from.y) * k / steps;
      ev.push({ type: 'mouseMove', x: Math.round(x), y: Math.round(y), button: 'left', modifiers: [...mods, 'leftButtonDown'] }, { wait: 16 });
    }
    ev.push({ wait: 150 }, { type: 'mouseUp', x: Math.round(to.x), y: Math.round(to.y), button: 'left', clickCount: 1, modifiers: mods });
    return mouse(ev);
  };
  const click = (p, mods = []) => mouse([{ type: 'mouseMove', x: Math.round(p.x), y: Math.round(p.y) },
    { type: 'mouseDown', x: Math.round(p.x), y: Math.round(p.y), button: 'left', clickCount: 1, modifiers: mods },
    { type: 'mouseUp', x: Math.round(p.x), y: Math.round(p.y), button: 'left', clickCount: 1, modifiers: mods }, { wait: 60 }]);
  const label = p => (p.kind === 'pdf' ? p.index + 1 : p.kind);

  if (info.part === 'all' || info.part === 'pages') try {
    for (const n of [1, 100, 1000]) {
      const S = report.scenarios[`pages_${n}`] = {};
      const painted0 = app.thumbs.stats.painted;
      const t0 = performance.now();
      const [doc] = await app.openPaths([`${D}\\pages_${n}.pdf`]);
      S.open_ms = Math.round(performance.now() - t0);
      S.first_thumb_ms = Math.round(performance.now() - t0) + await until(() => app.thumbs.stats.painted > painted0);
      S.first_page_ms = Math.round(performance.now() - t0) + await until(() => viewerReady(app));
      S.visible_thumbs_ms = Math.round(performance.now() - t0) + await until(() => visibleReady(app));
      check(`[${n}] документ открыт, страниц ${doc.pages.length}`, doc.pages.length === n, `${S.open_ms} мс`);
      if (n === 1000) await window.host.test.shot('01_open_1000.png');
      if (n >= 100) {
        const el = app.thumbs.el;
        const full = el.scrollHeight - el.clientHeight;
        S.thumbs_scroll_all_4s = await animate(4000, k => { el.scrollTop = full * k; });
        S.thumbs_catch_up_ms = await until(() => visibleReady(app));
        el.scrollTop = 0; await sleep(100);
        const rowH = 208, perSec = 30 / app.thumbs.cols;          // 30 страниц в секунду
        S.thumbs_scroll_30pps = await animate(3000, k => { el.scrollTop = rowH * perSec * 3 * k; });
        S.thumbs_catch_up_30pps_ms = await until(() => visibleReady(app));
        const v = app.viewer.el;
        const pageH = app.viewer.offsets[1] ? app.viewer.offsets[1].y - app.viewer.offsets[0].y : 1000;
        S.viewer_scroll_3pps = await animate(3000, k => { v.scrollTop = pageH * 9 * k; });
        S.viewer_catch_up_ms = await until(() => viewerReady(app));
        v.scrollTop = 0; el.scrollTop = 0; await sleep(300); await until(() => visibleReady(app));
        // ---- перетаскивание одной страницы настоящей мышью
        const p1 = doc.pages[0];
        const from = app.thumbs.cellCenter(p1.uid);
        const target = app.thumbs.cellCenter(doc.pages[5].uid);
        const to = { x: target.x + 20, y: target.y };
        const expected = app.thumbs.slotAt(to.x, to.y, doc.pages.length - 1);
        const before = doc.pages.map(label);
        S.drag_one = await framesDuring(drag(from, to));
        await sleep(300);
        check(`[${n}] перетаскивание страницы 1 мышью`, doc.indexOf(p1.uid) === expected && doc.pages.map(label).join() !== before.join(),
          `теперь позиция ${doc.indexOf(p1.uid) + 1} (ожидалась ${expected + 1})`);
        if (n === 100) await window.host.test.shot('02_after_drag.png');
        // ---- несколько страниц: Ctrl-щелчки и перетаскивание в начало
        app.thumbs.el.scrollTop = 0; await sleep(120);
        const picks = [2, 4, 6].map(i => doc.pages[i]);              // видимые в панели
        await click(app.thumbs.cellCenter(picks[0].uid));
        for (const p of picks.slice(1)) await click(app.thumbs.cellCenter(p.uid), ['control']);
        check(`[${n}] выделение Ctrl-щелчками`, doc.selection.size === 3, `выделено ${doc.selection.size}`);
        const first = app.thumbs.cellCenter(doc.pages[0].uid);
        S.drag_three = await framesDuring(drag(app.thumbs.cellCenter(picks[1].uid), { x: first.x - 30, y: first.y - 60 }));
        await sleep(300);
        check(`[${n}] перетаскивание трёх выделенных страниц в начало`, picks.every((p, k) => doc.pages[k] === p),
          doc.pages.slice(0, 4).map(label).join(','));
        // ---- история: 600 команд, хранится 500
        const h = doc.history;
        const t1 = performance.now();
        for (let k = 0; k < 600; k++) doc.run(new RotateCmd(doc, [doc.pages[k % doc.pages.length].uid], 90));
        S.commands_600_ms = Math.round(performance.now() - t1);
        check(`[${n}] история ограничена 500 шагами`, h.undoStack.length === 500, `${h.undoStack.length}`);
        let undone = 0; const t2 = performance.now();
        while (h.canUndo) { h.undo(); undone++; }
        S.undo_500_ms = Math.round(performance.now() - t2);
        check(`[${n}] отмена всех 500 шагов`, undone === 500, `${S.undo_500_ms} мс`);
        for (let k = 0; k < 3; k++) h.redo();
        // ---- дублирование, удаление
        app.select(doc, [doc.pages[2].uid]); app.duplicate();
        app.select(doc, [doc.pages[3].uid]); app.remove();
        check(`[${n}] дублирование и удаление`, doc.pages.length === n, `${doc.pages.length} стр.`);
        // ---- сохранение и проверка результата
        const out = `${TMP}\\saved_${n}.pdf`;
        const t3 = performance.now();
        const ok = await app.writePdf(doc, out);
        S.save_ms = Math.round(performance.now() - t3);
        const texts = await window.host.core('page_texts', { path: out, limit: 30 });
        const got = texts.map(t => +((t.replace(/\s/g, ' ').match(/Стр\. (\d+)\//) || [])[1] || -1));
        const exp = doc.pages.map(p => p.index + 1);
        const mism = got.filter((g, k) => g !== exp[k]).length;
        check(`[${n}] сохранённый PDF: порядок страниц совпадает`, ok && mism === 0, `${S.save_ms} мс, расхождений ${mism}`);
        const inf = await window.host.core('info', { path: out });
        const mm = v => v / 72 * 25.4;
        let maxDev = 0;
        inf.sizes.forEach(([w, hh], k) => {
          const p = doc.pages[k], rot = p.rotate % 180 !== 0;
          maxDev = Math.max(maxDev, Math.abs(mm(w) - mm(rot ? p.h : p.w)), Math.abs(mm(hh) - mm(rot ? p.w : p.h)));
        });
        S.page_size_max_dev_mm = +maxDev.toFixed(3);
        check(`[${n}] размеры страниц после сохранения`, maxDev < 0.01, `макс. отклонение ${maxDev.toFixed(3)} мм`);
      }
    }
    // ---- объединение разных типов в документ на 100 страниц
    const doc100 = app.docs.find(d => d.pages.length === 100);
    app.activate(doc100);
    const M = report.scenarios.merge = {};
    const n0 = doc100.pages.length;
    const tm = performance.now();
    await app.importInto(doc100, [`${D}\\spec.docx`, `${D}\\spec.xlsx`, `${D}\\seal.png`, `${D}\\pages_1.pdf`], 0);
    M.merge_ms = Math.round(performance.now() - tm);
    check('объединение DOCX + XLSX + PNG + PDF одним шагом', doc100.pages.length === n0 + 4 && doc100.history.undoStack.at(-1).label.startsWith('Объединение'), `${M.merge_ms} мс`);
    doc100.history.undo();
    check('отмена объединения', doc100.pages.length === n0);
    // ---- перенос страницы в другой документ через вкладку
    const doc1 = app.docs.find(d => d.pages.length === 1);
    const tab = [...app.tabsEl.children].find(t => t.dataset.id === doc1.id).getBoundingClientRect();
    await sleep(200);
    const src = doc100.pages[2];
    const from = app.thumbs.cellCenter(src.uid);
    const tabPt = { x: tab.left + tab.width / 2, y: tab.top + tab.height / 2 };
    const ev = [{ type: 'mouseMove', x: from.x, y: from.y }, { type: 'mouseDown', x: from.x, y: from.y, button: 'left', clickCount: 1 }];
    for (let k = 1; k <= 12; k++) ev.push({ type: 'mouseMove', x: Math.round(from.x + (tabPt.x - from.x) * k / 12), y: Math.round(from.y + (tabPt.y - from.y) * k / 12), button: 'left', modifiers: ['leftButtonDown'] }, { wait: 16 });
    ev.push({ wait: 700 });                                          // задержка над вкладкой — переключение
    const r = app.thumbs.el.getBoundingClientRect();
    const dropPt = { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + 400) };
    for (let k = 1; k <= 10; k++) ev.push({ type: 'mouseMove', x: Math.round(tabPt.x + (dropPt.x - tabPt.x) * k / 10), y: Math.round(tabPt.y + (dropPt.y - tabPt.y) * k / 10), button: 'left', modifiers: ['leftButtonDown'] }, { wait: 16 });
    ev.push({ wait: 150 }, { type: 'mouseUp', x: dropPt.x, y: dropPt.y, button: 'left', clickCount: 1 });
    await mouse(ev);
    await sleep(300);
    check('перенос страницы в другой документ через вкладку', doc1.pages.length === 2 && doc100.pages.length === n0 && app.active === doc1,
      `во втором документе ${doc1.pages.length} стр.`);
    // ---- разбиение
    const tsp = performance.now();
    const res = await window.host.core('split', { pages: doc100.spec(), mode: 'every', param: 25, out_dir: `${TMP}\\split`, base: 'doc100' });
    report.scenarios.split_every25_ms = Math.round(performance.now() - tsp);
    check('разбиение по 25 страниц', res.files.length === 4 && res.files.every(f => f.pages === 25), `${report.scenarios.split_every25_ms} мс`);
    app.activate(app.docs.find(d => d.pages.length === 1000));
    app.applyTheme('dark'); await sleep(600);
    await window.host.test.shot('03_dark_1000.png');
    app.applyTheme('light');
  } catch (e) {
    check('сценарий выполнен без исключений', false, e.stack || String(e));
  }
  if (info.part === 'all' || info.part === 'edits') try {
    await runEdits(app, { D, TMP, check, mouse, drag, click, report });
  } catch (e) {
    check('сценарий правки выполнен без исключений', false, e.stack || String(e));
  }
  if (info.part === 'all' || info.part === 'stage3') try {
    const { runStage3 } = await import('./test_stage3.js');
    await runStage3(app, { D, TMP, root: info.root, check, mouse, drag, click, report });
  } catch (e) {
    check('сценарий этапа 3 выполнен без исключений', false, e.stack || String(e));
  }
  if (info.part === 'all' || info.part === 'stage4') try {
    const { runStage4 } = await import('./test_stage4.js');
    await runStage4(app, { D, TMP, root: info.root, check, mouse, drag, click, report });
  } catch (e) {
    check('сценарий этапа 4 выполнен без исключений', false, e.stack || String(e));
  }
  if (info.part === 'all' || info.part === 'stage5') try {
    const { runStage5 } = await import('./test_stage5.js');
    await runStage5(app, { D, TMP, root: info.root, check, mouse, drag, click, report });
  } catch (e) {
    check('проверка на реальном документе выполнена без исключений', false, e.stack || String(e));
  }
  if (info.part === 'cmds') try {
    const { runCmds } = await import('./test_cmds.js');
    await runCmds(app, { D, TMP, root: info.root, check, mouse, report });
  } catch (e) { check('проверка команд без исключений', false, e.stack || String(e)); }
  if (info.part === 'all' || info.part === 'fixes') try {
    const { runFixes } = await import('./test_fixes.js');
    await runFixes(app, { D, TMP, root: info.root, check, mouse, drag, click, report });
  } catch (e) { check('проверка исправлений без исключений', false, e.stack || String(e)); }
  if (info.part === 'merge') try {
    const { runMerge } = await import('./test_merge.js');
    await runMerge(app, { D, TMP, root: info.root, check, mouse, drag, click, report });
  } catch (e) { check('объединение без исключений', false, e.stack || String(e)); }
  if (info.part === 'real') try {
    const { runReal } = await import('./test_real.js');
    await runReal(app, { D, TMP, root: info.root, check, mouse, drag, click, report });
  } catch (e) { check('проверка реальных файлов без исключений', false, e.stack || String(e)); }
  if (info.part === 'cad') try {
    const { runCad } = await import('./test_cad.js');
    await runCad(app, { D, TMP, root: info.root, check, mouse, drag, click, report });
  } catch (e) { check('чертёж DWG без исключений', false, e.stack || String(e)); }
  if (info.part === 'all' || info.part === 'new') try {
    const { runNew } = await import('./test_new.js');
    await runNew(app, { D, TMP, root: info.root, check, mouse, drag, click, report });
  } catch (e) { check('проверка новых функций без исключений', false, e.stack || String(e)); }
  if (prevLang === null) localStorage.removeItem('lang'); else localStorage.setItem('lang', prevLang);
  if (prevOcr === null) localStorage.removeItem('ocr-lang'); else localStorage.setItem('ocr-lang', prevOcr);
  report.failed = report.checks.filter(c => !c.ok).length;
  report.finished = new Date().toISOString();
  await window.host.test.done(report);
}
