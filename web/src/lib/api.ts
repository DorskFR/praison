import { m } from '#lib/paraglide/messages.js';

export type DayType =
	| 'working_day'
	| 'weekend'
	| 'holiday'
	| 'paid_leave'
	| 'half_day_paid_leave'
	| 'unpaid_leave';
export type Leave = 'none' | 'half' | 'full' | 'unpaid';

export interface Session {
	signed_in: boolean;
	needs_reauth: boolean;
	praise_url: string | null;
	praise_email: string | null;
	today: string;
	/** The hmm server for feedback reports; null hides the panel. */
	feedback_url: string | null;
	/** An account is linked to the passkeys, this one or another. */
	passkeys_linked: boolean;
}

export interface LoginStarted {
	verification_url: string;
	user_code: string;
	interval_seconds: number;
}

export interface Settings {
	hours_per_day: number;
	wfh_hours_per_business_day: number;
}

export interface Plan {
	office_minutes: number;
	remote_minutes: number;
	leave: Leave;
	note: string;
}

/** Hours are sent as typed ("7:30"); the server reads them. */
export interface PlanInput {
	office_minutes: string;
	remote_minutes: string;
	leave: Leave;
	note: string;
}

export interface Day {
	date: string;
	day_type: DayType;
	office_minutes: number;
	remote_minutes: number;
	balance_minutes: number;
	note: string;
	plan: Plan | null;
	can_plan: boolean;
}

export interface Stats {
	office_clocked_minutes: number | null;
	remote_clocked_minutes: number | null;
	office_planned_minutes: number;
	office_required_minutes: number;
	remote_planned_minutes: number;
	remote_quota_minutes: number;
	total_required_minutes: number;
	total_deficit_minutes: number;
	balance_minutes: number;
	leave_at: string | null;
	working_days: number;
	paid_leave_days: number;
	/** Office and WFH together, the WFH above the quota included. */
	all_clocked_minutes: number | null;
	all_balance_minutes: number;
	all_deficit_minutes: number;
}

export interface Month {
	year: number;
	month: number;
	today: string;
	fetched_at: string | null;
	needs_reauth: boolean;
	fetch_error: string | null;
	warnings: string[];
	stats: Stats;
	days: Day[];
}

export class ApiError extends Error {
	constructor(
		message: string,
		readonly status: number
	) {
		super(message);
	}
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
	let response: Response;
	try {
		response = await fetch(`/api${path}`, {
			method,
			headers: body === undefined ? {} : { 'content-type': 'application/json' },
			body: body === undefined ? undefined : JSON.stringify(body)
		});
	} catch {
		throw new ApiError(m.error_network(), 0);
	}
	if (response.status === 204) return undefined as T;
	const answer = await response.json().catch(() => null);
	if (response.ok) return answer as T;
	if (response.status === 422) throw new ApiError(m.error_input(), 422);
	const detail = typeof answer?.detail === 'string' ? answer.detail : null;
	throw new ApiError(detail ?? m.error_unknown({ status: response.status }), response.status);
}

export const api = {
	session: () => call<Session>('GET', '/session'),
	login: (praise_url: string) => call<LoginStarted>('POST', '/login', { praise_url }),
	pollLogin: () => call<{ state: 'pending' | 'done' }>('POST', '/login/poll'),
	logout: () => call<void>('POST', '/logout'),
	/** Signs in to the account the passkeys are linked to; 409 when there is none. */
	passkeySession: () => call<void>('POST', '/passkey/session'),
	/** Links the passkeys to this account, which must be signed in, as must a passkey. */
	passkeyLink: (praise_url: string, praise_email: string) =>
		call<void>('POST', '/passkey/link', { praise_url, praise_email }),
	settings: () => call<Settings>('GET', '/settings'),
	saveSettings: (settings: Settings) => call<Settings>('PUT', '/settings', settings),
	month: (year: number, month: number) => call<Month>('GET', `/month/${year}/${month}`),
	refresh: (year: number, month: number) => call<Month>('POST', `/month/${year}/${month}/refresh`),
	savePlan: (day: string, plan: PlanInput) => call<Month>('PUT', `/plan/${day}`, plan),
	deletePlan: (day: string) => call<Month>('DELETE', `/plan/${day}`)
};
