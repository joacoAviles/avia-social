from django.core.management import call_command


def test_probe_runs_with_no_accounts(db, capsys):
    call_command("avia_dm_probe")
    assert capsys.readouterr().err == ""
