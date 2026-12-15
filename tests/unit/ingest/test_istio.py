from datetime import timedelta

import pytest

from outagedna.ingest import istio_defaults
from outagedna.ingest.common import ParseProblem
from outagedna.ingest.istio import parse_destination_rule, parse_virtual_service
from outagedna.ingest.yaml_loader import load_file
from outagedna.models.inventory import Origin

VS = """\
apiVersion: networking.istio.io/v1
kind: VirtualService
metadata:
  name: payment
  namespace: shop
spec:
  hosts: [payment]
  http:
    - route:
        - destination: {host: payment}
      timeout: 3s
      retries:
        attempts: 3
        perTryTimeout: 500ms
        retryOn: 5xx
    - match:
        - headers: {x-canary: {exact: "1"}}
      route:
        - destination: {host: payment}
"""


def _doc(write, text: str):
    return load_file(write("x.yaml", text))[0]


def test_virtual_service_routes(write) -> None:
    vs = parse_virtual_service(_doc(write, VS), "default")
    assert vs.applies_to_mesh
    first, second = vs.http
    assert first.timeout == timedelta(seconds=3)
    assert first.retries is not None
    assert first.retries.total_tries == 4
    assert first.retries.per_try_timeout == timedelta(milliseconds=500)
    assert (first.retries.retry_on, first.retries.retry_on_origin) == ("5xx", Origin.EXPLICIT)
    assert first.retries.source.line == 13  # the attempts line
    assert first.destination_hosts == ["payment"]
    assert not first.has_match
    assert second.has_match
    assert second.retries is None  # mesh default applies
    assert second.timeout is None


def test_retry_on_default_when_unset(write) -> None:
    vs = parse_virtual_service(_doc(write, VS.replace("        retryOn: 5xx\n", "")), "default")
    retries = vs.http[0].retries
    assert retries is not None
    assert retries.retry_on == istio_defaults.VIRTUAL_SERVICE_DEFAULT_RETRY_ON
    assert retries.retry_on_origin == Origin.PLATFORM_DEFAULT


def test_gateway_only_virtual_service(write) -> None:
    text = VS.replace("  hosts: [payment]\n", "  hosts: [payment]\n  gateways: [shop-gw]\n")
    assert not parse_virtual_service(_doc(write, text), "default").applies_to_mesh


def test_bad_timeout_reports_its_line(write) -> None:
    with pytest.raises(ParseProblem) as info:
        parse_virtual_service(_doc(write, VS.replace("timeout: 3s", "timeout: soon")), "default")
    assert info.value.line == 11


def test_destination_rule_policies(write) -> None:
    text = (
        "apiVersion: networking.istio.io/v1\nkind: DestinationRule\nmetadata:\n  name: p\n"
        "spec:\n  host: payment\n  trafficPolicy:\n    connectionPool:\n      http:\n"
        "        maxRetries: 10\n    outlierDetection:\n      consecutive5xxErrors: 5\n"
    )
    dr = parse_destination_rule(_doc(write, text), "shop")
    assert (dr.host, dr.max_retries, dr.has_outlier_detection) == ("payment", 10, True)
    assert dr.has_connection_pool
    assert not dr.has_subsets_or_port_settings


def test_destination_rule_without_policy(write) -> None:
    text = (
        "apiVersion: networking.istio.io/v1\nkind: DestinationRule\n"
        "metadata:\n  name: p\nspec:\n  host: payment\n"
    )
    dr = parse_destination_rule(_doc(write, text), "shop")
    assert (dr.max_retries, dr.has_outlier_detection, dr.has_connection_pool) == (
        None,
        False,
        False,
    )


def test_pinned_defaults_match_istio_docs() -> None:
    # Values checked against istio/api release-1.32; see istio_defaults module docstring.
    assert istio_defaults.MESH_DEFAULT_RETRY_ATTEMPTS == 2
    assert istio_defaults.ROUTE_TIMEOUT is None
    assert istio_defaults.DEFAULT_MAX_RETRIES == 4294967295
