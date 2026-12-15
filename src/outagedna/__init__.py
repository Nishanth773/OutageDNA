"""OutageDNA: pre-deployment detection of cascading failure risks in Kubernetes and Istio."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("outagedna")
except PackageNotFoundError:  # running from a source tree without installation
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
