"""The documentation book builds and is well-formed for BookStack import."""

import json
import re
import zipfile

from scripts import build_bookstack_export as builder

ROOT = builder.ROOT


def test_every_source_document_exists():
    for _, _, pages in builder.STRUCTURE:
        for source, _ in pages:
            assert (ROOT / source).exists(), source


def test_export_structure_and_links(tmp_path):
    output = tmp_path / "book.zip"
    data = builder.build_export(ROOT, output, write_code_index=False)

    with zipfile.ZipFile(output) as archive:
        names = archive.namelist()
        assert "data.json" in names
        assert "files/" in names
        loaded = json.loads(archive.read("data.json"))

    assert loaded["instance"]["id"] and loaded["instance"]["version"]
    book = loaded["book"]
    assert book["name"] == "MiSOC Provisioning"
    assert [c["name"] for c in book["chapters"]] == [
        "Start here", "Operating the application", "Administration",
        "Troubleshooting", "Engineering", "Reference",
    ]

    ids = set()
    for chapter in book["chapters"]:
        assert chapter["pages"], chapter["name"]
        for page in chapter["pages"]:
            assert page["name"] and page["markdown"].strip()
            assert page["id"] not in ids
            ids.add(page["id"])
            # No page keeps a duplicate H1 that BookStack would show twice.
            assert not page["markdown"].lstrip().startswith("# ")
            # Every bsexport reference points at a page in the book.
            for ref in re.findall(r"\[\[bsexport:page:(\d+)\]\]", page["markdown"]):
                assert int(ref) in {
                    p["id"] for c in book["chapters"] for p in c["pages"]
                }, ref

    # Every relative link between the handbook's own documents resolved.
    assert data["_unresolved_links"] == []


def test_code_index_covers_the_application():
    text = builder.build_code_index(ROOT)
    assert "## `app/webapp.py`" in text
    assert "`create_app(" in text
    assert "class `ProvisioningExecutor`" in text
    assert "## `scripts/diagnostics/inspect_support_groups.py`" in text
    assert "## `wsgi.py`" in text
