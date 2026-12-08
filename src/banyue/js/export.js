const CONFIG = JSON.parse(__CONFIG__);

const tabId = await eda.dmt_EditorControl.openDocument(CONFIG.pcbUuid);
if (!tabId) throw new Error('打开 PCB 失败');
await eda.dmt_EditorControl.activateDocument(tabId);
if (!(await eda.dmt_EditorControl.waitForDocumentReady(tabId, 30000))) {
  throw new Error('PCB 未就绪');
}

const dir = CONFIG.dir;
await eda.sys_FileSystem.createDirectoryInFileSystem(dir);

const saved = [];
const EXT = {
  Gerber: '.zip',
  BOM: '.xlsx',
  PickAndPlace: '.xlsx',
  Netlist: '.enet',
  PCB_Info: '.txt'
};
async function dump(label, file) {
  if (!file) {
    saved.push({ label, error: 'no file' });
    return;
  }
  const fromName = (String(file.name || '').match(/\.[A-Za-z0-9]{1,6}$/) || [null])[0];
  const ext = fromName || EXT[label] || '.bin';
  const path = dir + '\\' + label + ext;
  try {
    const ok = await eda.sys_FileSystem.saveFileToFileSystem(path, file);
    saved.push({ label, path, name: file.name, size: file.size, ok });
  } catch (e) {
    saved.push({ label, error: String(e).slice(0, 200) });
  }
}

await dump('Gerber', await eda.pcb_ManufactureData.getGerberFile());
await dump('BOM', await eda.pcb_ManufactureData.getBomFile());
await dump('PickAndPlace', await eda.pcb_ManufactureData.getPickAndPlaceFile());
await dump('Netlist', await eda.pcb_ManufactureData.getNetlistFile());
await dump('PCB_Info', await eda.pcb_ManufactureData.getPcbInfoFile());

return { dir, saved };
