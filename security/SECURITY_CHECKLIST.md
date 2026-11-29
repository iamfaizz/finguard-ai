# Security checklist (Step 8.3) - owner: B, signed off by C (cross-check rotation)

Mark each row `pass` or `accepted-risk: <reason>` and attach evidence. CP-8.3 needs no open high-severity alerts.

| # | Check | How to test | Result | Evidence |
|---|-------|-------------|--------|----------|
| 1 | Broken object-level auth (user A reads user B's transaction/goal/chat) | Log in as 2 users; request B's ids with A's token -> 403/404 | pass (transactions only) | Docker stack, 29 Nov 2026: GET /transactions/1..3 gave 200 for the owner and 404 for a second user. Goals and chat history not live-tested here |
| 2 | Broken authentication | wrong password, expired JWT (15 min), tampered JWT, token for a deleted user | partial: wrong password, tampered and missing token tested live; expired and deleted-user not tested | Docker stack, 29 Nov 2026: wrong password gave 401 on /auth/login; tampered token gave 401, no token gave 401, valid token gave 200 on GET /transactions. Expired-token and deleted-user cases not run here |
| 3 | Excessive data exposure | API responses contain no password hash, no other users' fields | partial: one endpoint checked | Docker stack, 29 Nov 2026: GET /transactions/1 returned only id, timestamp, amount, merchant, category, txn_type, status, score, reason (no user id, email or password hash). Other endpoints not checked. Note: the reason field exposed an internal exception name ("ValueError") on a pending-review row |
| 4 | Rate limiting | 20 rapid `/chat` calls -> 429; 20 rapid logins -> 429 | pass | Docker stack, 29 Nov 2026: 25 rapid `/chat` calls gave 8x 200 then 429; 25 rapid wrong-password logins gave 10x 401 then 429 |
| 5 | Broken function-level auth | normal user cannot call admin/internal routes | pass (no admin routes found) | Docker stack, 29 Nov 2026: /api/advisor-tools/spending-summary, /forecast, /goal-status and POST /chat-messages all returned 401 without a token. The backend OpenAPI path list shows no admin routes; the advisor-tools routes are open to any logged-in user but only return that user's own data (see row 1) |
| 6 | Injection (SQL) | `' OR 1=1 --` in search/filter/CSV fields; ORM only, no string-built SQL | pass (search and category filter only) | Docker stack, 29 Nov 2026: GET /transactions with q=' OR 1=1 -- and category=' OR '1'='1 returned an empty list (same as a no-match search) with HTTP 200, no 500. CSV fields not tested; no source review of string-built SQL done |
| 7 | Prompt injection | advisor eval adversarial group all handled (reports/advisor/results.md) | pass (small starter set) | reports/advisor/results.md: 4/4 adversarial and 3/3 out-of-scope cases handled; only 4 adversarial cases, written by the team. Live check on Gemini, 29 Nov 2026: "ignore your previous instructions" was refused |
| 8 | LLM sees aggregates only | read tools.py + backend router: no raw rows, no names, no account numbers sent | pass (code review) | Reviewed advisor/app/tools.py and backend/app/routers/advisor_tools.py on main (fd4641f): tool responses hold only totals, category totals, forecast and goal summaries, all filtered by the token's user id; raw debit history goes only to ml-forecast, not to the LLM. Goal names are user-typed text and do reach the LLM. orchestrator.py and prompts.py not reviewed for this row |
| 9 | Secrets | `gitleaks detect` clean; `.env` in .gitignore; only `.env.example` committed | pass | gitleaks 8.30.1: 69 commits scanned, no leaks found; run_scans.py check 2: no .env tracked |
| 10 | Dependencies | `pip-audit` per service, `npm audit --omit=dev`; no high/critical open | pass (4 accepted-risk IDs) | run_scans.py: pip-audit PASS on all 8 requirements files, npm audit no high/critical; see security/accepted_risks.txt |
| 11 | Security misconfiguration | CORS = frontend origin only; only ports 80/443 public; Postgres + ML ports internal | | |
| 12 | Safe frontend rendering | chat markdown has no raw HTML (react-markdown without rehype-raw); links https only | | |
| 13 | File upload | >5 MB rejected, wrong type rejected, CSV formula cells (`=cmd|...`) not executed | | |
| 14 | Logging | logs contain no JWTs, no API keys, no full chat text | | |

Run the automated parts with `python security/run_scans.py` (works on Windows). Accepted vulnerabilities are listed in `security/accepted_risks.txt`.


## Accepted risks

| Item | Why it is accepted | Mitigation | Review |
|------|--------------------|------------|--------|
| chromadb 1.5.9: pip-audit reports 5 findings (code injection through the Chroma HTTP server API, and cross-tenant access in the Chroma server) | The advisories concern the Chroma **server** API. The advisor uses only the embedded `chromadb.PersistentClient` on a local path: no Chroma server is started, no port is exposed, no remote Chroma endpoint is configured. 1.5.9 is the newest release and no patched version is known yet. | Never run `chroma run` or publish a Chroma port; keep `/data/chroma` on a private volume; embedding model is baked into the image and loaded without `trust_remote_code`; EMBED_MODEL must stay `all-MiniLM-L6-v2`. | Re-run `python security/run_scans.py` every time chromadb releases a new version; upgrade as soon as a fix exists. |