'use strict';
// Stand-in maker, pure parts: pick checks, reading, the confirm screen's facts (describe), the stand-in and its leaks.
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

/** Calls run() with every console method recording; returns what was printed. */
function printedBy(run) {
  const printed = [];
  const methods = ['log', 'info', 'warn', 'error', 'debug'];
  const saved = methods.map(name => console[name]);
  for (const name of methods) console[name] = (...args) => printed.push(name + ': ' + args.join(' '));
  try {
    run();
  } finally {
    methods.forEach((name, i) => { console[name] = saved[i]; });
  }
  return printed;
}

test('readWorkbook: an OpenDocument sheet renamed .xlsx -> P5, nothing printed (only xlsx and xlsm are read)', () => {
  const book = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(book, XLSX.utils.aoa_to_sheet([['Customer'], ['Abernethy Supplies']]), 'Sales');
  const ods = new Uint8Array(XLSX.write(book, {type: 'array', bookType: 'ods'}));
  assert.ok(Object.keys(unzip(ods)).includes('content.xml'), 'expected an OpenDocument zip');
  assert.equal(maker.checkPick('renamed.xlsx', ods.length, ods), null);  // passes the pick checks: zip head
  let result;
  assert.deepEqual(printedBy(() => { result = maker.readWorkbook(XLSX, ods); }), []);
  assert.deepEqual(result, {ok: false, message: 'P5'});
});

test('readWorkbook: a reader that names any book type but xlsx or xlsm -> P5', () => {
  const reading = bookType => ({read: () => ({SheetNames: ['S'], Sheets: {S: {}}, bookType}), SSF: XLSX.SSF});
  const bytes = fixture('planted.xlsx');
  for (const bookType of ['ods', 'xlsb', 'fods', 'html', 'csv', undefined]) {
    assert.deepEqual(maker.readWorkbook(reading(bookType), bytes), {ok: false, message: 'P5'}, String(bookType));
  }
  for (const bookType of ['xlsx', 'xlsm']) assert.equal(maker.readWorkbook(reading(bookType), bytes).ok, true, bookType);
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

test('describe: a date-typed cell counts as a date only when it holds a serial number, else as text', () => {
  assert.equal(onlyColumn([{t: 'd', v: 46000}, {t: 'd', v: 46001}]).type, 'date');
  const objects = [{t: 'd', v: new Date(Date.UTC(2026, 0, 15))}, {t: 'd', v: new Date(Date.UTC(2026, 0, 16))}];
  assert.equal(onlyColumn(objects).type, 'text');
  assert.equal(onlyColumn([{t: 'd', v: '2026-01-15'}, {t: 'd', v: '2026-01-16'}]).type, 'text');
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
  assert.ok(elapsed < 1000, 'took ' + elapsed + ' ms');  // red was 2,276 ms; 1 s leaves room on a loaded machine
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

test('describe: a very long digits-then-letter heading starts unticked at once (length checked first)', () => {
  const heading = '1'.repeat(60000) + 'x';
  const started = process.hrtime.bigint();
  const [sheet] = maker.describe(XLSX, bookOf([[text(heading)], [number(1)]]), {});
  const elapsed = Number(process.hrtime.bigint() - started) / 1e6;
  assert.equal(sheet.columns[0].ticked, false);
  assert.ok(elapsed < 1000, 'took ' + elapsed + ' ms');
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

// --- transform: helpers ------------------------------------------------------------------------------------------
// Output read with unzip.js and regexes, never SheetJS (previewRows' own test aside).

const TODAY = {year: 2026, month: 11, day: 11};

function mulberry32(seed) {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const seeded = (seed = 1) => ({random: mulberry32(seed), today: TODAY});
const plantedChoices = (screen = {}) => maker.choicesFrom(plantedSheets(), Object.assign({headingRows: {[SALES]: 3}}, screen));
const plantedStandIn = (screen = {}, seed = 1) =>
  maker.makeStandIn(XLSX, readOk(fixture('planted.xlsx')), plantedChoices(screen), seeded(seed));

function standInOf(workbook, screen = {}, seed = 1) {
  const choices = maker.choicesFrom(maker.describe(XLSX, workbook, screen.headingRows || {}), screen);
  return maker.makeStandIn(XLSX, workbook, choices, seeded(seed));
}

const XML_ENTITIES = {'&lt;': '<', '&gt;': '>', '&quot;': '"', '&apos;': "'", '&amp;': '&'};
const unescapeXml = value => value.replace(/&(lt|gt|quot|apos|amp);/g, entity => XML_ENTITIES[entity]);

/** [{name, cells: {A1: {kind, value}}}] in workbook order; kind text | number | date | boolean. */
function outputSheets(bytes) {
  const parts = unzip(bytes);
  const rels = {};
  for (const [, id, target] of String(parts['xl/_rels/workbook.xml.rels']).matchAll(/Id="(\w+)"[^>]*Target="([^"]+)"/g)) {
    rels[id] = 'xl/' + target;
  }
  const sheets = [];
  for (const [, name, id] of String(parts['xl/workbook.xml']).matchAll(/<sheet name="([^"]*)"[^>]*r:id="(\w+)"/g)) {
    const cells = {};
    const xml = String(parts[rels[id]]);
    for (const [, address, attributes, body] of xml.matchAll(/<c r="([A-Z]+\d+)"([^>]*?)(?:\/>|>([\s\S]*?)<\/c>)/g)) {
      const found = /<v>([\s\S]*?)<\/v>/.exec(body || '');
      if (!found) continue;
      const raw = unescapeXml(found[1]);
      const type = (/ t="(\w+)"/.exec(attributes) || [])[1];
      if (type === 'str' || type === 'inlineStr' || type === 's') cells[address] = {kind: 'text', value: raw};
      else if (type === 'b') cells[address] = {kind: 'boolean', value: raw === '1'};
      else cells[address] = {kind: / s="[1-9]\d*"/.test(attributes) ? 'date' : 'number', value: Number(raw)};
    }
    sheets.push({name: unescapeXml(name), xml, cells});
  }
  return sheets;
}

/** Cells of one output column from row `from` (1-based) to `to`, null where empty. */
function columnOf(sheet, letter, from, to) {
  return Array.from({length: to - from + 1}, (_, k) => sheet.cells[letter + (from + k)] || null);
}

function countsOf(values) {
  const counts = new Map();
  for (const value of values) counts.set(value, (counts.get(value) || 0) + 1);
  return counts;
}

/** A one-column book: heading 'Heading' in A1, then the cells; the stand-in's column A, rows 2.. */
function oneColumnOut(cells, screen = {}, seed = 1) {
  const sheets = outputSheets(standInOf(bookOf([[text('Heading')], ...cells.map(cell => [cell])]), screen, seed));
  return columnOf(sheets[1], 'A', 2, 1 + Math.max(cells.length, screen.hideMore ? maker.HIDE_MORE_ROWS : 0));
}

// 1900-system serial -> 'yyyy-mm-dd' in the test only (UTC fields: no zone).
const isoOf = serial => new Date(Date.UTC(1899, 11, 30) + serial * 86400000).toISOString().slice(0, 10);
const serialOf = iso => Math.round((Date.parse(iso + 'T00:00:00Z') - Date.UTC(1899, 11, 30)) / 86400000);

// --- choicesFrom -------------------------------------------------------------------------------------------------

test('choicesFrom: defaults from describe leave the hidden sheet out and rename the email and long headings', () => {
  const choices = plantedChoices();
  assert.equal(choices.hideMore, false);
  assert.deepEqual(choices.sheets.map(sheet => [sheet.index, sheet.include, sheet.keepName, sheet.headingRow]),
    [[SALES, true, true, 3], [TARGETS, true, true, 1], [HIDDEN, false, false, 1]]);
  const sales = plantedSheets()[SALES];
  const kept = choices.sheets[SALES].columns.map(column => column.keepName);
  assert.deepEqual(kept, sales.columns.map(column => column.ticked));
  assert.equal(kept[8], false);  // the email heading
  assert.equal(kept[9], false);  // the 45-character heading
  assert.equal(kept.filter(keep => !keep).length, 2);
});

test('choicesFrom: a visible sheet is always in; its tick keeps its name', () => {
  const choices = plantedChoices({sheetTicks: {[SALES]: false}});
  assert.deepEqual([choices.sheets[SALES].include, choices.sheets[SALES].keepName], [true, false]);
  assert.deepEqual([choices.sheets[TARGETS].include, choices.sheets[TARGETS].keepName], [true, true]);
});

test('choicesFrom: a hidden sheet ticked is in with its name; unticked it is out', () => {
  const ticked = plantedChoices({sheetTicks: {[HIDDEN]: true}}).sheets[HIDDEN];
  assert.deepEqual([ticked.include, ticked.keepName], [true, true]);
  const unticked = plantedChoices({sheetTicks: {[HIDDEN]: false}}).sheets[HIDDEN];
  assert.deepEqual([unticked.include, unticked.keepName], [false, false]);
});

test('choicesFrom: an empty sheet is out whatever its tick', () => {
  const workbook = readOk(fixture('planted.xlsx'));
  workbook.SheetNames.push('Blank');
  workbook.Sheets.Blank = {};
  const choices = maker.choicesFrom(maker.describe(XLSX, workbook, {}), {sheetTicks: {3: true}});
  assert.deepEqual([choices.sheets[3].include, choices.sheets[3].keepName], [false, false]);
});

test('choicesFrom: column ticks keep headings; hide more and heading rows pass through', () => {
  const choices = plantedChoices({hideMore: true, columnTicks: {[SALES]: {row: 3, ticks: [false, true]}}});
  assert.equal(choices.hideMore, true);
  assert.deepEqual(choices.sheets[SALES].columns.slice(0, 3).map(column => column.keepName), [false, true, true]);
  assert.equal(choices.sheets[SALES].headingRow, 3);
});

const HEADING_MARKERS = ['TITLE', 'EMAIL', 'LONGHEAD'];  // unticked by default at the row that shows each

test('choicesFrom: stale sheets plus a new heading row -> the row they were described at, no unticked heading kept (I1)', () => {
  const workbook = readOk(fixture('planted.xlsx'));
  const stale = plantedSheets();  // described at row 3; the screen now says row 1, whose title starts unticked
  const choices = maker.choicesFrom(stale, {headingRows: {[SALES]: 1}});
  assert.equal(choices.sheets[SALES].headingRow, 3);
  const bytes = maker.makeStandIn(XLSX, workbook, choices, seeded());
  assert.deepEqual(leaksIn(bytes, HEADING_MARKERS.map(markerOf)), []);
});

test('makeStandIn: column ticks for another row, or one tick for another heading, keep no heading (I1)', () => {
  const workbook = readOk(fixture('planted.xlsx'));
  const choices = plantedChoices();
  const withSales = sales => ({hideMore: false, sheets: choices.sheets.map(sheet => sheet.index === SALES ? sales : sheet)});
  const otherRow = withSales(Object.assign({}, choices.sheets[SALES], {headingRow: 1}));  // 14 ticks, 1 column there
  const otherRowOut = maker.makeStandIn(XLSX, workbook, otherRow, seeded());
  assert.deepEqual(leaksIn(otherRowOut, HEADING_MARKERS.map(markerOf)), []);
  assert.equal(outputSheets(otherRowOut)[1].cells.B1.value, 'Column 1');
  const shifted = choices.sheets[SALES].columns.map((tick, c) => Object.assign({}, tick, c === 1 ? {heading: 'Other'} : {}));
  const shiftedOut = outputSheets(maker.makeStandIn(XLSX, workbook,
    withSales(Object.assign({}, choices.sheets[SALES], {columns: shifted})), seeded()));
  assert.deepEqual(['B3', 'C3', 'J3'].map(address => shiftedOut[1].cells[address].value), ['Column 1', 'Column 2', 'Column 9']);
});

// Two heading rows of equal width: row 1 at A..C (all ticked), row 3 at B..D holding the planted email and long headings.
function equalWidthBook() {
  const filler = [number(1), number(2), number(3), number(4)];
  return bookOf([[text('Name'), text('Ref'), text('Team')], filler,
    [null, text('Region'), text(markerOf('EMAIL') + '@example.com'), text(markerOf('LONGHEAD').padEnd(45, ' x'))],
    filler, filler]);
}
const UNTICKED_AT_ROW_3 = [markerOf('EMAIL'), markerOf('LONGHEAD')];

test('makeStandIn: equal-width rows A..C and B..D, choice moved to row 3 by hand -> no heading kept (I1)', () => {
  const book = equalWidthBook();
  const choices = maker.choicesFrom(maker.describe(XLSX, book, {}), {});
  assert.deepEqual(choices.sheets[0].columns.map(tick => tick.keepName), [true, true, true]);
  const moved = {hideMore: false, sheets: [Object.assign({}, choices.sheets[0], {headingRow: 3})]};
  const bytes = maker.makeStandIn(XLSX, book, moved, seeded());
  assert.deepEqual(leaksIn(bytes, UNTICKED_AT_ROW_3), []);
  assert.deepEqual(['B3', 'C3', 'D3'].map(address => outputSheets(bytes)[1].cells[address].value),
    ['Column 1', 'Column 2', 'Column 3']);
});

test('choicesFrom: column ticks from another heading row are ignored -> defaults (I1)', () => {
  const book = equalWidthBook();
  const sheets = maker.describe(XLSX, book, {0: 3});
  const choices = maker.choicesFrom(sheets, {headingRows: {0: 1}, columnTicks: {0: {row: 1, ticks: [true, true, true]}}});
  assert.deepEqual(choices.sheets[0].columns.map(tick => tick.keepName), [true, false, false]);
  assert.deepEqual(leaksIn(maker.makeStandIn(XLSX, book, choices, seeded()), UNTICKED_AT_ROW_3), []);
  const same = maker.choicesFrom(sheets, {headingRows: {0: 3}, columnTicks: {0: {row: 3, ticks: [false, true]}}});
  assert.deepEqual(same.sheets[0].columns.map(tick => tick.keepName), [false, true, false]);
});

test('choicesFrom: column ticks made on another row are ignored even when headingRows matches the sheets (M1)', () => {
  const book = equalWidthBook();
  const sheets = maker.describe(XLSX, book, {0: 3});  // row 3: Region, the email and the long heading
  const defaults = [true, false, false];
  const stale = maker.choicesFrom(sheets, {headingRows: {0: 3}, columnTicks: {0: {row: 1, ticks: [true, true, true]}}});
  assert.deepEqual(stale.sheets[0].columns.map(tick => tick.keepName), defaults);
  assert.deepEqual(leaksIn(maker.makeStandIn(XLSX, book, stale, seeded()), UNTICKED_AT_ROW_3), []);
  for (const given of [[true, true, true], {ticks: [true, true, true]}, {row: '3', ticks: [true, true, true]}]) {
    const loose = maker.choicesFrom(sheets, {headingRows: {0: 3}, columnTicks: {0: given}});
    assert.deepEqual(loose.sheets[0].columns.map(tick => tick.keepName), defaults, JSON.stringify(given));
  }
});

// --- roundOutward ------------------------------------------------------------------------------------------------

test('roundOutward: one significant figure, away from the inside; 0 stays 0', () => {
  const table = [[12.40, false, 10], [98450, true, 100000], [-340, false, -400], [-340, true, -300], [0, false, 0],
    [0, true, 0], [0.037, true, 0.04], [100, true, 100], [7, false, 7]];
  for (const [value, up, expected] of table) assert.equal(maker.roundOutward(value, up), expected, value + ' ' + up);
});

// --- transform rules ---------------------------------------------------------------------------------------------

test('labels: <column name> 1..n, n = different values, each dealt floor or ceil of rows/n times', () => {
  const out = oneColumnOut(Array.from({length: 10}, (_, i) => text('value ' + (i % 3))));
  assert.ok(out.every(cell => cell && cell.kind === 'text'));
  const counts = countsOf(out.map(cell => cell.value));
  assert.deepEqual([...counts.keys()].sort(), ['Heading 1', 'Heading 2', 'Heading 3']);
  assert.ok([...counts.values()].every(count => count === 3 || count === 4));
});

test('labels: n = min(different values, filled cells written); rows written stop at 1,000', () => {
  const out = oneColumnOut(Array.from({length: 1200}, (_, i) => text('value ' + i)));
  assert.equal(out.slice(0, 1000).filter(Boolean).length, 1000);
  assert.ok(out.slice(1000).every(cell => cell === null));
  assert.equal(new Set(out.slice(0, 1000).map(cell => cell.value)).size, 1000);
});

test('few-valued numbers: whole numbers 1..n dealt evenly', () => {
  const out = oneColumnOut(Array.from({length: 12}, (_, i) => number([5.5, 7, 900][i % 3])));
  const counts = countsOf(out.map(cell => cell.value));
  assert.ok(out.every(cell => cell.kind === 'number'));
  assert.deepEqual([...counts.keys()].sort(), [1, 2, 3]);
  assert.ok([...counts.values()].every(count => count === 4));
});

const decimalsIn = value => (String(value).split('.')[1] || '').length;

test('range numbers: inside the rounded-out bounds, with the commonest decimals', () => {
  const source = Array.from({length: 30}, (_, i) => number(i === 0 ? 12.4 : i === 29 ? 98450 : 100 + i * 31.25));
  const out = oneColumnOut(source);
  assert.ok(out.every(cell => cell.kind === 'number' && cell.value >= 10 && cell.value <= 100000));
  assert.ok(out.every(cell => decimalsIn(cell.value) <= 2));
  assert.ok(out.some(cell => decimalsIn(cell.value) === 2));
});

test('range numbers: decimals capped at 4; negative bounds round outward', () => {
  const out = oneColumnOut(Array.from({length: 30}, (_, i) => number(-340 + i * 1.1234567)));
  assert.ok(out.every(cell => cell.value >= -400 && cell.value <= -300 && decimalsIn(cell.value) <= 4));
  assert.ok(out.some(cell => decimalsIn(cell.value) === 4));
});

test('range numbers: a tie in decimals goes to the larger count, whatever the row order (M1)', () => {
  const one = Array.from({length: 15}, (_, i) => number(10.5 + i));
  const three = Array.from({length: 15}, (_, i) => number(50.125 + i));
  for (const source of [[...one, ...three], [...three, ...one]]) {
    const out = oneColumnOut(source);
    assert.ok(out.every(cell => decimalsIn(cell.value) <= 3) && out.some(cell => decimalsIn(cell.value) === 3));
  }
});

test('range numbers: bounds narrower than one step -> values inside the bounds (M2)', () => {
  for (const [low, high] of [[1e-7, 3e-7], [-3e-5, -1e-5]]) {
    const out = oneColumnOut(Array.from({length: 25}, (_, i) => number(low + (high - low) * i / 24)));
    assert.ok(out.every(cell => cell.kind === 'number' && cell.value >= low && cell.value <= high),
      out.map(cell => cell.value).join());
    assert.ok(distinctOf(out.map(cell => cell.value)) > 1);
  }
});

const DAY_JAN_20 = serialOf('2026-01-20');
const dayColumn = step => Array.from({length: 30}, (_, i) => date(DAY_JAN_20 + step * i));

test('dates: whole days from the first day of the earliest month to the last day of the latest, yyyy-mm-dd', () => {
  const out = oneColumnOut(dayColumn(1.5).map(cell => Object.assign(cell, {v: cell.v + 0.75})));  // times of day
  assert.ok(out.every(cell => cell.kind === 'date' && Number.isInteger(cell.value)));
  assert.ok(out.every(cell => isoOf(cell.value) >= '2026-01-01' && isoOf(cell.value) <= '2026-03-31'));
  const parts = unzip(standInOf(bookOf([[text('Heading')], [date(DAY_JAN_20)]])));
  assert.match(String(parts['xl/styles.xml']), /formatCode="yyyy-mm-dd"/);
});

test('dates: ascending stays ascending, descending stays descending (M3)', () => {
  const up = oneColumnOut(dayColumn(2)).map(cell => cell.value);
  assert.deepEqual(up, [...up].sort((a, b) => a - b));
  const down = oneColumnOut(dayColumn(-2)).map(cell => cell.value);
  assert.deepEqual(down, [...down].sort((a, b) => b - a));
  assert.ok(new Set(up).size > 1 && new Set(down).size > 1);
});

test('firstRows: a 1904-system workbook shows its real dates in the grid', () => {
  const [sheet] = maker.describe(XLSX, readOk(fixture('dates1904.xlsx')), {});
  assert.equal(sheet.firstRows[0][0], 'Day');
  assert.equal(sheet.firstRows[1][0], '2026-02-24');
  assert.equal(sheet.firstRows[9][0], '2026-03-04');
});

test('dates: a 1904-system workbook gives the right days, written in the 1900 system', () => {
  const bytes = standInOf(readOk(fixture('dates1904.xlsx')));
  assert.ok(!/date1904/.test(String(unzip(bytes)['xl/workbook.xml'])));
  const out = Object.values(outputSheets(bytes)[1].cells).filter(cell => cell.kind === 'date');
  assert.equal(out.length, 10);
  assert.ok(out.every(cell => isoOf(cell.value) >= '2026-02-01' && isoOf(cell.value) <= '2026-03-31'),
    out.map(cell => isoOf(cell.value)).join());
});

test('true/false: booleans, both values on 20 rows and more (M3)', () => {
  for (const seed of [1, 2, 3]) {
    const out = oneColumnOut(Array.from({length: 20}, () => bool(true)), {}, seed);
    assert.ok(out.every(cell => cell.kind === 'boolean'));
    assert.deepEqual(new Set(out.map(cell => cell.value)), new Set([true, false]));
  }
});

test('empty share per column stays within one row of the source share', () => {
  const source = Array.from({length: 40}, (_, i) => (i % 4 === 1 ? null : text('v' + (i % 5))));
  for (const seed of [1, 2, 3]) {
    const empties = oneColumnOut(source, {}, seed).filter(cell => cell === null).length;
    assert.ok(Math.abs(empties - 10) <= 1, String(empties));
  }
});

test('Review Focus 5: digits stored as text -> labels; an error-valued formula counts as empty', () => {
  const digits = oneColumnOut(Array.from({length: 10}, (_, i) => text(String(1000 + i))));
  assert.ok(digits.every(cell => cell.kind === 'text' && cell.value.startsWith('Heading ')));
  const source = Array.from({length: 10}, (_, i) => (i % 2 === 0 ? {t: 'e', v: 7, f: '1/0', w: '#DIV/0!'} : number(i)));
  assert.equal(oneColumnOut(source).filter(cell => cell === null).length, 5);
});

// --- Hide more ---------------------------------------------------------------------------------------------------

test('Hide more: Sheet n / Column n, exactly 500 rows, at most 20 labels, numbers 1..1,000, dates in 24 months', () => {
  const bytes = plantedStandIn({hideMore: true});
  const sheets = outputSheets(bytes);
  assert.deepEqual(sheets.map(sheet => sheet.name), ['_about', 'Sheet 1', 'Sheet 2']);
  const sales = sheets[1];
  const letters = 'BCDEFGHIJKLMNO'.split('');
  assert.deepEqual(letters.map(letter => sales.cells[letter + 3].value), letters.map((_, i) => 'Column ' + (i + 1)));
  const rows = Object.keys(sales.cells).map(address => Number(/\d+/.exec(address)[0]));
  assert.equal(Math.max(...rows), 3 + 500);
  const column = letter => columnOf(sales, letter, 4, 503).filter(Boolean);
  assert.equal(new Set(column('B').map(cell => cell.value)).size, 20);  // Customer: 60 different values
  for (const letter of ['C', 'D', 'K']) {
    assert.ok(column(letter).every(cell => cell.kind === 'number' && cell.value >= 1 && cell.value <= 1000), letter);
  }
  assert.ok(column('D').some(cell => !Number.isInteger(cell.value)));  // Price keeps its decimals
  const days = column('E').map(cell => isoOf(cell.value));
  assert.ok(days.every(day => day >= '2024-11-11' && day <= '2026-11-10'), days.join());
  const rules = Object.values(sheets[0].cells).map(cell => cell.value);
  assert.ok(rules.includes('hidden-numbers') && rules.includes('hidden-dates'));
  assert.ok(!rules.includes('range-numbers') && !rules.includes('dates') && !rules.includes('small-numbers'));
});

// --- layout, names, _about, preview ------------------------------------------------------------------------------

test('layout: the heading sits on row 3 from column B; rows above and columns left stay empty', () => {
  const sales = outputSheets(plantedStandIn())[1];
  assert.equal(sales.cells.B3.value, 'Customer');
  assert.ok(Object.keys(sales.cells).every(address => !/^A\d/.test(address) && Number(/\d+/.exec(address)[0]) >= 3));
  assert.match(sales.xml, /<dimension ref="B3:O63"\/>/);
});

test('names: unticked -> Column n / Sheet n; kept headings and names as they were', () => {
  const sheets = outputSheets(plantedStandIn({sheetTicks: {[SALES]: false}}));
  assert.deepEqual(sheets.map(sheet => sheet.name), ['_about', 'Sheet 1', 'Targets']);
  assert.equal(sheets[1].cells.J3.value, 'Column 9');
  assert.equal(sheets[1].cells.K3.value, 'Column 10');
  assert.equal(sheets[1].cells.C3.value, 'Units');
  const labels = columnOf(sheets[1], 'J', 4, 63).filter(Boolean);
  assert.ok(labels.length > 0 && labels.every(cell => /^Column 9 \d+$/.test(cell.value)));
});

test('_about: first sheet, A1-A3 exact, a Sheet row (name, heading row, first column, rows) then its Column rows', () => {
  const sheets = outputSheets(plantedStandIn());
  const about = sheets[0];
  assert.equal(about.name, '_about');
  assert.equal(about.cells.A1.value, 'stand-in-maker format 1');
  assert.equal(about.cells.A2.value, 'Maker version: 1.0.0');
  assert.equal(about.cells.A3.value, 'Every value in this workbook is made up.');
  assert.equal(about.cells.A4, undefined);
  const described = plantedSheets();
  const expected = [];
  [SALES, TARGETS].forEach((index, position) => {
    const sheet = described[index];
    const output = sheets[position + 1];
    expected.push(['Sheet', output.name, sheet.headingRow, sheet.firstColumn, sheet.rowsWritten]);
    sheet.columns.forEach((column, c) => {
      const letter = XLSX.utils.encode_col(sheet.firstColumn - 1 + c);
      expected.push(['Column', output.cells[letter + sheet.headingRow].value, column.type, column.rule]);
    });
  });
  const rows = expected.map((_, k) => 'ABCDE'.split('').map(letter => (about.cells[letter + (5 + k)] || {}).value));
  assert.deepEqual(rows, expected.map(row => [...row, ...new Array(5 - row.length).fill(undefined)]));
  assert.equal(about.cells['A' + (5 + expected.length)], undefined);
});

test('_about: no unticked original name, no number beyond the counts describe returned', () => {
  const about = outputSheets(plantedStandIn())[0];
  const values = Object.values(about.cells).map(cell => String(cell.value));
  for (const place of ['EMAIL', 'LONGHEAD', 'SHEETNAME', 'TITLE']) {
    assert.ok(!values.some(value => value.includes(markerOf(place))), place);
  }
  const allowed = new Set(plantedSheets().flatMap(sheet => [sheet.headingRow, sheet.firstColumn, sheet.rowsWritten]));
  const numbers = Object.values(about.cells).filter(cell => cell.kind === 'number').map(cell => cell.value);
  assert.ok(numbers.length > 0 && numbers.every(value => allowed.has(value)), numbers.join());
});

test('previewRows: one entry per data sheet, no _about, at most 5 rows, headings = the output names', () => {
  const bytes = plantedStandIn();
  const preview = maker.previewRows(XLSX, bytes);
  const sheets = outputSheets(bytes);
  assert.deepEqual(preview.map(entry => entry.name), ['Sales', 'Targets']);
  assert.equal(preview[0].headings[0], 'Customer');
  assert.equal(preview[0].headings[8], 'Column 9');
  assert.deepEqual(preview[0].headings, 'BCDEFGHIJKLMNO'.split('').map(letter => sheets[1].cells[letter + 3].value));
  assert.equal(preview[0].rows.length, 5);
  assert.ok(preview[0].rows.every(row => row.length === 14));
  assert.ok(preview[0].rows.every(row => /^(\d{4}-\d{2}-\d{2})?$/.test(row[3])));  // Order date as a day
  assert.deepEqual(preview[1], {name: 'Targets', headings: ['Region', 'Target'], rows: []});
});

test('Review Focus 2: clashing and invalid names come out unique and valid, _about first and once', () => {
  const book = {SheetNames: [], Sheets: {}};
  const add = (name, headings) => {
    book.SheetNames.push(name);
    book.Sheets[name] = bookOf([headings.map(text), headings.map(() => number(1))], name).Sheets[name];
  };
  add('_about', ['Amount', 'amount', 'Column 4', 'x']);
  add('Sheet 2', ['a']);
  add('Renamed', ['b']);
  add('x'.repeat(40), ['c']);
  add('a/b', ['d']);
  const choices = maker.choicesFrom(maker.describe(XLSX, book, {}),
    {sheetTicks: {2: false}, columnTicks: {0: {row: 1, ticks: [true, true, true, false]}}});
  const out = outputSheets(maker.makeStandIn(XLSX, book, choices, seeded()));
  assert.deepEqual(out.map(sheet => sheet.name), ['_about', '_about (2)', 'Sheet 2', 'Sheet 3', 'Sheet 4', 'Sheet 5']);
  assert.deepEqual(['A1', 'B1', 'C1', 'D1'].map(address => out[1].cells[address].value),
    ['Amount', 'amount (2)', 'Column 4', 'Column 4 (2)']);
});

test('Review Focus 2: a kept Sheet 2 beside a sheet renamed Sheet 2 -> unique', () => {
  const clash = {SheetNames: ['Sheet 2', 'Renamed'], Sheets: {}};
  for (const name of clash.SheetNames) clash.Sheets[name] = bookOf([[text('a')], [number(1)]], name).Sheets[name];
  const clashChoices = maker.choicesFrom(maker.describe(XLSX, clash, {}), {sheetTicks: {1: false}});
  assert.deepEqual(outputSheets(maker.makeStandIn(XLSX, clash, clashChoices, seeded())).map(sheet => sheet.name),
    ['_about', 'Sheet 2', 'Sheet 2 (2)']);
});

test('names: a 31-unit kept name clashing in another case is cut to fit its suffix, never inside a surrogate pair (M8)', () => {
  const smile = '\u{1F600}';
  const plain = 'q'.repeat(31);
  const paired = 'x'.repeat(26) + smile + 'yyy';  // 31 UTF-16 units; a 27-unit cut would split the pair
  const book = {SheetNames: [plain, plain.toUpperCase(), paired, paired.toUpperCase()], Sheets: {}};
  for (const name of book.SheetNames) book.Sheets[name] = bookOf([[text('a')], [number(1)]], name).Sheets[name];
  const names = outputSheets(maker.makeStandIn(XLSX, book, maker.choicesFrom(maker.describe(XLSX, book, {}), {}), seeded()))
    .map(sheet => sheet.name);
  assert.deepEqual(names, ['_about', plain, 'Q'.repeat(27) + ' (2)', paired, 'X'.repeat(26) + ' (2)']);
  assert.ok(names.every(name => name.length <= 31 && name.isWellFormed()));
});

test('Review Focus 1: a headings-only sheet and an empty heading row write without a throw', () => {
  const targets = outputSheets(plantedStandIn())[2];
  assert.deepEqual(Object.keys(targets.cells).sort(), ['A1', 'B1']);
  const bytes = standInOf(bookOf([[null], [text('a')]]), {headingRows: {0: 1}});
  assert.deepEqual(outputSheets(bytes).map(sheet => sheet.name), ['_about', 'Data']);
});

// --- stand-in leaks ----------------------------------------------------------------------------------------------

const escapeBasic = value => value.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const escapeXml = value => escapeBasic(value).replace(/"/g, '&quot;').replace(/'/g, '&apos;');

/** Needles found in any part or the zip itself: UTF-8 and UTF-16LE, each plain and XML-escaped. */
function leaksIn(bytes, needles) {
  const parts = Object.entries(unzip(bytes)).concat([['(zip)', Buffer.from(bytes)]]);
  const found = [];
  for (const needle of needles) {
    const forms = [...new Set([needle, escapeXml(needle), escapeBasic(needle)])];
    for (const [name, data] of parts) {
      if (forms.some(form => data.includes(Buffer.from(form, 'utf8')) || data.includes(Buffer.from(form, 'utf16le')))) {
        found.push(needle + ' in ' + name);
      }
    }
  }
  return found;
}

test('leak search finds a needle in each form it looks for', () => {
  const needle = MARKERS.texts.find(value => value.startsWith('<img'));
  for (const form of [needle, escapeXml(needle)]) {
    for (const encoding of ['utf8', 'utf16le']) {
      const bytes = zip({'a.xml': Buffer.from('<x>' + form + '</x>', encoding)});
      assert.equal(leaksIn(bytes, [needle]).length, 1, form + ' ' + encoding);
    }
  }
});

const CHOICE_SETS = [['defaults', {}], ['Hide more', {hideMore: true}], ['hidden sheet ticked', {sheetTicks: {[HIDDEN]: true}}]];

for (const [label, screen] of CHOICE_SETS) {
  test('planted, ' + label + ': no marker and no data text in any output part', () => {
    const bytes = plantedStandIn(screen);
    const hiddenKept = label === 'hidden sheet ticked';
    const needles = MARKERS.markers.filter(marker => !(hiddenKept && marker === markerOf('SHEETNAME')));
    assert.deepEqual(leaksIn(bytes, [...needles, ...MARKERS.texts]), []);
    const names = outputSheets(bytes).map(sheet => sheet.name);
    assert.equal(names.includes(markerOf('SHEETNAME')), hiddenKept);
    assert.equal(names.length, hiddenKept ? 4 : 3);
  });
}

test('planted: the output holds no properties, comments, names, links, validation, merges, widths, hidden rows', () => {
  for (const [, screen] of CHOICE_SETS) {
    const parts = unzip(plantedStandIn(screen));
    const names = Object.keys(parts);
    assert.deepEqual(names.filter(name => /custom\.xml|comment|vml|externalLink|drawing|vbaProject/i.test(name)), []);
    const xml = names.filter(name => /\.(xml|rels)$/.test(name)).map(name => String(parts[name])).join('\n');
    for (const banned of ['<definedName', '<hyperlink', '<dataValidation', '<mergeCell', '<cols', '<col ', 'hidden="1"',
      'state="hidden"', '<f>', '<f ', 'customHeight', 'date1904']) {
      assert.ok(!xml.includes(banned), banned);
    }
  }
});

test('a workbook read earlier leaves no number format in a later stand-in (SheetJS keeps one format table)', () => {
  readOk(fixture('planted.xlsx'));
  const bytes = standInOf(bookOf([[text('Day'), text('Amount')], [date(DAY_JAN_20), number(1234.5)],
    [date(DAY_JAN_20 + 40), number(17.25)]]));
  const styles = String(unzip(bytes)['xl/styles.xml']);
  assert.ok(!styles.includes(markerOf('NUMFMT')));
  assert.deepEqual([...styles.matchAll(/formatCode="([^"]*)"/g)].map(found => found[1]), ['yyyy-mm-dd']);
});

const DATED_ROWS = [[text('Day'), text('Amount')], [date(DAY_JAN_20), number(1234.5)], [date(DAY_JAN_20 + 40), number(17.25)]];

test('a workbook read earlier: the stand-in is byte-equal to one made in a fresh process, date format id pinned (M3)', () => {
  const tests = JSON.stringify(__dirname);
  const script = [
    "'use strict';",
    'const path = require("path"); const dir = ' + tests + ';',
    'const XLSX = require(path.join(dir, "../../../third-party/sheetjs/xlsx.mini.min.js"));',
    'const maker = require(path.join(dir, "../page/maker.js"));',
    'const mulberry32 = ' + mulberry32.toString() + ';',
    'const rows = ' + JSON.stringify(DATED_ROWS) + ';',
    'const sheet = {"!ref": "A1:B3"};',
    'rows.forEach((row, r) => row.forEach((cell, c) => { sheet[XLSX.utils.encode_cell({r, c})] = cell; }));',
    'const book = {SheetNames: ["Data"], Sheets: {Data: sheet}};',
    'const choices = maker.choicesFrom(maker.describe(XLSX, book, {}), {});',
    'const bytes = maker.makeStandIn(XLSX, book, choices, {random: mulberry32(1), today: {year: 2026, month: 11, day: 11}});',
    'process.stdout.write(Buffer.from(bytes).toString("base64"));',
  ].join('\n');
  const {execFileSync} = require('node:child_process');
  const fresh = Buffer.from(execFileSync(process.execPath, ['-e', script], {encoding: 'utf8'}), 'base64');
  readOk(fixture('planted.xlsx'));
  const later = Buffer.from(standInOf(bookOf(DATED_ROWS)));
  assert.ok(later.equals(fresh), 'stand-in bytes differ after a read');
  const styles = String(unzip(later)['xl/styles.xml']);
  // SheetJS gives the one custom format id 60 (first free in its table); pinned so a shift by an earlier read shows.
  assert.deepEqual([...styles.matchAll(/<numFmt numFmtId="(\d+)"/g)].map(found => found[1]), ['60']);
  assert.ok(/<xf numFmtId="60"/.test(styles));
});

// --- twins and golden --------------------------------------------------------------------------------------------

const TWIN_SETS = [['defaults', {}], ['Hide more', {hideMore: true}], ['hidden sheet ticked', {sheetTicks: {1: true}}]];

for (const [label, screen] of TWIN_SETS) {
  test('twins, ' + label + ': same seed and today -> every unzipped part byte-equal', () => {
    const [a, b] = ['twin-a.xlsx', 'twin-b.xlsx'].map(name => unzip(standInOf(readOk(fixture(name)), screen)));
    assert.deepEqual(Object.keys(a), Object.keys(b));
    for (const name of Object.keys(a)) assert.ok(a[name].equals(b[name]), name);
    assert.equal(String(a['xl/workbook.xml']).includes('Archive'), label === 'hidden sheet ticked');
  });
}

test('golden: the planted stand-in with seed 1 and today 2026-11-11 equals stand-in-golden.xlsx', () => {
  const bytes = plantedStandIn();
  const golden = path.join(FIXTURES, 'stand-in-golden.xlsx');
  if (process.env.UPDATE_GOLDEN === '1') {
    fs.writeFileSync(golden, bytes);
    assert.fail('stand-in-golden.xlsx regenerated; run again without UPDATE_GOLDEN');
  }
  const made = unzip(bytes);
  const kept = unzip(new Uint8Array(fs.readFileSync(golden)));
  assert.deepEqual(Object.keys(made), Object.keys(kept));
  for (const name of Object.keys(made)) assert.ok(made[name].equals(kept[name]), name);
});

// --- time zones (I4) ---------------------------------------------------------------------------------------------

test('dates: the same serials under Kiritimati, Los Angeles and UTC, each child checking its zone', () => {
  const tests = JSON.stringify(__dirname);
  const script = [
    "'use strict';",
    'const path = require("path"); const fs = require("fs"); const dir = ' + tests + ';',
    'const XLSX = require(path.join(dir, "../../../third-party/sheetjs/xlsx.mini.min.js"));',
    'const maker = require(path.join(dir, "../page/maker.js")); const {unzip} = require(path.join(dir, "unzip.js"));',
    'const offset = new Date(2026, 0, 1).getTimezoneOffset();',
    'if (offset !== Number(process.env.EXPECTED_OFFSET)) { process.stdout.write("offset " + offset); process.exit(3); }',
    'const mulberry32 = ' + mulberry32.toString() + ';',
    'const out = [];',
    'for (const [name, rows] of [["planted.xlsx", {0: 3}], ["dates1904.xlsx", {}]]) {',
    '  const book = maker.readWorkbook(XLSX, new Uint8Array(fs.readFileSync(path.join(dir, "fixtures", name)))).workbook;',
    '  const choices = maker.choicesFrom(maker.describe(XLSX, book, rows), {headingRows: rows});',
    '  const bytes = maker.makeStandIn(XLSX, book, choices, {random: mulberry32(1), today: {year: 2026, month: 11, day: 11}});',
    '  out.push(String(unzip(bytes)["xl/worksheets/sheet2.xml"]));',
    '}',
    // Month edges: 2026-02-01 00:00 .. 2026-02-28 18:00. A zone-bound day count moves a month bound by a day.
    'const edge = {"!ref": "A1:A29", A1: {t: "s", v: "Day"}};',
    'for (let i = 0; i < 28; i++) edge["A" + (i + 2)] = {t: "n", v: 46054 + i + (i === 27 ? 0.75 : 0), z: "yyyy-mm-dd"};',
    'const edgeBook = {SheetNames: ["Edge"], Sheets: {Edge: edge}};',
    'const edgeChoices = maker.choicesFrom(maker.describe(XLSX, edgeBook, {}), {});',
    'const edgeBytes = maker.makeStandIn(XLSX, edgeBook, edgeChoices, {random: mulberry32(1), today: {year: 2026, month: 11, day: 11}});',
    'out.push(String(unzip(edgeBytes)["xl/worksheets/sheet2.xml"]));',
    'process.stdout.write(JSON.stringify(out));',
  ].join('\n');
  const { execFileSync } = require('node:child_process');
  const run = (zone, offset) => execFileSync(process.execPath, ['-e', script],
    {env: Object.assign({}, process.env, {TZ: zone, EXPECTED_OFFSET: String(offset)}), encoding: 'utf8'});
  const utc = run('UTC', 0);
  assert.equal(run('Pacific/Kiritimati', -840), utc);
  assert.equal(run('America/Los_Angeles', 480), utc);
  const [sales, , edge] = JSON.parse(utc);
  assert.ok(/<c r="E\d+" s="1"><v>\d+<\/v>/.test(sales));  // Order date cells were made
  const edgeDays = [...edge.matchAll(/<v>(\d+)<\/v>/g)].map(found => Number(found[1]));
  assert.equal(edgeDays.length, 28);
  assert.ok(edgeDays.every(serial => serial >= 46054 && serial <= 46081), edgeDays.join());  // February only
});

test('no clock in the stand-in: properties carry no created or modified time', () => {
  const parts = unzip(plantedStandIn());
  const properties = Object.keys(parts).filter(name => name.startsWith('docProps/')).map(name => String(parts[name]));
  assert.ok(properties.length > 0);
  assert.ok(properties.every(xml => !/created|modified|\d{4}-\d{2}-\d{2}T/.test(xml)));
});

test('no clock in the zip: every local and central header time and date is 0 (M4)', () => {
  for (const [, screen] of CHOICE_SETS) {
    const found = entries(plantedStandIn(screen));
    assert.ok(found.length > 0);
    for (const entry of found) assert.deepEqual(entry.times, [0, 0, 0, 0], entry.name);
  }
});

const PAGE_PART = "\nif (typeof document !== 'undefined'";  // maker.js's browser-only part starts here

test('no clock or randomness in maker.js: Date calls, performance.now, Math.random; today and random passed in (M5)', () => {
  const source = fs.readFileSync(path.join(__dirname, '../page/maker.js'), 'utf8');
  assert.equal(source.split(PAGE_PART).length, 2);
  const [pure, page] = source.split(PAGE_PART);
  const banned = /Date\.now|\bDate\s*\(|Date\.UTC|Date\.parse|performance\.now|Math\.random/g;
  assert.deepEqual(pure.match(banned) || [], []);
  for (const call of ['Date()', 'new Date(0)', 'performance.now()', 'Math.random()']) assert.ok(call.match(banned), call);
  // The page part is what passes them in: one local clock read for today, randomness from crypto only.
  assert.deepEqual(page.match(banned), ['Date(']);
  assert.match(page, /const now = new Date\(\);/);
  assert.match(page, /crypto\.getRandomValues\(/);
});

test('maker.js after SheetJS in one global scope, as the page loads them: no clash, nothing run without a document', () => {
  const vm = require('node:vm');
  const read = name => fs.readFileSync(path.join(__dirname, name), 'utf8');
  const context = vm.createContext({});
  vm.runInContext(read('../../../third-party/sheetjs/xlsx.mini.min.js'), context, {filename: 'sheetjs'});
  vm.runInContext(read('../page/maker.js'), context, {filename: 'maker.js'});
  assert.equal(vm.runInContext('typeof XLSX.read + typeof choicesFrom + typeof document', context),
    'functionfunctionundefined');
});

test('Hide more on a headings-only sheet writes its headings and no rows', () => {
  const sheets = outputSheets(plantedStandIn({hideMore: true}));
  assert.deepEqual(Object.keys(sheets[2].cells).sort(), ['A1', 'B1']);
  const sheetRow = Object.keys(sheets[0].cells).find(address => sheets[0].cells[address].value === 'Sheet 2');
  assert.equal(sheets[0].cells['E' + /\d+/.exec(sheetRow)[0]].value, 0);
});

// --- confirm screen under Hide more (T6 review I1) ---------------------------------------------------------------

test('keptText: off -> describe\'s words; Hide more on -> the Hide more rule for every type (I1)', () => {
  const sales = plantedSheets()[SALES];
  for (const column of sales.columns) assert.equal(maker.keptText(column, false), column.kept);
  const byRule = rule => maker.keptText({type: 'x', rule, kept: maker.KEPT[rule]}, true);
  assert.match(byRule('labels'), /at most 20 different/);
  for (const rule of ['small-numbers', 'range-numbers']) assert.match(byRule(rule), /from 1 to 1,000/);
  assert.match(byRule('dates'), /last 24 months/);
  assert.equal(byRule('true-false'), maker.KEPT['true-false']);
  for (const rule of RULES) assert.notEqual(byRule(rule), undefined, rule);
  for (const rule of RULES.filter(rule => rule !== 'true-false')) assert.notEqual(byRule(rule), maker.KEPT[rule], rule);
});

test('tickLocks: Hide more locks every sheet and column tick; off, only an empty sheet\'s tick is locked (I1)', () => {
  const [sales, , hidden] = plantedSheets();
  const empty = {state: 'empty', columns: []};
  assert.deepEqual(maker.tickLocks(sales, false), {sheet: false, columns: false});
  assert.deepEqual(maker.tickLocks(hidden, false), {sheet: false, columns: false});
  assert.deepEqual(maker.tickLocks(empty, false), {sheet: true, columns: false});
  for (const sheet of [sales, hidden, empty]) assert.deepEqual(maker.tickLocks(sheet, true), {sheet: true, columns: true});
});

test('sheetNotes: one Hide more line on each card that is not empty, saying what the sheet becomes (I1)', () => {
  const [sales, , hidden] = plantedSheets();
  const empty = {state: 'empty', columns: []};
  assert.deepEqual(maker.sheetNotes(sales, true, false), [maker.SCREEN.sheetVisible]);
  assert.deepEqual(maker.sheetNotes(hidden, false, false), [maker.SCREEN.sheetHidden]);
  assert.deepEqual(maker.sheetNotes(empty, false, true), [maker.SCREEN.sheetEmpty]);
  const [, on] = maker.sheetNotes(sales, true, true);
  assert.match(on, /Hide more is on/);
  assert.match(on, /Sheet 1/);
  assert.match(on, /Column 1/);
  assert.equal(maker.sheetNotes(sales, true, true).length, 2);
  const [, hiddenIn] = maker.sheetNotes(hidden, true, true);
  assert.equal(hiddenIn, on);  // a ticked hidden sheet goes in, under a plain name too
  const [, hiddenOut] = maker.sheetNotes(hidden, false, true);
  assert.match(hiddenOut, /Hide more is on/);
  assert.match(hiddenOut, /stays out/);
});

test('messages: the start screen has its own W1, shorter than the one beside the stand-in', () => {
  assert.equal(typeof maker.MESSAGES.W1_START, 'string');
  assert.ok(maker.MESSAGES.W1_START.length > 20 && !/ticked/.test(maker.MESSAGES.W1_START));
});
