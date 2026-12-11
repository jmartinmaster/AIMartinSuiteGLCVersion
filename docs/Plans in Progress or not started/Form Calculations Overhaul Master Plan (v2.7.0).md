# Form Calculations Overhaul Master Plan (v2.7.0)

> **Status**: 📋 Planned / Ready for Execution  
> **Target Version**: 2.7.0  
> **GitHub Milestone**: `Release 2.7.0` (Epic `#99`, Issues `#100`–`#139`)  
> **Initiation Trigger Keyword**: `EXECUTE_V270_FORM_CALCULATIONS_PLAN`  
> **Owner**: Core Architecture Team  
> **Last Updated**: December 11, 2026

---

## Executive Summary & Vision

Building on the decoupled `data/forms/<form_id>/calculations.json` package architecture delivered in **v2.5.8** and the performance foundation delivered in **v2.6.0**, **v2.7.0** completely modernizes the **Form Calculations** module into a clean, accessible, dual-mode formula authoring environment:

1. **Formula Engine Core (`#100`–`#109`)**: Explicit tokenizer + AST parser, type-safe evaluator (`number`, `text`, `date`, `boolean`), rich standard function library, dependency graph with cycle detection and deterministic topological evaluation, compile cache, divide-by-zero/operand guardrails, and versioned schema serialization.
2. **Live Variable Catalog & Context Integration (`#120`–`#127`)**: Real-time grouped Variable Catalog reflecting the active **Form Loader** form and **Layout Manager** schema, with search/filter/favorites, one-click variable insertion, type/scope validation before save, and an upstream dependency viewer.
3. **Dual-Mode Authoring UI (`#110`–`#119`, `#128`–`#129`)**:
   - **Basic Tab**: Click-and-drag block canvas with arithmetic/comparison/conditional blocks, drop-zone snapping, undo/redo, synchronized inline formula preview, and a starter template gallery.
   - **Advanced Tab**: Code editor with syntax highlighting, bracket matching, autocomplete for variables/functions/operators, live lint diagnostics with quick-fix hints, and two-way synchronization with Basic mode.
   - **Theme & Layout**: Redesigned Martin-theme token-compliant layout for clarity.
4. **Sandbox, Legacy Migration, Versioning & Quality (`#130`–`#139`)**: What-if calculation sandbox, legacy formula migration utility + compatibility fallback mode, autosave/recovery, per-form formula version history with rollback/compare, parse/eval latency telemetry, non-blocking recalculation scheduling, full keyboard/NVDA accessibility pass, E2E QA matrix, and updated Help Center docs.

---

## Architecture Overview

```mermaid
graph TD
    subgraph Form Calculations v2.7.0
        A[Active Form Package: data/forms/form_id/] --> B[Variable Catalog Provider]
        C[Layout Manager Schema Context] --> B
        B --> D[Variable Catalog Panel: Search / Filter / Favorites]

        D --> E[Basic Tab: Drag-and-Drop Block Canvas]
        D --> F[Advanced Tab: Code Editor + Autocomplete + Lint]
        E <-->|Two-Way AST Sync| F

        F --> G[Tokenizer + AST Parser + Compile Cache]
        G --> H[Dependency Graph + Cycle Detector]
        H --> I[Type-Safe Evaluator + Standard Function Library]
        I --> J[What-If Sandbox & Live Form Loader Recalc]
        I --> K[Versioned calculations.json + Formula History]
    end
```

---

## Phased Execution Roadmap

### Phase 1: Formula Engine Core (`#100`–`#109`)
* **Goal**: Replace ad-hoc string/AST evaluation with a complete, deterministic, type-safe formula engine and compile cache.
* **Target Files**:
  * `app/formula_engine/` (new modular package: `tokenizer.py`, `parser.py`, `evaluator.py`, `functions.py`, `dependency_graph.py`, `validator.py`, `serializer.py`)
  * `app/safe_expression.py` (backward-compatible bridge to new engine)
  * `tests/test_formula_engine.py`
* **Issue Coverage**:
  * `#100` Explicit tokenizer & AST parser with operator precedence and source spans
  * `#101` Type-safe evaluator (`number`, `text`, `date`, `boolean`)
  * `#102` Standard function library (aggregates, rounding, text, date/shift, conditional logic)
  * `#103` Dependency graph with cycle detection
  * `#104` Formula validation pipeline with precise error ranges & messages
  * `#105` Deterministic topological evaluation order for chained calculated fields
  * `#106` Safe execution guardrails (divide-by-zero, invalid operand, null coercion)
  * `#107` Formula compile cache keyed by expression hash
  * `#108` Unit-test fixture harness for parser/evaluator correctness
  * `#109` Forward-compatible versioned formula serialization format in `calculations.json`

---

### Phase 2: Live Variable Catalog & Module Integration (`#120`–`#127`)
* **Goal**: Give authors real-time, context-aware access to every header field, repeating-section column, lookup table, and calculated output in the active form.
* **Target Files**:
  * `app/models/variable_catalog_model.py`
  * `app/views/variable_catalog_qt_panel.py`
  * `app/models/production_log_calculations_model.py`
  * `app/controllers/production_log_calculations_qt_controller.py`
* **Issue Coverage**:
  * `#120` Variable catalog panel with grouped data points (Header, Repeating Sections, Global Lookups, Calculated) & metadata
  * `#121` Active Form Loader context integration
  * `#122` Active Layout Manager schema context integration
  * `#123` Real-time catalog refresh on active form or layout change
  * `#124` Variable search, filter, and favorites
  * `#125` One-click variable insertion shortcuts into both Basic and Advanced tabs
  * `#126` Variable type and scope compatibility checks before formula save
  * `#127` Upstream dependency view showing data points feeding each calculation

---

### Phase 3: Dual-Mode Authoring UI (`#110`–`#119`, `#128`–`#129`)
* **Goal**: Deliver a clean, theme-compliant Basic + Advanced authoring experience with lossless two-way synchronization.
* **Target Files**:
  * `app/views/production_log_calculations_qt_view.py`
  * `app/views/formula_basic_builder_qt_widget.py`
  * `app/views/formula_advanced_editor_qt_widget.py`
  * `app/controllers/production_log_calculations_qt_controller.py`
* **Issue Coverage**:
  * `#128` Redesigned Form Calculations page layout for dual-mode workflow clarity
  * `#129` Martin theme token-compliant visual styling
  * `#110` Basic tab canvas with click-and-drag formula builder workflow
  * `#111` Draggable operation blocks (arithmetic, comparisons, conditional logic, functions)
  * `#112` Drop-zone snapping and visual insertion cues
  * `#113` Undo/redo stack for Basic builder interactions
  * `#114` Synchronized inline formula preview panel
  * `#115` Advanced tab code editor with syntax highlighting & bracket matching
  * `#116` Autocomplete for variables, functions, and operators
  * `#117` Live lint diagnostics and quick-fix hints
  * `#118` Two-way AST synchronization between Basic and Advanced tabs
  * `#119` Formula template gallery for common production & general form calculations

---

### Phase 4: Sandbox, Legacy Migration, Versioning & Quality (`#130`–`#139`)
* **Goal**: Harden reliability, backward compatibility, performance, accessibility, and documentation for release.
* **Target Files**:
  * `app/models/production_log_calculations_model.py`
  * `app/views/production_log_calculations_qt_view.py`
  * `app/controllers/production_log_qt_controller.py`
  * `docs/help/production_log_calculations.md`
  * `tests/test_formula_calculations_e2e.py`
* **Issue Coverage**:
  * `#131` Calculation sandbox for what-if testing with sample input values
  * `#132` Migration utility for legacy formulas into new parser schema
  * `#133` Compatibility mode for unresolved legacy formulas during transition
  * `#134` Autosave and recovery support for in-progress formula editing
  * `#135` Per-form formula version history with rollback and compare view
  * `#136` Calculation performance telemetry for parse and evaluation latency
  * `#137` Optimized recalculation scheduling to avoid UI stalls on large forms
  * `#130` Accessibility and keyboard navigation pass for all calculation controls
  * `#138` End-to-end QA matrix for Basic/Advanced modes across module integrations
  * `#139` Updated Help Center content for dual-mode authoring and Variable Catalog usage

---

## Validation & Verification Gate

1. **Automated Tests**:
   ```bash
   .venv/bin/python -m pytest -q
   .venv/bin/python scripts/benchmark_startup.py --gate
   ```
2. **Formula Engine Gate**:
   * Tokenizer/AST/evaluator fixture suite passes across numeric, text, date, and boolean expressions.
   * Cyclic references are rejected cleanly with clear diagnostics; chained calculations evaluate in deterministic topological order.
3. **Dual-Mode Sync & Sandbox Gate**:
   * Build a formula in Basic mode → switch to Advanced → edit → switch back to Basic with zero data loss.
   * Test live what-if values in the Sandbox without mutating active form drafts.
4. **Legacy Parity & Migration Gate**:
   * Existing `temp_form_title` (`GLC Production Log`) formulas migrate cleanly with backup and produce identical `EFF%`, `Ghost Time`, and duration results.
5. **Accessibility & Performance Gate**:
   * Full keyboard navigation and `setAccessibleName`/`setAccessibleDescription` coverage across Basic, Advanced, Variable Catalog, and Sandbox controls.
   * Recalculation stays non-blocking on 25+ row forms.

---

## Quick Reference / Initiation Keyword

When ready to begin work on this plan:

> **"Please start executing the v2.7.0 Form Calculations Overhaul Master Plan using keyword EXECUTE_V270_FORM_CALCULATIONS_PLAN"**
