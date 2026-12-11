# Planning Overview and Index

> **Purpose**: Centralized reference for all active and completed project plans.
>
> **Last Updated**: December 11, 2026

---

## Status Summary

| Category | Plan | Status | Phases | Location |
|----------|------|--------|--------|----------|
| Architecture | PyQt6 Host Migration Master Plan | **Completed** | 1-12 | `docs/Completed Plans/` |
| Architecture | Layout Manager PyQt6 Migration Plan | **Historical Reference** | — | `docs/Completed Plans/` |
| Migration & Cleanup | Post-Migration Tk Cleanup and Parity Sweep | **Completed** | 1-6 | `docs/Completed Plans/` |
| Module Enhancements | Layout Manager Future Enhancements | **Completed** | 1-8 | `docs/Completed Plans/` |
| Module Enhancements | Form Loader (production_log) Upgrade, Layout-System Support, and Preferred Alias Rollout | **Completed** | 1-7 | `docs/Completed Plans/` |
| Architecture | Decouple Digital Form Engine and Global Registry System | **Completed (v2.5.8)** | 1-8 | `docs/Plans in Progress or not started/` |
| Performance | Performance & Optimization (Waves 1–5) | **Delivered / Ready for Release Validation (v2.6.0)** | Waves 1-5 (`#49`–`#98`) | `CHANGELOG.md` |
| Module Enhancements | Form Calculations Overhaul (v2.7.0) | **Planned (Target v2.7.0)** | 1-4 (`#99`–`#139`) | `docs/Plans in Progress or not started/` |
| Accessibility | Application-Wide NVDA Accessibility Verification | **Active (Next Up)** | 0-5 planned | `docs/Plans in Progress or not started/` |

---

## Completed Plans (Archive)

### [PyQt6 Host Migration Master Plan](docs/Completed Plans/pyqt6_host_migration_master_plan.md)
- **Status**: ✅ Completed (Phases 1-12)
- **Scope**: Migration from Tk/ttkbootstrap to PyQt6-only host shell with dedicated Layout Manager exception.
- **Key Deliverables**: 
  - Live PyQt6 host shell with shared viewport and sidebar navigation
  - Dedicated external-window runtime for Layout Manager (never add to shared viewport without plan revision)
  - Removal of generic sidecar migration scaffolding
  - Tk host complete removal with fast-fail on legacy backend requests
  - Overflow hardening and screen-fit clamping for all modules
  - Post-migration UI cleanup and wording normalization
- **Validation**: 19-check phase gate (`scripts/validate_pyqt6_phase_gate.py`), module-load validation (`scripts/validate_module_loads.py`), manual smoke tests.
- **Governance Note**: Do not reopen this document for routine feature planning. Future work should use dedicated feature plans (e.g., Layout Manager Future Enhancements).

### [Post-Migration Tk Cleanup and Parity Sweep](docs/Completed Plans/Post-Migration%20Tk%20Cleanup%20and%20Parity%20Sweep.md)
- **Status**: ✅ Completed (Phases 1-6)
- **Scope**: Remove dead Tk-era code from non-shadow `app/` files and restore missing user-facing parity features in PyQt6 runtime.
- **Key Deliverables**:
  - Phase 1: Extraction baseline (Help Viewer, Update Manager Qt paths stable)
  - Phase 2: Dependency sweep confirming no live runtime imports of Tk-era files
  - Phase 3: Archive of definite dead controller/view files with shadow retention
  - Phase 4: Live compatibility cleanup in host adapter, security, and Layout Manager files
  - Phase 5: Parity audit confirming all high-confidence user-facing features present
  - Phase 6: Shell/dedicated-window validation, packaging split implementation (private real data, public dummy data, git tracking inversion)
- **Validation**: Compile checks, module-load validation, PyQt6 phase gate, Windows build with packaging artifact verification.
- **Governance Note**: All cleanup work is now complete. No open deferred items. Layout Manager upgrades are tracked separately in the future-work plan.

### [Layout Manager Future Enhancements](docs/Completed Plans/Layout%20Manager%20Future%20Enhancements.md)
- **Status**: ✅ Completed (Phases 1-8)
- **Scope**: Dedicated Layout Manager runtime UX, performance, feature-expansion, and component-accessibility improvements.
- **Key Deliverables**:
  - Authoring-surface flattening with inner tabs across large multi-pane Layout Manager workflows
  - Undo/redo, version snapshots, context menus, bulk row-field tools, and dependency/safety guardrails
  - Component-level accessibility hardening including accessible labels, tab-order work, High Contrast, and readability font options
  - Documentation and focused regression closure for the dedicated Layout Manager runtime
- **Validation**: Focused compile checks, `validate_module_loads.py layout_manager`, and full `validate_pyqt6_phase_gate.py` pass.
- **Governance Note**: Final NVDA verification was re-scoped into a dedicated application-wide plan because the remaining accessibility gate depends on broader Form Loader modernization rather than Layout Manager-only scope.

### [Form Loader (production_log) Upgrade, Layout-System Support, and Preferred Alias Rollout](docs/Completed%20Plans/Production%20Log%20Upgrade,%20Layout-System%20Support,%20and%20Rename.md)
- **Status**: ✅ Completed (Phases 1-7)
- **Scope**: Execute the permanent internal `production_log` upgrade in sequenced tranches, keep layout-system support aligned with the live runtime contract, and finish the preferred `Form Loader` alias rollout without renaming compatibility-sensitive internal identifiers.
- **Key Deliverables**:
  * Fixed selector shell and section-driven body rendering for supported profiles.
  * External active-form guardrail alignment and default-form migration.
  * Integration of custom options sources and Excel import/export value transformations.
  * Preferred alias rollout in PyQt6 runtime text and help guides.
- **Validation**: Compile checks, `scripts/run_production_log_smoke.py` passes, and MVC file coverage.

### [Decouple Digital Form Engine and Global Registry System](docs/Plans%20in%20Progress%20or%20not%20started/Decouple%20Digital%20Form%20Engine%20and%20Global%20Registry%20System.md)
- **Status**: ✅ Completed (Phases 1-8 — **v2.5.8**)
- **Scope**: End-to-end decoupling of the Form Engine into a portable Create/Modify/Fill/Export digital form system with self-contained form packages in `data/forms/<form_id>/`, zero-defaults loading, declarative event-driven calculations and shift configs, Global Registry Editor (Rate Manager evolution), soft-deletion/restoration for packaged starter forms (`temp_form_title`, `shift_activity_log`, `inspection_checklist`), and graceful 0-form empty states.
- **Validation**: `tests/test_decoupled_form_engine.py`, automated legacy migration with backups, and full backward-compatibility parity for `temp_form_title`.

### Performance & Optimization (Waves 1–5)
- **Status**: ✅ Delivered / Ready for Release Validation (**v2.6.0**)
- **Scope**: Startup, module registry, theme/QSS caching, Qt repaint hygiene, persistence/I/O caching, Gatekeeper/Help Viewer/table hot-path speedups, and automated regression gating (`#49`–`#98`).
- **Key Deliverables**:
  - `scripts/benchmark_startup.py --gate` (`#88`) with latency regression thresholds
  - `tests/test_performance_gates.py` cache reuse and invalidation suite
  - Cold launcher import and full Shell + Form Loader startup latency reductions
- **Next Action**: Run final packaged Windows/Ubuntu release validation against `2.6.0`.

### [Layout Manager PyQt6 Migration Plan](docs/Completed Plans/layout_manager_pyqt6_migration_plan.md)
- **Status**: Historical Reference Only
- **Note**: Superseded by the PyQt6 Host Migration Master Plan and the live dedicated-window contract in `app/layout_manager_dispatcher.py`.
- **Use**: Reference only for understanding earlier migration strategy; do not use for active work.

---

## Active Plans (In Progress or Backlog)

### Form Calculations Overhaul (Target **v2.7.0**)
- **Status**: Next Up (Backlog — `#99`–`#139`)
- **Scope**: Next-milestone overhaul of the Form Calculations subsystem building on the v2.5.8 decoupled form engine and declarative `calculations.json` triggers.

### [Form Calculations Overhaul Master Plan (v2.7.0)](docs/Plans%20in%20Progress%20or%20not%20started/Form%20Calculations%20Overhaul%20Master%20Plan%20(v2.7.0).md)
- **Status**: Planned (Ready for execution — Target **v2.7.0**)
- **Scope**: Overhaul Form Calculations (`#99`–`#139`) with a dedicated tokenizer/AST formula engine, live Variable Catalog synced to Form Loader and Layout Manager, dual-mode Basic (drag-and-drop) + Advanced (code editor) authoring UI, calculation sandbox, legacy formula migration, and formula version history.
- **Trigger Keyword**: `EXECUTE_V270_FORM_CALCULATIONS_PLAN`

### [Application-Wide NVDA Accessibility Verification](docs/Plans%20in%20Progress%20or%20not%20started/Application-Wide%20NVDA%20Accessibility%20Verification.md)
- **Status**: Active (Next Up — Ready for execution)
- **Scope**: Verify NVDA accessibility across the full program after the upgraded Form Loader flows and related labels/workflows have stabilized.
- **Baseline**: Layout Manager component-level accessibility work is already delivered. Form Loader prerequisite upgrade and v2.5.8 decoupling have been completed and validated.
- **Key Constraints**: Review accessibility against the modern Form Loader state with proper role resolution.
- **Start Criteria**: The Form Loader upgrade plan is completed and archived.

---

## Planning Principles

### Active Plans
1. **No Mini-Plans**: Do not create module-specific or per-feature migration plans. Update the appropriate master plan in place.
2. **Canonical References**: 
  - PyQt6 host architecture → `docs/Completed Plans/pyqt6_host_migration_master_plan.md`
  - Post-migration cleanup → `docs/Completed Plans/Post-Migration Tk Cleanup and Parity Sweep.md`
  - Form Loader / `production_log` upgrade planning → `docs/Completed Plans/Production Log Upgrade, Layout-System Support, and Rename.md`
  - Application-wide NVDA verification → `docs/Plans in Progress or not started/Application-Wide NVDA Accessibility Verification.md`
3. **Governance Documents**: `.github/copilot-instructions.md` is the active runtime/architecture reference. Keep it aligned with completed phase closure summaries.

### Historical Plans
- Older migration runbooks and phase reports are preserved in `docs/` and `docs/Completed Plans/` as reference only.
- Do not extract new plans from historical artifacts. Update the canonical active plan instead.

### Validation Continuity
- **Canonical Validation Path**: Use the best available local path in this checkout: focused `py_compile`, available VS Code validation tasks, and direct manual smoke runs.
- **If Legacy Validators Exist**: `scripts/validate_pyqt6_phase_gate.py` and `scripts/validate_module_loads.py` remain the target validator surface and should be kept aligned with completed PyQt6 architecture.
- **Keep Updated**: Validation guidance must match the current repository snapshot and should not assume optional scripts are always present.

---

## Next Steps

### Immediate (December 2026)
1. Complete **v2.6.0** release validation (`scripts/benchmark_startup.py --gate`, `docs/release_regression_checklist.md`, and `docs/packaged_windows_validation_runbook.md`).
2. Begin **v2.7.0** Form Calculations Overhaul (`#99`–`#139`) and execute the **Application-Wide NVDA Accessibility Verification** plan.
3. Keep planning and delegation docs tidy by archiving completed plans and transient smoke/review artifacts out of active roots.

### Medium Term (1-2 months)
1. Deliver and validate the **v2.7.0** Form Calculations Overhaul.
2. Execute the remaining phases of the NVDA Accessibility Verification plan.
3. Maintain validator and performance-gate alignment with any new architecture changes.

### Long Term (Post-Enhancement Work)
1. Archive the v2.5.8 Decouple Digital Form Engine plan and the application-wide NVDA verification plan once sign-off is complete.
2. Use this index as the template for future planning governance.

---

## Quick Navigation

**Completed Work**: PyQt6 migration (12 phases), Tk cleanup (6 phases), Layout Manager enhancements, Form Loader upgrade, **v2.5.8** Decouple Digital Form Engine & Global Registry System (8 phases), **v2.5.9** Windows taskbar-pin retargeting, and **v2.6.0** Performance & Optimization (Waves 1–5, ready for release validation).

**Next Up**: **v2.7.0** Form Calculations Overhaul (`#99`–`#139`) and **Application-Wide NVDA Accessibility Verification**.

**Governance**: Use `.github/copilot-instructions.md` for architecture questions; use this index to find the right plan for your current task.

**Validation**: Run `scripts/validate_pyqt6_phase_gate.py` after any system changes to confirm architecture integrity.
