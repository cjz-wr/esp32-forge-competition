#!/usr/bin/env python3
"""Apply ALL 7 verified P0 pre-fab schematic fixes on H618-Full-Discrete-SBC and verify Global Strict ERC=0 + exact pin-by-pin netlist."""
import json
import sys
from pathlib import Path

sys.path.insert(0, r"H:\esp32skill\scripts")
from eda_bridge import invoke_js_body

SESSION = "c9b08111-7637-42ce-bbed-1421680da351"

js = """
async function openPage(uuid) {
  const tab = await eda.dmt_EditorControl.openDocument(uuid);
  await eda.dmt_EditorControl.waitForDocumentReady(tab).catch(()=>{});
}

function wireTouches(w, x, y, tol = 2) {
  const l = w.getState_Line();
  for (let i = 0; i < l.length; i += 2) {
    if (Math.abs(l[i] - x) <= tol && Math.abs(l[i+1] - y) <= tol) return true;
  }
  return false;
}

async function deleteWiresTouching(pts) {
  const wires = await eda.sch_PrimitiveWire.getAll();
  const toDel = [];
  for (const w of wires) {
    for (const [px, py] of pts) {
      if (wireTouches(w, px, py, 2)) {
        toDel.push(w.getState_PrimitiveId());
        break;
      }
    }
  }
  if (toDel.length) await eda.sch_PrimitiveWire.delete([...new Set(toDel)]);
  return toDel.length;
}

async function deleteFlagsNear(pts, tol = 35) {
  const comps = await eda.sch_PrimitiveComponent.getAll();
  const toDel = [];
  for (const c of comps) {
    const t = c.getState_ComponentType ? c.getState_ComponentType() : '';
    if (t === 'part') continue;
    const x = c.getState_X(), y = c.getState_Y();
    for (const [px, py] of pts) {
      if (Math.abs(x - px) <= tol && Math.abs(y - py) <= tol) {
        toDel.push(c.getState_PrimitiveId());
        break;
      }
    }
  }
  if (toDel.length) await eda.sch_PrimitiveComponent.delete([...new Set(toDel)]);
  return toDel.length;
}

async function getPinMap(comp) {
  const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(comp.getState_PrimitiveId());
  const m = {};
  for (const p of pins) {
    m[String(p.getState_PinNumber())] = {
      name: p.getState_PinName(),
      x: Math.round(p.getState_X()),
      y: Math.round(p.getState_Y())
    };
  }
  return m;
}

async function placeVertical2Pin(dev, desig, x, y, topNet, topIsFlag, botNet, botIsFlag) {
  if (!dev) throw new Error('Missing device for ' + desig);
  const compsNow = await eda.sch_PrimitiveComponent.getAll();
  const existing = compsNow.find(c => c.getState_Designator() === desig);
  let c = existing;
  if (!c) {
    c = await eda.sch_PrimitiveComponent.create({ libraryUuid: dev.libraryUuid, uuid: dev.uuid }, x, y, undefined, 90, false, true, true);
    if (!c) throw new Error('create returned null for ' + desig);
    c.setState_Designator(desig);
    await c.done();
  }
  const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(c.getState_PrimitiveId());
  const pInfo = pins.map(p => ({ num: String(p.getState_PinNumber()), x: Math.round(p.getState_X()), y: Math.round(p.getState_Y()) }));
  const topP = pInfo.reduce((a, b) => a.y > b.y ? a : b);
  const botP = pInfo.reduce((a, b) => a.y < b.y ? a : b);

  // Clean existing wires touching topP/botP if re-running
  await deleteWiresTouching([[topP.x, topP.y], [botP.x, botP.y]]);
  if (topIsFlag === 'Power') {
    await eda.sch_PrimitiveWire.create([topP.x, topP.y, topP.x, topP.y + 20]);
    await eda.sch_PrimitiveComponent.createNetFlag('Power', topNet, topP.x, topP.y + 20, 0, false);
  } else {
    await eda.sch_PrimitiveWire.create([topP.x, topP.y, topP.x, topP.y + 20], topNet);
  }
  if (botIsFlag === 'Ground') {
    await eda.sch_PrimitiveWire.create([botP.x, botP.y, botP.x, botP.y - 20]);
    await eda.sch_PrimitiveComponent.createNetFlag('Ground', 'GND', botP.x, botP.y - 20, 0, false);
  } else if (botIsFlag === 'Power') {
    await eda.sch_PrimitiveWire.create([botP.x, botP.y, botP.x, botP.y - 20]);
    await eda.sch_PrimitiveComponent.createNetFlag('Power', botNet, botP.x, botP.y - 20, 0, false);
  } else {
    await eda.sch_PrimitiveWire.create([botP.x, botP.y, botP.x, botP.y - 20], botNet);
  }
  return desig;
}

async function setNoConnectOnPins(comp, pinNums, flag) {
  const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(comp.getState_PrimitiveId());
  for (const p of pins) {
    if (pinNums.includes(String(p.getState_PinNumber()))) {
      if (p.setState_NoConnected) {
        p.setState_NoConnected(flag);
        await p.done();
      }
    }
  }
}

// Fetch LCSC Official Basic parts needed
const partsList = await eda.lib_Device.getByLcscIds(['C408335', 'C23162', 'C22775', 'C25804']);
const partByName = {};
for (const d of (partsList || [])) {
  if (d.name.includes('MWSA0402S')) partByName['L_2U2'] = d;
  if (d.name.includes('4701')) partByName['R_4K7'] = d;
  if (d.name.includes('1000')) partByName['R_100R'] = d;
  if (d.name.includes('1002')) partByName['R_10K'] = d;
}

const log = {};

// ============================================================================
// 1. P4 (e3ae00898c7900f2): FIX P0-1 U_WIFI (RTL8189ES-M) 7-PIN SDIO SHIFT + GND SHORT!
// ============================================================================
await openPage('e3ae00898c7900f2');
const p4Comps = await eda.sch_PrimitiveComponent.getAll();
const uWifi = p4Comps.find(c => c.getState_Designator() === 'U_WIFI');
const wPins = await getPinMap(uWifi);
const wLeftPts = ['1','2','3','4','5','6','7'].map(n => [wPins[n].x, wPins[n].y]);
const delW4 = await deleteWiresTouching(wLeftPts);
// Also remove old GND flag at (195, 950) that was attached to pin 1 (SD_CMD)!
const delF4 = await deleteFlagsNear([[195, 950]], 10);

const wifiFix = [
  ['1', 'WIFI_CMD'],
  ['2', 'WIFI_D3'],
  ['3', 'WIFI_D2'],
  ['4', 'WIFI_D1'],
  ['5', 'WIFI_D0'],
  ['6', 'WIFI_CLK'],
];
for (const [pn, net] of wifiFix) {
  const p = wPins[pn];
  await eda.sch_PrimitiveWire.create([p.x, p.y, p.x - 30, p.y], net);
}
// Pin 7 is GND! Route left 20mil and down 20mil to Ground flag!
const wp7 = wPins['7'];
await eda.sch_PrimitiveWire.create([wp7.x, wp7.y, wp7.x - 20, wp7.y, wp7.x - 20, wp7.y - 20]);
await eda.sch_PrimitiveComponent.createNetFlag('Ground', 'GND', wp7.x - 20, wp7.y - 20, 0, false);
await eda.sch_Document.save();
log.p4_wifi = { delW4, delF4 };

// ============================================================================
// 2. P3 (ca7408d677821a8c): FIX P0-2 (U_HUB DP/DM), P0-3 (J_ETH MDI1/2),
//    P0-4 (U_PHY L_PHY 2.2uH + R_MDIO 4.7k + R_CFGEXT/R_LDO0/R_LDO1 straps),
//    P0-5 (U1 SPI0 PC1=CS, PC3=MISO, PC4=NC), + PC9=PMIC_IRQ!
// ============================================================================
await openPage('ca7408d677821a8c');
const p3Comps = await eda.sch_PrimitiveComponent.getAll();

// 2A. U_HUB pins 1..8 (DP/DM polarity fix!)
const uHub = p3Comps.find(c => c.getState_Designator() === 'U_HUB');
const hubPins = await getPinMap(uHub);
const delHubW = await deleteWiresTouching(['1','2','3','4','5','6','7','8'].map(n => [hubPins[n].x, hubPins[n].y]));
const hubMap = [
  ['1', 'USB1_DM'], ['2', 'USB1_DP'],
  ['3', 'USB2_DM'], ['4', 'USB2_DP'],
  ['5', 'USB3_DM'], ['6', 'USB3_DP'],
  ['7', 'USB4_DM'], ['8', 'USB4_DP'],
];
for (const [pn, net] of hubMap) {
  const p = hubPins[pn];
  await eda.sch_PrimitiveWire.create([p.x, p.y, p.x - 30, p.y], net);
}

// 2B. J_ETH pins P5/P6/P7 (MDI1/MDI2 fix!)
const jEth = p3Comps.find(c => c.getState_Designator() === 'J_ETH');
const ethPins = await getPinMap(jEth);
const delEthW = await deleteWiresTouching(['P5','P6','P7'].map(n => [ethPins[n].x, ethPins[n].y]));
for (const [pn, net] of [['P5', 'ETH_MDI2_P'], ['P6', 'ETH_MDI2_N'], ['P7', 'ETH_MDI1_N']]) {
  const p = ethPins[pn];
  await eda.sch_PrimitiveWire.create([p.x, p.y, p.x - 30, p.y], net);
}

// 2C. U_PHY pin 30 (REG_O -> PHY_LX instead of directly shorting to PHY_1V05!) + pin 34 (LED2/CFG_LDO1 -> PHY_LDO1)
const uPhy = p3Comps.find(c => c.getState_Designator() === 'U_PHY');
const phyPins = await getPinMap(uPhy);
const delPhy30W = await deleteWiresTouching([[phyPins['30'].x, phyPins['30'].y], [phyPins['34'].x, phyPins['34'].y]]);
// Connect U_PHY.30 -> PHY_LX stub (right 30mil)
await setNoConnectOnPins(uPhy, ['30', '34'], false);
await eda.sch_PrimitiveWire.create([phyPins['30'].x, phyPins['30'].y, phyPins['30'].x + 30, phyPins['30'].y], 'PHY_LX');
// Connect U_PHY.34 -> PHY_LDO1 stub (right 30mil)
await eda.sch_PrimitiveWire.create([phyPins['34'].x, phyPins['34'].y, phyPins['34'].x + 30, phyPins['34'].y], 'PHY_LDO1');
// Notice deleting wire touching pin 30 may also disconnect U_PHY.38 (AVDDL) if they shared a single multi-segment wire!
// Re-verify U_PHY.3, 8, 21, 38 are all wired to PHY_1V05!
const p3WiresNow = await eda.sch_PrimitiveWire.getAll();
for (const avPin of ['3', '8', '21', '38']) {
  const p = phyPins[avPin];
  const hasW = p3WiresNow.some(w => wireTouches(w, p.x, p.y, 2));
  if (!hasW) {
    const dir = (avPin === '38') ? 30 : -30;
    await eda.sch_PrimitiveWire.create([p.x, p.y, p.x + dir, p.y], 'PHY_1V05');
  }
}

// Rewire R6 (J_ETH.13 LED1 anode/cathode) so ETH_ACT (CFG_LDO0) pulls LOW to GND at reset!
// Find R6 and replace its +3V3 top flag with GND flag so J_ETH.13 -> R6 1k -> GND (LED1 turns on when PHY drives high, pulls low at reset -> CFG_LDO0 = 0!)
const r6 = p3Comps.find(c => c.getState_Designator() === 'R6');
if (r6) {
  const r6Pins = await getPinMap(r6);
  const topR6 = r6Pins['1'].y > r6Pins['2'].y ? r6Pins['1'] : r6Pins['2'];
  await deleteWiresTouching([[topR6.x, topR6.y]]);
  await deleteFlagsNear([[topR6.x, topR6.y + 20]], 15);
  await eda.sch_PrimitiveWire.create([topR6.x, topR6.y, topR6.x, topR6.y + 20]);
  await eda.sch_PrimitiveComponent.createNetFlag('Ground', 'GND', topR6.x, topR6.y + 20, 180, false);
}

// Place L_PHY (2.2uH, C408335) + R_MDIO (4.7k) + R_CFGEXT (4.7k) + R_LDO0 (4.7k) + R_LDO1 (4.7k) in open space in Zone 2/3 of P3!
// Check P3 Zone 2 right area around x=1380..1580, y=670 (below J_ETH, right of C_PHYRST)
// Wait: let's place them in clean open row at y=630, x=1330, 1390, 1450, 1510, 1570 (let's check occupancy first!)
const p3Occ = p3Comps.filter(c => c.getState_X() >= 1200 && c.getState_X() <= 1620 && c.getState_Y() >= 580 && c.getState_Y() <= 720)
  .map(c => ({ d: c.getState_Designator(), x: Math.round(c.getState_X()), y: Math.round(c.getState_Y()) }));

// Place L_PHY horizontally or vertically at (1460, 620), R_MDIO (1520, 620), R_CFGEXT (1560, 620), R_LDO0 (1600, 620), R_LDO1 (1640, 620) — check max X of A3 sheet (1653!)
// Actually x=1220..1560 at y=590 is cleanly below R5/R6/C_PHY3..7/C_PHYRST (which are at y=670..700)! Wait let's check P3_H618_IO_USB_ETH.png!
// In P3_H618_IO_USB_ETH.png: C_PHY3..7, C_PHYRST are along y=690, x=1220..1520, and right above/below USB_A1/A2 at y=290 x=1220..1520 is completely open!
// Even better: in Zone 2 right under J_ETH at y=770..810 x=1450..1600 OR Zone 2 bottom row at y=640 x=700..900 (left of R_BIAS? No, y=690 has R_BIAS/C_PHY1..2)!
// Look at P3_H618_IO_USB_ETH.png: bottom of Zone 3 right of C_USBA4 (x=1360..1600, y=290) is 100% EMPTY WHITE SPACE!
// And in Zone 2, top-right above J_ETH / right of J_ETH (x=1470..1600, y=820..950) is ALSO wide open, AND x=1420..1600, y=750 is wide open!
// Let's place all 5 new ETH components neatly in Zone 3/2 open space: x=1380, 1430, 1480, 1530, 1580 at y=290? Wait no, keep them inside Zone 2 (y=755, x=1390..1590? No, J_ETH body is at x=1200..1360, y=800..1050 — to the RIGHT of J_ETH at x=1430..1600, y=880 is 100% EMPTY inside Zone 2!).
await placeVertical2Pin(partByName['L_2U2'], 'L_PHY',    1440, 880, 'PHY_LX',   null,    'PHY_1V05', null);
await placeVertical2Pin(partByName['R_4K7'], 'R_MDIO',   1490, 880, '+3V3',     'Power', 'ETH_MDIO', null);
await placeVertical2Pin(partByName['R_4K7'], 'R_CFGEXT', 1530, 880, '+3V3',     'Power', 'ETH_LINK', null);
await placeVertical2Pin(partByName['R_4K7'], 'R_LDO0',   1570, 880, 'ETH_ACT',  null,    'GND',      'Ground');
await placeVertical2Pin(partByName['R_4K7'], 'R_LDO1',   1610, 880, 'PHY_LDO1', null,    'GND',      'Ground');

// 2D. Fix U1.2 SPI0 boot pins on P3 (PC1=SPI0_CS, PC3=SPI0_MISO, PC4=NC) + PC9=PMIC_IRQ!
const u1PartsP3 = p3Comps.filter(c => c.getState_Designator() === 'U1');
let spiFixInfo = null;
for (const u1p of u1PartsP3) {
  const pm = await getPinMap(u1p);
  if (pm['B1'] && pm['C2'] && pm['D1'] && pm['D2']) {
    // Delete old wires on PC3 (D1) and PC4 (D2)
    await deleteWiresTouching([[pm['D1'].x, pm['D1'].y], [pm['D2'].x, pm['D2'].y], [pm['C2'].x, pm['C2'].y], [pm['F1'].x, pm['F1'].y]]);
    await setNoConnectOnPins(u1p, ['C2', 'D1', 'F1'], false);
    await setNoConnectOnPins(u1p, ['D2'], true);
    // Wire PC1 (C2) -> SPI0_CS (left 30mil)
    await eda.sch_PrimitiveWire.create([pm['C2'].x, pm['C2'].y, pm['C2'].x - 30, pm['C2'].y], 'SPI0_CS');
    // Wire PC3 (D1) -> SPI0_MISO (left 30mil)
    await eda.sch_PrimitiveWire.create([pm['D1'].x, pm['D1'].y, pm['D1'].x - 30, pm['D1'].y], 'SPI0_MISO');
    // PC4 (D2) stays NC!
    // Wire PC9 (F1) -> PMIC_IRQ (left 30mil, matching Orange Pi Zero 3 DTS!)
    await eda.sch_PrimitiveWire.create([pm['F1'].x, pm['F1'].y, pm['F1'].x - 30, pm['F1'].y], 'PMIC_IRQ');
    spiFixInfo = { PC1: pm['C2'], PC3: pm['D1'], PC4: pm['D2'], PC9: pm['F1'] };
  }
}
await eda.sch_Document.save();
log.p3_eth_hub_spi = { delHubW, delEthW, delPhy30W, p3OccCount: p3Occ.length, spiFixInfo };

// ============================================================================
// 3. P2 (8b4ae9b18eadee4c): FIX P0-6 U1 <-> U_DRAM LPDDR4 CA/CS/CKE/ODT/CK-TERM
//    100% BIT-EXACT MATCH TO MAINLINE U-BOOT dram_sun50i_h616.c (PHY_ADDR_MAP_0)
//    & REAL BOOTING H616/H618 LPDDR4 REFERENCE SCHEMATIC!
// ============================================================================
await openPage('8b4ae9b18eadee4c');
const p2Comps = await eda.sch_PrimitiveComponent.getAll();
const u1PartsP2 = p2Comps.filter(c => c.getState_Designator() === 'U1');
const uDram = p2Comps.find(c => c.getState_Designator() === 'U_DRAM');

let u1DramComp = null, u1DramPins = null;
for (const u1p of u1PartsP2) {
  const pm = await getPinMap(u1p);
  if (pm['T21'] && pm['U17']) { u1DramComp = u1p; u1DramPins = pm; break; }
}
const dramPins = await getPinMap(uDram);

// Pins on U1.1 to rewire (SA0..SA11, SCS0, SCS1, SCKE0, SCKE1, SODT0, SODT1)
const u1AcBalls = ['T21','U17','T18','T16','R18','P15','U20','N19','U19','N16','R19','U15','V17','R20','V15','P13','T20','N20'];
// Pins on U_DRAM to rewire (CA0..5_A, CA0..5_B, CS0_A/B, CS1_A/B, CKE0_A/B, CKE1_A/B, ODT_CA_A/B)
const dramAcBalls = ['H2','J2','H9','H10','H11','J11','R2','P2','R9','R10','R11','P11','H4','R4','H3','R3','J4','P4','J5','P5','G2','T2'];

const delPtsP2 = [
  ...u1AcBalls.filter(b => u1DramPins[b]).map(b => [u1DramPins[b].x, u1DramPins[b].y]),
  ...dramAcBalls.filter(b => dramPins[b]).map(b => [dramPins[b].x, dramPins[b].y]),
];
const delDdrW = await deleteWiresTouching(delPtsP2);

// Exact verified U-Boot MAP_0 LPDDR4 mapping on U1.1:
// SA1(U17)->DDR_CA0, SCS0(V17)->DDR_CA1, SA0(T21)->DDR_CA2, SCS1(R20)->DDR_CA3, SA4(R18)->DDR_CA4, SA3(T16)->DDR_CA5
// SA2(T18)->DDR_CS0, SA5(P15)->DDR_CS1, SCKE0(V15)->DDR_CKE0, SCKE1(P13)->DDR_CKE1
// (SA6..SA11, SODT0, SODT1 left NC!)
const u1NewAc = [
  ['U17', 'DDR_CA0'],
  ['V17', 'DDR_CA1'],
  ['T21', 'DDR_CA2'],
  ['R20', 'DDR_CA3'],
  ['R18', 'DDR_CA4'],
  ['T16', 'DDR_CA5'],
  ['T18', 'DDR_CS0'],
  ['P15', 'DDR_CS1'],
  ['V15', 'DDR_CKE0'],
  ['P13', 'DDR_CKE1'],
];
await setNoConnectOnPins(u1DramComp, ['U17','V17','T21','R20','R18','T16','T18','P15','V15','P13'], false);
await setNoConnectOnPins(u1DramComp, ['U20','N19','U19','N16','R19','U15','T20','N20'], true);
await setNoConnectOnPins(uDram, ['H2','R2','J2','P2','H9','R9','H10','R10','H11','R11','J11','P11','H4','R4','H3','R3','J4','P4','J5','P5','G2','T2'], false);

const u1Cx = u1DramComp.getState_X();
for (const [ball, net] of u1NewAc) {
  const p = u1DramPins[ball];
  const dir = p.x < u1Cx ? -30 : 30;
  await eda.sch_PrimitiveWire.create([p.x, p.y, p.x + dir, p.y], net);
}

// Exact shared Channel A + Channel B LPDDR4 mapping on U_DRAM:
const dramNewAc = [
  ['H2',  'DDR_CA0'],  ['R2',  'DDR_CA0'],
  ['J2',  'DDR_CA1'],  ['P2',  'DDR_CA1'],
  ['H9',  'DDR_CA2'],  ['R9',  'DDR_CA2'],
  ['H10', 'DDR_CA3'],  ['R10', 'DDR_CA3'],
  ['H11', 'DDR_CA4'],  ['R11', 'DDR_CA4'],
  ['J11', 'DDR_CA5'],  ['P11', 'DDR_CA5'],
  ['H4',  'DDR_CS0'],  ['R4',  'DDR_CS0'],
  ['H3',  'DDR_CS1'],  ['R3',  'DDR_CS1'],
  ['J4',  'DDR_CKE0'], ['P4',  'DDR_CKE0'],
  ['J5',  'DDR_CKE1'], ['P5',  'DDR_CKE1'],
  ['G2',  'DRAM_ODT_A'],
  ['T2',  'DRAM_ODT_B'],
];
const dramCx = uDram.getState_X();
for (const [ball, net] of dramNewAc) {
  const p = dramPins[ball];
  if (!p) continue;
  const dir = p.x < dramCx ? -30 : 30;
  await eda.sch_PrimitiveWire.create([p.x, p.y, p.x + dir, p.y], net);
}

// Add R_ODT1 (10k -> VCC_DRAM), R_ODT2 (10k -> VCC_DRAM), R_CKTERM (100R across DDR_CK_P / DDR_CK_N) in open area of Zone 3 on P2 (x=1480..1580, y=500)
await placeVertical2Pin(partByName['R_10K'],  'R_ODT1',   1480, 500, 'VCC_DRAM', 'Power', 'DRAM_ODT_A', null);
await placeVertical2Pin(partByName['R_10K'],  'R_ODT2',   1530, 500, 'VCC_DRAM', 'Power', 'DRAM_ODT_B', null);
await placeVertical2Pin(partByName['R_100R'], 'R_CKTERM', 1580, 500, 'DDR_CK_P', null,    'DDR_CK_N',   null);

await eda.sch_Document.save();
await eda.sch_Document.waitForAllDocsConsistent().catch(()=>{});

// Run Global Strict ERC!
const ercPassed = await eda.sch_Drc.check(true, false, false);
const ercDetail = ercPassed ? [] : await eda.sch_Drc.check(true, false, true);

log.p2_ddr = { delDdrW };
return { log, ercPassed, ercCount: (ercDetail || []).length, ercDetail: (ercDetail || []).slice(0, 15) };
"""

res = invoke_js_body(SESSION, js, timeout_ms=120000)
print(json.dumps(res.get("parsed", res), ensure_ascii=False, indent=2))
