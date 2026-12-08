const CONFIG = JSON.parse(__CONFIG__);

const wait = ms => new Promise(r => eda.sys_Timer.setTimeoutTimer('banyue-v-' + Math.random(), ms, r));
const result = {};

async function openReady(uuid, label) {
  const tabId = await eda.dmt_EditorControl.openDocument(uuid);
  if (!tabId) throw new Error(label + ' openDocument 失败');
  await eda.dmt_EditorControl.activateDocument(tabId);
  let ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId, 60000);
  if (!ready) {
    await wait(3000);
    await eda.dmt_EditorControl.activateDocument(tabId);
    ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId, 60000);
  }
  if (!ready) throw new Error(label + ' 未就绪: ' + tabId);
  return tabId;
}

// 先验原理图 ERC。
try {
  await openReady(CONFIG.pageUuid, '原理图页');
  const raw = await eda.sch_Drc.check(true, false, true);
  const list = Array.isArray(raw) ? raw : [];
  result.erc = {
    total: list.length,
    errors: list.filter(v => String(v.type).toLowerCase() === 'error').length,
    warnings: list.filter(v => String(v.type).toLowerCase() !== 'error').length,
    rules: list.reduce((acc, v) => {
      const key = String(v.type) + ':' + String(v.rule);
      acc[key] = (acc[key] || 0) + 1;
      return acc;
    }, {}),
    sample: list.slice(0, 12)
  };
} catch (e) {
  result.ercError = String(e).slice(0, 300);
}

// 再验 PCB：DRC + 飞线。
try {
  await openReady(CONFIG.pcbUuid, 'PCB');
  await wait(1200);
  const raw = await eda.pcb_Drc.check(true, false, true);
  const list = Array.isArray(raw) ? raw : [];
  const flat = [];
  function walk(node) {
    if (!node || typeof node !== 'object') return;
    if (Array.isArray(node.list)) {
      node.list.forEach(walk);
      return;
    }
    if (node.errorObjType) {
      flat.push({
        type: node.errorType || '',
        objType: node.errorObjType || '',
        rule: node.ruleTypeName || ''
      });
    }
  }
  list.forEach(walk);
  result.drc = {
    total: flat.length || list.length,
    items: flat,
    rules: list.reduce((acc, v) => {
      const key = String(v.type || '') + ':' + String(v.rule || '');
      acc[key] = (acc[key] || 0) + 1;
      return acc;
    }, {}),
    sample: list.slice(0, 12)
  };
  const ratlines = await eda.pcb_Document.getRatlines({ limit: 500 });
  const items = (ratlines && (ratlines.items || ratlines.list || ratlines.data)) || [];
  result.ratlines = {
    count: Number(ratlines && ratlines.total) || items.length,
    sample: items.slice(0, 10)
  };
} catch (e) {
  result.pcbError = String(e).slice(0, 300);
}

return result;
