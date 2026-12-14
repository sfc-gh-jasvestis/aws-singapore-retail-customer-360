"""Offline check that demo_contract.json matches the SQL, app, demo script and safety guards.

No Snowflake or AWS session. Usage: python scripts/validate_contract.py
Prints one line per problem and exits 1 if there are any.
"""
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'snowflake'))
from run_core import validate_target  # noqa: E402

REQUIRED_KEYS = ('version', 'repo', 'operation', 'data_classification', 'grains', 'metrics', 'chart_bindings',
                 'freshness', 'required_capabilities', 'builds')
OBJECT = re.compile(r'\b(?:RAW|CURATED|ML|APP|SEARCH)\.[A-Z][A-Z0-9_]*\b')
CREATED = re.compile(r'\bCREATE\b[^;(]*?\b((?:RAW|CURATED|ML|APP|SEARCH)\.[A-Z][A-Z0-9_]*)\b')
WORD = re.compile(r'\b[A-Z][A-Z0-9_]*\b')
SQL_FUNCTIONS = {'SUM', 'COUNT', 'LEAST', 'GREATEST', 'MAX', 'MIN', 'AVG', 'ROUND', 'NULLIF'}


def columns(expression):
    """Bare column names in a contract expression, without functions or schema-qualified objects."""
    return {w for w in WORD.findall(OBJECT.sub(' ', expression)) if w not in SQL_FUNCTIONS}


def formula(metric):
    """Metrics are either 'Title': 'formula' or 'id': {'formula': ..., 'unit': ...}."""
    return metric.get('formula', '') if isinstance(metric, dict) else metric


def kpi_titles_in_sql(sql):
    statement = re.search(r'CREATE DYNAMIC TABLE CURATED\.KPI_SUMMARY\b.*?;', sql, re.S)
    if not statement:
        return None
    return re.findall(r"SELECT\s+\d+(?:\s+AS\s+SORT_ORDER)?,\s*'([^']+)'", statement.group(0))


def kpi_titles_in_app(page):
    titles = set(re.findall(r"kpiVal\('([^']+)'\)", page))
    for group in re.findall(r'\[([^\]]+)\]\.map\(\(title\)', page):
        titles.update(re.findall(r"'([^']+)'", group))
    return titles


def kpi_titles_in_script(script):
    section = re.search(r'^## KPI cards.*?(?=^## )', script, re.S | re.M)
    if not section:
        return None
    rows = re.findall(r'^\|\s*([^|]+?)\s*\|', section.group(0), re.M)
    return [r for r in rows if r != 'Card' and not set(r) <= set('-: ')]


def problems(root=ROOT):
    contract = json.loads((root / 'demo_contract.json').read_text())
    missing = [key for key in REQUIRED_KEYS if key not in contract]
    if missing:
        return [f'contract is missing keys: {", ".join(missing)}']
    found = []
    sql = '\n'.join(path.read_text() for path in sorted((root / 'snowflake').glob('*.sql')))
    build_code = sql + '\n'.join(path.read_text() for path in sorted((root / 'aws').glob('*.py')))
    created = set(CREATED.findall(build_code))
    sql_words = set(WORD.findall(sql))

    repo = os.environ.get('GITHUB_REPOSITORY', '').rpartition('/')[2]
    if repo and contract['repo'] != repo:
        found.append(f"contract repo '{contract['repo']}' does not match repository '{repo}'")
    if 'synthetic' not in contract['data_classification'].lower():
        found.append('data_classification must state that the data is synthetic')

    for name in sorted(set(OBJECT.findall(json.dumps(contract))) - created):
        found.append(f'{name} is named in the contract but no build script creates it')

    metrics = contract['metrics']
    for name, metric in metrics.items():
        if not formula(metric):
            found.append(f"metric '{name}' has no formula")
        for column in sorted(columns(formula(metric)) - sql_words):
            found.append(f"metric '{name}' uses {column}, which is not in snowflake/*.sql")
    for chart, binding in contract['chart_bindings'].items():
        for column in sorted(columns(' '.join(binding)) - sql_words):
            found.append(f"chart '{chart}' binds {column}, which is not in snowflake/*.sql")

    sql_titles = kpi_titles_in_sql(sql)
    if not sql_titles:
        return found + ['CURATED.KPI_SUMMARY definition not found in snowflake/*.sql']
    # Title-keyed contracts must list exactly the KPI cards; id-keyed contracts may define extra metrics.
    if all(isinstance(metric, str) for metric in metrics.values()) and sorted(sql_titles) != sorted(metrics):
        found.append(f'CURATED.KPI_SUMMARY titles {sorted(sql_titles)} differ from contract metrics {sorted(metrics)}')

    for title in sorted(kpi_titles_in_app((root / 'app/src/app/page.tsx').read_text()) - set(sql_titles)):
        found.append(f"app KPI card '{title}' is not a CURATED.KPI_SUMMARY title")

    script_titles = kpi_titles_in_script((root / 'demo/demo_script.md').read_text())
    if script_titles is None:
        found.append("demo/demo_script.md has no '## KPI cards' table")
    elif sorted(script_titles) != sorted(sql_titles):
        found.append(f'demo script KPI cards {sorted(script_titles)} differ from CURATED.KPI_SUMMARY {sorted(sql_titles)}')

    builds = contract['builds']
    if set(builds) != {'snowflake', 'aws'}:
        found.append(f"builds must be exactly 'snowflake' and 'aws', got {sorted(builds)}")
    for mode, build in builds.items():
        try:
            validate_target(build.get('database', ''), 'CONTRACT_CHECK_WH')
        except ValueError as error:
            found.append(f"build '{mode}' database is rejected by run_core.py: {error}")
        if build.get('app_setting') != f'DEMO_PLATFORM={mode}':
            found.append(f"build '{mode}' app_setting must be DEMO_PLATFORM={mode}")
    if len({build.get('database') for build in builds.values()}) != len(builds):
        found.append('each build needs its own isolated database')

    readme = (root / 'README.md').read_text()
    for phrase in ('synthetic', 'not an official Snowflake offering'):
        if phrase not in readme:
            found.append(f"README.md must keep the '{phrase}' disclaimer")
    return found


def main():
    found = problems()
    for problem in found:
        print(f'FAIL {problem}')
    if found:
        return 1
    contract = json.loads((ROOT / 'demo_contract.json').read_text())
    print(f"OK demo_contract.json: {len(contract['metrics'])} metrics, {len(contract['chart_bindings'])} chart bindings, "
          f"{len(set(OBJECT.findall(json.dumps(contract))))} objects, {len(contract['builds'])} builds")
    return 0


if __name__ == '__main__':
    sys.exit(main())
