// Объединение реальных файлов пользователя кнопкой «Объединить» (часть merge, запускается отдельно).
// Файлы подставляются вместо системного окна выбора; окно порядка и кнопка «Объединить» — настоящими щелчками.
const sleep = ms => new Promise(r => setTimeout(r, ms));
const frame = () => new Promise(r => requestAnimationFrame(r));
async function until(cond, timeout = 120000) {
  const t = performance.now();
  while (!cond()) { if (performance.now() - t > timeout) throw new Error('timeout ' + cond); await frame(); }
}
const core = (m, p) => window.host.core(m, p);
const center = el => { const r = el.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; };

export async function runMerge(app, { root, check, click, report }) {
  const S = report.scenarios.merge = {};
  const dir = `${root}\\out\\user\\real`;
  const files = [
    `${dir}\\Л-41_25-19-ИОС4.18_стр75\\Л-41_25-19-ИОС4.18_стр75.docx`,
    `${dir}\\SP-50.13330.2024-Svod-Pravil.-Teplovaya-zashhita-zdanij (1)\\SP-50.13330.2024-Svod-Pravil.-Teplovaya-zashhita-zdanij (1).pdf`,
    `${dir}\\Расчет антик. защиты\\Расчет антик. защиты.xls`,
    `${dir}\\08_Л-41-25-23-ИОС4.5_ТЧ_Прил Д_ ХОВС_А3\\08_Л-41-25-23-ИОС4.5_ТЧ_Прил Д_ ХОВС_А3 .xls`,
  ];
  for (const d of [...app.docs]) { d.history.markClean(); await app.closeDoc(d); }
  app.testHooks = { ...(app.testHooks || {}), openFiles: files };
  // кнопка «Объединить» на панели инструментов — без открытого документа
  const btn = [...document.querySelectorAll('#toolbar button')].find(b => /Объединить/.test(b.title || '') || /Объединить/.test(b.textContent));
  check('кнопка «Объединить» есть и доступна без документа', btn && !btn.disabled, btn?.title);
  await click(center(btn));
  await until(() => document.querySelector('.modal .merge-list'), 15000);
  await sleep(400);
  const rows = [...document.querySelectorAll('.merge-row .merge-name')].map(x => x.textContent);
  S.rows = rows;
  check('окно порядка: все 4 файла в выбранном порядке', rows.length === 4 && rows.every((r, i) => files[i].endsWith(r)), rows.join(' | '));
  await window.host.test.shot('merge_dialog.png');
  const ok = [...document.querySelectorAll('.modal .btn.primary')].find(b => /Объединить/.test(b.textContent));
  const t0 = performance.now();
  await click(center(ok));
  await until(() => app.docs.length === 1 && app.active?.pages.length > 0, 180000);
  const doc = app.active;
  const secs = ((performance.now() - t0) / 1000).toFixed(1);
  const want = [];
  for (const f of files) want.push((await core('import', { path: f })).pages);
  const total = want.reduce((a, b) => a + b, 0);
  const toc = doc.toc.filter(t => t.level === 1).map(t => t.title);
  S.toc = toc; S.pages = doc.pages.length; S.want = want;
  check('новый документ: все страницы всех файлов по порядку', doc.pages.length === total, `${doc.pages.length} стр. (${want.join(' + ')}) за ${secs} с`);
  check('закладка на каждый файл', toc.length === 4 && toc[0].startsWith('Л-41_25-19') && toc[2] === 'Расчет антик. защиты', toc.join(' | '));
  // страницы на стыках файлов отрисованы
  const starts = [0, want[0], want[0] + want[1], want[0] + want[1] + want[2]];
  const inked = [];
  for (const i of starts) {
    app.viewer.el.scrollTop = Math.max(0, app.viewer.offsets[i].y - 10);
    await sleep(300);
    await until(() => app.viewer.nodes.get(doc.pages[i].uid)?._key, 60000);
    await sleep(300);
    const c = app.viewer.nodes.get(doc.pages[i].uid).querySelector('canvas');
    const x = c.getContext('2d', { willReadFrequently: true }).getImageData(0, 0, c.width, c.height).data;
    let k = 0, n = 0; for (let j = 0; j < x.length; j += 4 * 41) { n++; if (x[j] < 200) k++; }
    inked.push(+(k / n).toFixed(3));
  }
  check('первые страницы каждого файла отрисованы', inked.every(v => v > 0.002), inked.join(' / '));
  await window.host.test.shot('merge_doc.png');
  // миниатюры широких листов (документ Word 559×197 мм): пропорции и отрисовка
  const ts = document.querySelector('#thumbs-scroll'); ts.scrollTop = 0; await sleep(1500);
  const th = [...document.querySelectorAll('#thumbs-scroll .thumb')].slice(0, 2).map(t => {
    const c = t.querySelector('canvas'), r = (c || t).getBoundingClientRect();
    let ink = -1;
    if (c && c.width > 4) { const x = c.getContext('2d', { willReadFrequently: true }).getImageData(0, 0, c.width, c.height).data; let k = 0, n = 0; for (let j = 0; j < x.length; j += 4 * 13) { n++; if (x[j] < 200) k++; } ink = +(k / n).toFixed(3); }
    return { w: Math.round(r.width), h: Math.round(r.height), ink };
  });
  S.thumbs = th;
  check('миниатюры широких листов — широкие и отрисованы', th.length === 2 && th.every(t => t.w > t.h && t.ink > 0), JSON.stringify(th));
  await window.host.test.shot('merge_thumbs.png');
  const out = `${dir}\\merged.pdf`;
  await app.writePdf(doc, out);
  const inf = await core('info', { path: out });
  check('объединённый документ сохранён в PDF с закладками', inf.pages === total && inf.toc.filter(t => t[0] === 1).length === 4, `${inf.pages} стр., закладок 1-го уровня ${inf.toc.filter(t => t[0] === 1).length}`);
  app.testHooks.saveAs = `${dir}\\merged.docx`;
  const r = await app.exportAs('docx');
  delete app.testHooks.saveAs;
  check('объединённый документ экспортирован в Word', r?.check?.ok && r.check.pages === total, JSON.stringify(r?.check));
  delete app.testHooks.openFiles;
  doc.history.markClean();
  await app.closeDoc(doc);
}
