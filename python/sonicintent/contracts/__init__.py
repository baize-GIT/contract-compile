"""SonicIntent data contracts: schemas, typed models, checker.

    from sonicintent.contracts import check_documents, SCHEMAS
"""
from .definitions import CONTRACT_VERSION, FILENAMES, SCHEMA_CONST, SCHEMAS
from .schema import Issue, validate


def check_documents(*args, **kwargs):
    from .check import check_documents as _f   # lazy: keeps `python -m ...check` free of runpy warnings
    return _f(*args, **kwargs)


def find_documents(*args, **kwargs):
    from .check import find_documents as _f
    return _f(*args, **kwargs)

__all__ = ["CONTRACT_VERSION", "FILENAMES", "SCHEMA_CONST", "SCHEMAS", "Issue",
           "check_documents", "find_documents", "validate"]
