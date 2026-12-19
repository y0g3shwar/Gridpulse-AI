"""Canonical dataset adapters for GridPulse AI."""

from .base import CANONICAL_COLS, CANONICAL_REQUIRED_COLS, Provenance, validate_canonical
from .opsd import OPSD_PROVENANCE, adapt_opsd
from .tpcodl import TPCODL_PROVENANCE, adapt_tpcodl
from .uci_household import UCI_PROVENANCE, adapt_uci_household

__all__ = [
    "CANONICAL_COLS",
    "CANONICAL_REQUIRED_COLS",
    "Provenance",
    "validate_canonical",
    "TPCODL_PROVENANCE",
    "adapt_tpcodl",
    "UCI_PROVENANCE",
    "adapt_uci_household",
    "OPSD_PROVENANCE",
    "adapt_opsd",
]
