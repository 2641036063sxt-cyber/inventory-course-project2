# Inventory Reorder Advisor

Course project for **Multi-Paradigm Programming Languages – Practical Course** (2026/2027, semester 1). The app records small-shop inventory and recommends when and how many units to order. The repository includes a FastAPI backend, a Streamlit frontend, SQLAlchemy persistence, a scheduled asynchronous Render maintenance controller, one shared pytest suite, and GitHub Actions configuration. `.python-version` pins the Render runtime to Python 3.12.14.

## Completion status

The source and local tests are ready. **Cloud deployment, the required failed-then-successful GitHub Actions runs, and the actual cloud database replacement trial have not been performed.** Their links and evidence must be added after using the student's own accounts. A simulation or local backup test is not a substitute for the cloud trial.

| Requirement | Evidence in this repository |
| --- | --- |
| App data flow | `frontend/app.py` → `/recommendations` → `InventoryService` → SQLAlchemy `Product` |
| Procedural, functional, object-oriented | `run_replacement()` workflow; pure `recommend_reorder()`; `InventoryService` |
| Business endpoints | `GET /products`, `GET /products/{id}`, `POST /products`, `PUT /products/{id}`, `GET /recommendations` |
| Database | Code supports Render PostgreSQL; SQLite used for local runs and tests; cloud deployment pending |
| Tests | `python -m pytest` (15 cases, 10 distinct test functions) |
| CI | `.github/workflows/tests.yml`; actual run links pending |
| Cloud replacement | `maintenance/`; actual authorised trial and logs pending |

## Problem, data, and rule

This is a fictional stationery shop. `seed.py` provides three synthetic products; users can add and update product records. No real personal or confidential data is needed. The input values are the SKU, name, on-hand quantity, average daily demand, supplier lead time in days, and safety stock. The data source is the user or the synthetic seed script; no external API is required.

The pure rule `recommend_reorder(on_hand, daily_demand, lead_days, safety_stock, review_days=7)` computes:

```
reorder_point = ceil(daily_demand × lead_days) + safety_stock
needs_reorder = on_hand <= reorder_point
target_stock = ceil(daily_demand × (lead_days + review_days)) + safety_stock
order_quantity = max(0, target_stock - on_hand) if needs_reorder else 0
```

For 12 pens on hand, demand of 4/day, three lead days, and safety stock of 5, the reorder point is 17 and the suggested order is 33. At exactly 17 units, a reorder is also suggested. Negative or non-finite quantities are rejected. The rule assumes steady average demand and a fixed seven-day review period. It does not account for seasonality, supplier minimum orders, or orders already in transit; a buyer must review the recommendation.

The rule is used by the live `/recommendations` endpoint, Streamlit table and chart, tests, and restoration verification. `InventoryService` is a custom class with database-backed behaviours beyond the ORM and Pydantic models. Procedural work is visible in the named steps of `maintenance/controller.py`, and `recommend_reorder()` is pure: it has no database, file, network, or mutable input operations.

## Local installation and use (Windows, Python 3.12)

From the repository root in PowerShell:

```powershell
py -3.12 -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python seed.py
uvicorn backend.main:app --reload
```

In a second terminal with the same virtual environment:

```powershell
streamlit run frontend/app.py
```

The frontend opens at `http://localhost:8501`, the API at `http://127.0.0.1:8000`, and interactive API documentation at `http://127.0.0.1:8000/docs`. To run the shared suite, use `python -m pytest`. Local SQLite needs no separate database installation. For PostgreSQL use version 17, a reachable instance, a `postgresql://...` connection URL, and the pinned `psycopg[binary]` driver from `requirements.txt`. The maintenance backup is a typed JSON export implemented in Python; no external backup utility is needed. It is designed only for this one-table schema and the same app version.

Alternatively, `python start.py` starts the backend, frontend and scheduled maintenance checks together. Without Render credentials the controller performs a scheduled local database connectivity check. Starting the script alone never authorises deletion or replacement. Stop the combined process with Ctrl+C; it terminates child processes. If using separate terminals, stop each with Ctrl+C.

Copy `.env.example` to `.env` for local settings. `.env`, the virtual environment, backup files, controller state, and `.streamlit/secrets.toml` are ignored by Git. Never commit passwords, database URLs, or API tokens.

### API

| Method and route | Purpose |
| --- | --- |
| `GET /products` | List saved products |
| `GET /products/{id}` | Get one product, or 404 |
| `POST /products` | Save a product, or 409 for a duplicate SKU |
| `PUT /products/{id}` | Update a product, or 404/409 |
| `GET /recommendations?only_needed=true` | Return the business rule's decisions |
| `GET /health` | Process and maintenance-mode status; not a business endpoint |

Structured request and response bodies use Pydantic. Invalid input gets FastAPI validation errors. The service rolls back duplicate-SKU transactions. The frontend sets a network timeout, shows request failures and empty results, and does not cache stale data. The backend logs significant writes and database failures without logging secrets.

## Cloud deployment to complete

1. Push this folder as its own GitHub repository. Do not add a real `.env` or private backup. Verify GitHub Actions passes.
2. In Render, create a **free PostgreSQL 17** instance and a **free web service** from the repository in the same region. The build command is `pip install -r requirements.txt`; the start command is `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`. Set `DATABASE_URL` to the database's **internal** URL and `MAINTENANCE_MODE=false` directly on the service. Start the service and run `python seed.py` locally against the database's **external** URL if it is permitted by your network access list. Use only synthetic data. Record the source database, workspace and backend service identifiers privately.
3. In Streamlit Community Cloud, select the same repository and `frontend/app.py` as the entry point. In the app's secrets, set `API_BASE_URL` to the public Render backend URL. Select Python 3.12. Confirm data entry, the chart, and an API read through the deployed frontend.
4. Add the actual repository, Streamlit and Render links here. Keep the apps accessible from submission until presentation; expect free-service startup delays.

Render's [free-plan documentation](https://render.com/docs/free) states that only one free Postgres instance can be active per workspace, free Postgres expires after 30 days, and free web services have no persistent filesystem. Those constraints are why backups and controller state live on the student's computer, not on the Render backend. Review the current limits and the account's permissions immediately before the trial. Streamlit's [deployment guide](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy) and [secrets guide](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management) describe its repository and configuration steps.

Repository: **PENDING**. Streamlit: **PENDING**. Render backend: **PENDING**.

## Scheduled maintenance and authorised replacement

The controller runs outside the backend. `python -m maintenance.cli watch` schedules asynchronous Render API status checks at `MAINTENANCE_INTERVAL_MINUTES` and logs the provider's status and expiration timestamp. It uses `httpx.AsyncClient` for actual API requests. A lock prevents a second controller from running. A connection error or empty table never authorises a replacement. No public maintenance endpoint exists.

Configure the private `.env` on the computer running the controller with `RENDER_API_KEY`, `RENDER_OWNER_ID`, `RENDER_BACKEND_SERVICE_ID`, `RENDER_SOURCE_POSTGRES_ID`, `RENDER_BACKEND_URL`, and exact target `RENDER_REGION`, `RENDER_POSTGRES_VERSION`, `RENDER_POSTGRES_PLAN=free`. Set `BACKUP_DIR` and `MAINTENANCE_STATE_DIR` to durable directories on that computer, **outside the backend and source database**; retain them after the trial. Ensure the external Postgres URL is reachable from the controller's network. The Render API token must have permission to read and create Postgres resources, delete the designated instance, update direct service environment variables, and deploy the backend. Keep the token and all connection strings out of Git and logs.

For a planned trial, create a request while the watcher is running:

```powershell
python -m maintenance.cli request --source-id YOUR_SOURCE_ID --authorise-delete YOUR_SOURCE_ID --planned-at 2026-12-10T09:00:00+00:00
```

The timestamp is an **example**, not a scheduled course deadline. A request without `--planned-at` runs only when the configured expiry lead time is reached. For an immediate, explicitly authorised run, stop the watcher first (the lock requires one controller) and use:

```powershell
python -m maintenance.cli replace --source-id YOUR_SOURCE_ID --authorise-delete YOUR_SOURCE_ID
```

**This command deletes the named old cloud database after the backup and isolated trial restore have been verified.** Do not run it against another application's database or real user data. The controller checks that the backend and source belong to the configured workspace, that the backend currently points to the source, that there is exactly one active free database, and that region and version are compatible. It never changes to a paid plan.

The replacement sequence is:

1. Enable `MAINTENANCE_MODE=true` through Render's single-variable API, deploy and verify the backend reports write blocking. All normal POST/PUT requests then return 503. No background write jobs exist in this app.
2. Export the source's **current** product records, types, identifiers, timestamps and rule results to a local JSON backup. Store its creation time, source ID and SHA-256 checksum. Restore it to an empty isolated local SQLite database and verify all contents, decision results and a new-ID write.
3. With the source ID explicitly authorised for deletion, delete only that source and wait for deletion confirmation. Create one new free Postgres instance through Render's API, poll until available, then restore and verify it. If creation times out, reconcile using the persisted unique run name; never blindly create another instance.
4. Change only the backend's direct `DATABASE_URL` variable to the new internal URL, deploy, and verify the backend reads restored content. Make a controlled write to the new database while ordinary writes remain blocked; verify the backend sees it, then remove that test row.
5. Record the new active instance ID and success, disable maintenance mode through another deployment, and verify that the backend is writable again.

The controller stores each step in `MAINTENANCE_STATE_DIR/run.json`; the completed request is marked in `request.json`. Subsequent scheduled checks monitor the recorded **new active instance**. Re-running the same authorised command resumes from the recorded step and does not duplicate restored data. If a target is partly restored or a switch cannot be verified, it stops with maintenance mode active. Preserve the backup and state, inspect the exact target and the failure, then continue only after resolving it. It never automatically deletes an unrecorded target or assumes an old database still exists. Recovery after the source has already become unavailable requires separate authorisation and an earlier verified backup; changes after that backup may be lost. Never create sample data as a recovery substitute.

The backup is specific to the one-table inventory schema. It contains only synthetic data in the trial. For larger or different schemas, extend the export, restore and verification code before deployment. Check JSON export compatibility, network access, and PostgreSQL version before the real run.

The controller uses [Render's Postgres create API](https://api-docs.render.com/reference/create-postgres), [instance status API](https://api-docs.render.com/reference/retrieve-postgres), [connection-info API](https://api-docs.render.com/reference/retrieve-postgres-connection-info), [single environment-variable API](https://api-docs.render.com/reference/update-env-var), and [deploy API](https://api-docs.render.com/reference/create-deploy). The single-key environment-variable endpoint preserves unrelated service variables.

### Cloud trial evidence to add

**PENDING:** date, source ID, new ID, check status/expiry, backup file name and timestamp, checksum, record-content comparison, isolated restore result, provider creation and deletion results, backend deploy IDs and statuses, controlled write result, final frontend/backend URLs, downtime, and redacted logs from that **one** run. Keep secrets and connection strings out of published evidence. A simulated provider test is not cloud evidence.

## Tests and CI bug-fix evidence

`python -m pytest` runs one suite. It covers normal, boundary and invalid rule inputs; missing/corrupt backup; current-record backup and restore; provider temporary failure; interrupted creation reconciliation; and an API → service → isolated SQLite database → API response test. Tests use synthetic data, simulated provider calls, and no cloud credentials or deployed database.

GitHub Actions runs the same command on push and pull request. **PENDING:** demonstrate a failed CI run followed by a successful run after fixing an existing test-detected fault. Use a branch not connected to deployment; for example, temporarily change the rule's boundary condition, push it and retain the failing run link, then fix it, push and retain the successful run link. Do not skip the test or deploy the faulty branch. Document the observed symptom, cause, fix and verification here:

- Failed run: **PENDING**
- Successful run: **PENDING**
- Symptom/cause/fix: **PENDING**

## Design decisions

1. **Stable UUID identifiers.** A database sequence would require reset after restoring explicit IDs. UUID strings preserve identity across export/import and make a newly inserted record collision-resistant. The trade-off is longer IDs and less convenient manual reading.
2. **Preserve current data before deleting the one free instance.** The alternative is to rely on the seed script or counts, which would lose edits. A final backup plus exact-content isolated restore validates the data before deletion. This accepts planned maintenance downtime and requires durable local storage.
3. **Block writes with a deployed backend setting.** Hiding the Streamlit save form would leave the API writable. The backend checks `MAINTENANCE_MODE` on every write route; the controller deploys and verifies it before backup. This adds a deployment step and temporary unavailability during replacement.

## AI and sources

OpenAI Codex was used to plan the architecture, draft the source and tests, and check the local test results. The student must read, understand, review and test the code, especially the destructive maintenance path, before presenting or running it on cloud resources. AI output is not itself proof of a successful cloud trial. Do not provide AI tools with passwords, tokens or confidential data.

The fictional stationery data is original synthetic sample data. The application code is original for this project. Provider API details were checked against [Render's official API reference](https://render.com/docs/api); deployment details against the official Render and Streamlit documentation linked above. No optional extensions are claimed.

## Presentation checklist

In a 15-minute slot: show one product entered in Streamlit, its API result, its stored record and recommendation; explain the rule and its boundary case; point to the pure rule, `InventoryService` and procedural replacement steps; summarize tests, CI bug fix and the one real cloud trial; explain one design decision. Be ready to change a parameter or investigate an invalid input and verify the outcome.

Email the GitHub, Streamlit and Render links to the instructor at least **three days before** the presentation and keep them accessible. The course schedule places presentation in week 13, with possible additional online slots at the start of the examination period.
### CI bug fix
- Failed run: [tests #3](https://github.com/2641036063sxt-cyber/inventory-course-project2/actions)
- Problem: At the reorder point, the test expected a reorder but the code returned false.
- Cause: `on_hand <= trigger` was temporarily changed to `on_hand < trigger`.
- Fix: Restored `<=`.
- Successful run: [tests #4](https://github.com/2641036063sxt-cyber/inventory-course-project2/actions)
