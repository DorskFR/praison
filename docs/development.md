# Development

## Demo server

`make demo` runs the app on seeded data: a fixed clock (2026-06-17 14:30 JST), a generated Praise month and a few planned days. Nothing reaches a Praise server.

```sh
make demo DEMO_PORT=24699
# sign in: http://127.0.0.1:24699/demo-login
```

## Web UI

`web/` is the SvelteKit UI that replaces the HTML pages. It talks to the server under `/api`; Vite passes those calls on.

```sh
make demo DEMO_PORT=24699
cd web && npm ci && PRAISON_SERVER=http://127.0.0.1:24699 npm run dev
# sign in: http://localhost:5173/demo-login, then open http://localhost:5173
```

## Screenshots

The README images come from the demo server, captured with Playwright:

```sh
make demo DEMO_PORT=24699 &
make screenshots DEMO_PORT=24699
```

## Hooks

`.githooks/pre-commit` runs ruff on staged files; `.githooks/pre-push` runs mypy, the tests and the checks of the web UI.

## Image scan

```sh
make docker/build
make scan
```

Trivy (pinned by digest) scans `uv.lock` and the built image; any finding fails.
