"""
Offline tests for the read-only diagnostic helpers. No network access:
requests.get is replaced with a stub that records the call.
"""

from app.services.matrix_loader import load_matrix
from scripts.diagnostics import inspect_support_groups as groups_mod
from scripts.diagnostics import inspect_tms_task_fields as tms_mod

from tests.conftest import DTMB, task_row, write_workbook


class _Response:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status
        self.ok = status < 400
        self.text = str(payload)

    def json(self):
        return self._payload


def _stub_get(calls, payload, status=200):
    def fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return _Response(payload, status)
    return fake_get


def test_collect_groups_distinct_in_order_with_task_ids(tmp_path):
    path = write_workbook(
        tmp_path / "m.xlsx",
        [
            task_row("a", sequence=1),
            task_row("b", sequence=2, org="CTO", group="Other"),
            task_row("c", sequence=3),
            task_row("d", sequence=4, group=""),
        ],
        review_rows=[],
    )

    result = groups_mod.collect_groups(load_matrix(path))

    assert list(result) == [
        (DTMB, "CIP", "MCS Security Operations"),
        (DTMB, "CTO", "Other"),
    ]
    assert len(result[(DTMB, "CIP", "MCS Security Operations")]) == 2


def test_qualification_quotes_and_escapes_values():
    qual = groups_mod.build_qualification("Co", 'Org "X"', "NS Security/LB")

    assert qual == (
        "'Company' = \"Co\""
        " AND 'Support Organization' = \"Org \"\"X\"\"\""
        " AND 'Support Group Name' = \"NS Security/LB\""
    )


def test_lookup_group_is_a_get_on_support_group_form(monkeypatch):
    calls = []
    monkeypatch.setattr(
        groups_mod.requests,
        "get",
        _stub_get(calls, {"entries": [{"values": {"Status": "Enabled"}}]}),
    )

    matches = groups_mod.lookup_group(
        "https://helix.example", "tok", ("Co", "Org", "Grp"), True
    )

    assert matches == [{"Status": "Enabled"}]
    url, kwargs = calls[0]
    assert url == "https://helix.example/api/arsys/v1/entry/CTM:Support%20Group"
    assert kwargs["params"]["q"] == groups_mod.build_qualification(
        "Co", "Org", "Grp"
    )
    assert kwargs["headers"]["Authorization"] == "AR-JWT tok"


def test_lookup_group_raises_on_http_error(monkeypatch):
    monkeypatch.setattr(
        groups_mod.requests, "get", _stub_get([], {"error": "bad field"}, 400)
    )

    try:
        groups_mod.lookup_group("https://h", "t", ("a", "b", "c"), True)
    except RuntimeError as exc:
        assert "HTTP 400" in str(exc)
    else:
        raise AssertionError("expected RuntimeError")


def test_classify_matches_requires_exactly_one_enabled_record():
    enabled = {"Status": "Enabled"}
    offline = {"Status": "Offline"}

    assert groups_mod.classify_matches([]) == "NOT FOUND"
    assert groups_mod.classify_matches([enabled]) == "OK"
    assert groups_mod.classify_matches([{"Status": 1}]) == "OK"
    assert groups_mod.classify_matches([offline]) == "NOT ENABLED"
    assert groups_mod.classify_matches([{}]) == "NOT ENABLED"
    assert groups_mod.classify_matches([enabled, offline]) == "OK"
    assert groups_mod.classify_matches([enabled, enabled]) == "MULTIPLE"


def test_similar_name_qualifications_full_name_then_last_word():
    assert groups_mod.similar_name_qualifications("MiSAP Keylight") == [
        "'Support Group Name' LIKE \"%MiSAP Keylight%\"",
        "'Support Group Name' LIKE \"%Keylight%\"",
    ]
    assert groups_mod.similar_name_qualifications("Solo") == [
        "'Support Group Name' LIKE \"%Solo%\"",
    ]


def test_find_similar_groups_dedupes_across_searches(monkeypatch):
    calls = []
    record = {"Support Group ID": "SGP1", "Support Organization": "CTO"}
    monkeypatch.setattr(
        groups_mod.requests,
        "get",
        _stub_get(calls, {"entries": [{"values": record}]}),
    )

    found = groups_mod.find_similar_groups(
        "https://h", "t", "CIS Enterprise Monitoring", True
    )

    assert found == [record]
    assert len(calls) == 2
    assert all(c[0].endswith("/CTM:Support%20Group") for c in calls)


def test_matching_fields_ignores_case_whitespace_and_non_strings():
    values = {
        "Assignee Login ID": "RearickM ",
        "Assignee": "Moniqua Rearick",
        "Submitter": "ircma",
        "Priority": 2,
    }

    assert tms_mod.matching_fields(values, "rearickm") == ["Assignee Login ID"]
    assert tms_mod.matching_fields(values, "moniqua rearick") == ["Assignee"]
    assert tms_mod.matching_fields(values, None) == []


def test_is_assignee_field_is_case_insensitive():
    assert tms_mod.is_assignee_field("Assignee Group")
    assert tms_mod.is_assignee_field("zTmpRunAssignment")
    assert not tms_mod.is_assignee_field("Submitter")


def test_fetch_task_queries_task_id(monkeypatch):
    calls = []
    monkeypatch.setattr(
        tms_mod.requests, "get", _stub_get(calls, {"entries": []})
    )

    assert tms_mod.fetch_task("https://h", "t", "TAS001", True) == []
    url, kwargs = calls[0]
    assert url == "https://h/api/arsys/v1/entry/TMS:Task"
    assert kwargs["params"]["q"] == "'Task ID' = \"TAS001\""
