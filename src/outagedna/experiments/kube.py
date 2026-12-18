"""A thin kubectl wrapper. Every call names the context and namespace explicitly.

The command runner is injectable so tests can check exactly which commands would run.
"""

import json
import subprocess
from collections.abc import Callable
from typing import Any

Runner = Callable[[list[str], str | None], str]


class KubectlError(Exception):
    pass


def subprocess_runner(args: list[str], stdin: str | None) -> str:
    proc = subprocess.run(args, input=stdin, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise KubectlError(f"{' '.join(args)}: {proc.stderr.strip() or proc.stdout.strip()}")
    return proc.stdout


class Kubectl:
    def __init__(self, context: str, namespace: str, runner: Runner = subprocess_runner):
        self.context = context
        self.namespace = namespace
        self._run = runner

    def __call__(self, *args: str, stdin: str | None = None, namespaced: bool = True) -> str:
        cmd = ["kubectl", "--context", self.context]
        if namespaced:
            cmd += ["--namespace", self.namespace]
        return self._run([*cmd, *args], stdin)

    def namespace_labels(self) -> dict[str, str]:
        out = self("get", "namespace", self.namespace, "-o", "json", namespaced=False)
        data: dict[str, Any] = json.loads(out)
        labels: dict[str, str] = data.get("metadata", {}).get("labels") or {}
        return labels

    def deployment_replicas(self, name: str) -> int:
        return int(self("get", "deployment", name, "-o", "jsonpath={.spec.replicas}") or 0)

    def scale(self, name: str, replicas: int) -> None:
        self("scale", f"deployment/{name}", f"--replicas={replicas}")

    def apply(self, manifest_yaml: str) -> None:
        self("apply", "-f", "-", stdin=manifest_yaml)

    def delete(self, kind: str, name: str) -> None:
        self("delete", kind, name, "--ignore-not-found", "--wait=true")

    def rollout_status(self, name: str, timeout_seconds: int) -> None:
        self("rollout", "status", f"deployment/{name}", f"--timeout={timeout_seconds}s")

    def pod_names(self, selector: str) -> list[str]:
        out = self("get", "pods", "-l", selector, "-o", "name")
        return [line for line in out.splitlines() if line.strip()]

    def wait_job_complete(self, name: str, timeout_seconds: int) -> None:
        self("wait", "--for=condition=complete", f"job/{name}", f"--timeout={timeout_seconds}s")

    def logs(self, ref: str, container: str | None = None) -> str:
        args = ["logs", ref]
        if container:
            args += ["-c", container]
        return self(*args)
