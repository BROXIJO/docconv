// Мост между интерфейсом и основным процессом: только явно перечисленные функции.
const { contextBridge, ipcRenderer, webUtils } = require('electron');

// перевод заголовков и фильтров системных окон (функцию передаёт интерфейс, см. i18n.js)
let tr = null;
const loc = o => {
  if (!tr || !o) return o;
  const t = s => (typeof s === 'string' ? tr(s) : s);
  return { ...o, title: t(o.title), buttonLabel: t(o.buttonLabel), filters: o.filters?.map(f => ({ ...f, name: t(f.name) })) };
};

contextBridge.exposeInMainWorld('host', {
  // ошибка ядра — с чистым текстом (без «Error invoking remote method…»)
  core: (method, params) => ipcRenderer.invoke('core', method, params)
    .catch(e => { throw new Error(String(e.message).replace(/^Error invoking remote method '[^']+':\s*(Error:\s*)?/, '')); }),
  onCoreEvent: cb => ipcRenderer.on('core-event', (_e, msg) => cb(msg)),
  initialFiles: () => ipcRenderer.invoke('app:initial-files'),
  onOpenFiles: cb => ipcRenderer.on('open-files', (_e, files) => cb(files)),
  openDialog: opts => ipcRenderer.invoke('dialog:open', loc(opts)),
  saveDialog: opts => ipcRenderer.invoke('dialog:save', loc(opts)),
  dirDialog: opts => ipcRenderer.invoke('dialog:dir', loc(opts)),
  setTranslator: f => { tr = f; },
  showInFolder: p => ipcRenderer.invoke('shell:show', p),
  printPages: job => ipcRenderer.invoke('print:pages', job),
  installOda: () => ipcRenderer.invoke('oda:install'),
  pathFor: file => webUtils.getPathForFile(file),          // путь файла, брошенного из проводника
  info: () => ipcRenderer.invoke('app:info'),
  onCloseRequest: cb => ipcRenderer.on('app-close-request', cb),
  closeConfirmed: () => ipcRenderer.invoke('app:close-confirmed'),
  docUrl: p => 'docfile://f/' + encodeURIComponent(p),
  errLog: s => ipcRenderer.send('err:log', s),           // замечание — в личный журнал «Ошибки» (если он ведётся)
  test: {
    mouse: events => ipcRenderer.invoke('test:mouse', events),
    shot: name => ipcRenderer.invoke('test:shot', name),
    done: report => ipcRenderer.invoke('test:done', report),
  },
});
