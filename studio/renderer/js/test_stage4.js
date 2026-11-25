// Сценарий этапа 4: палитра команд, режимы просмотра, лупа, штамп, выноска, измерения с масштабом,
// привязка, обсуждения, слои, правка изображения, очистка скана, автосохранение, чтение вслух,
// параметры. Мышь и клавиатура — настоящие события; результат сверяется с сохранёнными файлами.
import * as F from './features.js';

const sleep = ms => new Promise(r => setTimeout(r, ms));
const frame = () => new Promise(r => requestAnimationFrame(r));
async function until(cond, timeout = 20000) {
  const t = performance.now();
  while (!cond()) { if (performance.now() - t > timeout) throw new Error('timeout ' + cond); await frame(); }
  return Math.round(performance.now() - t);
}
const MM = 25.4 / 72;
const core = (m, p) => window.host.core(m, p);

export async function runStage4(app, { D, TMP, root, check, mouse, drag: drag0, click, report }) {
  const FX3 = `${root}\\out\\core\\stage3\\fixtures`, FX4 = `${root}\\out\\core\\stage4\\fixtures`;
  const S = report.scenarios.stage4 = {};
  const ed = app.editor;
  const drag = async (...a) => { await drag0(...a); await sleep(90); };
  const key = (code, mods = []) => mouse([{ type: 'keyDown', keyCode: code, modifiers: mods }, { type: 'keyUp', keyCode: code, modifiers: mods }, { wait: 50 }]);
  const keys = async t => { const ev = []; for (const ch of t) ev.push({ type: 'char', keyCode: ch }, { wait: 6 }); await mouse(ev); };
  const center = el => { const r = el.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; };
  const nodeOf = (doc, i) => app.viewer.nodes.get(doc.pages[i].uid);
  const P = (doc, i, x, y) => { const n = nodeOf(doc, i), r = n.getBoundingClientRect(); return { x: r.left + x * n._k, y: r.top + y * n._k }; };
  const at = async (doc, i, y) => { const n = nodeOf(doc, i), v = app.viewer.el; v.scrollTop = Math.max(0, app.viewer.offsets[i].y + y * n._k - v.clientHeight / 2); await sleep(150); };
  const open = async path => { const [d] = await app.openPaths([path]); await until(() => [...app.viewer.nodes.values()].some(n => n._key)); app.viewer.fitWidth(); app.viewer.el.scrollTop = 0; await sleep(350); return d; };
  const focusViewer = async () => { const r = app.viewer.el.getBoundingClientRect(); await click({ x: r.left + 6, y: r.top + 120 }); await sleep(40); };
  const okDialog = async () => { const b = [...document.querySelectorAll('.modal-back.in .btn.primary')].at(-1); await click(center(b)); await sleep(220); };
  const step = name => { S.step = name; console.log('[stage4] ' + name); };
  const dog = setTimeout(() => { check(`этап 4: шаг «${S.step}» завис`, false); report.failed = report.checks.filter(c => !c.ok).length; window.host.test.done(report); }, 300000);
  app.testHooks = {};
  localStorage.setItem('author', 'Тестовый Автор');
  // выбор инструментов запоминается между запусками — начать с умолчаний
  Object.assign(ed.defaults.stamp, { text: 'СОГЛАСОВАНО', color: '#12a150', withDate: true });
  Object.assign(ed.defaults.measure, { kind: 'distance' });
  localStorage.setItem('snap', '1'); localStorage.setItem('grid', '0');

  // ================================================================ палитра команд и режимы просмотра
  step('палитра и режимы');
  {
    const doc = await open(`${D}\\pages_100.pdf`);
    await focusViewer();
    await key('K', ['control']);
    await until(() => document.querySelector('.cmdk-back.in input') === document.activeElement, 3000);
    check('Ctrl+K — палитра команд', !!app.palette.isOpen);
    await keys('две стр');
    await sleep(60);
    const first = document.querySelector('.cmdk-item.on .cmdk-label')?.textContent;
    check('палитра: поиск по словам', first === 'Две страницы рядом', first);
    await key('Return'); await sleep(400);
    const o = app.viewer.offsets;
    check('две страницы рядом: пары на одной высоте', app.viewer.spread && o[0].y === o[1].y && o[2].y > o[0].y && o[1].x > 0, `x2=${o[1].x}`);
    await key('2', ['control', 'shift']); await sleep(300);
    check('Ctrl+Shift+2 — обратно одна в ряд', !app.viewer.spread && app.viewer.offsets[1].y > app.viewer.offsets[0].y);
    await key('H', ['control', 'shift']); await sleep(300);
    const vw = app.viewer.el.clientWidth;
    check('режим чтения: панели скрыты, страница во всю ширину', document.body.classList.contains('reading') && getComputedStyle(document.querySelector('#side')).display === 'none' && vw > innerWidth - 80, `${vw} из ${innerWidth}`);
    await key('Escape'); await sleep(300);
    check('Esc — выход из режима чтения', !document.body.classList.contains('reading'));
    await key('F', ['control', 'shift']); await sleep(400);
    const other = [...app.viewer.nodes.values()].find(n => !n.classList.contains('current'));
    check('режим «фокус»: остальные страницы приглушены', other && +getComputedStyle(other).opacity < 0.5);
    await key('F', ['control', 'shift']);
    await key('L', ['control']);
    await until(() => document.querySelector('.present canvas'), 3000); await sleep(400);
    await key('Right'); await sleep(250);
    const pc = document.querySelector('.present-count')?.textContent;
    check('презентация: листание стрелкой с анимацией', pc === '2 / 100' && document.querySelector('.present-page.in-next'), pc);
    await window.host.test.shot('30_present.png');
    await key('Escape'); await sleep(200);
    check('презентация: Esc — выход', !document.querySelector('.present'));
    await at(doc, 0, 60);
    await focusViewer();
    await key('Z'); await sleep(60);
    const lp = P(doc, 0, 85, 62);                                     // надпись «Стр. 1/100»
    await mouse([{ type: 'mouseMove', x: Math.round(lp.x), y: Math.round(lp.y) }, { wait: 600 }]);
    const lens = document.querySelector('.lens.show canvas');
    let dark = 0;
    if (lens) { const px = lens.getContext('2d').getImageData(0, 0, lens.width, lens.height).data; for (let i = 0; i < px.length; i += 16) if (px[i] < 120) dark++; }
    check('лупа (Z): увеличенный фрагмент под курсором', !!app.lens && lens && dark > 20, `тёмных точек ${dark}`);
    await key('Z');
    check('лупа выключается той же клавишей', !app.lens && !document.querySelector('.lens'));
    await key('F1'); await sleep(200);
    check('F1 — сочетания клавиш', document.querySelectorAll('.keys tr').length > 20, `${document.querySelectorAll('.keys tr').length}`);
    await okDialog();
  }

  // ================================================================ штамп, выноска, привязка, обсуждение
  step('штамп и выноска');
  {
    const doc = app.active;
    await at(doc, 0, 400);
    await focusViewer(); await key('S'); await sleep(60);
    check('клавиша S — штамп', ed.tool === 'stamp');
    await click(P(doc, 0, 420, 400)); await sleep(80);
    const st = doc.pages[0].edits?.at(-1);
    check('штамп поставлен с датой и автором', st?.type === 'stamp' && st.text === 'СОГЛАСОВАНО' && /^\d\d\.\d\d\.\d{4}$/.test(st.date) && st.author === 'Тестовый Автор', JSON.stringify({ t: st?.text, d: st?.date, a: st?.author }));
    const rej = [...document.querySelectorAll('.stamp-btn')].find(b => b.textContent === 'ОТКЛОНЕНО');
    await click(center(rej)); await sleep(60);
    check('штамп: «Отклонено» с панели', doc.pages[0].edits.find(e => e.id === st.id).text === 'ОТКЛОНЕНО');
    await focusViewer(); await key('C'); await sleep(60);
    await drag(P(doc, 0, 300, 430), P(doc, 0, 360, 480));
    await until(() => document.querySelector('.modal-back.in textarea'), 3000); await sleep(150);
    await keys('Проверить отверстие');
    await okDialog();
    const co = doc.pages[0].edits.find(e => e.type === 'callout');
    check('выноска: остриё, рамка и текст', co && co.text === 'Проверить отверстие' && Math.abs(co.point[0] - 300) < 1 && co.rect[0] > 355, co?.rect?.map(v => v.toFixed(0)).join(', '));
    // привязка: прямоугольник подводится к правому краю штампа
    await focusViewer(); await key('R');
    await drag(P(doc, 0, 100, 560), P(doc, 0, 180, 600));
    const rc = doc.pages[0].edits.at(-1);
    const stR = doc.pages[0].edits.find(e => e.id === st.id).rect[2];
    const dx = stR - rc.rect[0] + 2.1;                        // почти вплотную (2 пт мимо) — должно «прилипнуть»
    await drag(P(doc, 0, 140, 580), P(doc, 0, 140 + dx, 580));
    const rc2 = doc.pages[0].edits.find(e => e.id === rc.id);
    S.snap_mm = +(Math.abs(rc2.rect[0] - stR) * MM).toFixed(3);
    check('привязка: край прилип к краю штампа', Math.abs(rc2.rect[0] - stR) < 0.01, `зазор ${S.snap_mm} мм`);
    // обсуждение
    await focusViewer(); await key('N');
    await click(P(doc, 0, 120, 300));
    await until(() => document.querySelector('.modal-back.in .note-dlg'), 3000); await sleep(150);
    await keys('Согласуйте размеры');
    await okDialog();
    const note = doc.pages[0].edits.find(e => e.type === 'note');
    const pr2 = ed.noteEditor(doc.pages[0].uid, note.id);
    await until(() => document.querySelector('.modal-back.in .reply-input'), 3000); await sleep(150);
    await click(center(document.querySelector('.modal-back.in .reply-input'))); await keys('Согласовано, 25.11');
    await okDialog(); await pr2;
    const n2 = doc.pages[0].edits.find(e => e.id === note.id);
    check('обсуждение: ответ в ветке с автором', n2.text === 'Согласуйте размеры' && n2.replies?.length === 1 && n2.replies[0].author === 'Тестовый Автор' && n2.replies[0].text === 'Согласовано, 25.11');
    await key('C', ['control', 'shift']); await sleep(200);
    check('панель комментариев', document.querySelectorAll('.comments .comment').length === 3, `${document.querySelectorAll('.comments .comment').length}`);
    await key('C', ['control', 'shift']);
    const cell = [...app.thumbs.cells.values()].find(c => c.dataset.uid === doc.pages[0].uid);
    check('миниатюра изменённой страницы отмечена', cell?.classList.contains('edited'));
    const out = `${TMP}\\stage4_annots.pdf`;
    await app.writePdf(doc, out);
    const cm = (await core('comments', { path: out })).comments;
    check('сохранено: заметка с ответом (/IRT) в PDF', cm.length === 1 && cm[0].replies.length === 1 && cm[0].author === 'Тестовый Автор');
    await app.closeDoc(doc);
  }

  // ================================================================ измерения и слои на чертеже
  step('измерения и слои');
  {
    const doc = await open(`${FX4}\\drawing.pdf`);
    await until(() => app.layerDefs(doc).length === 2, 5000);
    const chip = document.querySelector('#layers-chip');
    check('слои: значок на панели', chip.style.display !== 'none' && /Слои: 2/.test(chip.textContent), chip.textContent);
    await focusViewer(); await key('D'); await sleep(60);
    const det = [...document.querySelectorAll('.props button')].find(b => /штампу/.test(b.textContent));
    await click(center(det));
    await until(() => doc.scale === 100, 5000);
    check('масштаб по штампу: 1:100', doc.scale === 100);
    await at(doc, 0, 200);
    localStorage.setItem('snap', '0');
    await drag(P(doc, 0, 100, 200), P(doc, 0, 500, 200));
    const m = doc.pages[0].edits.at(-1);
    const len = Math.hypot(m.points[1][0] - m.points[0][0], m.points[1][1] - m.points[0][1]);
    S.measure_mm_paper = +(Math.abs(len - 400) * MM).toFixed(3);
    check('измерение длины мышью по масштабу', m.type === 'measure' && m.scale === 100 && /^14,1\d\d м$/.test(document.querySelector('.measure-val')?.textContent || ''),
      `${document.querySelector('.measure-val')?.textContent}; ошибка мыши ${S.measure_mm_paper} мм листа`);
    // площадь щелчками
    await focusViewer(); await key('D');
    const kind = document.querySelector('.props select'); kind.value = 'area'; kind.dispatchEvent(new Event('change')); await sleep(60);
    for (const [x, y] of [[600, 300], [672, 300], [672, 372], [600, 372]]) await click(P(doc, 0, x, y));
    await key('Return'); await sleep(100);
    const a = doc.pages[0].edits.at(-1);
    check('площадь: вершины щелчками, Enter — готово', a.type === 'measure' && a.kind === 'area' && a.points.length === 4, `${a.points.length} вершин`);
    localStorage.setItem('snap', '1');
    // слои
    await click(center(chip));
    await until(() => document.querySelector('.modal-back.in .layer'), 3000);
    const row = [...document.querySelectorAll('.modal-back.in .layer')].find(r => r.textContent.includes('Размеры'));
    await click(center(row.querySelector('.icon-btn'))); await sleep(500);
    check('слои: скрыть слой (шаг истории)', doc.layers?.['Размеры']?.on === false && doc.history.undoStack.at(-1).label.includes('скрыт'));
    await okDialog(); await sleep(600);
    const cv = nodeOf(doc, 0).querySelector('canvas'), k = cv.width / 842;
    const px = cv.getContext('2d').getImageData(Math.round(150 * k), Math.round(199 * k), Math.round(300 * k), Math.max(2, Math.round(2 * k))).data;
    let blue = 0; for (let i = 0; i < px.length; i += 4) if (px[i + 2] - px[i] > 80) blue++;
    check('слои: скрытый слой не рисуется на странице', blue === 0, `синих точек ${blue}`);
    const out = `${TMP}\\stage4_drawing.pdf`;
    await app.writePdf(doc, out);
    const ly = (await core('layers', { path: out })).layers;
    const ann = await core('page_annots', { path: out, index: 0 });
    check('сохранено: слой скрыт, измерения — аннотации с подписями', ly.find(l => l.name === 'Размеры')?.on === false && ann.some(x => x.content === '14,111 м' || /^14,1\d\d м$/.test(x.content)) && ann.some(x => /^S = /.test(x.content)),
      ann.map(x => x.content).filter(Boolean).join(' | '));
    await app.closeDoc(doc);
  }

  // ================================================================ изображение документа: поворот
  step('изображение');
  {
    const doc = await open(`${FX3}\\redact.pdf`);
    await focusViewer(); await key('V');
    await until(() => { const o = ed.objects.get(`${doc.pages[0].src}|0`); return o && !o.then; });
    await at(doc, 0, 275);
    await click(P(doc, 0, 425, 275)); await sleep(150);
    check('щелчок по печати выделяет изображение документа', ed.editOf()?.type === 'imgedit');
    const btn = [...document.querySelectorAll('.props button')].find(b => /Повернуть/.test(b.textContent));
    await click(center(btn));
    await until(() => document.querySelector('.modal-back.in .imgedit-canvas')?.width > 10, 5000);
    const rot = [...document.querySelectorAll('.modal-back.in .imgedit .btn')].find(b => /Вправо/.test(b.textContent));
    await click(center(rot)); await sleep(300);
    await okDialog(); await sleep(200);
    const ie = doc.pages[0].edits?.find(e => e.type === 'imgedit');
    check('изображение повёрнуто (новые данные, рамка развернулась)', ie?.data?.startsWith('data:image') && ie.rect, ie?.rect?.map(v => v.toFixed(0)).join(', '));
    const out = `${TMP}\\stage4_img.pdf`;
    await app.writePdf(doc, out);
    const po = await core('page_objects', { src: out, index: 0 });
    check('сохранено: одно изображение на месте', po.images.length === 1 && Math.abs(po.images[0].bbox[0] - ie.rect[0]) < 0.5, JSON.stringify(po.images[0]?.bbox));
    await app.closeDoc(doc);
  }

  // ================================================================ очистка скана
  step('очистка скана');
  {
    const doc = await open(`${FX4}\\dirty_scan.pdf`);
    const pr = F.cleanScanDialog(app);
    await until(() => document.querySelector('.modal-back.in input[type=checkbox]'), 3000); await sleep(150);
    await okDialog();
    const res = await pr;
    check('очистка скана: страница заменена очищенной', res && /clean-\d+\.pdf$/.test(doc.pages[0].src) && doc.pages[0].w < 400 && Math.abs(Math.abs(res.pages[0].skew) - 2) < 0.5,
      res ? `перекос ${res.pages[0].skew}°, ${res.seconds} с` : '');
    await focusViewer(); await key('Z', ['control']); await sleep(200);
    check('очистка скана: отменяется одним шагом', doc.pages[0].src.endsWith('dirty_scan.pdf'));
    // автосохранение и восстановление
    step('автосохранение');
    await at(doc, 0, 620);
    await focusViewer(); await key('R');
    await drag(P(doc, 0, 100, 600), P(doc, 0, 200, 650));
    const n = await app.autosave.tick(true);
    const lst = (await core('autosave_list', {})).items;
    check('автосохранение: снимок несохранённого документа', n >= 1 && lst.some(i => i.key === doc.id), `${n}`);
    const before = app.docs.length;
    const rest = await app.autosave.recover(true);                       // как после сбоя
    const rd = rest.find(x => x.title === doc.title && x.pages[0]?.edits?.some(e => e.type === 'rect'));   // при полном прогоне восстанавливаются и другие документы
    check('восстановление после сбоя: документ с правками, помечен несохранённым', app.docs.length === before + rest.length && rd && rd.history.dirty, `восстановлено: ${rest.length}`);
    for (const x of rest.filter(z => z !== rd)) { x.history.markClean(); await app.closeDoc(x); }
    rd.history.markClean(); await app.closeDoc(rd);
    doc.history.markClean(); await app.closeDoc(doc);
  }

  // ================================================================ чтение вслух, диктовка, параметры
  step('речь и параметры');
  {
    const doc = await open(`${D}\\pages_100.pdf`);
    await until(() => speechSynthesis.getVoices().length, 5000).catch(() => {});
    await key('Y', ['control', 'shift']);
    await until(() => document.querySelector('.tts-bar'), 4000); await sleep(400);
    const v = F.speech.voice();
    check('чтение вслух: русский голос, страница читается', v && /ru/i.test(v.lang) && (speechSynthesis.speaking || speechSynthesis.pending) && /стр\. 1/.test(document.querySelector('.tts-bar').textContent), v ? `${v.name}` : 'голоса нет');
    S.tts_voice = v?.name;
    await key('Y', ['control', 'shift']); await sleep(100);
    check('чтение вслух: остановка той же клавишей', !speechSynthesis.speaking && !document.querySelector('.tts-bar'));
    const st = await core('dictation_status', {});
    S.dictation = st;
    if (!st.available) {
      const dp = F.dictation(app);
      await until(() => document.querySelector('.modal-back.in'), 3000); await sleep(100);
      check('диктовка: без движка — понятное сообщение', /Vosk/.test(document.querySelector('.modal-back.in').textContent), st.reason);
      await okDialog(); await dp;
    } else if ((await window.host.info()).fakeAudio) {
      // «микрофон» — файл WAV с русской фразой (--fake-audio), текст набирается в текстовый блок
      await at(doc, 0, 500);
      await focusViewer(); await key('T');
      await click(P(doc, 0, 300, 500));
      await until(() => ed.editing?.el, 4000);
      const t0 = performance.now();
      await F.dictation(app);
      await until(() => /согласовать договор поставки/.test(ed.editing?.el?.textContent || ''), 25000).catch(() => {});
      S.dictation_ui_ms = Math.round(performance.now() - t0);
      await F.dictation(app); await sleep(300);
      const txt = ed.editing?.el?.textContent || '';
      // распознавание речи не дословно (звук «микрофона» пересэмплируется) — ключевые слова фразы
      check('диктовка: речь с микрофона набирается в текстовый блок', /согласовать договор поставки д[оа] пятницы/.test(txt), `«${txt.slice(0, 80)}», ${S.dictation_ui_ms} мс`);
      check('диктовка: остановка той же командой', !document.querySelector('.tts-bar.dict'));
      ed.finishText(true);
    }
    const sp = F.settingsDialog(app);
    await until(() => document.querySelector('.modal-back.in .settings'), 3000); await sleep(150);
    const nameInp = document.querySelector('.modal-back.in .settings input[type=text]');
    await click(center(nameInp)); await key('A', ['control']); await keys('Сидоров П.');
    const tbBox = document.querySelector('.modal-back.in .tb-groups input'); tbBox.checked = false;
    await okDialog(); await sp;
    check('параметры: имя автора', localStorage.getItem('author') === 'Сидоров П.');
    check('параметры: группа кнопок скрыта с панели', document.querySelectorAll('#toolbar .tb-hidden').length > 0);
    localStorage.setItem('toolbar-hidden', '[]'); F.applyToolbar();
    doc.history.markClean(); await app.closeDoc(doc);
  }
  step('конец');
  for (const d of [...app.docs]) { d.history.markClean(); await app.closeDoc(d); }
  localStorage.removeItem('author');
  clearTimeout(dog);
}
