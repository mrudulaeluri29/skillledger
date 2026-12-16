#!/usr/bin/env bash
# Run the k6 load test against a running app and check the ledger afterwards.
#
#   DATABASE_URL=postgresql://... BASE_URL=http://127.0.0.1:5000 scripts/run_loadtest.sh
#
# Writes results/k6-summary.json and results/loadtest.json (ledger entries
# before/after and the chain verifier's report).
set -euo pipefail
cd "$(dirname "$0")/.."

: "${DATABASE_URL:?set DATABASE_URL to the database the app uses}"
BASE_URL="${BASE_URL:-http://127.0.0.1:5000}"
K6="${K6:-k6}"
PY="${PYTHON:-python}"
mkdir -p results

count() { "$PY" - "$DATABASE_URL" <<'PYEOF'
import sys
from sqlalchemy import create_engine, text
url = sys.argv[1].split('?')[0]
with create_engine(url).connect() as c:
    print(c.execute(text('SELECT count(*) FROM skillledger.verification_ledger')).scalar())
PYEOF
}

before=$(count)
echo "ledger entries before: $before"
"$K6" run --no-usage-report -e BASE_URL="$BASE_URL" --summary-export results/k6-summary.json loadtest/k6.js
after=$(count)
echo "ledger entries after:  $after"

verify_url="${DATABASE_URL%%\?*}"
set +e
"$PY" scripts/verify_chain.py --database-url "$verify_url" --engine both --json > results/verify_after_loadtest.json
status=$?
set -e
cat results/verify_after_loadtest.json

"$PY" - "$before" "$after" "$status" <<'PYEOF'
import json, sys
before, after, status = map(int, sys.argv[1:])
k6 = json.load(open('results/k6-summary.json'))
m = k6['metrics']
def endpoint(name):
    d = m.get(f'http_req_duration{{name:{name}}}', {})
    r = m.get(f'http_reqs{{name:{name}}}', {})
    return {'requests': r.get('count'), 'rps': round(r.get('rate', 0), 1),
            'p50_ms': round(d.get('med', 0), 2), 'p95_ms': round(d.get('p(95)', 0), 2)}
report = {
    'total': {'requests': m['http_reqs']['count'], 'rps': round(m['http_reqs']['rate'], 1),
              'p50_ms': round(m['http_req_duration']['med'], 2), 'p95_ms': round(m['http_req_duration']['p(95)'], 2),
              'failed_rate': m['http_req_failed']['value'], 'checks_passed_rate': m['checks']['value']},
    'endpoints': {n: endpoint(n) for n in ['login', 'student_dashboard', 'feed', 'mentor_pending', 'mentor_approve']},
    'ledger_entries_before': before, 'ledger_entries_after': after, 'approvals_recorded': after - before,
    'approve_requests_sent': m.get('approve_requests', {}).get('count'),
    'chain_valid_after': status == 0,
    'verifier': json.load(open('results/verify_after_loadtest.json')),
}
json.dump(report, open('results/loadtest.json', 'w'), indent=2)
print(json.dumps({k: report[k] for k in ('total', 'endpoints', 'approvals_recorded', 'chain_valid_after')}, indent=2))
sys.exit(status)
PYEOF
