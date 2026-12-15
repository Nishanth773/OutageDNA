import pytest

from outagedna.ingest.hosts import HostResolver

RESOLVER = HostResolver(
    internal=frozenset({"shop/payment", "billing/ledger"}),
    externals={"api.cardprocessor.example": "ext/card-processor"},
)


@pytest.mark.parametrize(
    ("host", "namespace", "expected"),
    [
        ("payment", "shop", "shop/payment"),
        ("payment.shop", "other", "shop/payment"),
        ("payment.shop.svc", "other", "shop/payment"),
        ("payment.shop.svc.cluster.local", "other", "shop/payment"),
        ("PAYMENT.shop.svc.cluster.local", "other", "shop/payment"),
        ("ledger.billing", "shop", "billing/ledger"),
        ("api.cardprocessor.example", "shop", "ext/card-processor"),
        ("payment", "billing", None),  # short name resolves in the caller's namespace
        ("payment.shop.svc.example.org", "shop", None),
        ("*.shop.svc.cluster.local", "shop", None),
        ("unknown", "shop", None),
        ("", "shop", None),
    ],
)
def test_resolve(host: str, namespace: str, expected: str | None) -> None:
    assert RESOLVER.resolve(host, namespace) == expected
