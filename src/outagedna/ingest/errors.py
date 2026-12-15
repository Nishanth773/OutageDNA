"""Errors raised for inputs OutageDNA cannot read at all."""


class InputError(Exception):
    """An input file is missing, unreadable or malformed. Maps to exit code 2."""
