// Сценарий этапа 3: формы, сокрытие, поиск (в т.ч. по OCR), замена, оформление, сравнение,
// сжатие, пакетная обработка. Мышь и клавиатура — настоящие события; результат сверяется с файлами.
// Исходные файлы форм, скана и версий создаёт tests\test_core_stage3.py (out\core\stage3\fixtures).
import * as tools from './tools.js';

const sleep = ms => new Promise(r => setTimeout(r, ms));
const frame = () => new Promise(r => requestAnimationFrame(r));
async function until(cond, timeout = 30000) {
  const t = performance.now();
  while (!cond()) { if (performance.now() - t > timeout) throw new Error('timeout ' + cond); await frame(); }
  return Math.round(performance.now() - t);
}
const MM = 25.4 / 72;
const core = (m, p) => window.host.core(m, p);

export async function runStage3(app, { D, TMP, root, check, mouse, drag: drag0, click, report }) {
  const FX = `${root}\\out\\core\\stage3\\fixtures`;
  const drag = async (...a) => { await drag0(...a); await sleep(90); };
  const S = report.scenarios.stage3 = {};
  const ed = app.editor;
  const key = (code, mods = []) => mouse([{ type: 'keyDown', keyCode: code, modifiers: mods }, { type: 'keyUp', keyCode: code, modifiers: mods }, { wait: 40 }]);
  const keys = async text => { const ev = []; for (const ch of text) ev.push({ type: 'char', keyCode: ch }, { wait: 6 }); await mouse(ev); };
  const center = el => { const r = el.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; };
  const nodeOf = (doc, i) => app.viewer.nodes.get(doc.pages[i].uid);
  const P = (doc, i, x, y) => { const n = nodeOf(doc, i), r = n.getBoundingClientRect(); return { x: r.left + x * n._k, y: r.top + y * n._k }; };
  const at = async (doc, i, y) => { const n = nodeOf(doc, i) || {}, v = app.viewer.el, k = n._k || app.viewer.offsets[i].w / doc.pages[i].w; v.scrollTop = Math.max(0, app.viewer.offsets[i].y + y * k - v.clientHeight / 2); await sleep(120); };
  const open = async path => { const [d] = await app.openPaths([path]); await until(() => [...app.viewer.nodes.values()].some(n => n._key)); app.viewer.fitWidth(); app.viewer.el.scrollTop = 0; await sleep(350); return d; };
  const menu = async text => {
    const dd = [...document.querySelectorAll('#toolbar .dropdown')].find(x => x.querySelector('.tools-menu'));
    await click(center(dd.firstChild)); await sleep(80);
    const b = [...dd.querySelectorAll('.tools-menu button')].find(x => x.textContent.includes(text));
    await click(center(b)); await sleep(150);
  };
  const focusViewer = async () => { const r = app.viewer.el.getBoundingClientRect(); await click({ x: r.left + 6, y: r.top + 120 }); await sleep(40); };
  const okDialog = async () => { const b = [...document.querySelectorAll('.modal-back .btn.primary')].at(-1); await click(center(b)); await sleep(220); };
  app.testHooks = {};
  // сторожевой таймер: если шаг завис, отчёт всё равно записывается (с именем шага)
  const step = name => { S.step = name; console.log('[stage3] ' + name); };
  const dog = setTimeout(() => { check(`этап 3: шаг «${S.step}» завис`, false); report.failed = report.checks.filter(c => !c.ok).length; window.host.test.done(report); }, 300000);

  // ================================================================ формы: заполнение на странице
  step('формы');
  {
    const doc = await open(`${FX}\\form.pdf`);
    await until(() => app.fieldsOf(doc.pages[0])?.length, 8000);
    await until(() => nodeOf(doc, 0)?.querySelector('.forms .ff'), 5000);
    const box = nodeOf(doc, 0).querySelector('.forms');
    check('формы: поля файла показаны поверх страницы', box.querySelectorAll('.ff').length === 5, `${box.querySelectorAll('.ff').length} полей`);
    const f = name => app.fieldsOf(doc.pages[0]).find(x => x.name === name);
    const el = name => box.querySelector(`[data-fx="${f(name).xref}"]`);
    // поле ввода стоит на рамке поля PDF
    const n = nodeOf(doc, 0), nr = n.getBoundingClientRect(), er = el('fio').getBoundingClientRect();
    const dx = Math.abs((er.left - nr.left) / n._k - f('fio').rect[0]) * MM, dy = Math.abs((er.top - nr.top) / n._k - f('fio').rect[1]) * MM;
    S.form_input_offset_mm = +Math.max(dx, dy).toFixed(3);
    check('формы: поле ввода на месте поля PDF', Math.max(dx, dy) < 0.3, `${S.form_input_offset_mm} мм`);
    await click(center(el('fio')));
    await keys('Иванов Иван');
    await key('Tab');
    await sleep(80);
    const fv = () => doc.pages[0].edits?.filter(e => e.type === 'formval') || [];
    check('формы: ввод с клавиатуры → значение поля (шаг истории)', fv().some(e => e.name === 'fio' && e.value === 'Иванов Иван'), JSON.stringify(fv().map(e => e.value)));
    await click(center(el('birth')));
    await keys('31.02.2020'); await key('Tab'); await sleep(60);
    check('формы: неверная дата не принимается', el('birth').classList.contains('bad') && !fv().some(e => e.name === 'birth'));
    await click(center(el('birth')));
    await key('A', ['control']); await keys('05.03.2026'); await key('Tab'); await sleep(60);
    check('формы: дата дд.мм.гггг', fv().some(e => e.name === 'birth' && e.value === '05.03.2026'));
    await click(center(el('agree'))); await sleep(60);
    check('формы: флажок щелчком', fv().some(e => e.name === 'agree' && e.value === true));
    const sel = el('city'); sel.value = 'Пермь'; sel.dispatchEvent(new Event('change'));   // выпадающий список Windows — системное окно
    await focusViewer(); await key('Z', ['control']); await sleep(60);
    check('формы: отмена (Ctrl+Z) возвращает значение в поле', !fv().some(e => e.name === 'city') && el('city').value !== 'Пермь');
    await key('Y', ['control']); await sleep(60);
    check('формы: повтор (Ctrl+Y)', el('city').value === 'Пермь');
    // новое поле инструментом «Поле формы»
    await focusViewer(); await key('F'); await sleep(60);
    check('формы: клавиша F — инструмент «Поле»', ed.tool === 'field');
    await at(doc, 0, 470);
    await drag(P(doc, 0, 160, 460), P(doc, 0, 330, 478));
    const nf = doc.pages[0].edits.at(-1);
    check('формы: поле нарисовано мышью и выделено', nf?.type === 'field' && ed.sel?.id === nf.id && Math.abs(nf.rect[0] - 160) < 1 && Math.abs(nf.rect[3] - 478) < 1, nf?.rect?.map(v => v.toFixed(1)).join(', '));
    const typeSel = document.querySelector('.props select'); typeSel.value = 'date'; typeSel.dispatchEvent(new Event('change')); await sleep(60);
    const nameInp = [...document.querySelectorAll('.props input[type=text]')][0];
    await click(center(nameInp)); await key('A', ['control']); await keys('Дата подачи'); await key('Tab'); await sleep(60);
    check('формы: тип и имя на панели свойств', doc.pages[0].edits.find(e => e.id === nf.id)?.ftype === 'date' && doc.pages[0].edits.find(e => e.id === nf.id)?.name === 'Дата подачи');
    const out = `${TMP}\\form_ui.pdf`;
    const t0 = performance.now();
    await app.writePdf(doc, out);
    S.form_save_ms = Math.round(performance.now() - t0);
    const ff = (await core('form_fields', { path: out })).pages[0];
    const v = nm => ff.find(x => x.name === nm);
    check('формы: значения и новое поле в сохранённом PDF', v('fio')?.value === 'Иванов Иван' && v('birth')?.value === '05.03.2026' && v('agree')?.value === true
      && v('city')?.value === 'Пермь' && v('Дата подачи')?.type === 'date', `${S.form_save_ms} мс; ${ff.map(x => `${x.name}=${x.value}`).join(', ')}`);
    // распознавание полей «плоской» формы
    const flat = await open(`${FX}\\flat_form.pdf`);
    await menu('Найти поля формы');
    await until(() => flat.pages[0].edits?.some(e => e.type === 'field'), 8000);
    const found = flat.pages[0].edits.filter(e => e.type === 'field');
    check('формы: «Найти поля» в плоской форме', found.length === 8 && found.filter(e => e.ftype === 'check').length === 2 && found.some(e => e.ftype === 'signature'), found.map(e => `${e.ftype}:${e.name}`).join(', '));
    await key('Z', ['control']);
    check('формы: найденные поля убираются одной отменой', !flat.pages[0].edits?.some(e => e.type === 'field'));
  }

  // ================================================================ сокрытие
  step('сокрытие');
  {
    const doc = await open(`${FX}\\redact.pdf`);
    await focusViewer(); await key('X'); await sleep(60);
    check('сокрытие: клавиша X — инструмент', ed.tool === 'redact');
    await until(() => { const o = ed.objects.get(`${doc.pages[0].src}|0`); return o && !o.then; });
    const objs = ed.objects.get(`${doc.pages[0].src}|0`);
    const mail = objs.words.find(w => w[4].startsWith('ivanov@'));
    await at(doc, 0, 160);
    await drag(P(doc, 0, mail[0] + 2, (mail[1] + mail[3]) / 2), P(doc, 0, mail[2] - 2, (mail[1] + mail[3]) / 2));
    const r1 = doc.pages[0].edits.at(-1);
    check('сокрытие: по тексту — точно по слову', r1?.type === 'redact' && Math.abs(r1.rects[0][0] - (mail[0] - 0.6)) < 0.01 && Math.abs(r1.rects[0][2] - (mail[2] + 0.6)) < 0.01, r1?.rects?.[0]?.map(x => x.toFixed(1)).join(', '));
    await at(doc, 0, 260);
    await drag(P(doc, 0, 340, 190), P(doc, 0, 430, 280));
    const r2 = doc.pages[0].edits.at(-1);
    const dev = Math.max(...[340, 190, 430, 280].map((v, i) => Math.abs(r2.rects[0][i] - v))) * MM;
    S.redact_area_mm = +dev.toFixed(3);
    check('сокрытие: область мышью', r2?.type === 'redact' && r2.id !== r1.id && dev < 0.3, `${S.redact_area_mm} мм`);
    check('сокрытие: инструмент остаётся (можно помечать подряд)', ed.tool === 'redact');
    const chip = document.querySelector('#doc-chip');
    check('сокрытие: счётчик пометок на панели', /К сокрытию: 2/.test(chip.textContent), chip.textContent);
    await key('Escape');
    const out = `${TMP}\\redact_ui.pdf`;
    app.testHooks = { redact: { ok: true, sanitize: { metadata: true, attachments: true, javascript: true } } };
    const t0 = performance.now();
    await app.writePdf(doc, out);
    S.redact_save_ms = Math.round(performance.now() - t0);
    app.testHooks = {};
    const rd = app.lastSave?.redaction;
    check('сокрытие: файл проверен после записи — чисто', rd?.ok && rd.areas === 2, `${S.redact_save_ms} мс; ${JSON.stringify(rd)}`);
    check('сокрытие: документ перечитан из сохранённого файла, история очищена', doc.pages[0].src.endsWith('redact_ui.pdf') && !doc.pages[0].edits?.length && !doc.history.canUndo);
    const s = await core('search', { pages: [{ kind: 'pdf', src: out, index: 0 }], query: 'ivanov', ocr: 'no' });
    check('сокрытие: скрытый адрес не находится в файле', s.count === 0);
  }

  // ================================================================ поиск, замена, скрыть все найденные
  step('поиск');
  {
    const doc = await open(`${D}\\pages_100.pdf`);
    await focusViewer();
    await key('F', ['control']); await sleep(60);
    check('поиск: Ctrl+F открывает строку поиска', app.search.isOpen && document.activeElement === app.search.input);
    const t0 = performance.now();
    await keys('Позиция 5:');
    await until(() => app.search.hits.length, 10000);
    S.search_100_ms = Math.round(performance.now() - t0) - 260;          // за вычетом паузы набора
    check('поиск: найдено на всех 100 страницах', app.search.hits.length === 100 && app.search.byUid.size === 100, `${app.search.hits.length} за ~${S.search_100_ms} мс (ядро ${app.search.lastMs} мс)`);
    await key('Return'); await key('Return'); await sleep(250);
    check('поиск: Enter — следующее совпадение', app.search.idx === 2 && app.search.countEl.textContent === '3 из 100', app.search.countEl.textContent);
    const curUid = app.search.current.uid;
    await until(() => app.viewer.nodes.get(curUid)?.querySelector('.shit.cur'), 4000);
    const cn = app.viewer.nodes.get(curUid), cur = cn.querySelector('.shit.cur').getBoundingClientRect(), vr = app.viewer.el.getBoundingClientRect();
    check('поиск: текущее совпадение подсвечено и в окне', cur.top > vr.top && cur.bottom < vr.bottom);
    const objs = await ed.objectsReady(doc.pages[2]);
    const w5 = objs.words.filter(w => w[4] === 'Позиция')[4];
    const hr = app.search.current.rects[0];
    S.search_hit_mm = +(Math.abs(hr[0] - w5[0]) * MM).toFixed(3);
    check('поиск: рамка совпадения на слове', Math.abs(hr[0] - w5[0]) * MM < 0.05, `${S.search_hit_mm} мм`);
    const badge = [...app.thumbs.cells.values()].find(c => c.dataset.uid === curUid)?.querySelector('.thumb-hits');
    check('поиск: число совпадений на миниатюре', badge?.classList.contains('show') && badge.textContent === '1');
    // замена
    await key('H', ['control']); await sleep(80);
    await click(center(app.search.repl)); await keys('Пункт пятый:'); await key('Return');
    await until(() => doc.pages[0].edits?.some(e => e.type === 'textedit'), 15000);
    const te = doc.pages.flatMap(p => p.edits || []).filter(e => e.type === 'textedit');
    check('замена: «Заменить все» — правки строк одним шагом', te.length === 100 && te.every(e => e.text.startsWith('Пункт пятый: деталь')) && doc.history.undoStack.at(-1).label.startsWith('Замена'), `${te.length} строк`);
    await focusViewer(); await key('Z', ['control']); await sleep(80);
    check('замена: отменяется одним шагом', !doc.pages.some(p => p.edits?.some(e => e.type === 'textedit')));
    // скрыть все найденные (с подтверждением)
    app.search.open(); app.search.input.value = 'Позиция 3'; app.search.input.dispatchEvent(new Event('input'));
    await until(() => app.search.hits.length === 100, 8000);
    const pr = app.search.redactAll();
    await until(() => document.querySelector('.modal-back.in'), 3000); await sleep(150);
    await okDialog(); await pr;
    const reds = doc.pages.flatMap(p => p.edits || []).filter(e => e.type === 'redact');
    check('поиск: «Скрыть все найденные» — пометки на всех страницах', reds.length === 100, `${reds.length}`);
    await key('Z', ['control']);
    // персональные данные (шаблоны)
    const big = await open(`${D}\\pages_1000.pdf`);
    app.search.open(); app.search.input.value = 'Раздел 7'; app.search._seq = 0;
    const t1 = performance.now();
    await app.search.run();
    S.search_1000_ms = Math.round(performance.now() - t1);
    check('поиск: 1000 страниц', app.search.hits.length >= 10, `${app.search.hits.length} за ${S.search_1000_ms} мс`);
    app.search.close();
    await app.closeDoc(big);
  }

  // ================================================================ поиск по скану: распознать и найти
  step('OCR');
  {
    // свежая копия скана (готовит команда запуска) — распознавание не берётся из кэша прошлых запусков
    const doc = await open(`${TMP}\\scan_ui.pdf`);
    app.search.open(); app.search.input.value = 'нагрузку'; app.search.input.dispatchEvent(new Event('input'));
    await until(() => app.search.needOcr.length || app.search.hits.length, 10000);
    check('OCR: поиск предлагает распознать сканы', app.search.needOcr.length === 3 && /Распознать/.test(app.search.info.textContent), app.search.info.textContent);
    const link = app.search.info.querySelector('button.link');
    const t0 = performance.now();
    await click(center(link));
    await until(() => app.search.hits.length === 3, 60000);
    S.ocr_3_pages_ms = Math.round(performance.now() - t0);
    check('OCR: после распознавания найдено на всех страницах (в т.ч. повёрнутой)', app.search.hits.length === 3 && doc.pages.every(p => p.edits?.some(e => e.type === 'ocr')), `${S.ocr_3_pages_ms} мс (из кэша, если уже распознавали)`);
    app.search.close();
    // маркер по словам скана (слова — из OCR)
    await focusViewer(); await key('H'); await sleep(60);
    await until(() => { const o = ed.objects.get(`${doc.pages[0].src}|0`); return o && !o.then; });
    const o = ed.objects.get(`${doc.pages[0].src}|0`);
    const w = o.words.find(x => x[4].startsWith('нагрузк'));
    await at(doc, 0, w[1]);
    await drag(P(doc, 0, w[0] + 2, (w[1] + w[3]) / 2), P(doc, 0, w[2] - 2, (w[1] + w[3]) / 2));
    check('OCR: маркер по распознанному слову скана', o.ocr && doc.pages[0].edits.at(-1)?.type === 'highlight');
    await key('Escape');
    const out = `${TMP}\\scan_ocr_ui.pdf`;
    await app.writePdf(doc, out);
    const s = await core('search', { pages: [0, 1, 2].map(i => ({ kind: 'pdf', src: out, index: i })), query: 'выдержал нагрузку', ocr: 'no' });
    check('OCR: в сохранённом PDF текст ищется без распознавания', s.count === 3, `${s.count}`);
  }

  // ================================================================ оформление: водяной знак и номера
  step('оформление');
  {
    const doc = await open(`${D}\\pages_100.pdf`);
    await menu('Водяной знак');
    await until(() => document.querySelector('.marks-dlg'), 3000);
    const wmInp = document.querySelector('.marks-form input[type=text]');
    await click(center(wmInp)); await keys('ЧЕРНОВИК');
    const pre = [...document.querySelectorAll('.marks-form select')].find(s => [...s.options].some(o => o.value === 'num-of'));
    pre.value = 'num-of'; pre.dispatchEvent(new Event('change'));
    const t0 = performance.now();
    await until(() => document.querySelector('.marks-prev img')?.src?.startsWith('data:image/png'), 8000);
    S.marks_preview_ms = Math.round(performance.now() - t0);
    await okDialog();
    check('оформление: применено (шаг истории)', doc.marks?.watermark?.text === 'ЧЕРНОВИК' && doc.marks.footer.right === 'Стр. {n} из {N}' && doc.history.undoStack.at(-1).label === 'Оформление страниц', `предпросмотр ${S.marks_preview_ms} мс`);
    await until(() => nodeOf(doc, 0)?.querySelector('svg.ovm text.mark-footer'), 4000);
    const ft = nodeOf(doc, 0).querySelector('svg.ovm text.mark-footer');
    check('оформление: номер и водяной знак видны на странице', ft.textContent === 'Стр. 1 из 100' && nodeOf(doc, 0).querySelector('svg.ovm text.mark-watermark'));
    const out = `${TMP}\\marks_ui.pdf`;
    await app.writePdf(doc, out);
    const po = await core('page_objects', { src: out, index: 0 });
    const ws = po.words.filter(x => x[4] === 'Стр.');
    const pdfX = ws.at(-1)[0], uiX = parseFloat(ft.getAttribute('x'));   // раскладка экрана (пт) против слова в PDF
    S.marks_ui_vs_pdf_mm = +(Math.abs(pdfX - uiX) * MM).toFixed(3);
    check('оформление: номер в PDF там же, где на экране', Math.abs(pdfX - uiX) * MM < 0.2, `${S.marks_ui_vs_pdf_mm} мм`);
    const last = await core('page_objects', { src: out, index: 99 });
    check('оформление: номер последней страницы', last.spans.some(sp => sp.text === 'Стр. 100 из 100') && last.words.some(w => w[4] === 'ЧЕРНОВИК'));
    // сжатие копии
    app.testHooks = { saveAs: `${TMP}\\marks_small.pdf` };
    const po2 = tools.optimizeDialog(app);
    await until(() => document.querySelector('.modal-back.in'), 3000); await sleep(150);
    await okDialog();
    const res = await po2;
    app.testHooks = {};
    check('сжатие: копия документа с правками', res && res.after > 0 && res.after <= res.before, res ? `${Math.round(res.before / 1024)} → ${Math.round(res.after / 1024)} КБ` : '');
  }

  // ================================================================ сравнение версий
  step('сравнение');
  {
    const a = await open(`${FX}\\v1.pdf`);
    const b = await open(`${FX}\\v2.pdf`);
    await menu('Сравнить версии');
    await until(() => document.querySelector('.modal-back.in select'), 3000); await sleep(120);
    const osel = document.querySelector('.modal-back.in select');            // открыто несколько вкладок — выбрать v1
    osel.value = a.id; osel.dispatchEvent(new Event('change'));
    const t0 = performance.now();
    await okDialog();
    await until(() => app.compareView, 20000);
    S.compare_ms = Math.round(performance.now() - t0);
    const cv = app.compareView;
    const items = [...cv.list.querySelectorAll('.cmp-item')];
    check('сравнение: окно с отличиями', items.length === 4 && cv.res.summary.changed === 2 && cv.res.summary.added === 1 && cv.res.summary.removed === 1,
      `${items.map(i => i.querySelector('.ck').textContent).join(', ')}; ${S.compare_ms} мс`);
    const chItem = items.find(i => i.classList.contains('change'));
    check('сравнение: текст изменения «было → стало»', /110\s*→\s*125/.test(chItem?.textContent || ''), chItem?.textContent);
    await click(center(chItem)); await sleep(700);
    const fl = cv.scroll.querySelector('rect.flash');
    const sr = cv.scroll.getBoundingClientRect(), fr = fl?.getBoundingClientRect();
    check('сравнение: щелчок по отличию — прокрутка и подсветка', fl && fr.top > sr.top && fr.bottom < sr.bottom);
    await until(() => cv.scroll.querySelector('.cmp-page.ready'), 8000);
    app.testHooks = { saveAs: `${TMP}\\compare_report.pdf` };
    const rep = await cv.report();
    app.testHooks = {};
    check('сравнение: отчёт PDF', rep?.pages === 5, `${rep?.pages} стр.`);
    await window.host.test.shot('20_compare.png');
    await key('Escape'); await sleep(100);
    check('сравнение: Esc закрывает окно', !app.compareView && !document.querySelector('.compare'));
    await app.closeDoc(a); await app.closeDoc(b);
    await sleep(300);
    S.zoom_after_close = { zoom: +app.viewer.zoom.toFixed(3), fit: app.viewer.fit, w: app.viewer.el.clientWidth, nodes: app.viewer.nodes.size, doc: app.active?.title };
    check('просмотр: после закрытия вкладок масштаб «по ширине» сохранён', app.viewer.zoom > 0.3 && app.viewer.nodes.size > 0, JSON.stringify(S.zoom_after_close));
  }

  // ================================================================ пакетная обработка
  step('пакет');
  {
    const bd = tools.batchDialog(app);
    await until(() => document.querySelector('.batch-dlg'), 3000);
    check('пакет: окно настройки', document.querySelectorAll('.batch-act').length === 6);
    await sleep(250);
    await click(center(document.querySelector('.modal-back.in .modal-foot .btn:not(.primary)')));   // «Отмена»
    await bd;
    const inputs = [`${D}\\pages_100.pdf`, `${FX}\\scan.pdf`, `${D}\\seal.png`, `${FX}\\redact.pdf`];
    const t0 = performance.now();
    const res = await tools.runBatch(app, { inputs, out_dir: `${TMP}\\batch_ui`, suffix: '_обр', overwrite: true, actions: [
      { op: 'ocr' }, { op: 'redact', presets: ['email', 'phone'] },
      { op: 'marks', marks: { footer: { right: '{bates}' }, bates: { prefix: 'Б-', digits: 5, start: 1 }, margin: 8, size: 9 } }, { op: 'convert', format: 'pdf' }] });
    S.batch_4_files_ms = Math.round(performance.now() - t0);
    check('пакет: 4 файла, отчёт', res?.ok === 4 && res.report.endsWith('.csv'), `${S.batch_4_files_ms} мс`);
    await until(() => document.querySelector('.batch-table'), 3000);
    check('пакет: таблица результатов', document.querySelectorAll('.batch-table tbody tr').length === 4);
    await window.host.test.shot('21_batch.png');
    await sleep(150); await okDialog();                                     // «Закрыть»
    const s = await core('search', { pages: [{ kind: 'pdf', src: `${TMP}\\batch_ui\\redact_обр.pdf`, index: 0 }], query: '', presets: ['email', 'phone'], ocr: 'no' });
    check('пакет: телефоны и почта скрыты', s.count === 0, `${s.count}`);
  }
  step('закрытие');
  for (const d of [...app.docs]) { d.history.markClean(); await app.closeDoc(d); }
  clearTimeout(dog);
}
