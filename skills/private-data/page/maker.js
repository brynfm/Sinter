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

function hasFilledCell(XLSX, sheet) {
  return Object.keys(sheet).some(key => key.charAt(0) !== '!' && cellKind(XLSX, sheet[key]) !== null);
}

function cellText(XLSX, cell) {
  if (!cell || cell.v === undefined || cell.v === null) return '';
  if (cell.t === 's') return String(cell.v);
  try {
    return String(XLSX.utils.format_cell(cell));
  } catch (error) {
    return String(cell.v);
  }
}

function headingStartsTicked(kind, heading) {
  const trimmed = heading.trim();
  if (trimmed === '' || kind === 'number' || kind === 'date') return false;
  if (/^[-+]?[\d.,\s]*\d[\d.,\s]*%?$/.test(trimmed)) return false;  // digits stored as text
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

function firstRowsOf(XLSX, sheet, range) {
  const rows = [];
  const lastRow = Math.min(range.e.r, FIRST_ROWS - 1);
  for (let r = 0; r <= lastRow; r++) {
    const row = [];
    for (let c = 0; c <= range.e.c; c++) row.push(cellText(XLSX, sheet[XLSX.utils.encode_cell({r, c})]));
    rows.push(row);
  }
  return rows;
}

function describeColumns(XLSX, sheet, range, headingRow) {
  const r = headingRow - 1;  // 0-based
  if (r < range.s.r || r > range.e.r) return {columns: [], firstColumn: 0, rowsFound: 0};
  const headingKinds = [];
  let first = -1;
  let last = -1;
  for (let c = range.s.c; c <= range.e.c; c++) {
    const cell = sheet[XLSX.utils.encode_cell({r, c})];
    const kind = cellKind(XLSX, cell);
    const blank = kind === null || (kind === 'text' && String(cell.v).trim() === '');
    headingKinds[c] = blank ? null : kind;
    if (!blank) {
      if (first < 0) first = c;
      last = c;
    }
  }
  if (first < 0) return {columns: [], firstColumn: 0, rowsFound: 0};
  // Rows: below the heading to the last row with a filled cell in the heading columns.
  let lastRow = r;
  for (let row = range.e.r; row > r && lastRow === r; row--) {
    for (let c = first; c <= last; c++) {
      if (cellKind(XLSX, sheet[XLSX.utils.encode_cell({r: row, c})]) !== null) {
        lastRow = row;
        break;
      }
    }
  }
  const columns = [];
  for (let c = first; c <= last; c++) {
    const headingCell = sheet[XLSX.utils.encode_cell({r, c})];
    const heading = headingKinds[c] === null ? '' : cellText(XLSX, headingCell);
    const counts = {};
    const values = new Set();
    for (let row = r + 1; row <= lastRow; row++) {
      const cell = sheet[XLSX.utils.encode_cell({r: row, c})];
      const kind = cellKind(XLSX, cell);
      if (kind === null) continue;
      counts[kind] = (counts[kind] || 0) + 1;
      values.add(cell.t + ':' + String(cell.v));
    }
    const type = columnType(counts);
    const rule = ruleFor(type, values.size);
    columns.push({
      position: c - first + 1, heading, ticked: headingStartsTicked(headingKinds[c], heading), type,
      distinct: values.size, rule, kept: KEPT[rule],
    });
  }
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
  return workbook.SheetNames.map((name, index) => {
    const sheet = workbook.Sheets[name] || {};
    const headingRow = validHeadingRow(chosen[index]);
    const range = sheetRange(XLSX, sheet);
    const hidden = Boolean(states[index] && states[index].Hidden);
    const empty = range === null || !hasFilledCell(XLSX, sheet);
    const state = empty ? 'empty' : hidden ? 'hidden' : 'visible';
    const facts = empty ? {columns: [], firstColumn: 0, rowsFound: 0} : describeColumns(XLSX, sheet, range, headingRow);
    return {
      index, name, state, ticked: state === 'visible', headingRow,
      firstRows: empty ? [] : firstRowsOf(XLSX, sheet, range),
      rowsFound: facts.rowsFound, rowsWritten: Math.min(facts.rowsFound, ROW_CAP), firstColumn: facts.firstColumn,
      columns: facts.columns,
    };
  });
}

if (typeof module !== 'undefined') {
  module.exports = {
    VERSION, MARKER, MAX_FILE_BYTES, ROW_CAP, HIDE_MORE_ROWS, MESSAGES, KEPT,
    checkPick, readWorkbook, describe,
  };
}
