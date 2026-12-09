"""Built-in modules. Adding a module = adding a package here and listing its manifest below."""

from rvcc.core.contract import ModuleManifest


def builtin_manifests() -> list[ModuleManifest]:
    from rvcc.modules.checklist import manifest as checklist
    from rvcc.modules.control_center import manifest as control_center

    return [control_center, checklist]
