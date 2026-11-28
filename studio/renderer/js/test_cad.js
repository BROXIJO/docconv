// Чертёж DWG в программе как обычный PDF (часть cad, запускается отдельно: --test-part=cad).
// Лист A0 из 4.dwg: открытие, надписи — текст, плавное увеличение до 800 % без потери чёткости
// (видимая часть дорисовывается в полном разрешении), прокрутка при увеличении, правка строки штампа
// и новые детали, сохранение — правки в файле.
const sleep = ms => new Promise(r => setTimeout(r, ms));
const frame = () => new Promise(r => requestAnimationFrame(r));
async function until(cond, timeout = 30000) {
  const t = performance.now();
  while (!cond()) { if (performance.now() - t > timeout) throw new Error('timeout ' + cond); await frame(); }
}
const core = (m, p) => window.host.core(m, p);

export async function runCad(app, { root, check, mouse, drag, click, report }) {
  const S = report.scenarios.cad = {};
  const ed = app.editor, v = app.viewer, dpr = window.devicePixelRatio || 1;
  const key = (code, mods = []) => mouse([{ type: 'keyDown', keyCode: code, modifiers: mods }, { type: 'keyUp', keyCode: code, modifiers: mods }, { wait: 60 }]);
  const keys = async t => { const ev = []; for (const ch of t) ev.push({ type: 'char', keyCode: ch }, { wait: 6 }); await mouse(ev); };
  const src = `${root}\\out\\user\\dwg3\\4.dwg`;
  const t0 = performance.now();
  const [doc] = await app.openPaths([src]);
  S.open_ms = Math.round(performance.now() - t0);
  check('DWG открыт как лист PDF (A0)', doc?.pages.length === 1 && Math.round(doc.pages[0].w * 25.4 / 72) === 1189, `${doc?.pages.length} стр. за ${S.open_ms} мс`);
  const page = doc.pages[0];
  const node = () => v.nodes.get(page.uid);
  const P = (x, y) => { const n = node(), r = n.getBoundingClientRect(); return { x: r.left + x * n._k, y: r.top + y * n._k }; };
  const o = await ed.objectsReady(page);
  const all = o.spans.map(s => s.text).join(' ');
  check('надписи чертежа — текст (штамп, экспликация помещений)', /Л-41\/25-19/.test(all) && /Экспликация/.test(all), `${o.spans.length} строк`);

  // ---------------------------------------------------------------- увеличение
  v.fitWidth();
  await until(() => node()?._key, 60000);
  const base = node().firstChild;
  check('лист на экране: изображение всего листа не больше 4096 точек', Math.max(base.width, base.height) <= 4096, `${base.width}×${base.height}`);
  // колесо с Ctrl: 15 шагов к штампу (правый нижний угол), как пользователь
  const target = [page.w * 0.88, page.h * 0.95];
  let maxStep = 0, maxGap = 0, last = performance.now(), zooming = true;
  (async () => { while (zooming) { await frame(); const t = performance.now(); maxGap = Math.max(maxGap, t - last); last = t; } })();
  for (let i = 0; i < 15; i++) {
    const p = P(...target);
    const t = performance.now();
    v.zoomBy(1.2, p.x, p.y);
    maxStep = Math.max(maxStep, performance.now() - t);
    await sleep(35);
  }
  zooming = false;
  S.zoom = +v.zoom.toFixed(2); S.zoom_step_ms = Math.round(maxStep); S.zoom_frame_gap_ms = Math.round(maxGap);
  check('увеличение колесом идёт плавно (шаг < 50 мс, без подвисаний кадров > 120 мс)', maxStep < 50 && maxGap < 120,
    `до ${Math.round(v.zoom * 100)} %: шаг ${S.zoom_step_ms} мс, наибольший перерыв кадров ${S.zoom_frame_gap_ms} мс`);
  const t1 = performance.now();
  const sharp = () => { const n = node(), off = v.offsets[doc.pages.indexOf(page)]; return n?._det && n._det.ow === off.w; };
  await until(sharp, 20000);
  S.sharp_ms = Math.round(performance.now() - t1);
  const det = node().children[1];
  const dens = det.width / parseFloat(det.style.width);
  check('после остановки видимая часть чёткая (полное разрешение экрана)', det.style.display === 'block' && Math.abs(dens - dpr) < 0.02 && Math.max(base.width, base.height) <= 4096,
    `через ${S.sharp_ms} мс; ${det.width}×${det.height} точек на ${det.style.width}×${det.style.height}`);
  await window.host.test.shot('cad_zoom.png');
  // прокрутка увеличенного листа
  const t2 = performance.now();
  v.el.scrollLeft -= v.el.clientWidth * 1.5;
  v.el.scrollTop -= v.el.clientHeight * 1.2;
  v.el.dispatchEvent(new Event('scroll'));
  await sleep(120);
  const covers = () => {
    const n = node(), d = n._det, off = v.offsets[doc.pages.indexOf(page)];
    if (!d || d.ow !== off.w) return false;
    const innerW = parseFloat(v.inner.style.width) || v.el.clientWidth, px = Math.round((innerW - off.rowW) / 2) + off.x;
    const vx0 = Math.max(0, v.el.scrollLeft - px), vy0 = Math.max(0, v.el.scrollTop - off.y);
    return d.r.x <= vx0 + 1 && d.r.y <= vy0 + 1 && d.r.x + d.r.w >= Math.min(off.w, vx0 + v.el.clientWidth) - 1 && d.r.y + d.r.h >= Math.min(off.h, vy0 + v.el.clientHeight) - 1;
  };
  await until(covers, 20000);
  S.pan_ms = Math.round(performance.now() - t2);
  check('прокрутка при увеличении: новая часть листа чёткая', true, `${S.pan_ms} мс`);
  // 800 %
  v.setZoom(8);
  await sleep(200);
  await until(sharp, 20000);
  check('800 %: лист не превращается в огромное изображение, видимое — чётко', Math.max(base.width, base.height) <= 4096 && node().children[1].style.display === 'block',
    `база ${base.width}×${base.height}, видимая часть ${node().children[1].width}×${node().children[1].height}`);
  await window.host.test.shot('cad_zoom800.png');

  // ---------------------------------------------------------------- правка: строка штампа и новые детали
  v.setZoom(1.5);
  await sleep(300);
  const sp = o.spans.find(s => s.text.startsWith('Отопление. План'));
  check('строка штампа найдена для правки', !!sp, sp?.text);
  if (sp) {
    const vr = v.el.getBoundingClientRect();
    const n = node(), off = v.offsets[doc.pages.indexOf(page)];
    const innerW = parseFloat(v.inner.style.width) || v.el.clientWidth;
    v.el.scrollLeft = Math.round((innerW - off.rowW) / 2) + off.x + (sp.bbox[0] + sp.bbox[2]) / 2 * n._k - vr.width / 2;
    v.el.scrollTop = off.y + (sp.bbox[1] + sp.bbox[3]) / 2 * n._k - vr.height / 2;
    await sleep(400);
    await click({ x: vr.left + 8, y: vr.top + 100 }); await sleep(60);
    await key('E');
    await click(P((sp.bbox[0] + sp.bbox[2]) / 2, (sp.bbox[1] + sp.bbox[3]) / 2));
    await until(() => ed.editing?.el, 8000);
    await key('End'); await keys(' (изм.)'); await key('Return');
    await sleep(300);
    const te = doc.pages[0].edits?.find(e => e.type === 'textedit');      // страница после правки — новый объект
    check('правка строки штампа инструментом «Править текст»', te?.text === sp.text + ' (изм.)', te?.text);
    // новая деталь — прямоугольник рядом со штампом
    await key('R');
    const a = P(sp.bbox[0], sp.bbox[1] - 40), b = P(sp.bbox[0] + 80, sp.bbox[1] - 12);
    await drag(a, b);
    await sleep(200);
    await key('Escape');
    check('новая деталь (прямоугольник) добавлена', doc.pages[0].edits?.some(e => e.type === 'rect'));
    await window.host.test.shot('cad_edit.png');
    const out = `${root}\\out\\user\\dwg3\\4_ui_edited.pdf`;
    await app.writePdf(doc, out);
    const res = await core('page_objects', { src: out, index: 0 });
    const texts = res.spans.map(s => s.text);
    check('сохранённый PDF: новая строка на месте старой, остальные надписи — текст', texts.includes(sp.text + ' (изм.)') && !texts.includes(sp.text) && texts.length > 300,
      `${texts.length} строк`);
  }
  doc.history.markClean();
  await app.closeDoc(doc);
}
