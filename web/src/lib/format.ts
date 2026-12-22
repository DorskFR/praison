/** "07:30", "-00:45". */
export function duration(minutes: number): string {
	const total = Math.abs(minutes);
	const pad = (n: number) => String(n).padStart(2, '0');
	return `${minutes < 0 ? '-' : ''}${pad(Math.floor(total / 60))}:${pad(total % 60)}`;
}

/** Always with a sign: a surplus is "+01:00". */
export const signed = (minutes: number) => (minutes < 0 ? '' : '+') + duration(minutes);

const utc = (date: string) => new Date(`${date}T00:00:00Z`);

const WEEKDAY = new Intl.DateTimeFormat('en-US', { weekday: 'short', timeZone: 'UTC' });
const LONG = new Intl.DateTimeFormat('en-GB', {
	weekday: 'long',
	day: 'numeric',
	month: 'short',
	year: 'numeric',
	timeZone: 'UTC'
});

/** "19 Fri" */
export const dayLabel = (date: string) => `${utc(date).getUTCDate()} ${WEEKDAY.format(utc(date))}`;

/** "Friday 19 Jun 2026" */
export const longDay = (date: string) => LONG.format(utc(date)).replace(',', '');

export const monthLabel = (year: number, month: number) =>
	`${year}-${String(month).padStart(2, '0')}`;

export function shiftMonth(year: number, month: number, by: number): [number, number] {
	const index = year * 12 + (month - 1) + by;
	return [Math.floor(index / 12), (index % 12) + 1];
}
