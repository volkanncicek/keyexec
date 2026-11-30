import json

import pytest

from keyexec import cli, store
from keyexec.errors import UsageError
from keyexec.inject import template_entries


@pytest.mark.usefixtures("tty")
def test_headers_outputs_json(capsys):
    store.set_secret("acme", "tok-1")
    store.set_secret("org.id", "42")
    code = cli.main(["headers", "--header", "Authorization=Bearer {acme}", "--header", "X-Org={org.id}"])
    assert code == 0
    out, err = capsys.readouterr()
    assert json.loads(out) == {"Authorization": "Bearer tok-1", "X-Org": "42"}
    assert err == ""


@pytest.mark.usefixtures("no_tty")
def test_headers_brace_escapes(capsys):
    store.set_secret("acme", "v")
    assert cli.main(["headers", "--header", "X-Raw={{literal}} {acme} }}"]) == 0
    assert json.loads(capsys.readouterr().out) == {"X-Raw": "{literal} v }"}


@pytest.mark.usefixtures("no_tty")
def test_headers_value_with_equals(capsys):
    store.set_secret("acme", "a=b")
    assert cli.main(["headers", "--header", "X=k={acme}"]) == 0
    assert json.loads(capsys.readouterr().out) == {"X": "k=a=b"}


@pytest.mark.usefixtures("no_tty")
def test_headers_missing_entry(capsys):
    assert cli.main(["headers", "--header", "Authorization=Bearer {nope}"]) == 3
    out, err = capsys.readouterr()
    assert out == ""
    assert "nope" in err


@pytest.mark.parametrize("template", ["{acme", "acme}", "{Bad}", "{acme:>5}", "{acme!r}", "{}"])
def test_template_rejects_malformed(template):
    with pytest.raises(UsageError):
        template_entries(template)


@pytest.mark.parametrize("spec", ["NoEquals", "=value", "Bad Name=x"])
@pytest.mark.usefixtures("no_tty")
def test_headers_rejects_bad_spec(spec):
    assert cli.main(["headers", "--header", spec]) == 2


@pytest.mark.usefixtures("no_tty")
def test_headers_requires_one():
    assert cli.main(["headers"]) == 2
