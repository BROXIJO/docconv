// Реальные файлы пользователя через интерфейс (часть real, запускается отдельно: --test-part=real).
// Для каждого файла: открытие, отрисовка первой и далёкой страницы, миниатюры, правка мышью (текст),
// отмена/повтор, сохранение PDF, экспорт в Word/Excel/DWG, печать в PDF. Файлы — копии в out/user/real.
const sleep = ms => new Promise(r => setTimeout(r, ms));
const frame = () => new Promise(r => requestAnimationFrame(r));
async function until(cond, timeout = 30000) {
  const t = performance.now();
  while (!cond()) { if (performance.now() - t > timeout) throw new Error('timeout ' + cond); await frame(); }
}
const core = (m, p) => window.host.core(m, p);
const FILES = ['Расчет антик. защиты.xls', '08_Л-41-25-23-ИОС4.5_ТЧ_Прил Д_ ХОВС_А3 .xls', 'Л-41_25-19-ИОС4.18_стр75.docx',
  '1.dwg', '11.dwg', 'SP-50.13330.2024-Svod-Pravil.-Teplovaya-zashhita-zdanij (1).pdf', 'Л-41_25-19-ИОС4.18.pdf'];

/** Доля «чернил» на холсте страницы просмотра (0 — пустой холст). */
function ink(n) {
  const c = n?.querySelector('canvas');
  if (!c || c.width < 8) return 0;
  const x = c.getContext('2d', { willReadFrequently: true }).getImageData(0, 0, c.width, c.height).data;
  let k = 0, all = 0;
  for (let i = 0; i < x.length; i += 4 * 37) { all++; if (x[i] < 200 || x[i + 1] < 200 || x[i + 2] < 200) k++; }
  return k / all;
}

export async function runReal(app, { root, check, mouse, click, report }) {
  const S = report.scenarios.real = {};
  const ed = app.editor;
  const key = (code, mods = []) => mouse([{ type: 'keyDown', keyCode: code, modifiers: mods }, { type: 'keyUp', keyCode: code, modifiers: mods }, { wait: 60 }]);
  const keys = async t => { const ev = []; for (const ch of t) ev.push({ type: 'char', keyCode: ch }, { wait: 8 }); await mouse(ev); };
  const nodeOf = (doc, i) => app.viewer.nodes.get(doc.pages[i].uid);
  const P = (doc, i, x, y) => { const n = nodeOf(doc, i), r = n.getBoundingClientRect(); return { x: r.left + x * n._k, y: r.top + y * n._k }; };
  const goto = async (doc, i) => { const v = app.viewer.el; v.scrollTop = Math.max(0, app.viewer.offsets[i].y - 20); await sleep(300); await until(() => nodeOf(doc, i)?._key, 60000); await sleep(400); };
  const dir = `${root}\\out\\user\\real`;
  for (const name of FILES) {
    const base = name.replace(/\.[^.]+$/, '').trim();
    const path = `${dir}\\${base}\\${name.trim()}`;
    const out = `${dir}\\${base}\\ui`;
    const R = S[name] = {};
    const t0 = performance.now();
    let doc;
    try { [doc] = await app.openPaths([path]); } catch (e) { R.open = e.message; }
    check(`${name}: открыт`, doc && doc.pages.length > 0, doc ? `${doc.pages.length} стр. за ${Math.round(performance.now() - t0)} мс` : R.open);
    if (!doc) continue;
    try {
      app.viewer.fitWidth();
      await goto(doc, 0);
      const i0 = ink(nodeOf(doc, 0));
      const far = Math.min(doc.pages.length - 1, Math.max(0, doc.pages.length - 3));
      await goto(doc, far);
      const i1 = ink(nodeOf(doc, far));
      await until(() => document.querySelectorAll('#thumbs-scroll canvas').length > 0, 20000).catch(() => {});
      check(`${name}: страницы отрисованы (первая и стр. ${far + 1}), есть миниатюры`, i0 > 0.002 && i1 > 0.001 && document.querySelectorAll('#thumbs-scroll canvas').length > 0, `${i0.toFixed(3)} / ${i1.toFixed(3)}`);
      // правка мышью: текст на первой странице
      await goto(doc, 0);
      const n0 = (doc.pages[0].edits || []).length;
      ed.setTool('text');
      await click(P(doc, 0, 60, 60)); await sleep(250);
      await keys('Проверка ДокКонв');
      await key('Escape'); await sleep(250);
      const added = (doc.pages[0].edits || []).length === n0 + 1 && doc.pages[0].edits.at(-1).text === 'Проверка ДокКонв';
      await key('Z', ['control']); await sleep(150);
      const undone = (doc.pages[0].edits || []).length === n0;
      await key('Y', ['control']); await sleep(150);
      check(`${name}: правка текста мышью, отмена и повтор`, added && undone && (doc.pages[0].edits || []).length === n0 + 1);
      // сохранение и экспорт (большие документы — первые 15 страниц)
      const part = doc.pages.slice(0, 15);
      const saved = `${out}_saved.pdf`;
      const w = await app.writePdf(doc, saved).catch(e => ({ error: e.message }));
      const inf = await core('info', { path: saved }).catch(e => ({ error: e.message }));
      check(`${name}: сохранение PDF`, inf.pages === doc.pages.length, w?.error || inf.error || `${inf.pages} стр.`);
      for (const fmt of ['docx', 'xlsx', 'dwg']) {
        app.testHooks = { ...(app.testHooks || {}), saveAs: `${out}.${fmt}` };
        const r = await app.exportAs(fmt, part.length < doc.pages.length ? part : null);
        delete app.testHooks.saveAs;
        const err = document.querySelector('.toast.error:last-child')?.textContent;
        check(`${name}: экспорт ${fmt.toUpperCase()}${part.length < doc.pages.length ? ' (15 стр.)' : ''}`, r && (r.check?.ok || r.sheets), err || JSON.stringify(r?.check || {}));
      }
      app.testHooks.printToPdf = `${out}_print.pdf`;
      app.lastPrint = null;
      await app.print(part.length < doc.pages.length ? part.map(p => p.uid) : null);
      delete app.testHooks.printToPdf;
      check(`${name}: печать`, app.lastPrint?.ok, JSON.stringify(app.lastPrint));
    } catch (e) {
      check(`${name}: проверка без исключений`, false, e.stack || String(e));
    }
    doc.history.markClean();
    await app.closeDoc(doc);
  }
}
