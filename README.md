<img src="docs/assets/icon.svg" width="64" height="64" alt="">

# praison

Plans office, WFH and leave days on top of a Praise time-tracking account and projects the month's hours.

[![release](https://img.shields.io/github/v/release/DorskFR/praison)](https://github.com/DorskFR/praison/releases)
[![CI](https://github.com/DorskFR/praison/actions/workflows/ci.yml/badge.svg)](https://github.com/DorskFR/praison/actions/workflows/ci.yml)
[![license](https://img.shields.io/github/license/DorskFR/praison)](LICENSE)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero-dark.png">
  <img alt="praison month view with office, WFH, balance and end-of-month totals above a day-by-day table" src="docs/assets/hero-light.png" width="800">
</picture>

Reads clocked sessions and leave from Praise, merges them with planned future days, and checks the month against the office floor, the WFH quota and the daily hour target. Sign-in uses Praise's device authorization: praison never sees a Praise password.

## Features

- Month view: clocked, planned and required hours for office and WFH
- Running balance per day and the clock-out time that clears today's target
- Planned days: office hours, WFH hours, full, half or unpaid leave, a note
- Per-user hours per day and WFH allowance per business day
- Japanese public holidays

## Quick start

```sh
docker compose up
```

Open <http://localhost:24601>, enter the Praise URL, and approve the code shown in Praise. The encryption key and Postgres data persist in named Docker volumes.

Single container, SQLite in the volume:

```sh
docker run -d -p 24601:24601 -v praison-data:/data ghcr.io/dorskfr/praison:latest
```

## Configuration

| Variable | Default | Effect |
|---|---|---|
| `DB_HOST` | unset | Postgres host; SQLite under `$XDG_CONFIG_HOME/praison` when unset |
| `DB_NAME`, `DB_USER`, `DB_PASS` | `praison`, `postgres`, `postgres` | Postgres connection |
| `PRAISON_ALLOWED_PRAISE_URLS` | unset (any) | Comma-separated Praise hosts accepted at sign-in |
| `PRAISON_HTTPS_ONLY` | `true` | `Secure` flag on the session cookie |
| `PRAISON_SECRET_KEY` | generated in `/data` | Key that encrypts stored Praise tokens |
| `PRAISON_FEEDBACK_URL` | unset | [hmm](https://github.com/DorskFR/hmm) server for the feedback panel; no panel when unset |
| `PRAISON_PASSKEY_SERVICE` | unset | Address of a [kagi-service](https://github.com/DorskFR/kagi/blob/main/docs/owner.md) for one person's passkeys; no passkeys when unset. `/auth/passkey` must reach the service |
| `PORT` | `24601` | Listen port |
| `LOG_LEVEL` | `INFO` | Log level; logs are logfmt on stderr |

`GET /healthz` returns 200 when the database answers. `GET /version` returns `{"version": "x.y.z"}`.

## Limitations

- Holidays and the WFH rules follow Japanese workplaces.
- Any account on an allowed Praise server can sign in.

## Development

```sh
git clone https://github.com/DorskFR/praison && cd praison
make setup
make test lint
make web/build
make run          # http://localhost:24601
```

Demo data and screenshots: [docs/development.md](docs/development.md).

## License

[MIT](LICENSE)
