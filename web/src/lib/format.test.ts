import { expect, test } from 'vitest';
import { dayLabel, duration, longDay, monthLabel, shiftMonth, signed } from './format';

test('durations keep two digits and their sign', () => {
	expect([0, 5, 450, 6000, -45, -600].map(duration)).toEqual([
		'00:00',
		'00:05',
		'07:30',
		'100:00',
		'-00:45',
		'-10:00'
	]);
	expect([60, 0, -60].map(signed)).toEqual(['+01:00', '+00:00', '-01:00']);
});

test('dates are the same in every time zone', () => {
	expect(dayLabel('2026-06-19')).toBe('19 Fri');
	expect(longDay('2026-06-05')).toBe('Friday 5 Jun 2026');
	expect(monthLabel(2026, 6)).toBe('2026-06');
});

test('months roll over the year', () => {
	expect(shiftMonth(2026, 12, 1)).toEqual([2027, 1]);
	expect(shiftMonth(2026, 1, -1)).toEqual([2025, 12]);
	expect(shiftMonth(2026, 6, 1)).toEqual([2026, 7]);
});
