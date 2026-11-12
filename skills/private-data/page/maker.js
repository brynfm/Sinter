'use strict';
// Stand-in maker, pure parts. Reads a workbook in the browser, describes what a stand-in keeps, writes the stand-in.
// No DOM at load; SheetJS (`XLSX`) is passed in. Own-code bans: see the plan's Global Constraints.

const VERSION = '1.0.0';
const MARKER = 'stand-in-maker format 1';
const MAX_FILE_BYTES = 50 * 1024 * 1024;  // measured 2026-11-12, Edge: 50 MB made in 27.5 s of the 60 s limit
const ROW_CAP = 1000;  // rows written per sheet
const HIDE_MORE_ROWS = 500;  // rows per sheet under "Hide more"
const FIRST_ROWS = 10;  // rows shown in the heading-row grid
const LONG_HEADING = 40;  // a heading over this many characters starts unticked
const SMALL_NUMBERS = 20;  // at most this many different numbers -> whole numbers 1..n; Hide more labels cap
const HIDE_MORE_HIGH = 1000;  // Hide more numbers: 1..1,000
const HIDE_MORE_MONTHS = 24;  // Hide more dates: the 24 months before today
const thousands = n => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ',');

// Hand-edited; P1, W1_START, N1, KEPT and SCREEN had a humanizer pass (T6 fix round 1). Meanings fixed by the spec. None quotes a cell; P5 shows no exception text.
const MESSAGES = {
  P1: 'Save this page to your computer, then open the saved copy. Opened from a website, it cannot read files.',
  P2: 'This page reads Excel workbooks (.xlsx, .xlsm). Open your file in Excel, save it as .xlsx, then pick the saved copy.',
  P3: megabytes => 'This file is too big for the page (limit ' + megabytes + ' MB). '
    + 'Data this size suits Power BI or a database. Ask in chat for your options.',
  P4: 'This workbook is protected. Save an unprotected copy first, then pick the copy.',
  P5: 'The page could not read this file. Nothing was sent anywhere. Open it in Excel, save a fresh copy as .xlsx, '
    + 'and try again.',
  W1: 'Names can still give things away. Look at what is ticked, and read the stand-in before you upload it.',
  W1_START: 'Names can still give things away. On the next screen you choose which names the stand-in keeps.',
  N1: 'Open stand-in.xlsx in Excel and read its _about sheet. If it looks safe, upload stand-in.xlsx to Claude. '
    + 'Never upload your real file, or any workbook you have typed real data into.',
};

// What each rule keeps, in words for the confirm screen. No value from the file.
const KEPT = {
  'labels': 'Made-up labels, one for each different value',
  'small-numbers': 'Numbers 1, 2, 3 and so on, one for each different value',
  'range-numbers': 'Made-up numbers in the same rough range',
  'dates': 'Made-up dates in the same months, in the same order if the column was sorted',
  'true-false': 'True or false, picked at random',
};

// The same under Hide more: what makeStandIn writes when hideMore is on (I1).
const KEPT_HIDDEN = {
  'labels': 'Made-up labels, at most ' + SMALL_NUMBERS + ' different ones',
  'small-numbers': 'Made-up numbers from 1 to ' + thousands(HIDE_MORE_HIGH),
  'range-numbers': 'Made-up numbers from 1 to ' + thousands(HIDE_MORE_HIGH),
  'dates': 'Made-up dates from the last ' + HIDE_MORE_MONTHS + ' months, in the same order if the column was sorted',
  'true-false': 'True or false, picked at random',
};

// Confirm and preview screen wording, built by the page part. Only names, headings and counts go beside it.
const SCREEN = {
  sheetVisible: 'Ticked, the stand-in keeps this sheet\'s name. Unticked, it calls the sheet Sheet 1, Sheet 2 and so on.',
  sheetHidden: 'This sheet is hidden in Excel, so it is left out. Tick it to put it in with its real name.',
  hideMoreIn: 'Hide more is on, so you cannot change the ticks. This sheet becomes Sheet 1, Sheet 2 and so on, '
    + 'and its columns Column 1, Column 2 and so on.',
  hideMoreOut: 'Hide more is on, so you cannot change the ticks. This sheet stays out.',
  hideMoreHelp: 'Every sheet and column gets a plain name, and each sheet gets ' + HIDE_MORE_ROWS + ' rows. Labels '
    + 'repeat more, numbers run from 1 to ' + thousands(HIDE_MORE_HIGH) + ', and dates fall in the last '
    + HIDE_MORE_MONTHS + ' months.',
  columnTickName: (n, heading) => 'Keep heading ' + n + ': ' + heading,
  sheetEmpty: 'Empty sheet. Left out.',
  pickHeading: 'Click the row that holds the headings. Until you do, row 1 is used.',
  rowNumber: 'Row',
  noColumns: 'This row holds no headings, so the stand-in gets no columns from this sheet.',
  columnHint: 'Unticked headings become Column 1, Column 2 and so on.',
  columnHeads: ['Keep heading', 'Heading', 'Type', 'Different values', 'What the stand-in holds'],
  noHeading: '(no heading)',
  rows: (found, written) => 'Rows found: ' + found + '. Rows in the stand-in: ' + written + '.',
  types: {text: 'Text', number: 'Number', date: 'Date', boolean: 'True or false'},
  previewEmpty: 'The stand-in has no sheets of data. It holds only _about, the sheet that says how it was made.',
  previewNoColumns: 'No columns.',
};

const PICK_EXTENSIONS = ['.xlsx', '.xlsm'];
const ZIP_HEAD = [0x50, 0x4b, 0x03, 0x04];
const PROTECTED_HEAD = [0xd0, 0xcf, 0x11, 0xe0];  // compound file: password- or rights-protected workbook
const READ_OPTIONS = {type: 'array', cellDates: false, cellNF: true};  // cellNF keeps `.z` for SSF.is_date

function startsWith(bytes, head) {
  if (!bytes || bytes.length < head.length) return false;
  return head.every((byte, i) => bytes[i] === byte);
}

/** null when the pick may be read, else the message key: extension, then size, then container. */
function checkPick(name, size, head) {
  const lower = String(name).toLowerCase();
  if (!PICK_EXTENSIONS.some(extension => lower.endsWith(extension))) return 'P2';
  if (size > MAX_FILE_BYTES) return 'P3';
  if (startsWith(head, PROTECTED_HEAD)) return 'P4';
  return null;
}

const BOOK_TYPES = ['xlsx', 'xlsm'];  // SheetJS names an .xlsm 'xlsx'; an OpenDocument or .xlsb zip -> P5 (spec v1 input)

/** {ok: true, workbook} or {ok: false, message: 'P4' | 'P5'}. Never passes on the reader's error text. */
function readWorkbook(XLSX, bytes) {
  if (startsWith(bytes, PROTECTED_HEAD)) return {ok: false, message: 'P4'};
  if (!startsWith(bytes, ZIP_HEAD)) return {ok: false, message: 'P5'};  // else SheetJS would read it as plain text
  let workbook;
  try {
    workbook = XLSX.read(bytes, Object.assign({}, READ_OPTIONS));
  } catch (error) {
    const said = error && typeof error.message === 'string' ? error.message : '';
    return {ok: false, message: /password|encrypt/i.test(said) ? 'P4' : 'P5'};
  }
  if (!workbook || !Array.isArray(workbook.SheetNames) || !workbook.Sheets) return {ok: false, message: 'P5'};
  if (!BOOK_TYPES.includes(workbook.bookType)) return {ok: false, message: 'P5'};  // only the proven parser's output
  return {ok: true, workbook};
}

// --- describe ------------------------------------------------------------------------------------------------

/** 'text' | 'number' | 'date' | 'boolean', or null when the cell counts as empty (none, blank, error). */
function cellKind(XLSX, cell) {
  if (!cell || cell.t === 'z' || cell.t === 'e' || cell.v === undefined || cell.v === null) return null;
  if (cell.t === 's') return cell.v === '' ? null : 'text';
  if (cell.t === 'n') return typeof cell.z === 'string' && XLSX.SSF.is_date(cell.z) ? 'date' : 'number';
  if (cell.t === 'd') return typeof cell.v === 'number' ? 'date' : 'text';  // a Date object: no serial, fail closed
  if (cell.t === 'b') return 'boolean';
  return 'text';  // unknown: fail closed
}

function sheetRange(XLSX, sheet) {
  if (!sheet || typeof sheet['!ref'] !== 'string') return null;
  try {
    return XLSX.utils.decode_range(sheet['!ref']);
  } catch (error) {
    return null;
  }
}

const CELL_ADDRESS = /^[A-Z]{1,3}[1-9][0-9]*$/;
const NUMERIC_DATE = /^\d{1,4}[/\-.]\d{1,2}([/\-.]\d{1,4})?([ T]\d{1,2}:\d{2}(:\d{2})?)?$/;  // 15/01/2026, 2026-01
const MONTH_DATE = new RegExp('^(\\d{1,2}(st|nd|rd|th)?[\\s\\-/.]+)?(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)'
  + '[a-z]*\\.?[\\s\\-/.,]+(\\d{1,2}(st|nd|rd|th)?,?[\\s\\-/.]+)?\\d{2,4}$', 'i');  // Jan 2026, 15 Jan 2026
const DIGITS = /^[-+]?[\d.,\s]*\d[\d.,\s]*%?$/;  // 2026, 5%, 1,5 stored as text
const ERROR_TEXT = /^#[A-Z0-9/!?._]{1,15}$/;
const FIRST_ROWS_COLUMNS = 200;  // grid width cap

/**
 * Key of a filled cell's value for different-value counts; null when the cell counts as empty. Kinds stay apart:
 * number 1, text "1" and a date on serial 1 are three values. The transform counts with this same key.
 */
function valueKey(XLSX, cell) {
  const kind = cellKind(XLSX, cell);
  if (kind === null) return null;
  const value = cell.v instanceof Date ? cell.v.toISOString() : String(cell.v);
  return kind + ':' + value;
}

/** Cells inside the range, one pass over the sheet's keys (a sparse A1:XFD1048576 costs its cells only). */
function sheetCells(XLSX, sheet, range) {
  const found = [];
  for (const key of Object.keys(sheet)) {
    if (!CELL_ADDRESS.test(key)) continue;
    const {r, c} = XLSX.utils.decode_cell(key);
    if (r < range.s.r || r > range.e.r || c < range.s.c || c > range.e.c) continue;
    found.push({r, c, cell: sheet[key], kind: cellKind(XLSX, sheet[key])});
  }
  return found;
}

/** Raw value as text for the grid and headings: no number format applied, so no format's literal text shows. */
function displayText(XLSX, cell, date1904) {
  if (!cell || cell.v === undefined || cell.v === null) return '';
  try {
    if (cell.t === 's') return String(cell.v);
    if (cell.t === 'b') return cell.v ? 'TRUE' : 'FALSE';
    if (cell.t === 'e') return typeof cell.w === 'string' && ERROR_TEXT.test(cell.w) ? cell.w : '#ERROR';
    if (cell.t === 'd') return cell.v instanceof Date ? cell.v.toISOString().slice(0, 10) : String(cell.v);
    if (cell.t === 'n') {
      const format = cellKind(XLSX, cell) === 'date' ? 'yyyy-mm-dd' : 'General';
      return String(XLSX.SSF.format(format, cell.v, {date1904}));
    }
    return String(cell.v);
  } catch (error) {
    return String(cell.v);
  }
}

function headingStartsTicked(kind, heading) {
  const trimmed = heading.trim();
  if (trimmed === '' || kind === 'number' || kind === 'date' || trimmed.length > LONG_HEADING) return false;
  if (DIGITS.test(trimmed) || NUMERIC_DATE.test(trimmed) || MONTH_DATE.test(trimmed)) return false;  // after the length test: DIGITS is quadratic on long text
  return !trimmed.includes('@');
}

function columnType(counts) {
  let best = 'text';
  let bestCount = 0;
  let tie = false;
  for (const kind of Object.keys(counts)) {
    if (counts[kind] > bestCount) {
      best = kind;
      bestCount = counts[kind];
      tie = false;
    } else if (counts[kind] === bestCount) {
      tie = true;
    }
  }
  return tie || bestCount === 0 ? 'text' : best;
}

function ruleFor(type, distinct) {
  if (type === 'number') return distinct <= SMALL_NUMBERS ? 'small-numbers' : 'range-numbers';
  if (type === 'date') return 'dates';
  if (type === 'boolean') return 'true-false';
  return 'labels';
}

function validHeadingRow(row) {
  return typeof row === 'number' && Number.isInteger(row) && row >= 1 ? row : 1;
}

/** Rows 1..10 from column A, up to the last row and column holding a value there (at most 200 columns). */
function firstRowsOf(XLSX, cells, date1904) {
  const shown = [];
  let lastRow = -1;
  let lastColumn = -1;
  for (const entry of cells) {
    if (entry.r >= FIRST_ROWS || entry.c >= FIRST_ROWS_COLUMNS) continue;
    const text = displayText(XLSX, entry.cell, date1904);
    if (text === '') continue;
    shown.push([entry, text]);
    lastRow = Math.max(lastRow, entry.r);
    lastColumn = Math.max(lastColumn, entry.c);
  }
  const rows = [];
  for (let r = 0; r <= lastRow; r++) rows.push(new Array(lastColumn + 1).fill(''));
  for (const [entry, text] of shown) rows[entry.r][entry.c] = text;
  return rows;
}

function describeColumns(XLSX, cells, range, headingRow, date1904) {
  const none = {columns: [], firstColumn: 0, rowsFound: 0};
  const r = headingRow - 1;  // 0-based
  if (r < range.s.r || r > range.e.r) return none;
  const headings = new Map();
  let first = -1;
  let last = -1;
  for (const entry of cells) {
    if (entry.r !== r || entry.kind === null) continue;
    if (entry.kind === 'text' && String(entry.cell.v).trim() === '') continue;  // blank heading
    headings.set(entry.c, entry);
    first = first < 0 ? entry.c : Math.min(first, entry.c);
    last = Math.max(last, entry.c);
  }
  if (first < 0) return none;
  // Rows: below the heading to the last row with a filled cell in the heading columns.
  let lastRow = r;
  const byColumn = Array.from({length: last - first + 1}, () => []);
  for (const entry of cells) {
    if (entry.r <= r || entry.c < first || entry.c > last || entry.kind === null) continue;
    lastRow = Math.max(lastRow, entry.r);
    byColumn[entry.c - first].push(entry);
  }
  const columns = byColumn.map((entries, offset) => {
    const headingEntry = headings.get(first + offset);
    const heading = headingEntry ? displayText(XLSX, headingEntry.cell, date1904) : '';
    const counts = {};
    const values = new Set();
    for (const entry of entries) {
      counts[entry.kind] = (counts[entry.kind] || 0) + 1;
      values.add(valueKey(XLSX, entry.cell));
    }
    const type = columnType(counts);
    const rule = ruleFor(type, values.size);
    return {
      position: offset + 1, heading, ticked: headingStartsTicked(headingEntry ? headingEntry.kind : null, heading),
      type, distinct: values.size, rule, kept: KEPT[rule],
    };
  });
  for (const filled of byColumn) filled.sort((a, b) => a.r - b.r);
  return {columns, firstColumn: first + 1, rowsFound: lastRow - r, byColumn};
}

/** describe's sheets, each beside byColumn (filled entries per column, row order) and date1904: the transform's input. */
function sheetFacts(XLSX, workbook, headingRows) {
  const chosen = headingRows || {};
  const states = (workbook.Workbook && workbook.Workbook.Sheets) || [];
  const date1904 = Boolean(workbook.Workbook && workbook.Workbook.WBProps && workbook.Workbook.WBProps.date1904);
  return workbook.SheetNames.map((name, index) => {
    const sheet = workbook.Sheets[name] || {};
    const headingRow = validHeadingRow(chosen[index]);
    const range = sheetRange(XLSX, sheet);
    const cells = range === null ? [] : sheetCells(XLSX, sheet, range);
    const hidden = Boolean(states[index] && states[index].Hidden);
    const empty = !cells.some(entry => entry.kind !== null);
    const state = empty ? 'empty' : hidden ? 'hidden' : 'visible';
    const facts = empty ? {columns: [], firstColumn: 0, rowsFound: 0, byColumn: []}
      : describeColumns(XLSX, cells, range, headingRow, date1904);
    return {
      sheet: {
        index, name, state, ticked: state === 'visible', headingRow,
        firstRows: empty ? [] : firstRowsOf(XLSX, cells, date1904),
        rowsFound: facts.rowsFound, rowsWritten: Math.min(facts.rowsFound, ROW_CAP), firstColumn: facts.firstColumn,
        columns: facts.columns,
      },
      byColumn: facts.byColumn, date1904,
    };
  });
}

/**
 * Facts for the confirm screen, per sheet. headingRows: {sheet index (0-based): heading row (1-based)}.
 * Data-row values appear only in firstRows (shown locally); the rest is headings, names and counts.
 * Extra field beyond the plan's interface: firstColumn = 1-based column of the first heading, 0 when none.
 */
function describe(XLSX, workbook, headingRows) {
  return sheetFacts(XLSX, workbook, headingRows).map(facts => facts.sheet);
}

// --- transform -----------------------------------------------------------------------------------------------
// Cells are made up from allowed facts only: type, different-value count, empty count, rounded bounds, decimals,
// month range, sortedness. Random draws depend on those facts alone, so twins with equal facts give equal bytes.

const ABOUT = '_about';
const ABOUT_LINE = 'Every value in this workbook is made up.';
const DATE_FORMAT = 'yyyy-mm-dd';
const MAX_DECIMALS = 4;
const MAX_FINE_DECIMALS = 300;  // narrow bounds: finer steps up to here (10^300 stays finite)
const SHEET_NAME_LENGTH = 31;
const BAD_SHEET_NAME = /[:\\/?*[\]]/;
const PREVIEW_ROWS = 5;
const UNIX_SERIAL = 25569;  // 1900-system serial of 1970-01-01
const SERIAL_1904_OFFSET = 1462;  // 1904-system serial + this = 1900-system serial
const FIRST_TRUE_SERIAL = 61;  // 1900-03-01; below it Excel counts its made-up 1900-02-29

/** One significant figure, away from the inside: down = toward -infinity, up = toward +infinity. 0 stays 0. */
function roundOutward(value, up) {
  if (value === 0 || !Number.isFinite(value)) return value;
  const [mantissa, exponent] = value.toExponential().split('e').map(Number);
  const digit = up ? Math.ceil(mantissa) : Math.floor(mantissa);
  return exponent >= 0 ? digit * Math.pow(10, exponent) : digit / Math.pow(10, -exponent);
}

// Civil-day arithmetic (H. Hinnant): days since 1970-01-01 <-> year, month, day. No Date, no time zone.
function daysFromCivil(year, month, day) {
  const y = month <= 2 ? year - 1 : year;
  const era = Math.floor(y / 400);
  const yearOfEra = y - era * 400;
  const monthIndex = (month + 9) % 12;
  const dayOfYear = Math.floor((153 * monthIndex + 2) / 5) + day - 1;
  const dayOfEra = yearOfEra * 365 + Math.floor(yearOfEra / 4) - Math.floor(yearOfEra / 100) + dayOfYear;
  return era * 146097 + dayOfEra - 719468;
}

function civilFromDays(days) {
  const z = days + 719468;
  const era = Math.floor(z / 146097);
  const dayOfEra = z - era * 146097;
  const yearOfEra = Math.floor((dayOfEra - Math.floor(dayOfEra / 1460) + Math.floor(dayOfEra / 36524)
    - Math.floor(dayOfEra / 146096)) / 365);
  const dayOfYear = dayOfEra - (365 * yearOfEra + Math.floor(yearOfEra / 4) - Math.floor(yearOfEra / 100));
  const monthIndex = Math.floor((5 * dayOfYear + 2) / 153);
  const day = dayOfYear - Math.floor((153 * monthIndex + 2) / 5) + 1;
  const month = monthIndex < 10 ? monthIndex + 3 : monthIndex - 9;
  return {year: yearOfEra + era * 400 + (month <= 2 ? 1 : 0), month, day};
}

function serialToDays(serial, date1904) {
  const whole = Math.floor(date1904 ? serial + SERIAL_1904_OFFSET : serial);
  return whole - (whole < FIRST_TRUE_SERIAL ? UNIX_SERIAL - 1 : UNIX_SERIAL);
}

/** 1900-system serial, the only system the stand-in is written in. */
function daysToSerial(days) {
  const serial = days + UNIX_SERIAL;
  return serial < FIRST_TRUE_SERIAL ? serial - 1 : serial;
}

function randomInteger(random, low, high) {
  return low + Math.floor(random() * (high - low + 1));
}

function shuffle(random, items) {
  for (let i = items.length - 1; i > 0; i--) {
    const j = Math.floor(random() * (i + 1));
    [items[i], items[j]] = [items[j], items[i]];
  }
  return items;
}

/** count values 1..n dealt evenly (each floor or ceil of count/n times), in random order. */
function dealt(random, count, n) {
  return shuffle(random, Array.from({length: count}, (_, k) => k % n + 1));
}

function decimalsOf(value) {
  if (Number.isInteger(value)) return 0;
  const written = String(Math.abs(value));
  const exponent = written.indexOf('e-');
  if (exponent >= 0) return MAX_DECIMALS;
  return Math.min(written.length - written.indexOf('.') - 1, MAX_DECIMALS);
}

/** Commonest decimal count among number cells, capped at 4; a tie goes to the larger count (row order is no fact). */
function commonDecimals(filled) {
  const counts = new Map();
  for (const entry of filled) {
    if (entry.kind !== 'number') continue;
    const decimals = decimalsOf(entry.cell.v);
    counts.set(decimals, (counts.get(decimals) || 0) + 1);
  }
  let best = 0;
  let bestCount = 0;
  for (const [decimals, count] of counts) {
    if (count > bestCount || (count === bestCount && decimals > best)) { best = decimals; bestCount = count; }
  }
  return best;
}

/** 'ascending' | 'descending' | 'none' over the raw serials of number and date cells, row order. */
function sortedness(filled) {
  const values = filled.filter(entry => entry.kind === 'number' || entry.kind === 'date').map(entry => entry.cell.v);
  if (new Set(values).size < 2) return 'none';
  if (values.every((value, i) => i === 0 || values[i - 1] <= value)) return 'ascending';
  if (values.every((value, i) => i === 0 || values[i - 1] >= value)) return 'descending';
  return 'none';
}

/** count values in low..high, steps of 10^-decimals; bounds narrower than one step -> finer steps, from the bounds. */
function randomSteps(random, count, low, high, decimals) {
  const stepsAt = scale => [Math.ceil(low * scale - 1e-9), Math.floor(high * scale + 1e-9)];
  let scale = Math.pow(10, decimals);
  let [lowStep, highStep] = stepsAt(scale);
  for (let places = decimals + 1; lowStep > highStep && places <= MAX_FINE_DECIMALS; places++) {
    scale = Math.pow(10, places);
    [lowStep, highStep] = stepsAt(scale);
  }
  if (lowStep > highStep) return new Array(count).fill(low);  // no step fits: low is inside the bounds
  return Array.from({length: count}, () => randomInteger(random, lowStep, highStep) / scale);
}

/** Made-up values for one column's filled cells, and the rule name for _about. */
function madeUpValues(random, column, filled, count, outputName, hideMore, today, date1904) {
  if (column.type === 'text') {
    const n = Math.min(column.distinct, count, hideMore ? SMALL_NUMBERS : Infinity);
    return {rule: 'labels', values: n === 0 ? [] : dealt(random, count, n).map(k => outputName + ' ' + k)};
  }
  if (column.type === 'boolean') {
    return {rule: 'true-false', values: shuffle(random, Array.from({length: count}, (_, k) => k % 2 === 0))};
  }
  if (column.type === 'number') {
    if (hideMore) {
      return {rule: 'hidden-numbers', values: randomSteps(random, count, 1, HIDE_MORE_HIGH, commonDecimals(filled))};
    }
    if (column.rule === 'small-numbers') {
      const n = Math.min(column.distinct, count);
      return {rule: column.rule, values: n === 0 ? [] : dealt(random, count, n)};
    }
    const numbers = filled.filter(entry => entry.kind === 'number').map(entry => entry.cell.v);
    const low = roundOutward(numbers.reduce((a, b) => Math.min(a, b)), false);
    const high = roundOutward(numbers.reduce((a, b) => Math.max(a, b)), true);
    return {rule: column.rule, values: randomSteps(random, count, low, high, commonDecimals(filled))};
  }
  // date
  let lowDay;
  let highDay;
  if (hideMore) {
    lowDay = daysFromCivil(today.year - HIDE_MORE_MONTHS / 12, today.month, today.day);
    highDay = daysFromCivil(today.year, today.month, today.day) - 1;
  } else {
    const days = filled.filter(entry => entry.kind === 'date').map(entry => serialToDays(entry.cell.v, date1904));
    const first = civilFromDays(days.reduce((a, b) => Math.min(a, b)));
    const last = civilFromDays(days.reduce((a, b) => Math.max(a, b)));
    lowDay = daysFromCivil(first.year, first.month, 1);
    highDay = daysFromCivil(last.year, last.month + 1, 1) - 1;  // month 13 rolls into January
  }
  const values = Array.from({length: count}, () => randomInteger(random, lowDay, highDay));
  const order = sortedness(filled);
  if (order === 'ascending') values.sort((a, b) => a - b);
  if (order === 'descending') values.sort((a, b) => b - a);
  return {rule: hideMore ? 'hidden-dates' : 'dates', values: values.map(daysToSerial)};
}

/** First `units` UTF-16 units of text, one fewer when the cut would split a surrogate pair. */
function cutUnits(text, units) {
  if (units <= 0) return '';
  const last = text.charCodeAt(units - 1);
  return text.slice(0, last >= 0xd800 && last <= 0xdbff ? units - 1 : units);
}

/** name, or name (2), (3)... not yet in used (lower case); the base cut so the whole fits limit (UTF-16 units). */
function uniqueName(name, used, limit) {
  let candidate = name;
  for (let k = 2; used.has(candidate.toLowerCase()); k++) {
    const suffix = ' (' + k + ')';
    candidate = cutUnits(name, limit - suffix.length) + suffix;
  }
  used.add(candidate.toLowerCase());
  return candidate;
}

function validSheetName(name) {
  return typeof name === 'string' && name.trim() !== '' && name.length <= SHEET_NAME_LENGTH
    && !BAD_SHEET_NAME.test(name) && !name.startsWith("'") && !name.endsWith("'");
}

/** Data rows a described sheet gets in the stand-in; the confirm screen shows the same number. */
function rowsToWrite(sheet, hideMore) {
  return sheet.columns.length === 0 || sheet.rowsFound === 0 ? 0 : hideMore ? HIDE_MORE_ROWS : sheet.rowsWritten;
}

/** One data sheet: grid from the heading cell on, and its _about rows. */
function standInSheet(XLSX, facts, choice, outputName, random, hideMore, today) {
  const {sheet, byColumn, date1904} = facts;
  const rows = rowsToWrite(sheet, hideMore);
  const used = new Set();
  const grid = [[]];
  for (let r = 0; r < rows; r++) grid.push(new Array(sheet.columns.length).fill(null));
  const about = [];
  const dateCells = [];
  // Ticks stand only for the row and headings they were made on: same count, each tick's row and heading text equal
  // to the re-read column's; any mismatch -> no heading kept on this sheet (I1).
  const given = Array.isArray(choice.columns) ? choice.columns : [];
  const matches = given.length === sheet.columns.length && given.every((tick, c) => Boolean(tick)
    && tick.row === sheet.headingRow && tick.heading === sheet.columns[c].heading);
  const ticks = matches ? given : [];
  sheet.columns.forEach((column, c) => {
    const tick = ticks[c];
    const kept = !hideMore && Boolean(tick) && tick.keepName === true && column.heading.trim() !== '';
    const name = uniqueName(kept ? column.heading : 'Column ' + (c + 1), used, Infinity);
    grid[0].push(name);
    const filled = byColumn[c];
    const empties = sheet.rowsFound === 0 ? 0 : Math.round(rows * (sheet.rowsFound - filled.length) / sheet.rowsFound);
    const order = shuffle(random, Array.from({length: rows}, (_, r) => r)).slice(empties).sort((a, b) => a - b);
    const made = madeUpValues(random, column, filled, order.length, name, hideMore, today, date1904);
    made.values.forEach((value, k) => {
      grid[order[k] + 1][c] = value;
      if (column.type === 'date') dateCells.push([order[k] + 1, c]);
    });
    about.push(['Column', name, column.type, made.rule]);
  });
  const top = sheet.headingRow - 1;
  const left = Math.max(sheet.firstColumn - 1, 0);
  const written = sheet.columns.length === 0 ? XLSX.utils.aoa_to_sheet([])
    : XLSX.utils.aoa_to_sheet(grid, {origin: {r: top, c: left}});
  for (const [r, c] of dateCells) written[XLSX.utils.encode_cell({r: top + r, c: left + c})].z = DATE_FORMAT;
  if (sheet.columns.length > 0) {
    written['!ref'] = XLSX.utils.encode_range({s: {r: top, c: left}, e: {r: top + rows, c: left + sheet.columns.length - 1}});
  }
  return {written, about: [['Sheet', outputName, sheet.headingRow, sheet.firstColumn, rows], ...about]};
}

/**
 * The stand-in workbook's bytes: _about first, then each included sheet, made of made-up cells only. Nothing
 * from the source workbook object is copied but the names and headings the user kept.
 */
function makeStandIn(XLSX, workbook, choices, source) {
  const hideMore = Boolean(choices && choices.hideMore);
  const picked = ((choices && choices.sheets) || []).filter(choice => choice && choice.include === true);
  const headingRows = {};
  for (const choice of picked) headingRows[choice.index] = choice.headingRow;
  const all = sheetFacts(XLSX, workbook, headingRows);
  const chosen = new Map(picked.map(choice => [choice.index, choice]));
  const used = new Set([ABOUT]);
  const parts = [];
  for (const facts of all) {
    const choice = chosen.get(facts.sheet.index);
    if (!choice || facts.sheet.state === 'empty') continue;
    const position = parts.length + 1;
    const keep = !hideMore && choice.keepName === true && validSheetName(facts.sheet.name);
    const outputName = uniqueName(keep ? facts.sheet.name : 'Sheet ' + position, used, SHEET_NAME_LENGTH);
    parts.push([outputName, standInSheet(XLSX, facts, choice, outputName, source.random, hideMore, source.today)]);
  }
  const aboutRows = [[MARKER], ['Maker version: ' + VERSION], [ABOUT_LINE], []];
  for (const [, part] of parts) aboutRows.push(...part.about);
  const book = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(book, XLSX.utils.aoa_to_sheet(aboutRows), ABOUT);
  for (const [name, part] of parts) XLSX.utils.book_append_sheet(book, part.written, name);
  book.SSF = {0: 'General'};  // SheetJS keeps one global format table: without this a read file's formats leak in
  return new Uint8Array(XLSX.write(book, {type: 'array', bookType: 'xlsx', compression: true}));
}

/** First 5 rows per data sheet of a stand-in, as text; headings = the output names. _about left out. */
function previewRows(XLSX, standIn) {
  const book = XLSX.read(standIn, Object.assign({}, READ_OPTIONS));
  return book.SheetNames.filter((name, index) => !(index === 0 && name === ABOUT)).map(name => {
    const sheet = book.Sheets[name];
    const range = sheetRange(XLSX, sheet);
    if (range === null) return {name, headings: [], rows: []};
    const textAt = (r, c) => displayText(XLSX, sheet[XLSX.utils.encode_cell({r, c})], false);
    const columns = Array.from({length: range.e.c - range.s.c + 1}, (_, k) => range.s.c + k);
    const rows = [];
    for (let r = range.s.r + 1; r <= Math.min(range.e.r, range.s.r + PREVIEW_ROWS); r++) {
      rows.push(columns.map(c => textAt(r, c)));
    }
    return {name, headings: columns.map(c => textAt(range.s.r, c)), rows};
  });
}

/** A sheet's screen column ticks {row, ticks}: the booleans when made on its described heading row, else none. */
function ticksOnRow(sheet, given) {
  return given && given.row === sheet.headingRow && Array.isArray(given.ticks) ? given.ticks : [];
}

/**
 * The confirm screen's ticks -> makeStandIn's choices. Visible sheet: always in, tick = keep its name. Hidden
 * sheet: tick = in with its name, else left out everywhere. Empty sheet: out. Column tick = keep its heading.
 * Anything the screen does not say -> describe's default. Heading row = the one `sheets` were described at: a new
 * row means describe again. Column ticks belong to one row: screen columnTicks[index] = {row, ticks}; a row other
 * than the sheet's described one, or screen headingRows naming another row -> ticks ignored (defaults). Each choice
 * tick carries its row and heading text; makeStandIn checks both (I1).
 */
function choicesFrom(sheets, screen) {
  const given = screen || {};
  const sheetTicks = given.sheetTicks || {};
  const columnTicks = given.columnTicks || {};
  const headingRows = given.headingRows || {};
  return {
    hideMore: given.hideMore === true,
    sheets: sheets.map(sheet => {
      const tick = typeof sheetTicks[sheet.index] === 'boolean' ? sheetTicks[sheet.index] : sheet.ticked;
      const include = sheet.state === 'visible' || (sheet.state === 'hidden' && tick);
      const screenRow = headingRows[sheet.index];
      const otherRow = screenRow !== undefined && validHeadingRow(screenRow) !== sheet.headingRow;
      const ticks = otherRow ? [] : ticksOnRow(sheet, columnTicks[sheet.index]);
      return {
        index: sheet.index, include, keepName: include && tick,
        headingRow: validHeadingRow(sheet.headingRow),
        columns: sheet.columns.map((column, c) => ({
          keepName: typeof ticks[c] === 'boolean' ? ticks[c] : column.ticked, row: sheet.headingRow, heading: column.heading,
        })),
      };
    }),
  };
}

/** "What the stand-in holds" for one column, as makeStandIn will write it (I1). */
function keptText(column, hideMore) {
  return hideMore ? KEPT_HIDDEN[column.rule] : column.kept;
}

/** Ticks the confirm screen locks: Hide more locks all (names are plain whatever they say); an empty sheet's. */
function tickLocks(sheet, hideMore) {
  return {sheet: hideMore || sheet.state === 'empty', columns: hideMore};
}

/** A sheet card's notes: its state, then under Hide more what it becomes. included = choicesFrom's include. */
function sheetNotes(sheet, included, hideMore) {
  if (sheet.state === 'empty') return [SCREEN.sheetEmpty];
  const notes = [sheet.state === 'hidden' ? SCREEN.sheetHidden : SCREEN.sheetVisible];
  if (hideMore) notes.push(included ? SCREEN.hideMoreIn : SCREEN.hideMoreOut);
  return notes;
}

if (typeof module !== 'undefined') {
  module.exports = {
    VERSION, MARKER, MAX_FILE_BYTES, ROW_CAP, HIDE_MORE_ROWS, MESSAGES, KEPT, KEPT_HIDDEN, SCREEN,
    keptText, tickLocks, sheetNotes,
    checkPick, readWorkbook, describe, valueKey, makeStandIn, previewRows, roundOutward, choicesFrom,
  };
}

// --- The page: browser only, never at load without a document. Screen state reaches makeStandIn only through
// choicesFrom (I3). Text from the file reaches the page by textContent only; classes, never inline styles; no logging:
// any exception shows P5 and nothing else (M1).
if (typeof document !== 'undefined' && typeof XLSX !== 'undefined') {
  const WORKBOOK_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
  const byId = id => document.getElementById(id);
  const ui = {
    message: byId('message'), start: byId('screen-start'), picker: byId('picker'), confirm: byId('screen-confirm'),
    hideMore: byId('hide-more'), sheets: byId('sheets'), make: byId('make'), confirmBack: byId('confirm-back'),
    previewScreen: byId('screen-preview'), preview: byId('preview'), download: byId('download'), back: byId('back'),
    next: byId('screen-next'),
  };
  let state = null;  // {workbook, sheets: describe's output, screen: what choicesFrom reads}
  let blobUrl = null;
  const REVOKE_DELAY_MS = 60000;

  const element = (tag, className, text) => {
    const made = document.createElement(tag);
    if (className) made.className = className;
    if (text !== undefined) made.textContent = String(text);
    return made;
  };
  const say = text => {
    ui.message.textContent = text;
    ui.message.hidden = text === '';
  };
  const show = screen => {
    for (const each of [ui.start, ui.confirm, ui.previewScreen, ui.next]) each.hidden = each !== screen;
  };
  const dropDownload = () => {
    const dropped = blobUrl;  // a download already started may still be reading it: revoke later (M10)
    if (dropped !== null) setTimeout(() => URL.revokeObjectURL(dropped), REVOKE_DELAY_MS);
    blobUrl = null;
    ui.download.removeAttribute('href');
  };
  const backToStart = text => {
    state = null;
    dropDownload();
    ui.sheets.replaceChildren();
    ui.preview.replaceChildren();
    ui.picker.value = '';
    show(ui.start);
    say(text);
  };
  const fail = () => backToStart(MESSAGES.P5);
  const guarded = handler => event => {
    try {
      handler(event);
    } catch (error) {
      fail();
    }
  };

  const today = () => {
    const now = new Date();
    return {year: now.getFullYear(), month: now.getMonth() + 1, day: now.getDate()};
  };
  const randomSource = () => {
    const words = new Uint32Array(256);
    let next = words.length;
    return () => {
      if (next === words.length) {
        crypto.getRandomValues(words);
        next = 0;
      }
      return words[next++] / 4294967296;
    };
  };
  const count = n => Number(n).toLocaleString('en-GB');

  // --- Pick ---
  const refuse = key => backToStart(key === 'P3' ? MESSAGES.P3(MAX_FILE_BYTES / (1024 * 1024)) : MESSAGES[key]);
  const pick = async () => {
    say('');
    const file = ui.picker.files && ui.picker.files[0];
    if (!file) return;
    const early = checkPick(file.name, file.size, null);  // extension and size before reading any bytes
    if (early !== null) return refuse(early);
    const bytes = new Uint8Array(await file.arrayBuffer());
    if (ui.picker.files[0] !== file) return;  // a newer pick (or Pick another file) overtook this one: it wins (M5)
    const late = checkPick(file.name, file.size, bytes);
    if (late !== null) return refuse(late);
    const read = readWorkbook(XLSX, bytes);
    if (!read.ok) return refuse(read.message);
    const screen = {hideMore: false, sheetTicks: {}, columnTicks: {}, headingRows: {}};
    state = {workbook: read.workbook, screen, sheets: describe(XLSX, read.workbook, screen.headingRows)};
    ui.hideMore.checked = false;
    renderConfirm();
    show(ui.confirm);
  };

  // --- Confirm ---
  const sheetOf = index => state.sheets.find(sheet => sheet.index === index);
  const sheetTicked = sheet => {
    const tick = state.screen.sheetTicks[sheet.index];
    return typeof tick === 'boolean' ? tick : sheet.ticked;
  };
  const columnTicksOf = sheet => {
    const given = ticksOnRow(sheet, state.screen.columnTicks[sheet.index]);
    return sheet.columns.map((column, c) => (typeof given[c] === 'boolean' ? given[c] : column.ticked));
  };
  const checkbox = (className, data, checked) => {
    const box = element('input', className);
    box.type = 'checkbox';
    Object.assign(box.dataset, data);
    box.checked = checked;
    return box;
  };
  const scrolling = table => {
    const wrap = element('div', 'scroll');
    wrap.append(table);
    return wrap;
  };

  const headingGrid = sheet => {
    const body = element('tbody');
    sheet.firstRows.forEach((cells, r) => {
      const chosen = r + 1 === sheet.headingRow;
      const row = element('tr', 'grid-row heading-row' + (chosen ? ' chosen' : ''));
      row.dataset.sheet = String(sheet.index);
      row.dataset.row = String(r + 1);
      row.tabIndex = 0;
      row.append(element('th', 'quiet', SCREEN.rowNumber + ' ' + (r + 1)));
      for (const text of cells) row.append(element('td', '', text));
      body.append(row);
    });
    const table = element('table', 'grid');
    table.append(body);
    return scrolling(table);
  };

  const columnTable = sheet => {
    const head = element('tr');
    for (const text of SCREEN.columnHeads) head.append(element('th', '', text));
    const thead = element('thead');
    thead.append(head);
    const body = element('tbody');
    const ticks = columnTicksOf(sheet);
    sheet.columns.forEach((column, c) => {
      const tickCell = element('td');
      const box = checkbox('column-tick', {sheet: String(sheet.index), column: String(c)}, ticks[c]);
      box.ariaLabel = SCREEN.columnTickName(c + 1, column.heading || SCREEN.noHeading);
      box.disabled = tickLocks(sheet, state.screen.hideMore).columns;
      tickCell.append(box);
      const row = element('tr');
      row.append(tickCell, element('td', column.heading === '' ? 'quiet' : '', column.heading || SCREEN.noHeading),
        element('td', '', SCREEN.types[column.type] || SCREEN.types.text), element('td', '', count(column.distinct)),
        element('td', '', keptText(column, state.screen.hideMore)));
      body.append(row);
    });
    const table = element('table', 'columns');
    table.append(thead, body);
    return scrolling(table);
  };

  const sheetCard = sheet => {
    const card = element('div', 'card sheet');
    const empty = sheet.state === 'empty';
    const tick = checkbox('sheet-tick', {sheet: String(sheet.index)}, !empty && sheetTicked(sheet));
    tick.disabled = tickLocks(sheet, state.screen.hideMore).sheet;
    const name = element('label', 'sheet-name');
    name.append(tick, element('strong', '', sheet.name));
    const included = sheet.state === 'visible' || (sheet.state === 'hidden' && sheetTicked(sheet));
    card.append(name, ...sheetNotes(sheet, included, state.screen.hideMore).map(note => element('p', 'quiet', note)));
    if (empty) return card;
    card.append(element('p', '', SCREEN.pickHeading), headingGrid(sheet));
    if (sheet.columns.length === 0) card.append(element('p', '', SCREEN.noColumns));
    else card.append(element('p', 'quiet', SCREEN.columnHint), columnTable(sheet));
    card.append(element('p', '', SCREEN.rows(count(sheet.rowsFound), count(rowsToWrite(sheet, state.screen.hideMore)))));
    return card;
  };

  const renderConfirm = () => ui.sheets.replaceChildren(...state.sheets.map(sheetCard));

  const chooseHeadingRow = (index, row) => {
    const sheet = sheetOf(index);
    if (!sheet || sheet.headingRow === row) return;
    state.screen.headingRows[index] = row;
    delete state.screen.columnTicks[index];  // ticks belong to the row they were made on (I1): defaults again
    state.sheets = describe(XLSX, state.workbook, state.screen.headingRows);
    renderConfirm();
    const again = ui.sheets.querySelector('.heading-row[data-sheet="' + index + '"][data-row="' + row + '"]');
    if (again) again.focus();
  };
  const headingRowEvent = event => {
    const row = event.target.closest('.heading-row');
    if (row) chooseHeadingRow(Number(row.dataset.sheet), Number(row.dataset.row));
  };

  const tickChanged = event => {
    const box = event.target;
    const index = Number(box.dataset.sheet);
    if (box.classList.contains('sheet-tick')) {
      state.screen.sheetTicks[index] = box.checked;
    } else if (box.classList.contains('column-tick')) {
      const sheet = sheetOf(index);
      const ticks = columnTicksOf(sheet);
      ticks[Number(box.dataset.column)] = box.checked;
      state.screen.columnTicks[index] = {row: sheet.headingRow, ticks};  // ticks stand for this row only (M1)
    }
  };

  // --- Preview and download ---
  const previewTable = sheet => {
    const part = element('div', 'preview-sheet');
    part.append(element('h3', '', sheet.name));
    if (sheet.headings.length === 0) {
      part.append(element('p', 'quiet', SCREEN.previewNoColumns));
      return part;
    }
    const head = element('tr');
    for (const text of sheet.headings) head.append(element('th', '', text));
    const thead = element('thead');
    thead.append(head);
    const body = element('tbody');
    for (const cells of sheet.rows) {
      const row = element('tr');
      for (const text of cells) row.append(element('td', '', text));
      body.append(row);
    }
    const table = element('table', 'grid');
    table.append(thead, body);
    part.append(scrolling(table));
    return part;
  };

  const make = () => {
    const choices = choicesFrom(state.sheets, state.screen);
    const bytes = makeStandIn(XLSX, state.workbook, choices, {random: randomSource(), today: today()});
    const sheets = previewRows(XLSX, bytes);
    ui.preview.replaceChildren(...(sheets.length === 0 ? [element('p', 'quiet', SCREEN.previewEmpty)]
      : sheets.map(previewTable)));
    dropDownload();
    blobUrl = URL.createObjectURL(new Blob([bytes], {type: WORKBOOK_TYPE}));
    ui.download.href = blobUrl;
    show(ui.previewScreen);
  };

  const downloaded = event => {
    if (blobUrl === null) {
      event.preventDefault();
      return;
    }
    ui.next.hidden = false;
  };

  // --- Start ---
  const start = () => {
    byId('warning-start').textContent = MESSAGES.W1_START;
    byId('warning-preview').textContent = MESSAGES.W1;
    byId('hide-more-help').textContent = SCREEN.hideMoreHelp;
    byId('next').textContent = MESSAGES.N1;
    show(ui.start);
    if (location.protocol !== 'file:') {
      say(MESSAGES.P1);
      return;  // the picker stays off, as the shell has it
    }
    ui.picker.disabled = false;  // only once the script has run on a file: page (M4)
    ui.picker.addEventListener('change', () => {
      pick().catch(fail);
    });
    ui.hideMore.addEventListener('change', guarded(() => {
      state.screen.hideMore = ui.hideMore.checked;
      renderConfirm();
    }));
    ui.sheets.addEventListener('change', guarded(tickChanged));
    ui.sheets.addEventListener('click', guarded(headingRowEvent));
    ui.sheets.addEventListener('keydown', guarded(event => {
      if ((event.key !== 'Enter' && event.key !== ' ') || !event.target.closest('.heading-row')) return;
      event.preventDefault();
      headingRowEvent(event);
    }));
    ui.make.addEventListener('click', guarded(make));
    ui.confirmBack.addEventListener('click', guarded(() => backToStart('')));
    ui.download.addEventListener('click', guarded(downloaded));
    ui.download.addEventListener('keydown', guarded(event => {
      if (event.key !== ' ') return;  // Enter already follows the link; role=button promises Space too (M9)
      event.preventDefault();
      ui.download.click();
    }));
    ui.back.addEventListener('click', guarded(() => {
      dropDownload();
      show(ui.confirm);
    }));
  };

  const pageAddress = document.URL.split('#')[0];
  window.addEventListener('error', event => {
    if (event.filename && event.filename.split('#')[0] !== pageAddress) return;  // not the page's own code (M6)
    event.preventDefault();
    fail();
  });
  window.addEventListener('unhandledrejection', event => {
    event.preventDefault();
    fail();
  });
  guarded(start)();
}
