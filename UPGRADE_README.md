# AardCentral Upgrade Package

Drop-in files to upgrade [AardCentral/aardcentral.github.io](https://github.com/AardCentral/aardcentral.github.io) into a searchable, auto-indexed Aardwolf MUSHclient plugin hub.

## Included Files
- `sources.json` — All 29 curated contributors extracted verbatim from the existing `index.html`, classified as `user`, `org`, or `repo`, with notes on special branches and URL quirks.
- `scripts/index_plugins.py` — Pure Python 3 standard-library indexer (zero pip installs). Uses `GITHUB_TOKEN` when available, walks recursive git trees on each repo's real `default_branch`, checks the first 32 KB of every `.xml` file to verify genuine `<muclient>` + `<plugin>` headers, extracts plugin metadata, and writes sorted `plugins.json`.
- `.github/workflows/index-plugins.yml` — Scheduled daily GitHub Action (plus manual `workflow_dispatch` and push triggers on `sources.json` / script changes) that commits `plugins.json` only when changed.
- `index.html`, `styles.css`, `app.js` — Upgraded dark-first responsive hub preserving the Aardwolf link, issue submission link, Crowley disclaimer, light/dark toggle, privacy link, and all 29 contributors while adding instant search, contributor filter, sorting, raw `.xml` downloads, graceful fallback before `plugins.json` exists, and a collapsible MUSHclient install guide.

## How to Install
1. Copy all files from this archive into the root of `AardCentral/aardcentral.github.io` (keep your existing `src/favicon.ico`, `privacy.html`, `README.md`, and `.gitattributes`).
2. **Security cleanup recommended:** Delete `src/chatbot.html` (an unused legacy page containing a hardcoded OpenAI API key) and revoke that key if it is still active.
3. In GitHub, go to **Settings → Actions → General → Workflow permissions** and select **Read and write permissions** so the workflow can commit `plugins.json`.
4. Commit and push the files to `main`.
5. Go to **Actions → Index Aardwolf Plugins → Run workflow** to generate the initial `plugins.json` immediately.

## Local Testing (Optional)
```bash
python3 scripts/index_plugins.py --sources sources.json --limit-sources 2 --dry-run
# Full run (recommended with a GitHub token to avoid the 60 req/hr anonymous limit):
GITHUB_TOKEN=ghp_yourtoken python3 scripts/index_plugins.py --sources sources.json --output plugins.json
```
