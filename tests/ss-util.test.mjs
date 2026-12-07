import test from 'node:test';
import assert from 'node:assert/strict';
import { parseSub, subHref, roomQuery, parsePage, toEn, fmtMinutes, ago, dailySeries, createMarks, memberStatus, initials } from '../app/static/study-space/ss-util.js';

test('parseSub: مسیرهای معتبر و ناشناخته', () => {
  assert.deepEqual(parseSub(''), { view: 'home' });
  assert.deepEqual(parseSub('rooms'), { view: 'rooms' });
  assert.deepEqual(parseSub('room/12'), { view: 'room', id: 12 });
  assert.deepEqual(parseSub('room/abc'), { view: 'home' });
  assert.deepEqual(parseSub('room/1; drop'), { view: 'home' });
  const t = 'a'.repeat(32);
  assert.deepEqual(parseSub('join/' + t), { view: 'join', token: t });
  assert.deepEqual(parseSub('join/short'), { view: 'home' });
  assert.equal(parseSub('admin/health').tab, 'health');
  assert.equal(parseSub('admin/evil').tab, 'overview');
  assert.equal(parseSub('../../x').view, 'home');
});
test('subHref', () => { assert.equal(subHref(), '#m:study_space'); assert.equal(subHref('room', 5), '#m:study_space/room/5'); });
test('roomQuery: فقط مقدارهای معتبر', () => {
  const q = roomQuery({ q: '  ریاضی ', visibility: 'hack', category: 'math', has_space: true, live: false, min_members: '3', sort: 'x', limit: 999, offset: -5 });
  assert.equal(q.get('q'), 'ریاضی'); assert.equal(q.get('visibility'), null); assert.equal(q.get('category'), 'math');
  assert.equal(q.get('has_space'), 'true'); assert.equal(q.get('live'), null); assert.equal(q.get('min_members'), '3');
  assert.equal(q.get('sort'), null); assert.equal(q.get('limit'), '50'); assert.equal(q.get('offset'), '0');
});
test('parsePage و ارقام فارسی', () => {
  assert.equal(parsePage('۱۲', 100), 12); assert.equal(parsePage('٣', 100), 3); assert.equal(parsePage('500', 100), 100);
  assert.equal(parsePage('0', 9), null); assert.equal(parsePage('abc', 9), null); assert.equal(toEn('۱۲۳'), '123');
});
test('fmtMinutes و ago', () => {
  assert.equal(fmtMinutes(5), '۵ دقیقه'); assert.equal(fmtMinutes(135), '۲ ساعت و ۱۵ دقیقه'); assert.equal(fmtMinutes(120), '۲ ساعت');
  const now = Date.parse('2026-01-01T12:00:00Z');
  assert.equal(ago('2026-01-01T11:59:50', now), 'همین الان'); assert.equal(ago('2026-01-01T11:30:00Z', now), '۳۰ دقیقه پیش'); assert.equal(ago(null), '—');
});
test('dailySeries روزهای خالی را صفر می‌کند', () => {
  const s = dailySeries([{ date: '2026-01-03', minutes: 30 }], 3, new Date(Date.UTC(2026, 0, 3)));
  assert.deepEqual(s.map(x => x.minutes), [0, 0, 30]); assert.equal(s[2].pct, 100); assert.equal(s[0].pct, 0);
});
test('نشانک‌ها: toggle، یادداشت، سقف، ورودی خراب', () => {
  let db = {}; const m = createMarks({ get: () => db, set: o => { db = o; } });
  assert.equal(m.toggle(5), true); assert.equal(m.has(5), true); assert.equal(m.toggle(5), false); assert.equal(m.count(), 0);
  assert.equal(m.toggle(0), false); assert.equal(m.toggle(1.5), false);
  assert.equal(m.setNote(7, 'x‮y\u0000z'), true); assert.equal(m.list()[0].note, 'xyz');
  const bad = createMarks({ get: () => [1, 2], set() {} }); assert.equal(bad.count(), 0);
  for (let i = 1; i <= 300; i++) m.toggle(i + 10); assert.equal(m.toggle(9999), false);
});
test('memberStatus', () => {
  assert.equal(memberStatus({ online: false, state: 'reading' }), 'away'); assert.equal(memberStatus({ online: true, state: 'reading', timer: 'break' }), 'break');
  assert.equal(memberStatus({ online: true, state: 'away' }), 'away'); assert.equal(initials('علی رضایی'), 'ع‌ر');
});
