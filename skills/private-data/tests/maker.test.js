'use strict';
// Stand-in maker, pure parts: pick checks, reading, the confirm screen's facts (describe).
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const XLSX = require('../../../third-party/sheetjs/xlsx.mini.min.js');
const maker = require('../page/maker.js');
const {entries, unzip, zip} = require('./unzip.js');

const FIXTURES = path.join(__dirname, 'fixtures');
const fixture = name => new Uint8Array(fs.readFileSync(path.join(FIXTURES, name)));
const MARKERS = JSON.parse(fs.readFileSync(path.join(FIXTURES, 'markers.json'), 'utf8'));
const ZIP_HEAD = Uint8Array.from([0x50, 0x4b, 0x03, 0x04]);
const OLE_HEAD = Uint8Array.from([0xd0, 0xcf, 0x11, 0xe0]);
const SALES = 0;  // planted.xlsx sheet order: Sales, Targets, hidden
const TARGETS = 1;
const HIDDEN = 2;
const RULES = ['labels', 'small-numbers', 'range-numbers', 'dates', 'true-false'];

function readOk(bytes) {
  const result = maker.readWorkbook(XLSX, bytes);
  assert.equal(result.ok, true, 'read failed: ' + result.message);
  return result.workbook;
}

function plantedSheets() {
  return maker.describe(XLSX, readOk(fixture('planted.xlsx')), {[SALES]: 3});
}

/** A one-sheet workbook from rows of cell objects (null = no cell); row 1 first, column A first. */
function bookOf(rows, name = 'Data') {
  const sheet = {};
  let lastColumn = 0;
  rows.forEach((row, r) => row.forEach((cell, c) => {
    if (cell) sheet[XLSX.utils.encode_cell({r, c})] = cell;
    lastColumn = Math.max(lastColumn, c);
  }));
  sheet['!ref'] = XLSX.utils.encode_range({s: {r: 0, c: 0}, e: {r: Math.max(rows.length - 1, 0), c: lastColumn}});
  return {SheetNames: [name], Sheets: {[name]: sheet}};
}

const text = v => ({t: 's', v});
const number = v => ({t: 'n', v});
const date = v => ({t: 'n', v, z: 'yyyy-mm-dd'});
const bool = v => ({t: 'b', v});
const error = () => ({t: 'e', v: 0x2a, w: '#N/A'});

function onlyColumn(rows) {
  const [sheet] = maker.describe(XLSX, bookOf([[text('Heading')], ...rows.map(cell => [cell])]), {});
  assert.equal(sheet.columns.length, 1);
  return sheet.columns[0];
}

function distinctOf(values) {
  return new Set(values.filter(value => value !== null).map(value => typeof value + ':' + value)).size;
}

// --- checkPick ---------------------------------------------------------------------------------------------------

test('checkPick refuses a name that is not .xlsx or .xlsm', () => {
  for (const name of ['a.xls', 'a.csv', 'a.xlsb', 'a', 'a.xlsx.txt']) {
    assert.equal(maker.checkPick(name, 100, ZIP_HEAD), 'P2', name);
  }
});

test('checkPick takes .xlsx and .xlsm in any case up to the size cap', () => {
  assert.equal(maker.checkPick('a.XLSX', 100, ZIP_HEAD), null);
  assert.equal(maker.checkPick('a.xlsm', 100, ZIP_HEAD), null);
  assert.equal(maker.checkPick('Report.Xlsm', maker.MAX_FILE_BYTES, ZIP_HEAD), null);
});

test('checkPick refuses a file over the size cap', () => {
  assert.equal(maker.checkPick('a.xlsx', maker.MAX_FILE_BYTES + 1, ZIP_HEAD), 'P3');
});

test('checkPick refuses a protected container', () => {
  assert.equal(maker.checkPick('a.xlsx', 100, OLE_HEAD), 'P4');
  assert.equal(maker.checkPick('a.xlsx', 100, Uint8Array.from([...OLE_HEAD, 0xa1, 0xb1])), 'P4');
});

test('checkPick checks the extension, then the size, then the container', () => {
  assert.equal(maker.checkPick('a.xls', maker.MAX_FILE_BYTES + 1, OLE_HEAD), 'P2');
  assert.equal(maker.checkPick('a.xlsx', maker.MAX_FILE_BYTES + 1, OLE_HEAD), 'P3');
  assert.equal(maker.checkPick('a.xlsx', 3, Uint8Array.from([0xd0, 0xcf, 0x11])), null);
});

test('constants hold the values the page and the stand-in rely on', () => {
  assert.equal(maker.VERSION, '1.0.0');
  assert.equal(maker.MARKER, 'stand-in-maker format 1');
  assert.equal(maker.MAX_FILE_BYTES, 50 * 1024 * 1024);
  assert.equal(maker.ROW_CAP, 1000);
  assert.equal(maker.HIDE_MORE_ROWS, 500);
});

test('messages: each one present, P3 names the limit, none shows error text', () => {
  for (const key of ['P1', 'P2', 'P4', 'P5', 'W1', 'N1']) {
    assert.equal(typeof maker.MESSAGES[key], 'string', key);
    assert.ok(maker.MESSAGES[key].length > 20, key);
  }
  assert.equal(typeof maker.MESSAGES.P3, 'function');
  assert.match(maker.MESSAGES.P3(50), /\(limit 50 MB\)/);
  assert.match(maker.MESSAGES.P3(50), /Power BI or a database/);
  assert.doesNotMatch(maker.MESSAGES.P5, /Error/);
  assert.doesNotMatch(maker.MESSAGES.P5, /\n\s*at |at \S+ \(|:\d+:\d+/);
  assert.match(maker.MESSAGES.P5, /Nothing was sent anywhere/);
  assert.match(maker.MESSAGES.N1, /stand-in\.xlsx/);
});

// --- readWorkbook ------------------------------------------------------------------------------------------------

test('readWorkbook reads planted.xlsx and macro.xlsm', () => {
  assert.deepEqual(readOk(fixture('planted.xlsx')).SheetNames.slice(0, 2), ['Sales', 'Targets']);
  assert.equal(readOk(fixture('macro.xlsm')).SheetNames.length, 1);
});

test('readWorkbook keeps number formats so a date cell can be told from a number', () => {
  const sales = readOk(fixture('planted.xlsx')).Sheets.Sales;
  assert.equal(XLSX.SSF.is_date(sales.E4.z), true);
});

test('readWorkbook: random bytes behind a zip signature -> P5, nothing else in the result', () => {
  let seed = 7;
  const bytes = new Uint8Array(40);
  bytes.set(ZIP_HEAD);
  for (let i = 4; i < 40; i++) bytes[i] = (seed = (seed * 1103515245 + 12345) % 2147483648) & 0xff;
  assert.deepEqual(maker.readWorkbook(XLSX, bytes), {ok: false, message: 'P5'});
});

test('readWorkbook: a protected container -> P4; a file that is no zip -> P5', () => {
  assert.deepEqual(maker.readWorkbook(XLSX, Uint8Array.from([...OLE_HEAD, 0xa1, 0xb1, 0x1a, 0xe1])),
    {ok: false, message: 'P4'});
  assert.deepEqual(maker.readWorkbook(XLSX, new TextEncoder().encode('Name,Amount\nA,1\n')),
    {ok: false, message: 'P5'});
});

test('readWorkbook: a password error from the reader -> P4; any other error -> P5', () => {
  const throwing = message => ({read() { throw new Error(message); }, SSF: XLSX.SSF, utils: XLSX.utils});
  const bytes = fixture('planted.xlsx');
  assert.deepEqual(maker.readWorkbook(throwing('File is password-protected'), bytes), {ok: false, message: 'P4'});
  assert.deepEqual(maker.readWorkbook(throwing('Unsupported ECMA-376 Encryption'), bytes), {ok: false, message: 'P4'});
  assert.deepEqual(maker.readWorkbook(throwing('Bad cell "Abernethy Supplies"'), bytes), {ok: false, message: 'P5'});
});

test('readWorkbook passes the read options that keep formats and leave dates as numbers', () => {
  let seen;
  const spy = {read(bytes, options) { seen = {...options}; return XLSX.read(bytes, options); }, SSF: XLSX.SSF};
  assert.equal(maker.readWorkbook(spy, fixture('macro.xlsm')).ok, true);
  assert.deepEqual(seen, {type: 'array', cellDates: false, cellNF: true});
});

test('readWorkbook: planted.xlsx re-packed deflated reads, and describes as the stored copy', () => {
  const stored = fixture('planted.xlsx');
  assert.ok(entries(stored).every(entry => entry.method === 0), 'fixture expected stored');
  const deflated = new Uint8Array(zip(unzip(stored), 'deflate'));
  assert.ok(entries(deflated).every(entry => entry.method === 8));
  assert.ok(deflated.length < stored.length);
  const fromDeflated = maker.describe(XLSX, readOk(deflated), {[SALES]: 3});
  assert.deepEqual(fromDeflated, plantedSheets());
});

// --- describe: sheets --------------------------------------------------------------------------------------------

test('describe lists every sheet with its state and default tick', () => {
  const sheets = plantedSheets();
  assert.deepEqual(sheets.map(sheet => sheet.index), [0, 1, 2]);
  assert.deepEqual(sheets.map(sheet => sheet.state), ['visible', 'visible', 'hidden']);
  assert.deepEqual(sheets.map(sheet => sheet.ticked), [true, true, false]);
  assert.equal(sheets[SALES].name, 'Sales');
  assert.equal(sheets[HIDDEN].name, MARKERS.markers.find(marker => marker.startsWith('PLANTED-SHEETNAME')));
});

test('describe marks a sheet with no cells empty and unticked', () => {
  // planted.xlsx has no such sheet (every fixture sheet holds cells): added in memory.
  const workbook = readOk(fixture('planted.xlsx'));
  workbook.SheetNames.push('Blank', 'Stubs', 'Ref only');
  workbook.Sheets.Blank = {};
  workbook.Sheets.Stubs = {'!ref': 'A1:B2', A1: {t: 'z'}, B2: {t: 's', v: ''}};
  workbook.Sheets['Ref only'] = {'!ref': 'A1:C3'};
  const sheets = maker.describe(XLSX, workbook, {});
  for (const sheet of sheets.slice(3)) {
    assert.equal(sheet.state, 'empty', sheet.name);
    assert.equal(sheet.ticked, false, sheet.name);
    assert.deepEqual(sheet.columns, [], sheet.name);
    assert.equal(sheet.rowsFound, 0, sheet.name);
    assert.equal(sheet.rowsWritten, 0, sheet.name);
  }
});

test('describe: Sales with heading row 3 -> columns B..O, 60 rows, outside cells in no column', () => {
  const sales = plantedSheets()[SALES];
  assert.equal(sales.headingRow, 3);
  assert.equal(sales.firstColumn, 2);
  assert.deepEqual(sales.columns.map(column => column.position), Array.from({length: 14}, (_, i) => i + 1));
  assert.equal(sales.columns[0].heading, 'Customer');
  assert.equal(sales.columns[13].heading, 'Internal code');
  assert.equal(sales.rowsFound, 60);
  assert.equal(sales.rowsWritten, 60);
  assert.ok(!JSON.stringify(sales.columns).includes('PLANTED-OUTSIDE'));
});

test('describe: the heading row defaults to 1', () => {
  const sales = maker.describe(XLSX, readOk(fixture('planted.xlsx')), {})[SALES];
  assert.equal(sales.headingRow, 1);
  assert.equal(sales.columns.length, 1);  // the merged title in B1 alone
});

test('describe: types, different values and rules per Sales column', () => {
  const columns = plantedSheets()[SALES].columns;
  const rows = Array.from({length: 60}, (_, i) => i);
  const check = rows.map(i => (i % 7 === 3 || i % 11 === 5 ? null : (i * 13) % 17));
  const status = rows.map(i => (i % 5 < 3 ? 'status' + (i % 3) : i % 5 === 3 ? i * 3 : i % 2 === 0));
  const expected = [
    ['Customer', 'text', 60, 'labels'],
    ['Units', 'number', 5, 'small-numbers'],
    ['Price', 'number', 60, 'range-numbers'],
    ['Order date', 'date', 40, 'dates'],
    ['Paid', 'boolean', 2, 'true-false'],
    ['Check', 'number', distinctOf(check), 'small-numbers'],  // error cells counted empty
    ['Status', 'text', distinctOf(status), 'labels'],  // mixed: text commonest
    ['Notes', 'text', 48, 'labels'],
    [columns[8].heading, 'text', 60, 'labels'],
    [columns[9].heading, 'number', 60, 'range-numbers'],
    ['Amount', 'number', distinctOf(rows.map(i => (i * 37) % 90 + 10)), 'range-numbers'],  // L14 a formula
    ['Amount', 'number', distinctOf(rows.map(i => (i * 53) % 70 + 5)), 'range-numbers'],
    ['Remarks', 'text', 60, 'labels'],
    ['Internal code', 'text', 60, 'labels'],
  ];
  assert.deepEqual(columns.map(column => [column.heading, column.type, column.distinct, column.rule]), expected);
  for (const column of columns) {
    assert.ok(RULES.includes(column.rule));
    assert.equal(typeof column.kept, 'string');
    assert.ok(column.kept.length > 0);
  }
  assert.equal(new Set(columns.map(column => column.kept)).size, 5);  // one wording per rule; all five seen here
});

test('describe: type is the commonest among filled cells; a tie is text', () => {
  assert.equal(onlyColumn([number(1), text('a')]).type, 'text');
  assert.equal(onlyColumn([number(1), number(2), bool(true), bool(false)]).type, 'text');
  assert.equal(onlyColumn([number(1), number(2), text('a')]).type, 'number');
  assert.equal(onlyColumn([bool(true), bool(false), number(3)]).type, 'boolean');
  assert.equal(onlyColumn([{t: 'q', v: 'odd'}, {t: 'q', v: 'odd2'}, number(1)]).type, 'text');  // unknown -> text
});

test('describe: error cells count as empty', () => {
  const column = onlyColumn([error(), error(), error(), number(5)]);
  assert.equal(column.type, 'number');
  assert.equal(column.distinct, 1);
  const allErrors = onlyColumn([error(), error()]);
  assert.equal(allErrors.distinct, 0);
});

test('describe: a formula counts as its stored value', () => {
  assert.equal(onlyColumn([{t: 's', v: 'x', f: 'A1'}, {t: 's', v: 'y', f: 'A1'}, number(1)]).type, 'text');
  assert.equal(onlyColumn([{t: 'n', v: 4, f: 'A1*2'}, {t: 'n', v: 5, f: 'A1*2'}, text('z')]).type, 'number');
});

test('describe: a date is a number with a date format', () => {
  assert.equal(onlyColumn([date(46000), date(46001)]).type, 'date');
  assert.equal(onlyColumn([{t: 'n', v: 46000, z: 'General'}, {t: 'n', v: 46001, z: '0.00'}]).type, 'number');
  assert.equal(onlyColumn([date(46000), date(46000), date(46031)]).distinct, 2);
});

test('describe: different values keep their kinds apart, by the exported key', () => {
  assert.equal(onlyColumn([number(1), text('1'), text('1'), text('a')]).distinct, 3);
  assert.equal(onlyColumn([date(46000), number(46000), date(46000)]).distinct, 2);
  assert.equal(onlyColumn([bool(true), text('true'), number(1)]).distinct, 3);
  assert.equal(maker.valueKey(XLSX, number(1)) === maker.valueKey(XLSX, text('1')), false);
  assert.equal(maker.valueKey(XLSX, date(46000)) === maker.valueKey(XLSX, number(46000)), false);
  assert.equal(maker.valueKey(XLSX, {t: 'n', v: 7, f: 'A1'}), maker.valueKey(XLSX, number(7)));
  assert.equal(maker.valueKey(XLSX, error()), null);
  assert.equal(maker.valueKey(XLSX, text('')), null);
});

test('describe: a column with every cell empty beside filled ones', () => {
  const [sheet] = maker.describe(XLSX, bookOf([
    [text('Name'), text('Blank'), text('Size')], [text('x'), null, number(1)], [text('y'), error(), number(2)]]), {});
  assert.deepEqual(sheet.columns.map(column => [column.heading, column.type, column.distinct, column.rule]),
    [['Name', 'text', 2, 'labels'], ['Blank', 'text', 0, 'labels'], ['Size', 'number', 2, 'small-numbers']]);
  assert.equal(sheet.rowsFound, 2);
});

test('describe: a sparse sheet as wide and tall as Excel allows reads fast and shows a small grid', () => {
  const sheet = {'!ref': 'A1:XFD1048576', A1: text('Name'), B1: text('Size'), A2: text('a'), B3: number(2),
    XFC5: text('far right'), XFD1048576: text('far corner')};
  const workbook = {SheetNames: ['Wide'], Sheets: {Wide: sheet}};
  const started = process.hrtime.bigint();
  for (const row of [1, 3, 1048576]) maker.describe(XLSX, workbook, {0: row});
  const [described] = maker.describe(XLSX, workbook, {});
  const elapsed = Number(process.hrtime.bigint() - started) / 1e6;
  assert.ok(elapsed < 200, 'took ' + elapsed + ' ms');
  assert.equal(described.rowsFound, 2);
  assert.equal(described.columns.length, 2);
  assert.equal(described.firstRows.length, 3);  // XFC5 lies past the grid's 200 columns: rows 1..3
  assert.ok(described.firstRows.every(row => row.length <= 200), 'grid width ' + described.firstRows[0].length);
});

test('describe: rows found are all rows, rows written stop at 1,000', () => {
  const rows = [[text('Amount')]];
  for (let i = 0; i < 1200; i++) rows.push([number(i)]);
  const [sheet] = maker.describe(XLSX, bookOf(rows), {});
  assert.equal(sheet.rowsFound, 1200);
  assert.equal(sheet.rowsWritten, 1000);
});

test('describe: rows end at the last row with a cell in the heading columns', () => {
  const [sheet] = maker.describe(XLSX, bookOf([
    [text('Name'), text('Size')], [text('a1'), number(1)], [null, null], [text('a3'), null],
    [null, null, text('outside the columns')]]), {});
  assert.equal(sheet.rowsFound, 3);
});

test('describe: headings that start unticked', () => {
  const [sheet] = maker.describe(XLSX, bookOf([
    [text('Name'), null, number(2026), date(46000), text('owner@example.com'), text('x'.repeat(41)),
      text('y'.repeat(40)), text('  '), text('Total')],
    [text('a'), number(1), number(2), number(3), number(4), number(5), number(6), number(7), number(8)]]), {});
  assert.deepEqual(sheet.columns.map(column => column.ticked),
    [true, false, false, false, false, false, true, false, true]);
  assert.equal(sheet.columns[1].heading, '');
});

test('describe: digits and dates stored as text start unticked, like numbers and dates', () => {
  const headings = ['2026', '5%', '1,5', ' 12 000 ', '15/01/2026', '2026-01-15', '1.2.26', '2026-01-15 10:30',
    'Jan 2026', '15 Jan 2026', 'January 15, 2026', 'Sept-26', 'Jan', 'Q1 2026', 'Order 15', 'Size'];
  const expected = [false, false, false, false, false, false, false, false,
    false, false, false, false, true, true, true, true];
  const [sheet] = maker.describe(XLSX, bookOf([headings.map(text), headings.map(() => number(1))]), {});
  assert.deepEqual(sheet.columns.map(column => [column.heading, column.ticked]),
    headings.map((heading, i) => [heading, expected[i]]));
});

test('describe: the planted email and 45-character headings start unticked, the others ticked', () => {
  const columns = plantedSheets()[SALES].columns;
  assert.equal(columns[9].heading.length, 45);
  assert.ok(columns[8].heading.includes('@'));
  assert.deepEqual(columns.map(column => column.ticked), columns.map((_, i) => i !== 8 && i !== 9));
});

test('describe: firstRows holds at most 10 rows from row 1, column A on', () => {
  const sheets = plantedSheets();
  const sales = sheets[SALES];
  assert.equal(sales.firstRows.length, 10);
  assert.equal(sales.firstRows[2][1], 'Customer');  // row 3, column B
  assert.ok(sales.firstRows.every(row => row.every(cell => typeof cell === 'string')));
  assert.equal(sheets[TARGETS].firstRows.length, 1);
  const rows = [[text('Amount')]];
  for (let i = 0; i < 30; i++) rows.push([number(i)]);
  assert.equal(maker.describe(XLSX, bookOf(rows), {})[0].firstRows.length, 10);
});

// --- Review Focus 1 ----------------------------------------------------------------------------------------------

test('describe: a heading row that is empty -> no columns, no rows, no throw', () => {
  const workbook = readOk(fixture('planted.xlsx'));
  for (const row of [2, 500, 1048576]) {
    const sales = maker.describe(XLSX, workbook, {[SALES]: row})[SALES];
    assert.equal(sales.headingRow, row);
    assert.deepEqual(sales.columns, []);
    assert.equal(sales.rowsFound, 0);
    assert.equal(sales.rowsWritten, 0);
  }
});

test('describe: a heading row that is not a row number falls back to row 1', () => {
  const workbook = readOk(fixture('planted.xlsx'));
  for (const row of [0, -2, 2.5, 'x', null]) {
    assert.equal(maker.describe(XLSX, workbook, {[SALES]: row})[SALES].headingRow, 1, String(row));
  }
});

test('describe: the headings-only sheet -> its columns, 0 rows', () => {
  const targets = plantedSheets()[TARGETS];
  assert.deepEqual(targets.columns.map(column => column.heading), ['Region', 'Target']);
  assert.equal(targets.rowsFound, 0);
  assert.equal(targets.rowsWritten, 0);
  assert.deepEqual(targets.columns.map(column => column.distinct), [0, 0]);
});

// --- leaks -------------------------------------------------------------------------------------------------------

const markerOf = place => MARKERS.markers.find(marker => marker.startsWith('PLANTED-' + place + '-'));
// Planted markers by where describe may show them. NEVER: parts and cell extras (link, formula, comment, format)
// that no screen shows. GRID_ONLY: data and outside cells, shown in the local grid alone. SHOWN: names and headings.
const NEVER = ['HYPERLINK', 'EXTERNAL', 'COMMENT', 'VALIDATION', 'DEFNAME', 'AUTHOR', 'COMPANY', 'CUSTOMPROP',
  'NUMFMT'];
const GRID_ONLY = ['HIDDENROW', 'HIDDENCOL', 'HIDDENSHEET', 'OUTSIDE'];
const SHOWN = ['SHEETNAME', 'TITLE', 'EMAIL', 'LONGHEAD'];

test('leak places: every planted marker is in exactly one of NEVER, GRID_ONLY, SHOWN', () => {
  const places = [...NEVER, ...GRID_ONLY, ...SHOWN];
  assert.equal(new Set(places).size, places.length);
  assert.deepEqual(places.map(markerOf).sort(), [...MARKERS.markers].sort());
});

for (const [label, headingRows] of [['default heading row', {}], ['heading row 3', {[SALES]: 3}]]) {
  test('describe output, ' + label + ': no planted marker or data value where it may not be', () => {
    const sheets = maker.describe(XLSX, readOk(fixture('planted.xlsx')), headingRows);
    const whole = JSON.stringify(sheets);
    const facts = JSON.stringify(sheets.map(({firstRows, ...rest}) => rest));
    const grid = JSON.stringify(sheets.map(sheet => sheet.firstRows));
    assert.deepEqual(NEVER.filter(place => whole.includes(markerOf(place))), []);
    assert.deepEqual(GRID_ONLY.filter(place => facts.includes(markerOf(place))), []);
    assert.deepEqual(MARKERS.texts.filter(value => facts.includes(value)), []);
    assert.ok(grid.includes(MARKERS.texts[0]) && grid.includes(markerOf('OUTSIDE')));  // the search finds
  });
}

test('firstRows shows raw values: no custom format text, dates as yyyy-mm-dd', () => {
  const sales = plantedSheets()[SALES];
  assert.equal(sales.firstRows[3][2], '12');  // C4, a custom format with literal text
  assert.equal(sales.firstRows[3][4], '2026-01-20');  // E4, a date
  assert.equal(sales.firstRows[3][5], 'FALSE');  // F4, Paid for i = 0
  assert.equal(sales.firstRows[6][6], '#N/A');  // G7, an error cell
});
