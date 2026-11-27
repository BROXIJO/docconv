// Проверки 2.0.3: объединение сразу нескольких файлов, подпись WMF/EMF, несколько объектов сразу,
// «не печатать и не экспортировать», печать (вместо принтера — PDF через тот же путь печати).
const sleep = ms => new Promise(r => setTimeout(r, ms));
const frame = () => new Promise(r => requestAnimationFrame(r));
async function until(cond, timeout = 15000) {
  const t = performance.now();
  while (!cond()) { if (performance.now() - t > timeout) throw new Error('timeout ' + cond); await frame(); }
}
const core = (m, p) => window.host.core(m, p);

export async function runNew(app, { D, TMP, root, check, mouse, drag: drag0, click, report }) {
  const S = report.scenarios.new = {};
  const ed = app.editor;
  const drag = async (...a) => { await drag0(...a); await sleep(90); };
  const key = (code, mods = []) => mouse([{ type: 'keyDown', keyCode: code, modifiers: mods }, { type: 'keyUp', keyCode: code, modifiers: mods }, { wait: 60 }]);
  const nodeOf = (doc, i) => app.viewer.nodes.get(doc.pages[i].uid);
  const P = (doc, i, x, y) => { const n = nodeOf(doc, i), r = n.getBoundingClientRect(); return { x: r.left + x * n._k, y: r.top + y * n._k }; };
  const at = async (doc, i, y) => { const n = nodeOf(doc, i), v = app.viewer.el; v.scrollTop = Math.max(0, app.viewer.offsets[i].y + y * n._k - v.clientHeight / 2); await sleep(250); };
  localStorage.setItem('snap', '0');

  // ---------------------------------------------------------------- объединение без открытого документа
  for (const d of [...app.docs]) { d.history.markClean(); await app.closeDoc(d); }
  app.testHooks = { ...(app.testHooks || {}), mergeOk: true };
  const files = [`${D}\\pages_1.pdf`, `${root}\\out\\core\\langs\\formats.pdf`];
  const doc = await app.mergeFilesDialog(files);
  await until(() => [...app.viewer.nodes.values()].some(n => n._key));
  app.viewer.fitWidth(); await sleep(300);
  check('объединение со старта: новый документ из двух файлов, закладка на каждый файл, не сохранён',
    doc && app.docs.length === 1 && doc.pages.length === 8 && doc.toc.filter(t => t.level === 1).length === 2 && doc.history.dirty,
    `${doc?.pages.length} стр., закладок ${doc?.toc.length}`);
  check('кнопка «Объединить» доступна без открытого документа', !document.querySelector('[data-act] .i, [title^="Объединить файлы (Ctrl+Shift+I)"]')?.disabled);

  // ---------------------------------------------------------------- подпись / картинка WMF и EMF
  for (const [ext, f] of [['wmf', `${root}\\out\\core\\wmf\\sig.wmf`], ['emf', `${root}\\out\\core\\wmf\\sig.emf`]]) {
    app.testHooks.imagePath = f;
    const n0 = doc.pages[app.viewer.currentIndex ?? 0].edits?.length || 0;
    await ed.insertImage();
    await sleep(200);
    const e = ed.editOf();
    check(`картинка из ${ext.toUpperCase()} вставлена`, e?.type === 'image' && /^data:image\//.test(e.data) && e.rect[2] - e.rect[0] > 20, e?.type);
    void n0;
  }
  delete app.testHooks.imagePath;
  ed.select(null);

  // ---------------------------------------------------------------- несколько объектов
  const uid = doc.pages[0].uid;
  await at(doc, 0, 300);
  const mk = (id, x, y) => ({ id, type: 'rect', rect: [x, y, x + 60, y + 40], stroke: '#e5372b', width: 2, fill: '#ffd400' });
  const base = doc.pages[0].edits || [];
  ed.commit(uid, [...base, mk('m1', 100, 200), mk('m2', 200, 200), mk('m3', 300, 200)], 'тест: три прямоугольника');
  app.viewer.refreshOverlays(); await sleep(250);
  await click(P(doc, 0, 130, 220)); await sleep(120);
  await click(P(doc, 0, 230, 220), ['shift']); await sleep(150);
  check('Shift+щелчок: выделены два объекта', ed.multi.size === 2 && ed.multi.has('m1') && ed.multi.has('m2'), [...ed.multi].join(','));
  check('у группы — рамки без маркеров размера', nodeOf(doc, 0).querySelectorAll('.selui').length === 2 && !nodeOf(doc, 0).querySelector('.selui .handle'));
  const steps0 = doc.history.undoStack.length;
  await drag(P(doc, 0, 130, 220), P(doc, 0, 130, 260));
  const p0 = doc.pages[0].edits;
  const r1 = p0.find(e => e.id === 'm1').rect, r2 = p0.find(e => e.id === 'm2').rect, r3 = p0.find(e => e.id === 'm3').rect;
  check('перетаскивание группы двигает оба объекта одним шагом', r1[1] > 225 && r2[1] > 225 && r3[1] === 200 && doc.history.undoStack.length === steps0 + 1, `${r1[1]} ${r2[1]} ${r3[1]}`);
  await key('C', ['control']);
  check('Ctrl+C: в буфере оба объекта', Array.isArray(ed.clip) && ed.clip.length === 2);
  const n1 = doc.pages[0].edits.length;
  await key('V', ['control']); await sleep(150);
  check('Ctrl+V: вставлены оба, новые выделены', doc.pages[0].edits.length === n1 + 2 && ed.multi.size === 2 && ![...ed.multi].some(id => id.startsWith('m')), `${doc.pages[0].edits.length - n1}`);
  await key('Delete'); await sleep(120);
  check('Delete: удалены оба вставленных', doc.pages[0].edits.length === n1);
  // рамка выделения по пустому месту
  await at(doc, 0, 300);
  const st = P(doc, 0, 80, 150), under = document.elementFromPoint(st.x, st.y);
  S.band_start = `${under?.tagName}.${under?.getAttribute('class')} ${JSON.stringify(doc.pages[0].edits.map(e => [e.id, e.type, (e.rect || []).map(Math.round)]))}`;
  const origMove = ed.onMove.bind(ed); let kinds = new Set();
  ed.onMove = ev => { if (ed.drag) kinds.add(ed.drag.kind + (ed.drag.moved ? '+' : '')); return origMove(ev); };
  await drag(st, P(doc, 0, 420, 330));
  ed.onMove = origMove;
  check('рамка по пустому месту выделяет объекты внутри', ed.multi.size >= 3 && ['m1', 'm2', 'm3'].every(id => ed.multi.has(id)), `${[...ed.multi].join(',')} | ${[...kinds].join(',')} | ${S.band_start.slice(0, 300)}`);
  const n2 = doc.pages[0].edits.length;
  await key('Delete'); await sleep(120);
  await key('Z', ['control']); await sleep(150);
  check('удаление группы отменяется одним Ctrl+Z', doc.pages[0].edits.length === n2, `${doc.pages[0].edits.length}/${n2}`);
  ed.select(null);
  // Ctrl+A — все объекты листа
  await click(P(doc, 0, 500, 700)); await sleep(80);
  await key('A', ['control']); await sleep(120);
  check('Ctrl+A с инструментом «Выбор» — все объекты листа', ed.multi.size === doc.pages[0].edits.filter(e => e.type !== 'ocr').length, `${ed.multi.size}`);
  ed.select(null);
  // копирование на другой лист — на то же место (подписи не съезжают); повторная вставка на тот же лист — со сдвигом
  ed.commit(uid, [...doc.pages[0].edits, { id: 'sig1', type: 'image', rect: [400, 740, 480, 770], data: doc.pages[0].edits.find(e => e.type === 'image')?.data || 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', opacity: 1 }], 'тест: подпись');
  ed.selectMany(uid, ['sig1', 'm1']);
  await ed.copySelection();
  const uid2 = doc.pages[1].uid, k0 = (doc.pages[1].edits || []).length;
  app.viewer.scrollToUid?.(uid2);
  ed.pasteClip(uid2);
  const pasted = doc.pages[1].edits.slice(k0);
  const src = doc.pages[0].edits.filter(e => e.id === 'sig1' || e.id === 'm1');
  const same = pasted.length === 2 && pasted.every(p => src.some(s => s.type === p.type && s.rect.every((v, i) => Math.abs(v - p.rect[i]) < 0.01)));
  ed.pasteClip(uid2);
  const again = doc.pages[1].edits.slice(k0 + 2);
  const shifted = again.length === 2 && again.every(p => pasted.some(q => q.type === p.type && Math.abs(p.rect[0] - q.rect[0] - 10) < 0.01));
  check('копирование на другой лист — на то же место, повторная вставка на этот лист — со сдвигом', same && shifted,
    `${JSON.stringify(pasted.map(e => e.rect.map(Math.round)))} ← ${JSON.stringify(src.map(e => e.rect.map(Math.round)))}`);
  ed.select(null);

  // ---------------------------------------------------------------- «не печатать и не экспортировать»
  ed.selectMany(uid, ['m3']);
  ed.setNoprint(true);
  await sleep(150);
  const e3 = doc.pages[0].edits.find(e => e.id === 'm3');
  check('отметка «не печатать»: свойство и вид на экране', e3.noprint === true && nodeOf(doc, 0).querySelector('.ed[data-id="m3"]')?.classList.contains('noprint'));
  const job = await core('print_pages', { pages: doc.spec([doc.pages[0]]), dpi: 72 });
  const img = await createImageBitmap(await (await fetch(window.host.docUrl(job.pages[0].path))).blob());
  const c = document.createElement('canvas'); c.width = img.width; c.height = img.height; c.getContext('2d').drawImage(img, 0, 0);
  const px = (x, y) => [...c.getContext('2d').getImageData(Math.round(x * img.width / doc.pages[0].w), Math.round(y * img.height / doc.pages[0].h), 1, 1).data];
  const a = px(330, 220), b = px(130, 245);
  check('печать: объект «не печатать» не выводится, обычный — выводится', !(a[0] > 200 && a[2] < 80) && b[0] > 200 && b[2] < 80, `${a} / ${b}`);

  // ---------------------------------------------------------------- печать
  const out = `${TMP}\\print_test.pdf`;
  app.testHooks.printToPdf = out;
  app.activate(doc);
  await app.print();
  await until(() => app.lastPrint, 60000);
  delete app.testHooks.printToPdf;
  const info = await core('info', { path: out }).catch(e => ({ error: e.message }));
  S.print = info;
  const sizes = info.sizes || [];
  const want = doc.pages.map(p => [p.w, p.h]);
  const sameSizes = sizes.length === want.length && sizes.every((s, i) => Math.abs(s[0] - want[i][0]) < 3 && Math.abs(s[1] - want[i][1]) < 3);
  check('печать: все страницы, каждая на листе своего размера (A4, A3, A5, Letter…)', app.lastPrint?.ok && sameSizes, `${sizes.length} стр.: ${JSON.stringify(sizes.slice(0, 8))}`);

  doc.history.markClean(); await app.closeDoc(doc);
  delete app.testHooks.mergeOk;

  // ---------------------------------------------------------------- чертежи AutoCAD: DWG/DXF ⇄ страницы
  const cst = await core('cad_status', {});
  S.cad = cst;
  const [dw] = await app.openPaths([`${root}\\out\\core\\dwg\\plan.dwg`]);
  const mm = p => [Math.round(p.w * 25.4 / 72), Math.round(p.h * 25.4 / 72)];
  check('DWG открыт: каждый лист — страница своего формата, названия листов — закладки',
    dw && dw.pages.length === 2 && mm(dw.pages[0]).join() === '420,297' && mm(dw.pages[1]).join() === '210,297' && dw.toc.map(t => t.title).join() === 'Лист1,Лист2',
    dw ? `${dw.pages.map(mm).join(' | ')} · ${dw.toc.map(t => t.title)} · ODA: ${cst.oda}` : 'не открыт');
  const [dx] = await app.openPaths([`${root}\\out\\core\\dwg\\plan.dxf`]);
  check('DXF открыт так же', dx && dx.pages.length === 2);
  if (dx) { dx.history.markClean(); await app.closeDoc(dx); }
  if (dw) {
    app.activate(dw);
    for (const fmt of cst.oda ? ['dwg', 'dxf'] : ['dxf']) {
      const out = `${TMP}\\cad_export.${fmt}`;
      app.testHooks.saveAs = out;
      const r = await app.exportAs(fmt);
      delete app.testHooks.saveAs;
      const back = r ? await core('import', { path: out }).catch(e => ({ error: e.message })) : null;
      check(`экспорт в ${fmt.toUpperCase()}: листы чертежа, файл снова открывается`, r?.sheets === 2 && back?.pages === 2, JSON.stringify(back?.error || back?.sizes));
    }
    dw.history.markClean(); await app.closeDoc(dw);
  }
  localStorage.setItem('snap', '1');
}
