"""scripts/verify_chain.py exit codes and output."""
import json

import pytest

from scripts import verify_chain


@pytest.fixture
def decided(make):
    mentor = make.mentor()
    for _ in range(3):
        make.decide(make.verification(make.internship(make.student(mentor)), mentor))


@pytest.mark.parametrize('engine', ['python', 'sql', 'both'])
def test_valid_chain_exits_zero(database, decided, capsys, engine):
    assert verify_chain.main(['--database-url', database, '--engine', engine]) == 0
    assert 'VALID' in capsys.readouterr().out


def test_tampered_chain_exits_one_and_names_the_row(database, decided, db, capsys):
    with db.cursor() as cur:
        cur.execute('SET session_replication_role = replica')
        cur.execute("UPDATE verification_ledger SET action = 'REJECT' WHERE chain_seq = 2")
        cur.execute('SET session_replication_role = DEFAULT')
    assert verify_chain.main(['--database-url', database, '--engine', 'both', '--all']) == 1
    out = capsys.readouterr().out
    assert 'BROKEN' in out and 'chain_seq=2' in out

    assert verify_chain.main(['--database-url', database, '--json']) == 1
    report = json.loads(capsys.readouterr().out)
    assert report['python']['first_broken']['chain_seq'] == 2


def test_missing_database_url_is_a_usage_error(monkeypatch):
    monkeypatch.delenv('DATABASE_URL', raising=False)
    monkeypatch.setattr(verify_chain, 'load_dotenv', lambda: None)
    with pytest.raises(SystemExit) as exc:
        verify_chain.main([])
    assert exc.value.code == 2
