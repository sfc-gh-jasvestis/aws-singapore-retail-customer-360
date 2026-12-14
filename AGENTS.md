# AGENTS.md

Project rules for AI coding agents and partner engineers. Read this before changing anything.

This repo is the **Singapore Retail Customer 360 - Loyalty Cohort Retention** demo. Its data is synthetic and seeded: `RAW.COHORTS` (48 rows) and `RAW.COHORT_DAILY` (4,320 rows), amounts in SGD. One shared Snowflake core runs in two build modes: Snowflake only (`DEMO_PLATFORM=snowflake`) and AWS + Snowflake (`DEMO_PLATFORM=aws`, live feed through Amazon Data Firehose, S3 and Snowpipe). It is one of 96 ASEAN builds made from the same template, so keep the layout, file names and runner interfaces stable.

## Layout

| Path | Contents |
|---|---|
| `demo_contract.json` | Source of truth: data grains, KPI formulas, chart bindings, required capabilities and both builds |
| `snowflake/` | Numbered SQL `00_setup.sql` to `08_native_engagement.sql`; guarded runners `run_core.py` and `run_intelligence.py`; `smoke_agent_live.py` |
| `aws/` | `setup_aws.py` and `teardown_aws.py` (ingestion, IAM, Snowpipe and Bedrock integrations), `publish_engagement.py` |
| `quicksight/` | `build_dashboards.py` (DIRECT_QUERY dashboard and Amazon Q topic), `theme.json` |
| `app/` | Next.js app for SPCS (routes `/api/data`, `/api/ask`, `/api/agent`), `Dockerfile`, `public/demo_narrative.json` |
| `demo/demo_script.md` | Presenter script for the 6-minute demo; its KPI table must match `CURATED.KPI_SUMMARY` |
| `docs/` | Interactive architecture diagrams for both builds; `build_architecture.py` regenerates them and the copies in `app/public/` |
| `scripts/validate_contract.py` | Offline check that the contract matches the SQL, app, demo script and safety guards |
| `.github/workflows/ci.yml` | Runs the offline tests and the contract check on pushes to `main` and on pull requests |

Tests: `aws/test_setup_aws.py`, `quicksight/test_build_dashboards.py`, `snowflake/test_run_core.py`.

## Commands

Offline checks need no credentials. Run both before every commit:

```bash
python -m pip install pytest botocore snowflake-connector-python
python -m pytest aws snowflake quicksight   # 14 mocked tests: safety guards, AWS and QuickSight request shapes
python scripts/validate_contract.py         # demo_contract.json against SQL, app, demo script and run_core.py
```

`<CONNECTION>` is a named connection in `~/.snowflake/connections.toml`. `<XS_WAREHOUSE>` must be X-Small with auto-suspend of 120 s or less. `run_core.py`, `aws/setup_aws.py`, `aws/teardown_aws.py` and `quicksight/build_dashboards.py` print a plan and change nothing unless you pass `--apply`. `run_intelligence.py` and `aws/publish_engagement.py` have no dry run: they act on the database or AWS account you name.

Snowflake-only build:

```bash
python snowflake/run_core.py --database SINGAPORE_RETAIL_CUSTOMER_360_SNOWFLAKE --warehouse <XS_WAREHOUSE> --connection <CONNECTION> --apply
python snowflake/run_intelligence.py --database SINGAPORE_RETAIL_CUSTOMER_360_SNOWFLAKE --platform snowflake --warehouse <XS_WAREHOUSE> --connection <CONNECTION> --alert-email you@example.com
# Build and push the app image first (header of snowflake/07_deploy_app.sql), then:
python snowflake/run_intelligence.py --database SINGAPORE_RETAIL_CUSTOMER_360_SNOWFLAKE --platform snowflake --warehouse <XS_WAREHOUSE> --connection <CONNECTION> --alert-email you@example.com --files 07_deploy_app.sql --compute-pool <COMPUTE_POOL>
```

AWS + Snowflake build:

```bash
python snowflake/run_core.py --database SINGAPORE_RETAIL_CUSTOMER_360_AWS --warehouse <XS_WAREHOUSE> --connection <CONNECTION> --apply
python aws/setup_aws.py --database SINGAPORE_RETAIL_CUSTOMER_360_AWS --account <AWS_ACCOUNT_ID> --connection <CONNECTION> --apply
python snowflake/run_intelligence.py --database SINGAPORE_RETAIL_CUSTOMER_360_AWS --platform aws --warehouse <XS_WAREHOUSE> --connection <CONNECTION> --alert-email you@example.com
python snowflake/run_intelligence.py --database SINGAPORE_RETAIL_CUSTOMER_360_AWS --platform aws --warehouse <XS_WAREHOUSE> --connection <CONNECTION> --alert-email you@example.com --files 07_deploy_app.sql --compute-pool <COMPUTE_POOL>
python quicksight/build_dashboards.py --database SINGAPORE_RETAIL_CUSTOMER_360_AWS --account <AWS_ACCOUNT_ID> --principal-arn <QUICKSIGHT_USER_ARN> --data-source-arn <DATA_SOURCE_ARN> --prefix sg-retail-customer-360 --apply --update --with-topic
```

During a demo:

```sql
CALL APP.SIMULATE_ENGAGEMENT(20);   -- Snowflake only: add live events to RAW.LIVE_ENGAGEMENT
EXECUTE ALERT APP.LIVE_ENGAGEMENT_ALERT;   -- raise the alert email
EXECUTE TASK APP.TASK_REFRESH_CURATED;   -- refresh the curated tables and rescore risk
```

```bash
python aws/publish_engagement.py --count 20   # AWS build: send live events instead of CALL APP.SIMULATE_ENGAGEMENT
```

Other commands:

```bash
python snowflake/smoke_agent_live.py <DATABASE> "<question>" <CONNECTION>   # live Cortex Agent smoke test
python3 docs/build_architecture.py                                         # regenerate both architecture diagrams
npm --prefix app ci && npm --prefix app run build && npm --prefix app start  # local app; set SNOWFLAKE_* env vars as in README.md
```

Teardown:

- Between demos: `ALTER SERVICE APP.SG_RETAIL_CUSTOMER_360_APP SUSPEND`, and `ALTER TASK APP.TASK_SIMULATE_ENGAGEMENT SUSPEND` if you resumed it.
- AWS build: `python aws/teardown_aws.py --database SINGAPORE_RETAIL_CUSTOMER_360_AWS --account <AWS_ACCOUNT_ID> --connection <CONNECTION> --apply` removes the AWS resources and the account-level Bedrock external-access and S3 storage integrations. It does not drop the database, and `build_dashboards.py` never deletes QuickSight resources, so remove the `sg-retail-customer-360` dashboard, datasets and topic in the QuickSight console.
- Finally `DROP DATABASE <DATABASE>`. The email integration `SG_RETAIL_CUSTOMER_360_EMAIL_INT` stays, because both builds use it.

## Hard guardrails

1. **Keep every safety check in `snowflake/run_core.py`.** It accepts only simple uppercase identifiers and databases prefixed `SINGAPORE_RETAIL_CUSTOMER_360_`, refuses databases that already exist, stops before any write on an `--expect-account` mismatch or a warehouse that is not X-Small with auto-suspend of 120 s or less, checks source cardinalities (`RAW.COHORTS` = 48, `RAW.COHORT_DAILY` = 4,320), checks each KPI against a recomputation from RAW, and suspends the dynamic tables it created. Do not weaken, bypass or remove any of these, do not point a build at an existing, live or customer database, and do not add `CREATE OR REPLACE` to `00_setup.sql`.
2. **Substitute only checked values into SQL.** Use `checked_identifier` or `ident` for identifiers and the email regex for `--alert-email`. Never format free text into SQL.
3. **Synthetic data only.** Data is aggregate, fictional and HASH-seeded. Keep the synthetic-data, fictional-company and "not an official Snowflake offering" disclaimers in `README.md` and `demo/demo_script.md`, and the `synthetic: true` flags in the app API routes. Never add real customer, personal or company data; real place names appear only as regions. Business-impact claims come only from the sourced references in `README.md`.
4. **Never hardcode credentials.** No passwords, tokens, keys, account locators, AWS account IDs, ARNs or real email addresses in code, SQL, specs or docs. Use named connections, environment variables for the local app (`.env*` is gitignored), SPCS OAuth inside the service, and placeholders such as `<AWS_ACCOUNT_ID>` and `you@example.com`.
5. **Keep `demo_contract.json` in sync.** A change to a KPI title or formula, table, column, chart binding or object name goes into the contract, the SQL, `app/src/app/page.tsx`, `demo/demo_script.md` and the README Key Demo Numbers in the same commit, and `python scripts/validate_contract.py` must pass. The app shows `Unavailable` rather than hardcoded fallback KPI values; keep it that way.
6. **Keep costs on demand.** X-Small warehouses only; dynamic tables, alerts and tasks stay suspended between demos. Do not add schedules that run continuously.
7. **AWS writes stay guarded.** Keep dry-run defaults, identity checks, prefix-, account- and region-scoped names, the S3 public access block and encryption, and least-privilege IAM.
8. **Do not change core demo logic** (seed generator, ML training windows, KPI formulas) unless you rebuild and refresh every quoted number from the new build.

## Adding or localising a use case

1. Start from the `aws-sea-demo-template` repository ("Use this template" on GitHub) and run `python scripts/new_use_case.py` there to set the new namespace. If you copy this repo instead, name it `aws-<country>-<industry>-<use-case>` and rename by hand.
2. Rename the namespace everywhere: the database prefix in `run_core.validate_target` and `test_run_core.py`, the `sg-retail-customer-360` resource prefix, `SG_RETAIL_CUSTOMER_360_` object and integration names, semantic view and agent names, and `repo` in the contract. `grep -rn "SINGAPORE_RETAIL_CUSTOMER_360\|SG_RETAIL_CUSTOMER_360\|sg-retail-customer-360" .` must come back empty.
3. Localise the setting: fictional company, real cities or regions used only as regions, local currency, personas and SOP documents.
4. Edit `demo_contract.json` first, then `02_raw_tables.sql` to `04_dynamic_tables.sql`, the cardinality and KPI checks in `run_core.py`, the native feed and publisher ID ranges, the app KPI titles and `demo/demo_script.md`.
5. Regenerate the diagrams with `python3 docs/build_architecture.py` and update `app/public/demo_narrative.json`.
6. Run the offline checks until both pass.
7. Build both modes into new isolated databases, run `smoke_agent_live.py`, and copy the Key Demo Numbers and demo script values from the real build. Never invent them.
8. Replace the Business Impact references with sourced, market-relevant ones; keep the disclaimers and `LICENSE`.
9. Tear everything down.
