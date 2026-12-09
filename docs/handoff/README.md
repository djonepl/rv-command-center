# RV Command Center — Claude Code handoff

Build a local-first, modular RV management platform for a full-time family of four. Two independently enabled applications: Control Center and Checklist. The supplied HTML is an interactive visual prototype, not production code. All telemetry and reservations are fictional. Do not infer hardware capabilities from the mockup.

## Start here
Read ARCHITECTURE.md, CONTROL-CENTER.md and CHECKLIST.md. Open mockup.html in a browser. Inspect any existing repository before making changes. If starting fresh, propose a repository structure and implementation plan, then build the shared shell and checklist MVP first. Keep hardware adapters mocked until actual equipment is confirmed. Do not hardcode family names, campground data, tank count or equipment models. Maintain a CHANGELOG and setup instructions. Use version control and tests.

## Acceptance goals
- Runs on a local Linux server with no internet required for checklist or cached dashboard.
- Responsive desktop, wall tablet and phone interface.
- Modules can be enabled/disabled independently without deleting data.
- Multiple users can update one shared checklist; state survives restart.
- All integrations start read-only; no automatic physical equipment operation.
- External services fail gracefully with explicit stale/unavailable states.
