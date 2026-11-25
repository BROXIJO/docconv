// Сценарий «проверка на реальном документе»: СП 50.13330.2024 (74 стр., out\user\sp50.pdf; если файла нет —
// pages_100.pdf). Контекстные меню (страницы, объекты, вкладки), буфер обмена страниц, копирование страницы
// картинкой, экспорт в Word/Excel через меню, и цепочка из разных действий: каждое отменяется (Ctrl+Z)
// и повторяется (Ctrl+Y) с точным сравнением состояния документа на каждом шаге.
const sleep = ms => new Promise(r => setTimeout(r, ms));
const frame = () => new Promise(r => requestAnimationFrame(r));
async function until(cond, timeout = 20000) {
  const t = performance.now();
  while (!cond()) { if (performance.now() - t > timeout) throw new Error('timeout ' + cond); await frame(); }
  return Math.round(performance.now() - t);
}
const core = (m, p) => window.host.core(m, p);

export async function runStage5(app, { D, TMP, root, check, mouse, drag: drag0, click, report }) {
  const S = report.scenarios.stage5 = {};
  const ed = app.editor;
  const drag = async (...a) => { await drag0(...a); await sleep(90); };
  const key = (code, mods = []) => mouse([{ type: 'keyDown', keyCode: code, modifiers: mods }, { type: 'keyUp', keyCode: code, modifiers: mods }, { wait: 60 }]);
  const keys = async t => { const ev = []; for (const ch of t) ev.push({ type: 'char', keyCode: ch }, { wait: 6 }); await mouse(ev); };
  const center = el => { const r = el.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; };
  const rclick = p => mouse([{ type: 'mouseMove', x: Math.round(p.x), y: Math.round(p.y) },
    { type: 'mouseDown', x: Math.round(p.x), y: Math.round(p.y), button: 'right', clickCount: 1 },
    { type: 'mouseUp', x: Math.round(p.x), y: Math.round(p.y), button: 'right', clickCount: 1 }, { wait: 120 }]);
  const menuItem = text => [...document.querySelectorAll('.ctx .ctx-item')].find(b => b.textContent.includes(text));
  const pick = async text => { const b = menuItem(text); if (!b) throw new Error('нет пункта меню: ' + text); await click(center(b)); await sleep(200); };
  const okDialog = async () => { await until(() => document.querySelector('.modal-back.in .btn.primary'), 4000); await sleep(150); const b = [...document.querySelectorAll('.modal-back.in .btn.primary')].at(-1); await click(center(b)); await sleep(250); };
  const nodeOf = (doc, i) => app.viewer.nodes.get(doc.pages[i].uid);
  const P = (doc, i, x, y) => { const n = nodeOf(doc, i), r = n.getBoundingClientRect(); return { x: r.left + x * n._k, y: r.top + y * n._k }; };
  const at = async (doc, i, y) => { app.viewer.scrollToUid(doc.pages[i].uid, false); await sleep(200); const n = nodeOf(doc, i), v = app.viewer.el; v.scrollTop = Math.max(0, app.viewer.offsets[i].y + y * n._k - v.clientHeight / 2); await sleep(200); };
  const thumb = uid => [...app.thumbs.cells.values()].find(c => c.dataset.uid === uid);
  const thumbMenu = async uid => {                    // миниатюра в видимой области → ПКМ → меню страницы
    app.thumbs.scrollToUid(uid); await sleep(250); app.thumbs.render(); await sleep(150);
    await rclick(center(thumb(uid)));
    await until(() => document.querySelector('.ctx .ctx-title'), 3000);
  };
  const focusViewer = async () => { const r = app.viewer.el.getBoundingClientRect(); await click({ x: r.left + 6, y: r.top + 120 }); await sleep(40); };
  const step = name => { S.step = name; console.log('[stage5] ' + name); };
  const dog = setTimeout(() => { check(`проверка на документе: шаг «${S.step}» завис`, false); report.failed = report.checks.filter(c => !c.ok).length; window.host.test.done(report); }, 420000);
  app.testHooks = {};
  localStorage.setItem('snap', '0');

  const src = `${root}\\out\\user\\sp50.pdf`;
  let doc;
  try { [doc] = await app.openPaths([src]); } catch {}
  if (!doc) [doc] = await app.openPaths([`${D}\\pages_100.pdf`]);
  await until(() => [...app.viewer.nodes.values()].some(n => n._key));
  app.viewer.fitWidth(); app.viewer.el.scrollTop = 0; await sleep(400);
  const N0 = doc.pages.length;
  S.doc = doc.title; S.pages = N0;
  check('документ открыт', N0 > 10, `${doc.title}: ${N0} стр.`);

  // ================================================================ экспорт через меню «Экспорт»
  step('экспорт');
  for (const [fmt, label] of [['docx', 'Word'], ['xlsx', 'Excel']]) {
    app.testHooks = { saveAs: `${TMP}\\stage5_full.${fmt}` };
    const dd = document.querySelector('#topbar .dropdown');
    await click(center(dd.querySelector('button'))); await sleep(150);
    const item = [...dd.querySelectorAll('.menu button')].find(b => b.textContent.includes(label));
    const t0 = performance.now(); app.lastExport = null;
    await click(center(item));
    await until(() => app.lastExport || document.querySelector('.toast.error'), 120000);
    S[`export_${fmt}_ms`] = Math.round(performance.now() - t0);
    const r = app.lastExport;
    check(`экспорт в ${label} через меню: весь документ, файл открывается`, r?.check?.ok && (fmt === 'docx' ? r.check.pages === N0 : r.check.sheets === N0),
      r ? `${JSON.stringify(r.check)}, ${S[`export_${fmt}_ms`]} мс` : document.querySelector('.toast.error')?.textContent);
  }
  app.testHooks = {};

  // ================================================================ контекстное меню страниц
  step('меню страниц');
  S.ctx_events = [];
  addEventListener('contextmenu', e => S.ctx_events.push(`${e.target.className || e.target.tagName}@${e.clientX},${e.clientY} prevented=${e.defaultPrevented}`), true);
  S.blur = 0; addEventListener('blur', () => S.blur++);
  const t2 = thumb(doc.pages[1].uid) || thumb(doc.pages[0].uid);
  S.t2 = JSON.stringify(t2?.getBoundingClientRect());
  await rclick(center(t2)); await sleep(200);
  S.after = document.querySelectorAll('.ctx').length;
  await window.host.test.shot('40_context_menu.png');
  check('ПКМ по миниатюре — меню страницы', document.querySelector('.ctx') && menuItem('Копировать') && menuItem('Экспорт в Word') && menuItem('Удалить'),
    [...document.querySelectorAll('.ctx .ctx-item')].length + ' пунктов');
  await pick('Копировать как изображение');
  await until(async () => true, 100); await sleep(700);
  let types = [];
  try { types = (await navigator.clipboard.read()).flatMap(i => i.types); } catch (e) { types = [String(e.message)]; }
  check('«Копировать как изображение» — картинка в буфере обмена', types.includes('image/png'), types.join(', '));
  // выбрать стр. 3–4 и экспортировать их в Excel из меню
  app.select(doc, [doc.pages[2].uid, doc.pages[3].uid], doc.pages[2].uid); await sleep(200);
  app.testHooks = { saveAs: `${TMP}\\stage5_p34.xlsx` }; app.lastExport = null;
  await rclick(center(thumb(doc.pages[2].uid)));
  await pick('Экспорт в Excel');
  await until(() => app.lastExport, 60000);
  check('меню страниц: экспорт выделенных страниц в Excel', app.lastExport?.check?.ok && app.lastExport.check.sheets === 2, JSON.stringify(app.lastExport?.check));
  app.testHooks = { saveAs: `${TMP}\\stage5_p34_img` };
  await rclick(center(thumb(doc.pages[2].uid)));
  await pick('Сохранить как изображения');
  await until(() => !document.querySelector('#busy.in'), 30000); await sleep(300);
  app.testHooks = {};

  // ================================================================ цепочка действий + отмена/повтор
  step('отмена и повтор');
  const snap = () => JSON.stringify({ pages: doc.pages.map(p => [p.uid, p.kind, p.src || '', p.index ?? '', p.rotate, (p.edits || []).map(e => JSON.stringify(e))]), marks: doc.marks || null });
  const states = [snap()], labels = [];
  const did = async (label, fn) => { const before = doc.history.undoStack.length; await fn(); await sleep(150); labels.push(label); states.push(snap()); return doc.history.undoStack.length - before; };
  const steps = [];
  steps.push(await did('перенос в конец (меню)', async () => { app.select(doc, [doc.pages[2].uid], doc.pages[2].uid); await thumbMenu(doc.pages[2].uid); await pick('Переместить в конец'); }));
  steps.push(await did('поворот (Ctrl+Shift++)', async () => { app.select(doc, [doc.pages[0].uid], doc.pages[0].uid); app.thumbs.el.focus(); await key('=', ['control', 'shift']); }));
  steps.push(await did('дублирование (Ctrl+D)', async () => { app.thumbs.el.focus(); await key('D', ['control']); }));
  steps.push(await did('копировать и вставить страницы', async () => { app.select(doc, [doc.pages[4].uid], doc.pages[4].uid); app.thumbs.el.focus(); await key('C', ['control']); app.select(doc, [doc.pages[6].uid], doc.pages[6].uid); await key('V', ['control']); }));
  steps.push(await did('вырезать страницу (Ctrl+X)', async () => { app.select(doc, [doc.pages[8].uid], doc.pages[8].uid); app.thumbs.el.focus(); await key('X', ['control']); }));
  steps.push(await did('удаление (Delete)', async () => { app.select(doc, [doc.pages[9].uid], doc.pages[9].uid); app.thumbs.el.focus(); await key('Delete'); }));
  steps.push(await did('пустая страница (меню)', async () => { await thumbMenu(doc.pages[1].uid); await pick('Вставить пустую страницу'); await okDialog(); }));
  // правка содержимого на стр. 5
  const pi = 5;
  await at(doc, pi, 300);
  steps.push(await did('прямоугольник', async () => { await focusViewer(); await key('R'); await drag(P(doc, pi, 80, 280), P(doc, pi, 220, 340)); }));
  steps.push(await did('правка строки текста', async () => {
    await focusViewer(); await key('E');
    const o = await ed.objectsReady(doc.pages[pi]);
    const sp = o.spans.find(s => s.text.length > 12 && s.bbox[1] > 120);
    await at(doc, pi, sp.bbox[1]);
    await click(P(doc, pi, (sp.bbox[0] + sp.bbox[2]) / 2, (sp.bbox[1] + sp.bbox[3]) / 2));
    await until(() => ed.editing?.el, 5000);
    await key('End'); await keys(' (изм.)'); await key('Return');
    S.textedit = doc.pages[pi].edits?.find(e => e.type === 'textedit')?.text;
  }));
  steps.push(await did('сокрытие области', async () => { await at(doc, pi, 300); await focusViewer(); await key('X'); await drag(P(doc, pi, 300, 280), P(doc, pi, 420, 320)); await key('Escape'); }));
  steps.push(await did('заметка (ПКМ → «Заметка здесь»)', async () => {
    await rclick(P(doc, pi, 582, 300)); await pick('Заметка здесь');          // правое поле листа — пусто
    await until(() => document.querySelector('.modal-back.in .note-dlg'), 4000); await sleep(150);
    await keys('Проверить'); await okDialog();
  }));
  steps.push(await did('на передний план (ПКМ по объекту)', async () => {
    const rc = doc.pages[pi].edits.find(e => e.type === 'rect');
    await at(doc, pi, 310); await focusViewer(); await key('V'); await sleep(150);
    // точка внутри прямоугольника, где сверху именно он (не правленая строка и не заметка)
    let pt = null;
    for (let y = 282; y < 340 && !pt; y += 4) for (let x = 82; x < 220 && !pt; x += 6) {
      const q = P(doc, pi, x, y), hit = document.elementFromPoint(q.x, q.y)?.closest('.ed');
      if (hit?.dataset.id === rc.id) pt = q;
    }
    await rclick(pt || P(doc, pi, 150, 310));
    await pick('На передний план');                    // прямоугольник создан раньше строки, сокрытия и заметки
    S.rect_last = doc.pages[pi].edits.at(-1)?.id === rc.id;
  }));
  steps.push(await did('оформление (водяной знак)', async () => {
    const m = app.tools.marksDialog(app);
    await until(() => document.querySelector('.marks-dlg'), 4000);
    const inp = document.querySelector('.marks-form input[type=text]'); await click(center(inp)); await keys('КОПИЯ');
    await okDialog(); await m;
  }));
  const N = labels.length;
  const single = steps.every(n => n === 1);
  check('цепочка действий: каждое — один шаг истории', single, labels.map((l, i) => `${l}: ${steps[i]}`).filter((_, i) => steps[i] !== 1).join('; ') || `${N} действий`);
  check('на передний план через меню объекта', S.rect_last);
  check('правка строки на реальном документе', /\(изм\.\)$/.test(S.textedit || ''), S.textedit);
  await focusViewer();
  let undoBad = [];
  for (let i = N; i >= 1; i--) {
    await key('Z', ['control']); await sleep(120);
    if (snap() !== states[i - 1]) undoBad.push(labels[i - 1]);
  }
  check(`отмена Ctrl+Z: все ${N} действий отменены, документ как до них`, !undoBad.length && snap() === states[0], undoBad.join(', '));
  let redoBad = [];
  for (let i = 1; i <= N; i++) {
    await key('Y', ['control']); await sleep(120);
    if (snap() !== states[i]) redoBad.push(labels[i - 1]);
  }
  check(`повтор Ctrl+Y: все ${N} действий вернулись`, !redoBad.length && snap() === states[N], redoBad.join(', '));
  for (let i = 0; i < 3; i++) await key('Z', ['control', 'shift']);            // Ctrl+Shift+Z — тоже повтор
  check('Ctrl+Shift+Z — повтор (ничего лишнего)', snap() === states[N]);
  const out = `${TMP}\\stage5_saved.pdf`;
  app.testHooks = { redact: { ok: true, sanitize: null } };
  await app.writePdf(doc, out);
  app.testHooks = {};
  const info = await core('info', { path: out });
  check('сохранение после правок и отмен', info.pages === doc.pages.length, `${info.pages} стр.`);

  // ================================================================ меню вкладки
  step('меню вкладки');
  const tab = document.querySelector('.tab.active');
  await rclick(center(tab));
  check('ПКМ по вкладке — меню', menuItem('Закрыть другие') && menuItem('Показать в папке'));
  await key('Escape');
  document.querySelectorAll('.ctx').forEach(x => x.remove());
  step('конец');
  doc.history.markClean();
  for (const d of [...app.docs]) { d.history.markClean(); await app.closeDoc(d); }
  localStorage.setItem('snap', '1');
  clearTimeout(dog);
}
