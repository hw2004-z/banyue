const CONFIG = JSON.parse(__CONFIG__);

const tabId = await eda.dmt_EditorControl.openDocument(CONFIG.pcbUuid);
if (!tabId) throw new Error('打开 PCB 失败');
await eda.dmt_EditorControl.activateDocument(tabId);
if (!(await eda.dmt_EditorControl.waitForDocumentReady(tabId, 30000))) {
  throw new Error('PCB 未就绪');
}

const wait = ms => new Promise(r => eda.sys_Timer.setTimeoutTimer('banyue-pcb-' + Math.random(), ms, r));
const summary = {};

try {
  summary.imported = await eda.pcb_Document.importChanges(CONFIG.schUuid, true);
} catch (e) {
  summary.importError = String(e).slice(0, 300);
}
await eda.dmt_Project.waitForReady(undefined, 60000);

// 设计里给了 PCB 摆放约束时，按约束落位，替代自动布局。
if (CONFIG.placements && CONFIG.placements.length) {
  const ids = (await eda.pcb_PrimitiveComponent.getAllPrimitiveId()) || [];
  const byRef = new Map();
  for (const id of ids) {
    const got = await eda.pcb_PrimitiveComponent.get(id);
    const comp = Array.isArray(got) ? got[0] : got;
    if (comp && comp.getState_Designator) byRef.set(comp.getState_Designator(), id);
  }
  let applied = 0;
  const missing = [];
  for (const item of CONFIG.placements) {
    const id = byRef.get(item.ref);
    if (!id) {
      missing.push(item.ref);
      continue;
    }
    await eda.pcb_PrimitiveComponent.modify(id, {
      x: item.x,
      y: item.y,
      rotation: item.rotation || 0
    });
    applied += 1;
  }
  summary.placements = { applied, missing };
}

const MM = 39.37007874015748;
const outline = CONFIG.outline || {};
const wMm = Number(outline.w || 45);
const hMm = Number(outline.h || 35);
const x0 = Number(outline.x0 == null ? 200 : outline.x0);
const y0 = Number(outline.y0 == null ? -50 : outline.y0);
const x1 = x0 + wMm * MM;
const y1 = y0 - hMm * MM;

try {
  const old = (await eda.pcb_PrimitivePolyline.getAllPrimitiveId()) || [];
  for (const id of old) {
    const got = await eda.pcb_PrimitivePolyline.get([id]);
    const pl = Array.isArray(got) ? got[0] : got;
    if (pl && pl.getState_Layer && pl.getState_Layer() === 11) {
      await eda.pcb_PrimitivePolyline.delete([id]);
    }
  }
  const polygon = eda.pcb_MathPolygon.createPolygon([x0, y0, 'L', x1, y0, x1, y1, x0, y1, x0, y0]);
  const created = await eda.pcb_PrimitivePolyline.create('', 11, polygon, 10, false);
  summary.outline = { wMm, hMm, x0, y0, x1, y1, id: created && created.getState_PrimitiveId() };
} catch (e) {
  summary.outlineError = String(e).slice(0, 300);
}

async function runJob(kind, start, deadlineMs) {
  const job = await start();
  const jobId = job && job.jobId;
  if (!jobId) return { kind, error: 'no jobId' };
  const deadline = Date.now() + deadlineMs;
  let last = null;
  while (Date.now() < deadline) {
    await wait(4000);
    const status = await eda.pcb_Document.getAutoJobStatus(jobId);
    if (!status) continue;
    last = status;
    const state = String(status.state || status.status || '');
    if (/complete|success|finish|fail|error|cancel/i.test(state) || Number(status.progress) >= 100) break;
  }
  let log = null;
  try { log = await eda.pcb_Document.getAutoJobLog(jobId); } catch (e) {}
  return {
    kind,
    jobId,
    state: last && (last.state || last.status),
    progress: last && last.progress,
    error: last && last.error,
    logResult: log && log.result,
    logTail: log && Array.isArray(log.logs) ? log.logs.slice(-8) : null
  };
}

if (CONFIG.layout) {
  try {
    summary.layout = await runJob('layout', () => eda.pcb_Document.startAutoLayout(), 420000);
  } catch (e) {
    summary.layoutError = String(e).slice(0, 300);
  }
  await eda.pcb_Document.save();
  await wait(1500);
}

if (CONFIG.route) {
  const rc = CONFIG.routeConfig || {};
  const power = new Set((CONFIG.powerNets || []).map(n => String(n)));
  const all = (CONFIG.nets || []).filter(n => n && !power.has(n));
  const engineConfig = {
    layers: [
      { id: 1, use: 'signal', dir: 'V' },
      { id: 2, use: 'signal', dir: 'H' }
    ],
    rules: {
      clearance: rc.clearance == null ? 6.5 : rc.clearance,
      padClearance: rc.padClearance == null ? 6.5 : rc.padClearance,
      edge: rc.edge == null ? 12 : rc.edge,
      width: rc.width == null ? 10 : rc.width,
      via: { d: 24, h: 12 }
    },
    classes: [
      { name: 'PWR', nets: [...power], width: rc.powerWidth == null ? 16 : rc.powerWidth, priority: 20, viaCost: 10 },
      { name: 'SIG', nets: all, width: rc.signalWidth == null ? 8 : rc.signalWidth, priority: 10, viaCost: 14 }
    ],
    pours: [
      { layer: 1, net: 'GND' },
      { layer: 2, net: 'GND' }
    ],
    skipNets: []
  };
  try {
    summary.route = await runJob('route', () => eda.pcb_Document.startAutoRouting({
      optimization: 2,
      existingPrimitiveMode: 'remove',
      engineConfig
    }), 480000);
  } catch (e) {
    summary.routeError = String(e).slice(0, 300);
  }
}

// 自动布线残留的飞线：按网络补一段直线，再复验。
if (CONFIG.route) {
  let stitched = 0;
  for (let attempt = 0; attempt < 3; attempt++) {
    const result = await eda.pcb_Document.getRatlines({ limit: 200 });
    const items = (result && (result.items || result.list || result.data)) || [];
    if (!items.length) break;
    for (const item of items.slice(0, 8)) {
      if (!item.start || !item.end) continue;
      const power = (CONFIG.powerNets || []).includes(item.net);
      try {
        await eda.pcb_PrimitiveLine.create(
          item.net || '',
          1,
          item.start.x,
          item.start.y,
          item.end.x,
          item.end.y,
          power ? 16 : 8,
          false
        );
        stitched += 1;
      } catch (e) {
        summary.stitchError = String(e).slice(0, 200);
      }
    }
    await wait(1500);
  }
  summary.stitch = stitched;
}

const saved = await eda.pcb_Document.save();
await wait(2000);

summary.saved = saved;
summary.componentCount = ((await eda.pcb_PrimitiveComponent.getAllPrimitiveId()) || []).length;
try { summary.lineCount = ((await eda.pcb_PrimitiveLine.getAllPrimitiveId()) || []).length; } catch (e) {}
try { summary.viaCount = ((await eda.pcb_PrimitiveVia.getAllPrimitiveId()) || []).length; } catch (e) {}

return summary;
