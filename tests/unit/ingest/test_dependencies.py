import pytest

from outagedna.ingest.dependencies import load_dependencies
from outagedna.ingest.errors import InputError
from outagedna.models.dependencies import Criticality, Fallback

VALID = """\
apiVersion: outagedna.io/v1alpha1
kind: ServiceDependencies
metadata:
  name: shop
spec:
  defaultNamespace: shop
  entrypoints: [frontend]
  services:
    - name: frontend
      calls:
        - target: checkout
        - target: catalog
          criticality: soft
          fallback: cached
    - name: checkout
      calls:
        - target: inventory
          appRetries: {attempts: 2}
  externals:
    - name: card-processor
      host: api.cardprocessor.example
"""


def test_valid_file(write) -> None:
    deps = load_dependencies(write("deps.yaml", VALID))
    frontend = deps.spec.services[0]
    assert frontend.calls[0].criticality == Criticality.HARD  # default
    assert frontend.calls[1].fallback == Fallback.CACHED
    assert deps.spec.services[1].calls[0].app_retries is not None
    names = [s.name for s in deps.internal_services()]
    assert names == ["frontend", "checkout", "catalog", "inventory"]  # leaves are implicit


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("criticality: soft", "criticality: maybe"), r"deps\.yaml:13: .*criticality"),
        (("appRetries: {attempts: 2}", "appRetry: {attempts: 2}"), r"deps\.yaml:18: .*appRetry"),
        (("entrypoints: [frontend]", "entrypoints: [checkout2]"), "entrypoint 'checkout2'"),
        (("- target: catalog", "- target: frontend"), "calls itself"),
        (("- target: catalog", "- target: checkout"), "twice"),
        (("    - name: card-processor", "    - name: checkout"), "more than once"),
        (("apiVersion: outagedna.io/v1alpha1", "apiVersion: v2"), "apiVersion"),
        (("- name: frontend", "- name: Front_End"), "pattern"),
    ],
)
def test_invalid_files_name_the_problem(write, change: tuple[str, str], message: str) -> None:
    path = write("deps.yaml", VALID.replace(*change, 1))
    with pytest.raises(InputError, match=message):
        load_dependencies(path)


def test_multiple_documents_rejected(write) -> None:
    with pytest.raises(InputError, match="exactly one"):
        load_dependencies(write("deps.yaml", VALID + "---\n" + VALID))
