import { expect, it } from 'vitest';
import {
  parseReportChartData,
  reportChartPoints,
  REPORT_CHART_MAX_INPUT,
  REPORT_CHART_MAX_ROWS,
} from './lib/reportChartData';
import { exportRows } from './lib/resultData';

it('reads copied result TSV by column position and restores signed numeric strings', () => {
  const pasted = exportRows(
    [
      { month: 'Jan, Feb', description: '', amount: '-12.50' },
      { month: 'Mar', description: 'note', amount: '+18.125' },
    ],
    'tsv',
  );
  const result = parseReportChartData(pasted + '\r\n');
  expect(result.columns).toEqual(['month', 'description', 'amount']);
  expect(reportChartPoints(result, 0, 2)).toEqual([
    { label: 'Jan, Feb', value: -12.5 },
    { label: 'Mar', value: 18.125 },
  ]);
});

it('reads CSV BOM, doubled quotes, embedded separators and newlines', () => {
  const result = parseReportChartData(
    '\uFEFF"Region\tname","Value","Notes"\r\n"North, ""HQ""","0.75","First\r\nrow"\r\n"South",".5",""',
  );
  expect(result).toEqual({
    columns: ['Region\tname', 'Value', 'Notes'],
    rows: [
      ['North, "HQ"', '0.75', 'First\r\nrow'],
      ['South', '.5', ''],
    ],
  });
  expect(reportChartPoints(result, 0, 1)).toEqual([
    { label: 'North, "HQ"', value: 0.75 },
    { label: 'South', value: 0.5 },
  ]);
});

it.each([
  ['', /Paste a header row/],
  ['Label', /columns/],
  ['Label,', /Give each column a name/],
  ['Label,Value\n', /at least one data row/],
  ['Label\tValue\nJanuary\nFebruary\t1', /row 1 has 1 columns/],
  ['Label,Value\nJanuary,1\n,', /row 2 is empty/],
  ['Label,Value\nJanuary,1\n\n', /row 2 is empty/],
  ['Label,Value\n"January,1', /quotation marks/],
  ['Label,Value\n"January"extra,1', /quotation marks/],
  ['Label,Value\nJa"nuary,1', /quotation marks/],
  ['Label,Value\n' + 'January,1\n'.repeat(REPORT_CHART_MAX_ROWS + 1), /30 data rows/],
  ['x'.repeat(REPORT_CHART_MAX_INPUT + 1), /characters or fewer/],
])('rejects an invalid table', (pasted, message) => {
  expect(() => parseReportChartData(pasted)).toThrow(message);
});

it('validates every selected point without skipping incomplete or unsupported rows', () => {
  const parsePoints = (text) => reportChartPoints(parseReportChartData(text), 0, 1);
  expect(() => parsePoints('Label,Value\n,1')).toThrow('data row 1 a label');
  expect(() => parsePoints(`Label,Value\n${'x'.repeat(81)},1`)).toThrow('1 to 80 characters');
  expect(() => parsePoints('Label,Value\nFirst,1\nSecond,')).toThrow('data row 2');
  for (const numeric of ['NaN', 'Infinity', '9007199254740992', '1e-500', "'=2+2", '0x10']) {
    expect(() => parsePoints(`Label,Value\nJan,${numeric}`)).toThrow('data row 1');
  }
  expect(parsePoints(`Label,Value\n${'😀'.repeat(80)},9007199254740991`)).toEqual([
    { label: '😀'.repeat(80), value: Number.MAX_SAFE_INTEGER },
  ]);
  const valid = parseReportChartData('Label,Value\nJan,-.5');
  expect(() => reportChartPoints(valid, 0, 0)).toThrow('Choose different columns');
  expect(() => reportChartPoints(valid, 1, 2)).toThrow('Choose different columns');
  expect(reportChartPoints(valid, 0, 1)).toEqual([{ label: 'Jan', value: -0.5 }]);
});
