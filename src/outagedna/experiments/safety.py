"""The safety gate. Every cluster action in this package goes through check_sandbox.

Experiments run only when BOTH hold:
1. the kube context name marks a local throwaway cluster (kind, k3d, minikube,
   docker-desktop), and
2. the target namespace carries the label outagedna.io/sandbox=true.

There is no flag to skip the gate. Never run experiments against production.
"""

SANDBOX_LABEL = "outagedna.io/sandbox"
LOCAL_CONTEXT_PREFIXES = ("kind-", "k3d-", "minikube", "docker-desktop")
PROTECTED_NAMESPACES = frozenset(
    {"default", "kube-system", "kube-public", "kube-node-lease", "istio-system"}
)


class SafetyError(Exception):
    """The cluster or namespace is not a sandbox. Nothing was changed."""


def check_target(context: str, namespace: str) -> None:
    """Checks that need no cluster access. Run before any kubectl call."""
    if not context.startswith(LOCAL_CONTEXT_PREFIXES):
        raise SafetyError(
            f"kube context {context!r} is not a local sandbox cluster; experiments run only "
            f"on contexts starting with {', '.join(LOCAL_CONTEXT_PREFIXES)}"
        )
    if namespace in PROTECTED_NAMESPACES:
        raise SafetyError(f"refusing to run experiments in namespace {namespace!r}")


def check_sandbox(context: str, namespace: str, namespace_labels: dict[str, str]) -> None:
    check_target(context, namespace)
    if namespace_labels.get(SANDBOX_LABEL) != "true":
        raise SafetyError(
            f"namespace {namespace!r} is not labelled {SANDBOX_LABEL}=true; label it only if "
            "it is a disposable sandbox: "
            f"kubectl --context {context} label namespace {namespace} {SANDBOX_LABEL}=true"
        )
