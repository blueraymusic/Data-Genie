import { chartNumber } from './resultData';

export const REPORT_CHART_MAX_ROWS = 30;
export const REPORT_CHART_MAX_INPUT = 24000;
const MAX_COLUMNS = 64;

function hasHeaderTab(text) {
  let quoted = false;
  let cellStart = true;
  for (let i = 0; i < text.length; i++) {
    const char = text[i];
    if (quoted) {
      if (char === '"' && text[i + 1] === '"') i++;
      else if (char === '"') quoted = false;
      continue;
    }
    if (char === '\t') return true;
    if (char === '\r' || char === '\n') break;
    if (cellStart && char === '"') quoted = true;
    cellStart = char === ',';
  }
  return false;
}

function csvRecords(text) {
  const records = [];
  let record = [];
  let cell = '';
  let quoted = false;
  let closedQuote = false;

  function finishCell() {
    record.push(cell);
    cell = '';
    closedQuote = false;
  }

  for (let i = 0; i < text.length; i++) {
    const char = text[i];
    if (quoted) {
      if (char === '"' && text[i + 1] === '"') {
        cell += char;
        i++;
      } else if (char === '"') {
        quoted = false;
        closedQuote = true;
      } else cell += char;
    } else if (char === ',') {
      finishCell();
    } else if (char === '\r' || char === '\n') {
      if (char === '\r' && text[i + 1] === '\n') i++;
      finishCell();
      records.push(record);
      record = [];
    } else if (closedQuote || (char === '"' && cell)) {
      throw new Error('Check the quotation marks in the CSV data.');
    } else if (char === '"') {
      quoted = true;
    } else cell += char;
  }

  if (quoted) throw new Error('Check the quotation marks in the CSV data.');
  if (record.length || cell || closedQuote) {
    finishCell();
    records.push(record);
  }
  return records;
}

function tsvRecords(text) {
  const lines = text.split(/\r\n|\r|\n/u);
  if (lines.at(-1) === '') lines.pop();
  return lines.map((line) => line.split('\t'));
}

export function parseReportChartData(input) {
  const text = input.replace(/^\uFEFF/u, '');
  if (text.length > REPORT_CHART_MAX_INPUT)
    throw new Error(`Use ${REPORT_CHART_MAX_INPUT.toLocaleString()} characters or fewer.`);
  if (!text.trim()) throw new Error('Paste a header row and at least one data row.');

  const [header, ...rows] = hasHeaderTab(text) ? tsvRecords(text) : csvRecords(text);
  const columns = header.map((name) => name.trim());
  if (columns.length < 2 || columns.length > MAX_COLUMNS)
    throw new Error(`Use between 2 and ${MAX_COLUMNS} columns.`);
  if (columns.some((name) => !name)) throw new Error('Give each column a name in the header row.');
  if (!rows.length) throw new Error('Paste at least one data row after the headers.');
  if (rows.length > REPORT_CHART_MAX_ROWS)
    throw new Error(`Use ${REPORT_CHART_MAX_ROWS} data rows or fewer.`);
  for (const [index, row] of rows.entries()) {
    if (row.every((cell) => !cell.trim())) throw new Error(`Data row ${index + 1} is empty.`);
    if (row.length !== columns.length)
      throw new Error(
        `Data row ${index + 1} has ${row.length} columns. Expected ${columns.length}.`,
      );
  }
  return { columns, rows };
}

export function reportChartPoints(data, labelColumn, valueColumn) {
  if (
    labelColumn === valueColumn ||
    ![labelColumn, valueColumn].every(
      (index) => Number.isInteger(index) && index >= 0 && index < data.columns.length,
    )
  )
    throw new Error('Choose different columns for the labels and values.');

  return data.rows.map((row, index) => {
    const label = row[labelColumn].trim();
    if (!label || Array.from(label).length > 80)
      throw new Error(`Give data row ${index + 1} a label of 1 to 80 characters.`);

    let numeric = row[valueColumn].trim();
    // Result exports prefix formula-like strings, including signed decimal strings.
    if (/^'\s*[+-]/u.test(numeric)) numeric = numeric.slice(1).trimStart();
    numeric = numeric.replace(/^([+-]?)\.(?=\d)/u, (_, sign) => sign + '0.');
    const value = chartNumber(numeric);
    if (value === null)
      throw new Error(
        `Use a number between −9,007,199,254,740,991 and 9,007,199,254,740,991 in data row ${index + 1}.`,
      );
    return { label, value };
  });
}
