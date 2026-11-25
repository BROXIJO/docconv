// Мост между интерфейсом и основным процессом: только явно перечисленные функции.
const { contextBridge, ipcRenderer, webUtils } = require('electron');

contextBridge.exposeInMainWorld('host', {
  // ошибка ядра — с чистым текстом (без «Error invoking remote method…»)
  core: (method, params) => ipcRenderer.invoke('core', method, params)
    .catch(e => { throw new Error(String(e.message).replace(/^Error invoking remote method '[^']+':\s*(Error:\s*)?/, '')); }),
  onCoreEvent: cb => ipcRenderer.on('core-event', (_e, msg) => cb(msg)),
  initialFiles: () => ipcRenderer.invoke('app:initial-files'),
  onOpenFiles: cb => ipcRenderer.on('open-files', (_e, files) => cb(files)),
  openDialog: opts => ipcRenderer.invoke('dialog:open', opts),
  saveDialog: opts => ipcRenderer.invoke('dialog:save', opts),
  dirDialog: opts => ipcRenderer.invoke('dialog:dir', opts),
  showInFolder: p => ipcRenderer.invoke('shell:show', p),
  pathFor: file => webUtils.getPathForFile(file),          // путь файла, брошенного из проводника
  info: () => ipcRenderer.invoke('app:info'),
  onCloseRequest: cb => ipcRenderer.on('app-close-request', cb),
  closeConfirmed: () => ipcRenderer.invoke('app:close-confirmed'),
  docUrl: p => 'docfile://f/' + encodeURIComponent(p),
  test: {
    mouse: events => ipcRenderer.invoke('test:mouse', events),
    shot: name => ipcRenderer.invoke('test:shot', name),
    done: report => ipcRenderer.invoke('test:done', report),
  },
});
