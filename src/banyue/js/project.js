const CONFIG = JSON.parse(__CONFIG__);

async function findExisting(name) {
  try {
    const ids = (await eda.dmt_Project.getAllProjectsUuid()) || [];
    for (const id of ids) {
      const info = await eda.dmt_Project.getProjectInfo(id);
      if (info && (info.friendlyName === name || info.name === '/' + name)) return id;
    }
  } catch (e) {}
  return null;
}

let projectUuid = CONFIG.useCurrent ? null : (CONFIG.reuse ? await findExisting(CONFIG.friendlyName) : null);
let created = false;
if (CONFIG.useCurrent) {
  let current = null;
  for (let attempt = 0; attempt < 30; attempt++) {
    current = await eda.dmt_Project.getCurrentProjectInfo();
    if (current) break;
    await new Promise(r => eda.sys_Timer.setTimeoutTimer('current-' + attempt, 1000, r));
  }
  if (!current) throw new Error('当前没有打开的工程');
  projectUuid = current.uuid;
} else if (!projectUuid) {
  projectUuid = await eda.dmt_Project.createProject(
    CONFIG.friendlyName,
    CONFIG.projectName,
    undefined,
    undefined,
    CONFIG.description || '板跃 BoardYue 流水线生成'
  );
  created = true;
}
if (!projectUuid) throw new Error('创建工程失败');

const opened = await eda.dmt_Project.openProject(projectUuid);
if (!opened) throw new Error('打开工程失败');
await eda.dmt_Project.waitForReady(projectUuid, 60000);

let tree = null;
let board = null;
for (let attempt = 0; attempt < 30; attempt++) {
  tree = await eda.dmt_Project.getCurrentProjectInfo();
  board = (tree && (tree.data || [])).find(item => item.itemType === 'Board' && item.pcb) || null;
  if (board) break;
  await new Promise(r => eda.sys_Timer.setTimeoutTimer('tree-' + attempt, 1000, r));
}
if (!tree) throw new Error('读取工程树失败');

if (!board) {
  // 新建工程的默认 Board 有时迟迟不落到工程树，显式创建一块 Board。
  try { await eda.dmt_Board.createBoard(); } catch (e) {}
  await eda.dmt_Project.waitForReady(projectUuid, 60000);
  for (let attempt = 0; attempt < 30; attempt++) {
    tree = await eda.dmt_Project.getCurrentProjectInfo();
    board = (tree && (tree.data || [])).find(item => item.itemType === 'Board' && item.pcb) || null;
    if (board) break;
    await new Promise(r => eda.sys_Timer.setTimeoutTimer('board-' + attempt, 1000, r));
  }
}
if (!board || !board.schematic || !board.pcb) {
  const schs = (await eda.dmt_Schematic.getAllSchematicsInfo()) || [];
  const pcbs = (await eda.dmt_Pcb.getAllPcbsInfo()) || [];
  if (schs.length && pcbs.length) {
    board = {
      itemType: 'Board',
      name: schs[0].parentBoardName || pcbs[0].parentBoardName || 'Board1',
      schematic: schs[0],
      pcb: pcbs[0]
    };
  }
}
if (!board || !board.schematic || !board.pcb) {
  throw new Error('新工程缺少 Board/原理图/PCB 文档: ' + JSON.stringify({
    projectUuid,
    created,
    opened,
    friendlyName: tree && tree.friendlyName,
    data: (tree && tree.data || []).map(x => x.itemType + ':' + x.name),
    schematics: ((await eda.dmt_Schematic.getAllSchematicsInfo()) || []).length,
    pcbs: ((await eda.dmt_Pcb.getAllPcbsInfo()) || []).length
  }));
}
const page = (board.schematic.page || [])[0];
if (!page) throw new Error('原理图没有图页');

return {
  projectUuid,
  created,
  friendlyName: tree.friendlyName,
  boardName: board.name,
  schematicUuid: board.schematic.uuid,
  schematicName: board.schematic.name,
  pageUuid: page.uuid,
  pageName: page.name,
  pcbUuid: board.pcb.uuid,
  pcbName: board.pcb.name
};
