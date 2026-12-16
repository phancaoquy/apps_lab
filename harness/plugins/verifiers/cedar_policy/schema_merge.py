"""Plugin-local re-export of Core additive Cedar schema merger."""

from harness.core.policies.schema_merge import (
    SchemaMergeConflictError,
    merge_cedar_schemas,
)

__all__ = ["SchemaMergeConflictError", "merge_cedar_schemas"]
