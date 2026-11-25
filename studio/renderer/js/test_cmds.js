// Проверка всех команд палитры (Ctrl+K): каждая выполняется так же, как из палитры, и должна дать
// видимый результат — окно, уведомление, шаг истории, режим, панель — и не вызвать ошибку.
import * as F from './features.js';

const sleep = ms => new Promise(r => setTimeout(r, ms));
const frame = () => new Promise(r => requestAnimationFrame(r));
async function until(cond, timeout = 8000) {
  const t = performance.now();
  while (!cond()) { if (performance.now() - t > timeout) return false; await frame(); }
  return true;
}

export async function runCmds(app, { D, TMP, root, check, mouse, report }) {
  const S = report.scenarios.cmds = { results: [] };
  const errors = [];
  const onErr = e => errors.push(String(e.reason?.message || e.message || e));
  addEventListener('error', onErr); addEventListener('unhandledrejection', onErr);
  const [doc] = await app.openPaths([`${D}\\pages_100.pdf`]);
  await until(() => [...app.viewer.nodes.values()].some(n => n._key), 15000);
  app.viewer.fitWidth(); await sleep(300);
  app.testHooks = { saveAs: `${TMP}\\cmd_out`, redact: { ok: true, sanitize: null } };
  const state = () => ({
    hist: doc.history.undoStack.length, redo: doc.history.redoStack.length, body: document.body.className, tool: app.editor.tool,
    modal: !!document.querySelector('.modal-back.in'), toasts: document.querySelectorAll('.toast').length,
    overlays: document.querySelectorAll('.present, .compare, .comments, .cmdk-back, .lens, .tts-bar, .searchbar.show').length,
    spread: app.viewer.spread, busy: document.querySelector('#busy.in') ? 1 : 0, zoom: +app.viewer.zoom.toFixed(3), theme: document.documentElement.dataset.theme,
    status: document.querySelector('#st-msg')?.textContent || '',
  });
  const closeAll = async () => {
    for (let i = 0; i < 4; i++) {
      const back = [...document.querySelectorAll('.modal-back.in')].at(-1);
      if (!back) break;
      const cancel = back.querySelector('.modal-foot .btn:not(.primary)') || back.querySelector('.modal-head .icon-btn');
      cancel?.click(); await sleep(250);
    }
    document.querySelector('.present') && app.presentation?.close();
    app.compareView?.close();
    if (app.lens) F.modes.magnifier(app, false);
    if (app.commentsEl) F.commentsPanel(app, false);
    F.speech.stop();
    if (document.body.classList.contains('reading')) F.modes.reading(app, false);
    if (document.body.classList.contains('focus-mode')) F.modes.focus(app, false);
    if (document.body.classList.contains('show-changes')) F.modes.changes(app, false);
    if (app.viewer.spread) F.modes.spread(app, false);
    if (app.search.isOpen) app.search.close();
    app.palette.close();
    document.querySelectorAll('.toast').forEach(t => t.remove());
    await until(() => !document.querySelector('#busy.in'), 60000);
    if (app.editor.tool !== 'select') app.editor.setTool('select');
  };
  const skip = new Set(['open', 'theme']);                  // системное окно открытия; тема проверяется отдельно
  for (const c of F.commands(app)) {
    if (skip.has(c.id)) continue;
    app.select(doc, [doc.pages[3].uid], doc.pages[3].uid);
    await sleep(60);
    const before = state(), e0 = errors.length;
    let threw = '';
    try { await Promise.race([Promise.resolve(c.run()), sleep(2500)]); } catch (e) { threw = e.message; }
    await sleep(500);
    const after = state();
    const changed = Object.keys(before).filter(k => k !== 'status' && JSON.stringify(before[k]) !== JSON.stringify(after[k]));
    if (after.status !== before.status && after.status) changed.push('status');
    const err = threw || errors.slice(e0).join('; ');
    S.results.push({ id: c.id, label: c.label, changed, err, status: after.status, toast: document.querySelector('.toast')?.textContent || '' });
    check(`команда «${c.label}»`, !err && changed.length > 0, err || (changed.length ? changed.join(',') : 'нет видимого результата'));
    await closeAll();
    // откатить изменения документа, сделанные командой
    while (doc.history.undoStack.length > 0) doc.history.undo();
    await sleep(80);
  }
  removeEventListener('error', onErr); removeEventListener('unhandledrejection', onErr);
  app.testHooks = {};
  doc.history.markClean();
  for (const d of [...app.docs]) { d.history.markClean(); await app.closeDoc(d); }
}
