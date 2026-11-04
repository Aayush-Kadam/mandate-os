# R0 clean-source reproduction

The proposed source archive includes all application/test source, frontend manifests/lock, six hash-locked Python dependencies, original synthetic lab definitions and curated previously captured public simulation evidence. It excludes installed packages, databases, caches, built assets and the bulk development evidence history. The included M5 case index is explicitly a subset (CASE-0999); signed bundles/checkpoints themselves are copied byte-for-byte.

Create a new Python 3.12 environment and install requirements-lock.txt, install the frontend with pnpm 11.25.0 and its frozen lockfile, then build frontend. Startup creates a fresh demo with no prior database. Browser tooling uses its installed Playwright browser, never a hardcoded user path, and MANDATE_PYTHON selects the fresh environment for owned server processes.

The R0 campaign extracts the ZIP rather than testing only the development directory. It executes release_acceptance.py, browser_acceptance.mjs and accessibility_m6.mjs in that extraction with PYTHONNOUSERSITE enabled and no system site packages. Optional tools/offline/sitecustomize.py denies non-loopback Python connections; browser routes deny non-loopback page requests during runtime acceptance. This establishes application-egress-blocked runtime after online installation, not an offline first installation or physically disconnected-machine test.

The existing Windows memory probes mean this release acceptance targets Windows 11 x64. Docker, Linux/macOS, power-loss durability and actual-model experiments remain unverified. Local artifacts are for owner review only; source/publication/license/version/assets/deployment approval remains pending.
