# Modules

Every feature, including the two top-level apps, is a module. The core finds modules through their **manifest** and does not need to know anything else about them.

## The manifest

`rvcc/core/contract.py` defines `ModuleManifest`:

| Field | Purpose |
| --- | --- |
| `id`, `name`, `version`, `description` | Stable identity. Never change `id`. |
| `is_app` | Top-level application (Control Center, Checklist). |
| `depends_on` | Module ids that must be enabled first. |
| `default_enabled` | State on first install. |
| `settings_model` | A Pydantic model. Fields typed `SecretStr` are stored apart from other settings and never returned by the API. |
| `nav` | Navigation entries (`path`, `label`, `icon`, `min_role`). |
| `cards` | Dashboard cards the module offers. The web app renders them by id (`apps/web/src/modules/control_center/cards.tsx`). |
| `router` | A FastAPI router. The core blocks it with `403 module_disabled` while the module is off. |
| `jobs` | Background loops that run only while the module is enabled. `interval_setting` names a setting (such as `poll_seconds`) that overrides the interval. |
| `event_handlers` | `{"event.type": async handler}`. These are called only while the module is enabled. |
| `test_connection` | Optional "Test connection" button in Module settings. |
| `alert_conditions` | Optional. Returns the alert conditions the module currently sees. The alerts module raises, updates and clears alerts from them by key. |

## Enable and disable

- **Enable** requires every module in `depends_on` to be enabled first. Otherwise it fails with `409 dependencies_disabled`.
- **Disable** stops jobs, hides navigation and cards, ignores event handlers, and blocks the API. **Tables and settings are never touched.**
- Disabling a module that other enabled modules need fails with `409 required_by_enabled_modules`. The admin can then confirm a cascade (`?cascade=true`), which disables the dependents first.
- Every change is audited and broadcast as `module.enabled` or `module.disabled`, so open screens update straight away.

## Adding a module

1. Create `apps/api/rvcc/modules/<id>/__init__.py` exporting `manifest`.
2. Put its models in that package, with table names prefixed `<id>_`. Then generate a migration: `cd apps/api && alembic revision --autogenerate -m "<id>: ..."`.
3. Add the manifest to `builtin_manifests()` in `rvcc/modules/__init__.py`.
4. For a data provider, depend on `control_center` and use `providers.polling_job(...)` to write readings in the telemetry contract. Add its card to `CARDS` in the web app.
5. For data from Home Assistant, depend on `homeassistant`, read `rvcc.modules.homeassistant.cache.values(...)` and register `cache.on_update(...)` to hear about new states. Never call Home Assistant from the browser.
6. Add its pages under `apps/web/src/modules/<id>/` and register them in `apps/web/src/modules/index.tsx`.
7. Add tests, including a test that the module's data survives being disabled and enabled again.

New modules ship through a normal code update (`git pull && make up`). Uploading executable plugins at runtime is deliberately not supported.
