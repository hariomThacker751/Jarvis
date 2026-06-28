"""
core/ — Autonerve v2 foundation layer.

Modules
-------
models.py        typed domain entities (no deps beyond stdlib)
db.py            thread-safe SQLite manager + full v2 schema
store.py         typed repository layer (the only place that knows SQL)
permissions.py   capability + policy model (the trust boundary)
audit.py         append-only audit log
migration.py     one-time v1->v2 data migration (idempotent, lossless)

This package has ZERO hard dependencies beyond the Python stdlib, so it can be
imported, tested, and reasoned about in complete isolation from FastAPI,
LangChain, and the browser stack.
"""
from . import models, db, store, permissions, audit, migration  # noqa: F401

__all__ = ["models", "db", "store", "permissions", "audit", "migration"]
