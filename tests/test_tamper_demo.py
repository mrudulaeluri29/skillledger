"""The README's deliberate-failure demo must keep producing what it claims."""
from scripts import tamper_demo
from tests.conftest import TEST_DATABASE_URL, _admin_url


def test_tamper_demo_detects_the_altered_row(database, capsys):
    assert tamper_demo.main(['--server-url', _admin_url(TEST_DATABASE_URL)]) == 0
    out = capsys.readouterr().out
    first, _, second = out.partition('as a superuser')
    assert 'chain VALID: 5 entries' in first
    assert 'append-only: UPDATE is not allowed' in first
    assert 'UPDATE 1' in second
    assert second.count('ledger_id=3 chain_seq=3: stored hash does not match recomputed hash') == 2
    assert '(exit status 1)' in second
