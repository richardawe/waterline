// Tests for fee-tracker/logic.js. Run with: node --test backend/tests/js/
// (backend/tests/test_fee_tracker.py runs them from pytest, so CI covers them.)
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { deflateRawSync } from 'node:zlib';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const L = require(path.resolve(here, '../../../fee-tracker/logic.js'));

const TODAY = '2026-12-12';

function baseState(overrides = {}) {
  const classes = [
    { id: 'c1', name: 'Primary 1', fee: 10000000 }, // ₦100,000
    { id: 'c2', name: 'JSS 1', fee: 15000000 },     // ₦150,000
  ];
  return {
    school: { name: 'Bright Future School', termId: 't1', termLabel: 'First Term 2026/27', dueDate: '2026-10-01',
      siblingDiscountPercent: 10, bank: { bankName: 'GTBank', accountName: 'Bright Future School', accountNumber: '0123456789' } },
    classes,
    levies: [
      { id: 'l1', name: 'PTA levy', amount: 500000, group: 'all', optional: false },
      { id: 'l2', name: 'Lesson', amount: 2000000, group: 'JSS', optional: false },
      { id: 'l3', name: 'Bus', amount: 3000000, group: 'all', optional: true },
    ],
    students: [],
    payments: [],
    ...overrides,
  };
}

test('parseAmount reads naira strings into kobo and refuses junk', () => {
  assert.equal(L.parseAmount('₦150,000'), 15000000);
  assert.equal(L.parseAmount('N 95,000.50'), 9500050);
  assert.equal(L.parseAmount('NGN2000'), 200000);
  assert.equal(L.parseAmount(1500), 150000);
  assert.equal(L.parseAmount(''), null);
  assert.equal(L.parseAmount('  '), null);
  assert.ok(Number.isNaN(L.parseAmount('abc')));
  assert.ok(Number.isNaN(L.parseAmount('-500')));
  assert.ok(Number.isNaN(L.parseAmount('1.234')));
});

test('formatNaira and plainAmount', () => {
  assert.equal(L.formatNaira(15000000), '₦150,000');
  assert.equal(L.formatNaira(9500050), '₦95,000.50');
  assert.equal(L.formatNaira(-250000), '-₦2,500');
  assert.equal(L.formatNaira(100, { always2dp: true }), '₦1.00');
  assert.equal(L.plainAmount(9500050), '95000.50');
  assert.equal(L.plainAmount(15000000), '150000');
});

test('amountInWords uses British English', () => {
  assert.equal(L.amountInWords(15000000), 'One hundred and fifty thousand naira only');
  assert.equal(L.amountInWords(105000), 'One thousand and fifty naira only');
  assert.equal(L.amountInWords(125000), 'One thousand, two hundred and fifty naira only');
  assert.equal(L.amountInWords(2500050), 'Twenty-five thousand naira, fifty kobo only');
  assert.equal(L.amountInWords(0), 'Zero naira only');
});

test('normalisePhone handles common Nigerian formats', () => {
  assert.equal(L.normalisePhone('08031234567'), '2348031234567');
  assert.equal(L.normalisePhone('+234 803 123 4567'), '2348031234567');
  assert.equal(L.normalisePhone('2348031234567'), '2348031234567');
  assert.equal(L.normalisePhone('8031234567'), '2348031234567'); // Excel dropped the 0
  assert.equal(L.normalisePhone('+2340803 123 4567'), '2348031234567');
  assert.equal(L.normalisePhone('+44 7700 900123'), '447700900123');
  assert.equal(L.normalisePhone('12345'), '');
  assert.equal(L.normalisePhone(''), '');
  assert.equal(L.displayPhone('2348031234567'), '0803 123 4567');
});

test('class names match loosely and fall into groups', () => {
  assert.equal(L.classKey('JSS1'), L.classKey('Jss 1'));
  assert.equal(L.classKey('J.S.S. 1'), 'jss1');
  assert.equal(L.classKey('SS 2'), 'sss2');
  assert.equal(L.classKey('Pry 3'), 'primary3');
  assert.equal(L.classGroup('Nursery 2'), 'Nursery');
  assert.equal(L.classGroup('Creche'), 'Nursery');
  assert.equal(L.classGroup('Primary 6'), 'Primary');
  assert.equal(L.classGroup('JS 3'), 'JSS');
  assert.equal(L.classGroup('SSS 1'), 'SSS');
  assert.equal(L.classGroup('Adult class'), 'Other');
  assert.equal(L.defaultClasses().length, 15);
});

test('parseDate accepts ISO, DD/MM/YYYY and Excel serials', () => {
  assert.equal(L.parseDate('2026-01-15'), '2026-01-15');
  assert.equal(L.parseDate('15/01/2026'), '2026-01-15');
  assert.equal(L.parseDate('5-1-2026'), '2026-01-05');
  assert.equal(L.parseDate('46037'), '2026-01-15');
  assert.equal(L.parseDate('31/13/2026'), '');
  assert.equal(L.parseDate(''), '');
});

test('computeAll: fees, levies, discounts, arrears, payments and statuses', () => {
  const st = baseState({
    students: [
      { id: 's1', name: 'Ada Obi', className: 'Primary 1', parentPhone: '08031111111', arrears: 0 },                          // unpaid
      { id: 's2', name: 'Tunde Obi', className: 'JSS 1', parentPhone: '0803 111 1111', arrears: 0, optionalLevyIds: ['l3'] }, // sibling of s1
      { id: 's3', name: 'Musa Bello', className: 'jss1', parentPhone: '08052222222', arrears: 5000000, discount: 1000000 },   // arrears + discount
      { id: 's4', name: 'Grace Eze', className: 'Primary 1', parentPhone: '08063333333' },
      { id: 's5', name: 'Old Student', className: 'Primary 1', archived: true },
    ],
    payments: [
      { id: 'p1', studentId: 's3', amount: 3000000, date: '2026-09-20', termId: 't1', method: 'cash' },
      { id: 'p2', studentId: 's4', amount: 10500000, date: '2026-09-10', termId: 't1', method: 'transfer' },
      { id: 'p3', studentId: 's1', amount: 9999999, date: '2026-05-01', termId: 'old-term', method: 'cash' }, // other term: ignored
    ],
  });
  const c = L.computeAll(st, TODAY);
  const s1 = c.rows.s1, s2 = c.rows.s2, s3 = c.rows.s3, s4 = c.rows.s4;

  // s2 (JSS 1, ₦150k) is the dearest child in the Obi family, so s1 gets 10% off tuition.
  assert.equal(s2.siblingDiscount, 0);
  assert.equal(s1.siblingDiscount, 1000000);
  assert.equal(s1.termFees, 10000000 + 500000 - 1000000);
  assert.equal(s1.status, 'Unpaid');
  assert.equal(s1.overdue, true); // past the 1 Oct due date

  // s2: tuition + PTA + JSS lesson + opted-in bus
  assert.equal(s2.termFees, 15000000 + 500000 + 2000000 + 3000000);
  assert.deepEqual(s2.levies.map((l) => l.name), ['PTA levy', 'Lesson', 'Bus']);

  // s3: matched "jss1" to "JSS 1"; ₦10k discount; ₦50k arrears; paid ₦30k
  assert.equal(s3.knownClass, true);
  assert.equal(s3.termFees, 15000000 + 500000 + 2000000 - 1000000);
  assert.equal(s3.expected, s3.termFees + 5000000);
  assert.equal(s3.paid, 3000000);
  assert.equal(s3.status, 'Part-paid');
  assert.equal(s3.overdue, true);

  // s4 paid exactly in full
  assert.equal(s4.balance, 0);
  assert.equal(s4.status, 'Paid');
  assert.equal(s4.overdue, false);

  assert.equal(c.rows.s5, undefined, 'archived students are left out');
  assert.equal(c.totals.students, 4);
  assert.equal(c.totals.expected, s1.expected + s2.expected + s3.expected + s4.expected);
  assert.equal(c.totals.collected, 3000000 + 10500000);
  assert.equal(c.totals.outstanding, s1.balance + s2.balance + s3.balance);
  assert.equal(c.totals.defaulters, 3);
  assert.deepEqual(c.totals.counts, { 'Paid': 1, 'Part-paid': 1, 'Unpaid': 2, 'Overdue': 3 });
});

test('before the due date only unpaid arrears make a student overdue', () => {
  const st = baseState({
    school: { ...baseState().school, dueDate: '2027-01-31' },
    students: [
      { id: 'a', name: 'A', className: 'Primary 1', arrears: 0 },
      { id: 'b', name: 'B', className: 'Primary 1', arrears: 2000000 },
      { id: 'c', name: 'C', className: 'Primary 1', arrears: 2000000 },
    ],
    payments: [{ id: 'p', studentId: 'c', amount: 2000000, date: '2026-12-01', termId: 't1' }],
  });
  const c = L.computeAll(st, TODAY);
  assert.equal(c.rows.a.overdue, false);
  assert.equal(c.rows.b.overdue, true);
  assert.equal(c.rows.c.overdue, false, 'arrears cleared, term fees not yet due');
  assert.equal(c.totals.defaulters, 1);
});

test('no sibling discount when the percentage is zero or for an only child', () => {
  const st = baseState({
    school: { ...baseState().school, siblingDiscountPercent: 0 },
    students: [
      { id: 'a', name: 'A', className: 'Primary 1', familyCode: 'OBI' },
      { id: 'b', name: 'B', className: 'Primary 1', familyCode: 'obi' },
    ],
  });
  assert.equal(L.computeAll(st, TODAY).rows.b.siblingDiscount, 0);
  st.school.siblingDiscountPercent = 20;
  const c = L.computeAll(st, TODAY);
  assert.equal(c.rows.a.siblingDiscount + c.rows.b.siblingDiscount, 2000000, 'family code groups siblings, case-insensitive');
});

test('promise to pay: pending, due, broken and kept', () => {
  const promise = { date: '2026-12-10', amount: 2000000, madeOn: '2026-12-01' };
  assert.equal(L.promiseState(promise, [], 5000000, '2026-12-05'), 'pending');
  assert.equal(L.promiseState(promise, [], 5000000, '2026-12-10'), 'due');
  assert.equal(L.promiseState(promise, [], 5000000, TODAY), 'broken');
  assert.equal(L.promiseState(promise, [{ amount: 1000000, date: '2026-11-20' }], 5000000, TODAY), 'broken', 'payments before the promise do not count');
  assert.equal(L.promiseState(promise, [{ amount: 2000000, date: '2026-12-08' }], 3000000, TODAY), 'kept');
  assert.equal(L.promiseState({ date: '2026-12-10', madeOn: '2026-12-01' }, [], 0, TODAY), 'kept', 'no amount: kept once cleared');
  assert.equal(L.promiseState(null, [], 100, TODAY), '');

  const st = baseState({ students: [{ id: 's', name: 'S', className: 'Primary 1', promise }] });
  assert.equal(L.computeAll(st, TODAY).rows.s.promise, 'broken');
});

test('class breakdown groups by fee-schedule order', () => {
  const st = baseState({
    students: [
      { id: 'a', name: 'A', className: 'JSS 1' },
      { id: 'b', name: 'B', className: 'Primary 1' },
      { id: 'c', name: 'C', className: 'Basement' },
    ],
  });
  const c = L.computeAll(st, TODAY);
  const b = L.classBreakdown(st, c);
  assert.deepEqual(b.map((g) => g.name), ['Primary 1', 'JSS 1', 'Basement']);
  assert.equal(b[2].expected, 500000, 'unknown class: only the all-class levy');
});

test('startNewTerm carries balances and credits forward', () => {
  const st = baseState({
    school: { ...baseState().school, siblingDiscountPercent: 0 },
    students: [
      { id: 'a', name: 'A', className: 'Primary 1', promise: { date: '2026-12-01' } },
      { id: 'b', name: 'B', className: 'Primary 1' },
    ],
    payments: [
      { id: 'p1', studentId: 'a', amount: 4000000, date: '2026-09-01', termId: 't1' },
      { id: 'p2', studentId: 'b', amount: 11500000, date: '2026-09-01', termId: 't1' },
    ],
  });
  const next = L.startNewTerm(st, { label: 'Second Term 2026/27', dueDate: '2027-02-01' }, TODAY);
  assert.notEqual(next.school.termId, 't1');
  assert.equal(next.school.termLabel, 'Second Term 2026/27');
  assert.deepEqual(next.school.previousTerms, [{ id: 't1', label: 'First Term 2026/27' }]);
  const a = next.students.find((s) => s.id === 'a'), b = next.students.find((s) => s.id === 'b');
  assert.equal(a.arrears, 10500000 - 4000000);
  assert.equal(a.promise, null);
  assert.equal(b.arrears, 0);
  assert.equal(b.credit, 1000000);
  const c = L.computeAll({ ...st, school: next.school, students: next.students }, '2027-01-10');
  assert.equal(c.rows.a.paid, 0, 'old-term payments do not count in the new term');
  assert.equal(c.rows.a.expected, 10500000 + 6500000);
  assert.equal(c.rows.b.expected, 10500000 - 1000000);
});

test('WhatsApp reminder text and wa.me link', () => {
  const st = baseState({ students: [{ id: 's', name: 'Ada Obi', parentName: 'Mrs Obi', className: 'Primary 1', parentPhone: '08031111111' }] });
  st.school.bursarName = 'Mr Ade';
  const row = L.computeAll(st, TODAY).rows.s;
  const text = L.reminderText(st.school, st.students[0], row);
  assert.match(text, /^Good day Mrs Obi,/);
  assert.match(text, /Ada Obi's school fees for First Term 2026\/27/);
  assert.match(text, /₦105,000/);
  assert.match(text, /GTBank\nBright Future School\n0123456789/);
  assert.match(text, /Mr Ade, Bright Future School Bursary$/);
  assert.doesNotMatch(text, /withhold|send .* home|not be allowed|lending|loan/i);
  const link = L.waLink('0803 111 1111', text);
  assert.ok(link.startsWith('https://wa.me/2348031111111?text='));
  assert.equal(decodeURIComponent(link.split('?text=')[1]), text);
  assert.equal(L.waLink('123', text), '');
});

test('CSV parse handles quotes, BOM, semicolons and CRLF; toCSV guards formulas', () => {
  const rows = L.parseCSV('﻿Name,Amount\r\n"Obi, Ada","150,000"\r\n"Say ""hi""",5\r\n\r\n');
  assert.deepEqual(rows, [['Name', 'Amount'], ['Obi, Ada', '150,000'], ['Say "hi"', '5']]);
  assert.deepEqual(L.parseCSV('a;b\n1;2'), [['a', 'b'], ['1', '2']]);
  const out = L.toCSV([['=SUM(A1)', 'x,y', 5, '-3', '@me', '+2348031234567', '-cmd|x', '+1+1']]);
  assert.equal(out, '\uFEFF\'=SUM(A1),"x,y",5,-3,\'@me,+2348031234567,\'-cmd|x,\'+1+1\r\n');
  assert.deepEqual(L.parseCSV(out), [["'=SUM(A1)", 'x,y', '5', '-3', "'@me", '+2348031234567', "'-cmd|x", "'+1+1"]]);
});

test('importRows maps headers, flags problems and creates opening payments', () => {
  const rows = [
    ['Pupil Name', 'Adm No', 'CLASS', 'Parent/Guardian', 'Phone Number', 'Arrears B/F', 'Amount paid'],
    ['Ada  Obi', 'BF/001', 'pry 1', 'Mrs Obi', '8031111111', '₦20,000', '50000'],
    ['Tunde Obi', 'BF/002', 'JSS1', 'Mrs Obi', '', '', ''],
    ['', 'BF/003', 'JSS 1', '', '', '', ''],
    ['Musa Bello', 'BF/001', 'JSS 1', '', '', '', ''],
    ['Grace Eze', 'BF/004', 'Year 7', 'Mr Eze', '0806', '', ''],
    ['Bad Amount', 'BF/005', 'JSS 1', '', '', 'lots', ''],
    ['Existing', 'OLD/1', 'JSS 1', '', '', '', ''],
    ['', '', '', '', '', '', ''],
  ];
  const r = L.importRows(rows, { classes: baseState().classes, students: [{ id: 'x', name: 'X', admissionNo: 'old/1' }], today: TODAY });
  assert.equal(r.total, 7);
  assert.deepEqual(r.students.map((s) => s.name), ['Ada Obi', 'Tunde Obi', 'Grace Eze']);
  assert.equal(r.students[0].className, 'Primary 1', 'matched to the schedule spelling');
  assert.equal(r.students[0].parentPhone, '2348031111111');
  assert.equal(r.students[0].arrears, 2000000);
  assert.deepEqual(r.newClasses, ['Year 7']);
  assert.equal(r.payments.length, 1);
  assert.equal(r.payments[0].amount, 5000000);
  assert.equal(r.payments[0].studentId, r.students[0].id);
  assert.equal(r.errors.length, 4);
  assert.match(r.errors.map((e) => e.message).join('|'), /name is empty.*appears twice.*not a number.*already in your list/);
  assert.equal(r.warnings.length, 2); // no phone; bad phone
});

test('importRows refuses a file without the key columns', () => {
  assert.match(L.importRows([['Foo', 'Class'], ['a', 'b']], {}).errors[0].message, /Student name/);
  assert.match(L.importRows([['Name', 'Bar'], ['a', 'b']], {}).errors[0].message, /Class/);
  assert.match(L.importRows([['Name']], {}).errors[0].message, /no rows/);
});

test('the import template headers are all recognised', () => {
  const map = L.mapHeaders(L.TEMPLATE_HEADERS);
  for (const f of Object.keys(L.IMPORT_FIELDS)) assert.ok(map[f] != null, f);
});

test('exported student CSV can be imported again', () => {
  const st = baseState({ students: [{ id: 's', name: 'Ada Obi', admissionNo: 'A1', className: 'Primary 1', parentName: 'Mrs Obi', parentPhone: '2348031111111', arrears: 100000, discount: 50000 }] });
  const csv = L.studentsCSV(st, L.computeAll(st, TODAY));
  const back = L.importRows(L.parseCSV(csv), { classes: st.classes, students: [], today: TODAY });
  assert.equal(back.errors.length, 0);
  assert.equal(back.students[0].name, 'Ada Obi');
  assert.equal(back.students[0].parentPhone, '2348031111111');
  assert.equal(back.students[0].arrears, 100000);
  assert.equal(back.students[0].discount, 50000);
});

test('payments CSV lists every payment with its term', () => {
  const st = baseState({
    students: [{ id: 's', name: 'Ada', className: 'Primary 1' }],
    payments: [{ id: 'p', studentId: 's', amount: 150050, date: '2026-09-01', termId: 't1', method: 'transfer', reference: 'TRF123', senderName: 'OBI C', receiptNo: 'RCT-00001' }],
  });
  const rows = L.parseCSV(L.paymentsCSV(st));
  assert.deepEqual(rows[1], ['2026-09-01', 'RCT-00001', 'Ada', '', 'Primary 1', '1500.50', 'Bank transfer', 'TRF123', 'OBI C', 'First Term 2026/27', '']);
});

test('handoff file matches the Collections school upload and holds only ticked, owing rows', () => {
  const st = baseState({
    students: [
      { id: 'a', name: 'Ada Obi', admissionNo: 'A1', className: 'Primary 1', parentName: 'Chika Obi', parentPhone: '08031111111', parentEmail: 'c@example.com', arrears: 2000000 },
      { id: 'b', name: 'Bisi Ola', className: 'Primary 1', parentName: 'Mr Ola', parentPhone: '' },
      { id: 'c', name: 'Cleared', className: 'Primary 1', parentName: 'Mrs C', parentPhone: '08032222222' },
      { id: 'd', name: 'Not ticked', className: 'Primary 1', parentName: 'Mrs D', parentPhone: '08033333333' },
      { id: 'e', name: 'Abroad', className: 'Primary 1', parentName: 'Mr E', parentPhone: '+44 7700 900123' },
    ],
    payments: [{ id: 'p', studentId: 'c', amount: 20000000, date: '2026-09-01', termId: 't1' }],
  });
  const comp = L.computeAll(st, TODAY);
  const h = L.handoffRows(st, comp, ['a', 'b', 'c', 'e']);
  assert.deepEqual(h.rows[0], ['debtor_name', 'phone', 'email', 'description', 'admission_number', 'dependant_first_name', 'amount_owed', 'due_date']);
  assert.equal(h.rows.length, 2);
  assert.deepEqual(h.rows[1], ['Chika Obi', '+2348031111111', 'c@example.com',
    'School fees – First Term 2026/27 (includes ₦20,000 from earlier terms)', 'A1', 'Ada', String((comp.rows.a.balance) / 100), '01/10/2026']);
  assert.equal(h.count, 1);
  assert.equal(h.total, comp.rows.a.balance);
  assert.deepEqual(h.skipped.map((s) => s.reason), ['no usable parent phone', 'nothing owed', 'not a Nigerian mobile number']);
  assert.doesNotMatch(L.toCSV(h.rows), /'\+/, 'phone numbers are not mangled by the formula guard');

  const msg = L.handoffMessage(st.school, h.count, h.total);
  assert.match(msg, /1 overdue account totalling ₦/);
  assert.doesNotMatch(msg, /Chika|Ada|0803/, 'no personal details in the WhatsApp message');
});

test('backup round trip and validation', () => {
  const st = baseState({ students: [{ id: 's', name: 'Ada', className: 'Primary 1' }], payments: [{ id: 'p', studentId: 's', amount: 100, termId: 't1' }] });
  const b = JSON.parse(JSON.stringify(L.makeBackup(st, new Date('2026-12-12T10:00:00Z'))));
  assert.equal(b.app, 'waterline-fee-tracker');
  assert.equal(b.exportedAt, '2026-12-12T10:00:00.000Z');
  const v = L.validateBackup(b);
  assert.equal(v.ok, true);
  assert.deepEqual(v.data.students, st.students);
  assert.equal(v.summary.payments, 1);

  assert.equal(L.validateBackup(null).ok, false);
  assert.equal(L.validateBackup({ app: 'other' }).ok, false);
  assert.match(L.validateBackup({ ...b, version: 99 }).error, /newer version/);
  assert.match(L.validateBackup({ ...b, students: 'x' }).error, /students/);
  assert.match(L.validateBackup({ ...b, payments: [{ id: 'p', amount: 1.5 }] }).error, /bad amount/);
  assert.match(L.validateBackup({ ...b, students: [{ name: 'x' }] }).error, /no id/);
});

test('receipt numbers and clearance codes are stable', () => {
  assert.equal(L.receiptNo('BFS', 42), 'BFS-00042');
  assert.equal(L.receiptNo('', 1), 'RCT-00001');
  const c = L.clearanceCode('student-1', 'term-1');
  assert.match(c, /^[A-HJ-NP-Z2-9]{6}$/);
  assert.equal(c, L.clearanceCode('student-1', 'term-1'));
  assert.notEqual(c, L.clearanceCode('student-1', 'term-2'));
});

// ---------------------------------------------------------------- xlsx
function zip(files) {
  const enc = new TextEncoder();
  const locals = [], centrals = [];
  let offset = 0;
  for (const [name, text, store] of files) {
    const raw = Buffer.from(enc.encode(text));
    const data = store ? raw : deflateRawSync(raw);
    const nameB = Buffer.from(name);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50, 0); local.writeUInt16LE(store ? 0 : 8, 8);
    local.writeUInt32LE(data.length, 18); local.writeUInt32LE(raw.length, 22); local.writeUInt16LE(nameB.length, 26);
    const central = Buffer.alloc(46);
    central.writeUInt32LE(0x02014b50, 0); central.writeUInt16LE(store ? 0 : 8, 10);
    central.writeUInt32LE(data.length, 20); central.writeUInt32LE(raw.length, 24); central.writeUInt16LE(nameB.length, 28);
    central.writeUInt32LE(offset, 42);
    locals.push(local, nameB, data); centrals.push(central, nameB);
    offset += 30 + nameB.length + data.length;
  }
  const cd = Buffer.concat(centrals);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0); end.writeUInt16LE(files.length, 8); end.writeUInt16LE(files.length, 10);
  end.writeUInt32LE(cd.length, 12); end.writeUInt32LE(offset, 16);
  const buf = Buffer.concat([...locals, cd, end]);
  return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
}

test('readXlsx reads the first sheet: shared strings, inline strings, numbers, gaps', async () => {
  const book = zip([
    ['xl/workbook.xml', '<workbook xmlns:r="r"><sheets><sheet name="Fees" sheetId="1" r:id="rId3"/></sheets></workbook>'],
    ['xl/_rels/workbook.xml.rels', '<Relationships><Relationship Id="rId3" Target="worksheets/fees.xml"/></Relationships>'],
    ['xl/sharedStrings.xml', '<sst><si><t>Student name</t></si><si><t>Class</t></si><si><r><t>Ada </t></r><r><t>Obi &amp; Co</t></r></si></sst>', true],
    ['xl/worksheets/fees.xml', '<worksheet><sheetData>' +
      '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="D1" t="inlineStr"><is><t>Phone</t></is></c></row>' +
      '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2" t="str"><v>JSS 1</v></c><c r="D2"><v>8031234567</v></c></row>' +
      '<row r="3"/>' +
      '</sheetData></worksheet>'],
  ]);
  const rows = await L.readXlsx(book);
  assert.deepEqual(rows, [['Student name', 'Class', '', 'Phone'], ['Ada Obi & Co', 'JSS 1', '', '8031234567']]);
  const imp = L.importRows(rows, { classes: baseState().classes, students: [], today: TODAY });
  assert.equal(imp.students[0].parentPhone, '2348031234567');
});

test('readXlsx rejects a file that is not a zip', async () => {
  await assert.rejects(L.readXlsx(new TextEncoder().encode('not a zip at all, just text').buffer), /does not look like an Excel/);
});
