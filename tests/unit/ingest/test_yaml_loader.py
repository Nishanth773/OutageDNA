from pathlib import Path

import pytest

from outagedna.ingest.errors import InputError
from outagedna.ingest.yaml_loader import LineDict, load_file, load_paths

MULTI = """\
apiVersion: v1
kind: Service
metadata:
  name: a
---
# comment
apiVersion: v1
kind: Service
metadata:
  name: b
spec:
  selector:
    app: b
---
"""


def test_multi_document_file_keeps_document_and_key_lines(write) -> None:
    docs = load_file(write("svc.yaml", MULTI))
    assert [d.data["metadata"]["name"] for d in docs] == ["a", "b"]
    assert docs[0].line == 1
    assert docs[1].line == 7
    spec = docs[1].data["spec"]
    assert isinstance(spec, LineDict)
    assert docs[1].data.line_of("spec") == 11
    assert spec["selector"].line_of("app") == 13


def test_empty_documents_are_skipped(write) -> None:
    assert load_file(write("empty.yaml", "---\n---\n")) == []


def test_invalid_yaml_reports_file_and_line(write) -> None:
    path = write("bad.yaml", "a: 1\nb: [unclosed\n")
    with pytest.raises(InputError, match=r"bad\.yaml:\d+: invalid YAML"):
        load_file(path)


def test_unrendered_helm_template_gets_a_hint(write) -> None:
    path = write("chart.yaml", "metadata:\n  name: {{ .Values.name }}\n")
    with pytest.raises(InputError, match="helm template"):
        load_file(path)


def test_non_mapping_document_is_rejected(write) -> None:
    with pytest.raises(InputError, match="not a mapping"):
        load_file(write("list.yaml", "- a\n- b\n"))


def test_unsafe_tags_are_refused(write) -> None:
    with pytest.raises(InputError):
        load_file(write("evil.yaml", "a: !!python/object/apply:os.system ['true']\n"))


def test_directories_are_walked_in_sorted_order(tmp_path: Path, write) -> None:
    write("b/two.yaml", "kind: B\n")
    write("a/one.yml", "kind: A\n")
    write("a/notes.txt", "ignored")
    docs = load_paths([tmp_path], base=tmp_path)
    assert [d.path for d in docs] == ["a/one.yml", "b/two.yaml"]


def test_missing_path_is_an_input_error(tmp_path: Path) -> None:
    with pytest.raises(InputError, match="no such file"):
        load_paths([tmp_path / "nope"])
