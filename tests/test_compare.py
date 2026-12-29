from aegis import explain
from aegis.compare import marked


def test_only_the_changed_part_is_marked():
    old, new = marked("v=DMARC1; p=none; rua=mailto:a@example.com", "v=DMARC1;p=quarantine; rua=mailto:a@example.com")
    assert [t.strip() for t, differs in old if differs] == ["p=none;"] and [t.strip() for t, differs in new if differs] == ["p=quarantine;"]
    old, new = marked("v=spf1 mx -all", "v=spf1 mx include:_spf.example.net -all")
    assert not any(d for _, d in old) and "".join(t for t, d in new if d).strip() == "include:_spf.example.net"
    assert "".join(t for t, _ in new) == "v=spf1 mx include:_spf.example.net -all", "the text must stay ready to copy"
    assert marked("", "v=spf1 -all")[0] == []


def test_every_part_of_a_dmarc_record_is_explained():
    parts = explain.tags("v=DMARC1; p=Reject ; foo=bar; rua")
    assert [p for p, _ in parts] == ["v=DMARC1", "p=Reject", "foo=bar", "rua"]
    assert "refuse" in parts[1][1] and "ignore" in parts[2][1]
