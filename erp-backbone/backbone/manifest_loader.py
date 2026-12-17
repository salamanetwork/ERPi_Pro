"""Bootstrap-safe manifest discovery and loading without Django imports."""
import json
from pathlib import Path

MANIFEST_FILES = [
    "backbone/core_manifest.json",
    *[
        f"modules/{package}/manifest.json"
        for package in ("assets", "workorders", "purchasing", "inventory", "accounting", "sales", "hr", "crm", "supply")
    ],
    "modules/purchasing/suppliers_manifest.json",
    "modules/purchasing/purchase_orders_manifest.json",
    "modules/accounting/supplier_invoices_manifest.json",
    "modules/sales/customers_manifest.json",
    "modules/hr/payroll_manifest.json",
]


def load_builtin_manifests(base_dir: Path, manifest_files=MANIFEST_FILES) -> dict:
    """Load built-in manifests from base_dir and reject duplicate manifest IDs."""
    manifests = {}
    for relative_path in manifest_files:
        manifest = json.loads((Path(base_dir) / relative_path).read_text(encoding="utf-8"))
        module_id = manifest["id"]
        if module_id in manifests:
            raise ValueError(f"Duplicate manifest id: {module_id}")
        manifests[module_id] = manifest
    return manifests


def merge_manifests(builtin_manifests: dict, extension_manifests: dict) -> dict:
    """Combine built-in and extension manifests while rejecting duplicate IDs."""
    merged = {}
    for source_name, group in (("built-in", builtin_manifests), ("extension", extension_manifests)):
        for module_id, manifest in group.items():
            if module_id in merged:
                raise ValueError(f"Duplicate manifest id ({source_name}): {module_id}")
            merged[module_id] = manifest
    return merged
