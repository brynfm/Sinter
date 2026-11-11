'use strict';
// Stand-in maker, pure parts. Reads a workbook in the browser and describes what a made-up stand-in keeps.
// No DOM at load; SheetJS (`XLSX`) is passed in. Own-code bans: see the plan's Global Constraints.

const VERSION = '1.0.0';
const MARKER = 'stand-in-maker format 1';
const MAX_FILE_BYTES = 50 * 1024 * 1024;  // provisional: measured in the real-browser step
const ROW_CAP = 1000;  // rows written per sheet
const HIDE_MORE_ROWS = 500;  // rows per sheet under "Hide more"
const FIRST_ROWS = 10;  // rows shown in the heading-row grid
const LONG_HEADING = 40;  // a heading over this many characters starts unticked

// Wording as drafted in the spec; the page task humanizes it. None quotes a cell; P5 shows no exception text.
const MESSAGES = {
  P1: 'Download this page and open it from your computer. It only reads files when opened from your own disk.',
  P2: 'This page reads Excel workbooks (.xlsx, .xlsm). Open your file in Excel, save it as .xlsx, then pick that.',
  P3: megabytes => 'This file is too big for the page (limit ' + megabytes + ' MB). '
    + 'Data this size suits Power BI or a database; ask in chat for the options.',
  P4: 'This workbook is protected. Save an unprotected copy first, then pick that.',
  P5: 'The page could not read this file. Nothing was sent anywhere. Open it in Excel, save a fresh copy as .xlsx, '
    + 'and try again.',
  W1: 'Names can still give things away. Look at what is ticked, and read the stand-in before you upload it.',
  N1: 'Open stand-in.xlsx in Excel. Read the _about sheet. If it looks safe, upload stand-in.xlsx to Claude. '
    + 'Never upload your real file, and never upload a workbook after real data went into it.',
};

// What each rule keeps, in words for the confirm screen. No value from the file.
const KEPT = {
  'labels': 'Made-up labels, one for each different value',
  'small-numbers': 'Whole numbers from 1 up, one for each different value',
  'range-numbers': 'Random numbers between rounded-out limits',
  'dates': 'Random days within the same months, in the same order when sorted',
  'true-false': 'Random true or false',
};

const PICK_EXTENSIONS = ['.xlsx', '.xlsm'];
const ZIP_HEAD = [0x50, 0x4b, 0x03, 0x04];
const PROTECTED_HEAD = [0xd0, 0xcf, 0x11, 0xe0];  // compound file: password- or rights-protected workbook
const READ_OPTIONS = {type: 'array', cellDates: false, cellNF: true};  // cellNF keeps `.z` for SSF.is_date
const SMALL_NUMBERS = 20;  // at most this many different numbers -> whole numbers 1..n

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
  return {ok: true, workbook};
}

// --- describe ------------------------------------------------------------------------------------------------

/** 'text' | 'number' | 'date' | 'boolean', or null when the cell counts as empty (none, blank, error). */
function cellKind(XLSX, cell) {
  if (!cell || cell.t === 'z' || cell.t === 'e' || cell.v === undefined || cell.v === null) return null;
  if (cell.t === 's') return cell.v === '' ? null : 'text';
  if (cell.t === 'n') return typeof cell.z === 'string' && XLSX.SSF.is_date(cell.z) ? 'date' : 'number';
  if (cell.t === 'd') return 'date';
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
  if (trimmed === '' || kind === 'number' || kind === 'date') return false;
  if (DIGITS.test(trimmed) || NUMERIC_DATE.test(trimmed) || MONTH_DATE.test(trimmed)) return false;
  return !trimmed.includes('@') && trimmed.length <= LONG_HEADING;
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
  return {columns, firstColumn: first + 1, rowsFound: lastRow - r};
}

/**
 * Facts for the confirm screen, per sheet. headingRows: {sheet index (0-based): heading row (1-based)}.
 * Data-row values appear only in firstRows (shown locally); the rest is headings, names and counts.
 * Extra field beyond the plan's interface: firstColumn = 1-based column of the first heading, 0 when none.
 */
function describe(XLSX, workbook, headingRows) {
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
    const facts = empty ? {columns: [], firstColumn: 0, rowsFound: 0}
      : describeColumns(XLSX, cells, range, headingRow, date1904);
    return {
      index, name, state, ticked: state === 'visible', headingRow,
      firstRows: empty ? [] : firstRowsOf(XLSX, cells, date1904),
      rowsFound: facts.rowsFound, rowsWritten: Math.min(facts.rowsFound, ROW_CAP), firstColumn: facts.firstColumn,
      columns: facts.columns,
    };
  });
}

if (typeof module !== 'undefined') {
  module.exports = {
    VERSION, MARKER, MAX_FILE_BYTES, ROW_CAP, HIDE_MORE_ROWS, MESSAGES, KEPT,
    checkPick, readWorkbook, describe, valueKey,
  };
}
