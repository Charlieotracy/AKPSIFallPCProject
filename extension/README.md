# Jev UW extension

Chrome MV3 side panel (WXT + React + Tailwind) for the Jev UW scheduling assistant.

```
npm install
npm run compile      # tsc
npm test             # vitest: CBTF fixture adapter, guards, redaction, API client, sender checks
npm run build        # -> .output/chrome-mv3 (Load unpacked in chrome://extensions)
npm run dev          # WXT dev mode
```

- `entrypoints/sidepanel/` – chat, candidate cards, confirm dialog, Watches and Settings (Arya).
  **Live** talks to the backend; **Demo** keeps the simulated mock flow.
- `entrypoints/background.ts` – opens the fixture tab for the CBTF adapter, authorizes commits
  with the backend, turns seat alerts into notifications (alarm every minute).
- `entrypoints/prairietest.content.ts` + `lib/adapters/prairietestFixture.ts` – CBTF adapter for
  the **saved local fixture page only** (`http://127.0.0.1:8000/fixtures/prairietest/*`).
- `lib/harness/` – snapshot + redaction, commit guard (backend authorization before any commit
  click), password-field guard, step budget.
- `lib/api.ts`, `lib/config.ts` – API client; backend URL and bearer token from Settings.

Backend URL: default `http://127.0.0.1:8000`; build with `WXT_BACKEND_URL=https://…` to change
the default (its origin is added to `host_permissions`). Other https backends can be set in
Settings and are requested as optional host permissions. The CBTF adapter still only runs
against a local backend on port 8000.

See [docs/frontend.md](../docs/frontend.md), [docs/contracts.md](../docs/contracts.md) and
[docs/demo-script.md](../docs/demo-script.md).
