// Сценарий этапа 2: правка текста и объектов, аннотации, подпись от руки, цифровая подпись.
// Всё делается настоящими событиями мыши и клавиатуры; результат сверяется с сохранённым PDF.
import { EditCmd, editId } from './model.js';
import { ASC_K, LINE_K, textWidth, wrapText } from './edits.js';

const sleep = ms => new Promise(r => setTimeout(r, ms));
const frame = () => new Promise(r => requestAnimationFrame(r));
async function until(cond, timeout = 30000) {
  const t = performance.now();
  while (!cond()) { if (performance.now() - t > timeout) throw new Error('timeout ' + cond); await frame(); }
  return Math.round(performance.now() - t);
}
const MM = 25.4 / 72;

export async function runEdits(app, { D, TMP, check, mouse, drag: drag0, click, report }) {
  const drag = async (...a) => { await drag0(...a); await sleep(90); };
  const S = report.scenarios.edits = {};
  const ed = app.editor;
  const [doc] = await app.openPaths([`${D}\\pages_100.pdf`]);
  await until(() => [...app.viewer.nodes.values()].some(n => n._key));
  app.viewer.fitWidth(); app.viewer.el.scrollTop = 0; await sleep(400);
  const page0 = () => doc.pages[0];
  const node = () => app.viewer.nodes.get(doc.pages[0].uid);
  const P = (x, y) => { const n = node(), r = n.getBoundingClientRect(); return { x: r.left + x * n._k, y: r.top + y * n._k }; };
  const tool = async t => { const b = document.querySelector(`.ptool[data-tool="${t}"]`).getBoundingClientRect(); await click({ x: b.left + b.width / 2, y: b.top + b.height / 2 }); await sleep(60); };
  const last = () => page0().edits.at(-1);
  const at = async y => { const n = node(), v = app.viewer.el; v.scrollTop = Math.max(0, app.viewer.offsets[0].y + y * n._k - v.clientHeight / 2); await sleep(90); };
  const dev = (a, b) => Math.max(...a.map((v, i) => Math.abs(v - b[i]))) * MM;
  const keys = async (text) => {
    const ev = [];
    for (const ch of text) ev.push({ type: 'char', keyCode: ch }, { wait: 8 });
    await mouse(ev);
  };
  const key = (code, mods = []) => mouse([{ type: 'keyDown', keyCode: code, modifiers: mods }, { type: 'keyUp', keyCode: code, modifiers: mods }, { wait: 40 }]);
  const k = node()._k;
  S.px_per_pt = +k.toFixed(3);
  const tol = 0.75 / k * MM + 0.01;                       // погрешность целочисленных координат мыши, мм
  S.mouse_rounding_mm = +tol.toFixed(3);

  // ---- фигуры мышью
  const t0 = performance.now();
  await at(640); await tool('rect'); await drag(P(60, 600), P(200, 680));
  check('прямоугольник мышью: положение', last()?.type === 'rect' && dev(last().rect, [60, 600, 200, 680]) <= tol, `отклонение ${dev(last().rect, [60, 600, 200, 680]).toFixed(3)} мм`);
  S.rect_dev_mm = +dev(last().rect, [60, 600, 200, 680]).toFixed(3);
  check('после фигуры инструмент — «Выбор», фигура выделена', ed.tool === 'select' && ed.sel?.id === last().id);
  await tool('ellipse'); await at(640); await drag(P(220, 600), P(330, 680));
  await tool('arrow'); await at(780); await drag(P(50, 790), P(250, 770));
  check('эллипс и стрелка', page0().edits.map(e => e.type).join() === 'rect,ellipse,arrow' && dev(last().points.flat(), [50, 790, 250, 770]) <= tol);
  await tool('ink'); await at(770);
  const pts = []; for (let i = 0; i <= 24; i++) pts.push(P(300 + i * 4, 770 + Math.sin(i / 3) * 12));
  const ev = [{ type: 'mouseMove', x: Math.round(pts[0].x), y: Math.round(pts[0].y) }, { type: 'mouseDown', x: Math.round(pts[0].x), y: Math.round(pts[0].y), button: 'left', clickCount: 1 }];
  for (const p of pts.slice(1)) ev.push({ type: 'mouseMove', x: Math.round(p.x), y: Math.round(p.y), button: 'left', modifiers: ['leftButtonDown'] }, { wait: 12 });
  ev.push({ type: 'mouseUp', x: Math.round(pts.at(-1).x), y: Math.round(pts.at(-1).y), button: 'left', clickCount: 1 }, { wait: 60 });
  await mouse(ev);
  check('карандаш: линия из точек', last()?.type === 'ink' && last().paths[0].length > 15, `${last()?.paths?.[0]?.length} точек`);
  await key('Escape');
  check('Esc — возврат к «Выбору»', ed.tool === 'select');

  // ---- разметка текста по словам
  await tool('highlight');
  await until(() => { const o = ed.objects.get(`${page0().src}|${page0().index}`); return o && !o.then; });
  const objs = ed.objects.get(`${page0().src}|${page0().index}`);
  const line = objs.spans.find(s => s.text === 'Позиция 1: деталь 1');
  await at(182);
  await drag(P(line.bbox[0] + 2, (line.bbox[1] + line.bbox[3]) / 2), P(line.bbox[2] - 2, (line.bbox[1] + line.bbox[3]) / 2));
  const hl = last();
  const words = objs.words.filter(w => w[1] >= line.bbox[1] - 1 && w[3] <= line.bbox[3] + 1);
  const wb = [Math.min(...words.map(w => w[0])), Math.min(...words.map(w => w[1])), Math.max(...words.map(w => w[2])), Math.max(...words.map(w => w[3]))];
  check('маркер по словам строки (точно по тексту)', hl?.type === 'highlight' && hl.rects.length === 1 && dev(hl.rects[0], wb) < 0.01, hl ? `${hl.rects.length} строк` : '');
  await key('Escape');

  // ---- правка существующей строки
  await tool('edittext');
  const title = objs.spans.find(s => s.text.startsWith('Стр.'));
  await at(120);
  await click(P((title.bbox[0] + title.bbox[2]) / 2, (title.bbox[1] + title.bbox[3]) / 2));
  await until(() => ed.editing?.el, 5000);
  check('щелчок по строке открывает правку с исходным текстом', ed.editing.el.textContent === title.text, ed.editing.el.textContent);
  await key('A', ['control']);
  await keys('Страница 1 из 100');
  await key('Return');
  await sleep(100);
  const te = page0().edits.find(e => e.type === 'textedit');
  check('маска под заменённой строкой — цвет фона страницы (белый)', te?.bg === '#ffffff', te?.bg);
  check('строка заменена: текст, шрифт, кегль, базовая линия', te && te.text === 'Страница 1 из 100' && te.font === 'Arial' && te.size === title.size && te.origin.join() === title.origin.join(), te?.text);
  await key('Escape');

  // ---- новый текстовый блок
  await tool('text'); await at(420);
  await click(P(300, 420));
  await until(() => ed.editing?.el, 5000);
  await keys('Новый абзац: текст переносится по словам в пределах рамки шириной двести двадцать пунктов.');
  await key('Return', ['control']);
  await sleep(100);
  const tb = page0().edits.find(e => e.type === 'text');
  check('текстовый блок создан и набран с клавиатуры', tb && tb.text.startsWith('Новый абзац') && ed.tool === 'select', tb?.text?.slice(0, 30));

  // ---- выбор, перемещение, размер, свойства
  const rectE = page0().edits.find(e => e.type === 'rect');
  await at(650);
  await click(P(100, 640));                                  // внутри рамки — выделить
  check('щелчок по фигуре выделяет её', ed.sel?.id === rectE.id);
  await drag(P(100, 640), P(130, 650));
  const mv = page0().edits.find(e => e.id === rectE.id);
  check('перемещение мышью', dev(mv.rect, [90, 610, 230, 690]) <= tol * 2, `отклонение ${dev(mv.rect, [90, 610, 230, 690]).toFixed(3)} мм`);
  await drag(P(230, 690), P(260, 700), [], 10);
  const rs = page0().edits.find(e => e.id === rectE.id);
  check('изменение размера за угол', dev(rs.rect, [90, 610, 260, 700]) <= tol * 3, rs.rect.map(v => v.toFixed(1)).join(', '));
  const sw = [...document.querySelectorAll('.props .swatch')].find(b => b.title === '#2f6bff');
  const swr = sw.getBoundingClientRect();
  await click({ x: swr.left + 10, y: swr.top + 10 });
  check('цвет из панели свойств', page0().edits.find(e => e.id === rectE.id).stroke === '#2f6bff' && ed.defaults.rect.stroke === '#2f6bff');
  await key('Right', ['shift']);
  check('сдвиг стрелкой (Shift — 10 пт)', Math.abs(page0().edits.find(e => e.id === rectE.id).rect[0] - rs.rect[0] - 10) < 1e-6);
  await key('D', ['control']);
  check('дублирование Ctrl+D', page0().edits.filter(e => e.type === 'rect').length === 2);
  await key('Delete');
  check('удаление Delete', page0().edits.filter(e => e.type === 'rect').length === 1);

  // ---- подпись от руки (окно, рисование мышью)
  localStorage.removeItem('signatures');
  const sigP = ed.signatureDialog();
  await until(() => document.querySelector('.sig-pad'));
  await sleep(250);
  const pad = document.querySelector('.sig-pad').getBoundingClientRect();
  const sp = []; for (let i = 0; i <= 30; i++) sp.push({ x: pad.left + 40 + i * 14, y: pad.top + 90 + Math.sin(i / 2.5) * 40 });
  const sev = [{ type: 'mouseMove', x: Math.round(sp[0].x), y: Math.round(sp[0].y) }, { type: 'mouseDown', x: Math.round(sp[0].x), y: Math.round(sp[0].y), button: 'left', clickCount: 1 }];
  for (const p of sp.slice(1)) sev.push({ type: 'mouseMove', x: Math.round(p.x), y: Math.round(p.y), button: 'left', modifiers: ['leftButtonDown'] }, { wait: 10 });
  sev.push({ type: 'mouseUp', x: Math.round(sp.at(-1).x), y: Math.round(sp.at(-1).y), button: 'left', clickCount: 1 });
  await mouse(sev);
  const okb = document.querySelector('.modal-foot .btn.primary').getBoundingClientRect();
  await click({ x: okb.left + 20, y: okb.top + 10 });
  await sigP;
  const sig = page0().edits.find(e => e.type === 'image' && e.sig);
  check('подпись нарисована мышью и поставлена на страницу', sig && sig.data.startsWith('data:image/png') && JSON.parse(localStorage.getItem('signatures') || '[]').length === 1);
  await sleep(300);
  await window.host.test.shot('04_edits.png');
  S.ui_actions_s = +((performance.now() - t0) / 1000).toFixed(1);

  // ---- миниатюра показывает правки
  await sleep(300);
  const cell = app.thumbs.cells.get(page0().uid);
  const cv = cell?.querySelector('canvas');
  let blue = 0;
  if (cv) {
    const c = cv.getContext('2d'), sc = cv.width / page0().w;
    const r = page0().edits.find(e => e.id === rectE.id).rect;
    const d = c.getImageData(Math.floor(r[0] * sc) - 2, Math.floor(r[1] * sc), 5, Math.ceil((r[3] - r[1]) * sc)).data;
    for (let i = 0; i < d.length; i += 4) if (d[i + 2] - d[i] > 40) blue++;     // синий контур (тонкая линия смешана с белым)
  }
  check('миниатюра страницы показывает правки', blue > 3, `${blue} точек контура`);

  // ---- отмена и повтор всех правок
  const n = page0().edits.length, steps = doc.history.undoStack.length;
  for (let i = 0; i < steps; i++) app.undo();
  const empty = !page0().edits?.length;
  for (let i = 0; i < steps; i++) app.redo();
  check('отмена всех правок и повтор', empty && page0().edits.length === n, `${steps} шагов, правок ${n}`);

  // ---- сохранение и сверка с PDF
  const out = `${TMP}\\edits_100.pdf`;
  const ts = performance.now();
  await app.writePdf(doc, out);
  S.save_ms = Math.round(performance.now() - ts);
  const po = await window.host.core('page_objects', { src: out, index: 0 });
  const newLine = po.spans.find(s => s.text === 'Страница 1 из 100');
  check('сохранено: строка заменена, старой нет', newLine && !po.spans.some(s => s.text === title.text), `${S.save_ms} мс`);
  S.textedit_baseline_mm = newLine ? +(Math.max(Math.abs(newLine.origin[0] - title.origin[0]), Math.abs(newLine.origin[1] - title.origin[1])) * MM).toFixed(3) : null;
  check('замена строки: базовая линия ≤ 0,05 мм', S.textedit_baseline_mm !== null && S.textedit_baseline_mm <= 0.05, `${S.textedit_baseline_mm} мм`);
  const tbe = page0().edits.find(e => e.type === 'text');
  const lines = wrapText(tbe.text, tbe, tbe.rect[2] - tbe.rect[0]);
  const got = po.spans.filter(s => s.origin[0] >= tbe.rect[0] - 1 && s.origin[1] > tbe.rect[1] && s.origin[1] < tbe.rect[1] + 200);
  check('переносы строк в редакторе и в PDF совпадают', got.map(s => s.text).join('|') === lines.join('|'), `${lines.length} строк`);
  let posDev = 0, wDev = 0;
  got.forEach((s, i) => {
    posDev = Math.max(posDev, Math.abs(s.origin[0] - tbe.rect[0]), Math.abs(s.origin[1] - (tbe.rect[1] + ASC_K * tbe.size + i * LINE_K * tbe.size)));
    wDev = Math.max(wDev, Math.abs((s.bbox[2] - s.bbox[0]) - textWidth(lines[i], tbe)));
  });
  S.textbox_pos_mm = +(posDev * MM).toFixed(3); S.text_width_ui_vs_pdf_mm = +(wDev * MM).toFixed(3);
  check('текстовый блок: положение строк ≤ 0,05 мм, ширина строк в редакторе = в PDF (≤ 0,1 мм)', posDev * MM <= 0.05 && wDev * MM <= 0.1, `положение ${S.textbox_pos_mm} мм, ширина ${S.text_width_ui_vs_pdf_mm} мм`);
  // сравнение отрисовки: ширина текста SVG на экране и строки PDF
  const svgText = node().querySelector(`.ed-text text`);
  // ширина отрисованного на экране текста (рамка глифов, с учётом textLength) против строки в PDF
  if (svgText) { S.svg_text_vs_pdf_mm = +(Math.abs(svgText.getBBox().width - (got[0].bbox[2] - got[0].bbox[0])) * MM).toFixed(3); }
  check('экранный текст той же ширины, что в PDF (≤ 0,2 мм)', S.svg_text_vs_pdf_mm <= 0.2, `${S.svg_text_vs_pdf_mm} мм`);
  const an = await window.host.core('page_annots', { path: out, index: 0 });
  const types = an.map(a => a.type).sort().join(',');
  check('аннотации в PDF: прямоугольник, эллипс, стрелка, карандаш, маркер', types === 'Circle,Highlight,Ink,Line,Square', types);
  const sq = an.find(a => a.type === 'Square');
  const er = page0().edits.find(e => e.id === rectE.id).rect;
  const w2 = 1;                                    // рамка аннотации шире на половину толщины линии
  S.annot_rect_mm = +(dev(sq.rect, [er[0] - w2, er[1] - w2, er[2] + w2, er[3] + w2])).toFixed(3);
  check('прямоугольник в PDF на месте (≤ 0,05 мм)', S.annot_rect_mm <= 0.05, `${S.annot_rect_mm} мм`);
  const imgs = (await window.host.core('page_objects', { src: out, index: 0 })).images;
  check('подпись от руки — изображение в PDF', imgs.some(i => dev(i.bbox, sig.rect) < 0.05));

  // ---- 300 правок на странице: перерисовка слоя
  const many = Array.from({ length: 300 }, (_, i) => ({ id: editId(), type: 'rect', rect: [20 + (i % 20) * 27, 60 + Math.floor(i / 20) * 45, 40 + (i % 20) * 27, 90 + Math.floor(i / 20) * 45], stroke: '#e5372b', width: 1, opacity: 1 }));
  doc.run(new EditCmd(doc, doc.pages[1].uid, many, '300 фигур'));
  app.viewer.scrollToUid(doc.pages[1].uid, false); await sleep(200);
  const tr = performance.now(); app.viewer.refreshOverlays(); S.overlay_300_edits_ms = +(performance.now() - tr).toFixed(1);
  check('слой из 300 правок перерисовывается быстрее кадра', S.overlay_300_edits_ms < 16, `${S.overlay_300_edits_ms} мс`);
  doc.history.undo();

  // ---- цифровая подпись: сертификат, окно подписи, рамка мышью, проверка
  const pw = Array.from(crypto.getRandomValues(new Uint8Array(9)), b => b.toString(36)).join('');   // тестовый пароль, создаётся здесь
  const pfx = `${TMP}\\test_cert.pfx`;
  await window.host.core('make_certificate', { out: pfx, name: 'Тестовый Подписант', password: pw });
  app.viewer.el.scrollTop = 0; await sleep(200);
  app.testHooks = { saveAs: `${TMP}\\edits_100_signed.pdf` };
  const nDocs = app.docs.length;
  const signP = app.signDigital();
  await until(() => document.querySelector('.modal input[type=password]'));
  const inputs = document.querySelectorAll('.modal input');
  inputs[0].value = pfx; document.querySelector('.modal input[type=password]').value = pw;
  const next = document.querySelector('.modal-foot .btn.primary').getBoundingClientRect();
  await click({ x: next.left + 20, y: next.top + 10 });
  await until(() => ed.pickRect, 8000);
  await at(780);
  await drag(P(380, 740), P(570, 815), [], 10);
  await Promise.race([signP, sleep(30000)]);
  await sleep(500);
  if (!app.active.signatures) console.log('Сообщения:', document.querySelector('#toasts').innerText);
  await until(() => app.docs.length === nDocs + 1 && app.active.signatures, 20000);
  const sd = app.active;
  check('цифровая подпись: документ подписан, подпись цела', sd.signatures.length === 1 && sd.signatures[0].intact && sd.signatures[0].signer.includes('Тестовый Подписант'));
  check('значок «Подписано» на панели', document.querySelector('#sig-chip.ok'));
  await sleep(500);
  await window.host.test.shot('05_signed.png');
  app.testHooks = {};
}
