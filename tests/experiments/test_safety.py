import pytest

from outagedna.experiments.safety import SANDBOX_LABEL, SafetyError, check_sandbox

OK = {SANDBOX_LABEL: "true"}


@pytest.mark.parametrize("context", ["kind-outagedna", "k3d-dev", "minikube", "docker-desktop"])
def test_local_context_with_label_passes(context: str) -> None:
    check_sandbox(context, "shop", OK)


@pytest.mark.parametrize(
    "context", ["prod", "gke_project_europe-west1_prod", "arn:aws:eks:x:cluster/prod", ""]
)
def test_non_local_context_is_refused(context: str) -> None:
    with pytest.raises(SafetyError, match="not a local sandbox"):
        check_sandbox(context, "shop", OK)


@pytest.mark.parametrize("labels", [{}, {SANDBOX_LABEL: "false"}, {SANDBOX_LABEL: "yes"}])
def test_namespace_without_label_is_refused(labels: dict[str, str]) -> None:
    with pytest.raises(SafetyError, match="not labelled"):
        check_sandbox("kind-x", "shop", labels)


@pytest.mark.parametrize("namespace", ["default", "kube-system", "istio-system"])
def test_protected_namespaces_are_refused_even_with_label(namespace: str) -> None:
    with pytest.raises(SafetyError, match="refusing"):
        check_sandbox("kind-x", namespace, OK)
