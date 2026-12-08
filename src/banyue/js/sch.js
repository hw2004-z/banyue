const CONFIG = JSON.parse(__CONFIG__);

const tabId = await eda.dmt_EditorControl.openDocument(CONFIG.pageUuid);
if (!tabId) throw new Error('打开原理图页失败');
await eda.dmt_EditorControl.activateDocument(tabId);
if (!(await eda.dmt_EditorControl.waitForDocumentReady(tabId, 30000))) {
  throw new Error('原理图页未就绪');
}

if (CONFIG.clear) {
  const compIds = (await eda.sch_PrimitiveComponent.getAllPrimitiveId()) || [];
  if (compIds.length) await eda.sch_PrimitiveComponent.delete(compIds);
  const wireIds = (await eda.sch_PrimitiveWire.getAllPrimitiveId()) || [];
  if (wireIds.length) await eda.sch_PrimitiveWire.delete(wireIds);
}

const wait = ms => new Promise(r => eda.sys_Timer.setTimeoutTimer('banyue-' + Math.random(), ms, r));

async function findDevice(comp) {
  if (comp.lcsc) {
    try {
      const device = await eda.lib_Device.getByLcscIds(comp.lcsc);
      if (device) return device;
    } catch (e) {}
  }
  const keyword = comp.search || comp.value;
  if (!keyword) return null;
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      const list = await eda.lib_Device.search(keyword, undefined, undefined, undefined, 20, 1);
      if (list && list.length) {
        const upper = String(keyword).toUpperCase();
        return list.find(d => String(d.name || '').toUpperCase() === upper) || list[0];
      }
    } catch (e) {}
    await wait(1500);
  }
  return null;
}

const placed = [];
const failures = [];
const refMap = new Map();

for (let i = 0; i < CONFIG.components.length; i++) {
  const comp = CONFIG.components[i];
  const device = await findDevice(comp);
  if (!device) {
    failures.push({ ref: comp.ref, code: 'DEVICE_NOT_FOUND', keyword: comp.search || comp.value });
    continue;
  }
  let x = comp.x, y = comp.y;
  if (x == null || y == null) {
    x = 150 + (i % 4) * 300;
    y = 120 + Math.floor(i / 4) * 230;
  }
  let primitive = null;
  try {
    primitive = await eda.sch_PrimitiveComponent.create(
      device, x, y, undefined, comp.rotation || 0, false, true, true
    );
  } catch (e) {
    failures.push({ ref: comp.ref, code: 'PLACE_FAILED', message: String(e).slice(0, 200) });
    continue;
  }
  if (!primitive) {
    failures.push({ ref: comp.ref, code: 'PLACE_FAILED', message: 'create 返回 undefined' });
    continue;
  }
  const ap = primitive.toAsync();
  ap.setState_Designator(comp.ref);
  ap.done();

  const id = primitive.getState_PrimitiveId();
  const pins = (await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(id)) || [];
  refMap.set(comp.ref, {
    id, x, y,
    pinMap: comp.pin_map || {},
    pins: pins.map(p => ({
      id: p.primitiveId,
      name: String(p.pinName || ''),
      number: String(p.pinNumber || ''),
      x: p.x,
      y: p.y
    })),
    used: new Set()
  });
  placed.push({
    ref: comp.ref,
    primitiveId: id,
    library: device.name,
    lcsc: device.supplierId,
    footprint: device.footprintName,
    pinCount: pins.length
  });
}

const up = value => String(value || '').toUpperCase().replace(/\s+/g, '');

function resolvePins(entry, logical) {
  const target = entry.pinMap[logical] || logical;
  const t = up(target);
  const free = entry.pins.filter(p => !entry.used.has(p.id));
  let hits = free.filter(p => up(p.name) === t);
  if (!hits.length) hits = free.filter(p => up(p.number) === t);
  if (!hits.length && t.startsWith('GPIO')) {
    const alias = 'IO' + t.slice(4);
    hits = free.filter(p => up(p.name) === alias);
  }
  let exact = hits.length > 0;
  if (!hits.length) {
    hits = free.filter(p => up(p.name).startsWith(t));
    exact = false;
  }
  if (!hits.length) {
    hits = free.filter(p => up(p.name).includes(t));
    exact = false;
  }
  if (!hits.length) return [];
  if (!exact) hits = [hits[0]];
  for (const pin of hits) entry.used.add(pin.id);
  return hits;
}

const labelFailures = [];
const unresolved = [];
let labelCount = 0;

for (const net of CONFIG.nets) {
  for (const member of net.members) {
    const idx = member.indexOf(':');
    if (idx < 0) {
      unresolved.push({ net: net.name, member, reason: '缺少 REF:PIN 分隔符' });
      continue;
    }
    const ref = member.slice(0, idx);
    const logical = member.slice(idx + 1);
    const entry = refMap.get(ref);
    if (!entry) {
      unresolved.push({ net: net.name, member, reason: '器件未放置' });
      continue;
    }
    const pins = resolvePins(entry, logical);
    if (!pins.length) {
      unresolved.push({
        net: net.name,
        member,
        reason: '引脚未匹配',
        target: entry.pinMap[logical] || logical,
        used: [...entry.used],
        available: entry.pins.map(p => ({ name: p.name, number: p.number }))
      });
      continue;
    }
    for (const pin of pins) {
      try {
        await eda.sch_PrimitiveAttribute.createNetLabel(pin.x, pin.y, net.name);
        labelCount += 1;
      } catch (e) {
        labelFailures.push({ net: net.name, member, pin: pin.name, message: String(e).slice(0, 160) });
      }
    }
  }
}

let ncSet = 0;
const ncFailures = [];
if (CONFIG.autoNoConnect) {
  for (const [ref, entry] of refMap) {
    for (const pin of entry.pins) {
      if (entry.used.has(pin.id)) continue;
      try {
        const result = await eda.sch_SourcePin.setNoConnect({
          projectId: CONFIG.projectUuid,
          schematicName: CONFIG.schematicName,
          pageName: CONFIG.pageName,
          primitiveId: entry.id,
          pinId: pin.id,
          noConnect: true
        });
        if (result && result.ok) ncSet += 1;
        else ncFailures.push({ ref, pin: pin.name, result });
      } catch (e) {
        ncFailures.push({ ref, pin: pin.name, message: String(e).slice(0, 160) });
      }
    }
  }
}

const saved = await eda.sch_Document.save();
await wait(5000);
try {
  if (eda.sch_SourceDocument && eda.sch_SourceDocument.waitForPersistReady) {
    await eda.sch_SourceDocument.waitForPersistReady();
  }
} catch (e) {}
try { await eda.sch_Document.waitForAllDocsConsistent(); } catch (e) {}

const netlistText = await eda.sch_Netlist.getNetlist('Protel2');
const nets = [];
let current = null;
let pending = false;
for (const line of String(netlistText).split(/\r?\n/)) {
  const text = line.trim();
  if (text === '(') {
    pending = true;
    continue;
  }
  if (pending) {
    current = { name: text, pins: 0 };
    pending = false;
    continue;
  }
  if (text.startsWith('(') && text.length > 1) {
    current = { name: text.slice(1).trim(), pins: 0 };
    continue;
  }
  if (text === ')') {
    if (current) nets.push(current);
    current = null;
    continue;
  }
  if (current && text && !text.startsWith('[')) current.pins += 1;
}

try { await eda.sch_Document.waitForAllDocsConsistent(); } catch (e) {}
const ercRaw = await eda.sch_Drc.check(true, false, true);
const erc = Array.isArray(ercRaw) ? ercRaw : [];
const errors = erc.filter(v => String(v.type).toLowerCase() === 'error');
const warnings = erc.filter(v => String(v.type).toLowerCase() !== 'error');
const rules = {};
for (const v of erc) {
  const key = String(v.type) + ':' + String(v.rule);
  rules[key] = (rules[key] || 0) + 1;
}

return {
  placed,
  failures,
  labelCount,
  labelFailures,
  unresolved,
  ncSet,
  ncFailures,
  saved,
  nets: nets.sort((a, b) => a.name.localeCompare(b.name)),
  erc: {
    total: erc.length,
    errors: errors.length,
    warnings: warnings.length,
    rules,
    sample: erc.slice(0, 10)
  }
};
