# Decision: Center dialogs on the QGIS main window by removing `parent` from the loader API

**Date:** 2026-12-03
**Status:** Accepted

## Context

Data items receive `parent` in `actions(self, parent)`: the browser panel widget that owns the menu. File and publication items pass it on to dialogs, wizards and `Loader` methods. Qt centers a dialog on its parent, so these dialogs appear over the left-hand datasource panel instead of the QGIS main window. Root and project actions never pass `parent`, so `communication.resolve_parent()` falls back to `iface.mainWindow()` and they are centered (issue #558).

## Decision

Option C: `Loader` workflow methods no longer take a `parent` argument; they use `resolve_parent()` (active modal widget, else main window). Dialogs shown directly by data items (history, file/publication info) use `resolve_parent()` too.

Only the small inline dialogs owned by the item stay on the panel `parent` from `actions()`: create folder, rename file/folder, delete file/folder (including their error dialogs). No per-item placement logic is added.

## Alternatives considered

- A: keep `parent` everywhere, pass the main window explicitly from `actions()`. Smaller diff, but any new action passing `parent` reintroduces the bug.
- B: loader ignores `parent`. Leaves misleading dead parameters.

## Consequences

- Centered by default; panel-relative placement is an explicit opt-in confined to three item methods.
- Loader callers that used a meaningful parent (e.g. processes dock) now center on the main window.
- Loader signatures and their tests change.
