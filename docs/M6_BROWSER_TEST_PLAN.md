# M6 browser test plan

browser_acceptance.mjs drives actual Chromium against the built local application. Its server/storage/processes are test-owned. No mocked financial responses are used. B18 injects an explicit temporary outage; B22 injects hostile research text; B26 alters an export only in its own disposable directory.

B01–B20 cover all required load/value/exposure/mandate/history/scenario/poisoned-research/denial/preservation/commit/update/replay/vault/verifier/legacy/retry/revocation/error/restart/reset workflows. B21 launches all twelve families; B22 checks XSS; B23 API boundaries; B24 all screens at laptop/desktop/narrow sizes; B25 keyboard/labels/alternatives; B26 altered-export rejection and explicit capture; B27 historical search/pagination/read-only verification.

accessibility_m6.mjs audits all six rendered screens at laptop/narrow sizes with axe WCAG 2 A/AA and 2.1 AA rules. Its browser disables GPU acceleration. Keyboard skip/focus and optional development-server resources are measured. Screenshots complement actual assertions; they never replace workflow acceptance. Failed timestamped runs remain preserved.
