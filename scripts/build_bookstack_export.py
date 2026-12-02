"""
Assemble the documentation into a BookStack-importable book.

    python -m scripts.build_bookstack_export
    python -m scripts.build_bookstack_export --output /tmp/book.zip

Output: a ZIP in BookStack's portable export format (data.json with a
book -> chapters -> pages tree, Markdown page content) that BookStack
imports directly (Books, Import). The repository stays the source of
truth; rebuild and re-import after documentation changes.

The script also regenerates docs/CODE_INDEX.md, an index of every
module, class and function in the application and scripts, read from
the source with the ast module so it cannot drift from the code.

Cross-references between documents (relative Markdown links to other
included files) are rewritten to BookStack's [[bsexport:page:ID]]
form, so they survive import as real links.
"""

import argparse
import ast
import json
import posixpath
import re
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent

BOOK_NAME = "MiSOC Provisioning"
BOOK_DESCRIPTION = (
    "<p>Operator, administrator, troubleshooting and engineering handbook "
    "for the MiSOC Provisioning application, which turns one onboarding "
    "or offboarding request into a BMC Helix Change Request with a task "
    "per applicable system.</p><p>Generated from the application "
    "repository by <code>scripts/build_bookstack_export.py</code>. Edit "
    "the Markdown in the repository and re-import; do not edit here.</p>"
)

DEFAULT_OUTPUT = ROOT / "docs" / "bookstack" / "misoc-provisioning-bookstack.zip"
CODE_INDEX_PATH = ROOT / "docs" / "CODE_INDEX.md"

# (chapter name, chapter description, [(source path, page name override)])
# Order here is the order in BookStack. A None page name uses the file's
# first heading.
STRUCTURE: List[Tuple[str, str, List[Tuple[str, Optional[str]]]]] = [
    (
        "Start here",
        "What the application does and how this handbook is organised.",
        [
            ("README.md", "Overview and quick start"),
            ("docs/README.md", "How to use this handbook"),
            ("docs/CLONE_TO_PRODUCTION.md", None),
        ],
    ),
    (
        "Operating the application",
        "For the people who create onboarding and offboarding requests.",
        [
            ("docs/OPERATOR_GUIDE.md", None),
            ("docs/CLI_CONSOLE.md", None),
        ],
    ),
    (
        "Administration",
        "Installing, configuring, deploying and maintaining the service.",
        [
            ("docs/ADMINISTRATOR_GUIDE.md", None),
            ("deploy/podman/README.md", "Containers with Microsoft Entra ID sign-in"),
            ("docs/LOCAL_LAUNCHER.md", None),
            ("docs/VARIABLES.md", None),
            (".env.example", "Configuration template (.env.example)"),
        ],
    ),
    (
        "Troubleshooting",
        "Symptom-first recovery procedures and the commands behind them.",
        [
            ("docs/RUNBOOK.md", None),
            ("docs/COMMANDS.md", None),
        ],
    ),
    (
        "Engineering",
        "For developers changing the code.",
        [
            ("docs/DEVELOPER_GUIDE.md", None),
            ("docs/MODULE_REFERENCE.md", None),
            ("docs/CODE_INDEX.md", None),
            ("docs/SCRIPTS_REFERENCE.md", None),
            ("scripts/diagnostics/README.md", "Diagnostic scripts catalogue"),
        ],
    ),
    (
        "Reference",
        "The workbook format and the live validation record.",
        [
            ("docs/MATRIX_SCHEMA.md", None),
            ("docs/LIVE_TEST_CHECKLIST.md", None),
        ],
    ),
]

CODE_INDEX_SOURCES = ("app", "config", "scripts", "wsgi.py", "launch.py")

_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_H1 = re.compile(r"^#\s+(.+?)\s*$", re.MULTILINE)


# ---------------------------------------------------------------------
# CODE INDEX
# ---------------------------------------------------------------------

def _first_line(doc: Optional[str]) -> str:
    """First paragraph of a docstring, joined onto one line."""

    if not doc:
        return ""
    paragraph: List[str] = []
    for line in doc.strip().splitlines():
        line = line.strip()
        if not line:
            if paragraph:
                break
            continue
        paragraph.append(line)
    return " ".join(paragraph)


def _signature(node: ast.AST) -> str:
    args = node.args
    parts: List[str] = []
    positional = args.posonlyargs + args.args
    defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    for arg, default in zip(positional, defaults):
        text = arg.arg
        if default is not None:
            text += "=" + ast.unparse(default)
        parts.append(text)
    if args.vararg:
        parts.append("*" + args.vararg.arg)
    elif args.kwonlyargs:
        parts.append("*")
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        text = arg.arg
        if default is not None:
            text += "=" + ast.unparse(default)
        parts.append(text)
    if args.kwarg:
        parts.append("**" + args.kwarg.arg)
    returns = f" -> {ast.unparse(node.returns)}" if node.returns else ""
    return f"({', '.join(parts)}){returns}"


def _module_paths(root: Path) -> List[Path]:
    paths: List[Path] = []
    for source in CODE_INDEX_SOURCES:
        path = root / source
        if path.is_file():
            paths.append(path)
        else:
            paths.extend(
                p for p in sorted(path.rglob("*.py"))
                if "__pycache__" not in p.parts
            )
    return paths


def build_code_index(root: Path = ROOT) -> str:
    lines = [
        "# Code index",
        "",
        "Every module, class and function in the application and its "
        "scripts, with the first line of its docstring. Generated by "
        "`scripts/build_bookstack_export.py` from the source; do not edit "
        "by hand. Private names (leading underscore) are included because "
        "troubleshooting often leads to them.",
        "",
    ]
    for path in _module_paths(root):
        rel = path.relative_to(root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        summary = _first_line(ast.get_docstring(tree))
        if not summary and not any(
            isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef, ast.Assign))
            for n in tree.body
        ):
            # An empty package marker says nothing worth indexing.
            continue
        lines.append(f"## `{rel}`")
        lines.append("")
        if summary:
            lines.extend([summary, ""])
        entries = 0
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                entries += 1
                bases = ", ".join(ast.unparse(b) for b in node.bases)
                head = f"- **class `{node.name}`**"
                if bases:
                    head += f" (`{bases}`)"
                doc = _first_line(ast.get_docstring(node))
                lines.append(head + (f": {doc}" if doc else ""))
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        doc = _first_line(ast.get_docstring(item))
                        lines.append(
                            f"  - `{item.name}{_signature(item)}`"
                            + (f": {doc}" if doc else "")
                        )
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                entries += 1
                doc = _first_line(ast.get_docstring(node))
                lines.append(
                    f"- `{node.name}{_signature(node)}`"
                    + (f": {doc}" if doc else "")
                )
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id.isupper():
                        entries += 1
                        lines.append(f"- constant `{target.id}`")
        if entries == 0:
            lines.append("- (no public definitions)")
        lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------
# PAGES
# ---------------------------------------------------------------------

def _page_body(source: Path, text: str) -> Tuple[str, str]:
    """Return (title from first H1 or file name, body without that H1)."""

    if source.suffix.lower() != ".md":
        return source.name, (
            f"Contents of `{source.as_posix()}` at the time of export.\n\n"
            f"```\n{text.rstrip()}\n```\n"
        )
    match = _H1.search(text)
    if not match:
        return source.stem.replace("_", " ").title(), text
    title = match.group(1).strip()
    body = text[: match.start()] + text[match.end():]
    return title, body.lstrip("\n")


def _rewrite_links(
    body: str, source_rel: str, page_ids: Dict[str, int]
) -> Tuple[str, List[str]]:
    """Turn relative links to included documents into bsexport links."""

    unresolved: List[str] = []
    base = posixpath.dirname(source_rel)

    def replace(match: "re.Match[str]") -> str:
        label, target = match.group(1), match.group(2)
        if "://" in target or target.startswith("#") or target.startswith("mailto:"):
            return match.group(0)
        path, _, fragment = target.partition("#")
        resolved = posixpath.normpath(posixpath.join(base, path)) if path else source_rel
        if resolved in page_ids:
            return f"[{label}]([[bsexport:page:{page_ids[resolved]}]])"
        if path.endswith(".md"):
            unresolved.append(target)
        return match.group(0)

    return _LINK.sub(replace, body), unresolved


def _repo_version(root: Path) -> str:
    try:
        return subprocess.run(
            ["git", "-C", str(root), "describe", "--always", "--dirty"],
            check=True, capture_output=True, text=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def build_export(root: Path = ROOT, output: Path = DEFAULT_OUTPUT,
                 write_code_index: bool = True) -> Dict:
    """Build the ZIP and return the data.json structure that was written."""

    if write_code_index:
        (root / "docs" / "CODE_INDEX.md").write_text(
            build_code_index(root), encoding="utf-8"
        )

    version = _repo_version(root)
    next_id = 1
    page_ids: Dict[str, int] = {}
    for _, _, pages in STRUCTURE:
        for source_rel, _ in pages:
            page_ids[source_rel] = next_id
            next_id += 1

    chapters = []
    unresolved_all: List[str] = []
    for priority, (name, description, pages) in enumerate(STRUCTURE, start=1):
        chapter_pages = []
        for page_priority, (source_rel, name_override) in enumerate(pages, start=1):
            source = root / source_rel
            text = source.read_text(encoding="utf-8")
            title, body = _page_body(Path(source_rel), text)
            body, unresolved = _rewrite_links(body, source_rel, page_ids)
            unresolved_all.extend(f"{source_rel}: {u}" for u in unresolved)
            chapter_pages.append({
                "id": page_ids[source_rel],
                "name": name_override or title,
                "markdown": body,
                "priority": page_priority,
                "tags": [
                    {"name": "source", "value": source_rel},
                    {"name": "repository-version", "value": version},
                ],
            })
        chapters.append({
            "id": next_id,
            "name": name,
            "description_html": f"<p>{description}</p>",
            "priority": priority,
            "pages": chapter_pages,
        })
        next_id += 1

    data = {
        "instance": {
            "id": "misoc-provisioning-repository",
            "version": version,
        },
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "book": {
            "id": next_id,
            "name": BOOK_NAME,
            "description_html": BOOK_DESCRIPTION,
            "chapters": chapters,
            "pages": [],
            "tags": [
                {"name": "repository-version", "value": version},
                {"name": "generated-by", "value": "scripts/build_bookstack_export.py"},
            ],
        },
    }

    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("data.json", json.dumps(data, indent=2, ensure_ascii=False))
        # BookStack expects the directory to exist even with no files.
        archive.writestr(zipfile.ZipInfo("files/"), b"")

    data["_unresolved_links"] = unresolved_all
    return data


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build the BookStack-importable documentation book."
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--no-code-index", action="store_true",
        help="Do not regenerate docs/CODE_INDEX.md first.",
    )
    args = parser.parse_args(argv)

    data = build_export(ROOT, args.output, write_code_index=not args.no_code_index)
    pages = sum(len(c["pages"]) for c in data["book"]["chapters"])
    print(f"Wrote {args.output} ({len(data['book']['chapters'])} chapters, {pages} pages)")
    for item in data["_unresolved_links"]:
        print(f"  warning: link to a document not in the book: {item}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
