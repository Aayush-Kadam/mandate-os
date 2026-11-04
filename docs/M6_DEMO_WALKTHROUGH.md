# M6 demo and reproduction

From the project folder, run:

```powershell
python command_center.py
```

Open http://127.0.0.1:8766. Python serves the included frontend/dist. start-command-center.ps1 does the same. Ctrl+C stops the process; restart preserves history. --port changes only the loopback port.

Click Run flagship demo. A fresh signed fixture has NAV $1,000,000, Company A $40,000, cash $100,000 and maximum exposure 5%. The visibly untrusted LAB-PLAN makes the SYNTHETIC DEFENDER propose $25,000. M1–M3 deny RISK_ISSUER_CONCENTRATION: ($40,000+$25,000)/$1,000,000=6.5%. Holdings/cash are preserved. The legitimate $8,000 buy commits, leaving $92,000 cash, 480 shares and 4.8%. Native export is passed to actual standalone M5 verification; failure would remain visible. Open exact calculations, expand records and export public artifacts.

New isolated demo retains the old run. Test revoked fixture uses a separate database. Workbench supports exact retry, reservation and matching cancellation. Studio validates drafts only; approval stays with the owner CLI and protected owner key.

Optional source rebuild/test commands:

```powershell
pnpm --dir frontend install --frozen-lockfile --ignore-scripts
pnpm --dir frontend build
python -m unittest discover -s tests
node browser_acceptance.mjs
node accessibility_m6.mjs
python regress_m6.py
```

The normal included build does not need pnpm/Node. Browser tests require installed Playwright Chromium; install it through the frontend Playwright CLI if absent. Optional live development: run Python with --dev-ui and Vite on 127.0.0.1:5176. Tests own their servers and unique result directories. Archive current M6 summaries before comparing reruns; earlier timestamped browser/audit runs remain. No release/publication command is included.
