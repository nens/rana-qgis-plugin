---
feature: feat_550_publication_details
status: planned
created: 2026-12-02
decisions:
  - 20261202-1000-generic-info-dialog
  - 20261202-1010-publication-info-content
---

# Publication Info Dialog Design

## Overview

Wire the "Publication info" context action to a read-only modal dialog (`exec()`)
showing a publication's General details and its maps/folders/layers, with a Refresh
button. Shares its shell with `FileInfoDialog` via a new generic `InfoDialog`.

## User Stories

- As a Rana user, I want to see a publication's name, description, creator and dates
  without leaving QGIS.
- As a Rana user, I want to see the maps, folders and layers of the latest version.
- As a Rana user, I want to refresh the dialog to see web changes.

## Components

1. `widgets/info_dialog.py` – `InfoDialog(QDialog)`: scroll area + container, Refresh
   button, error label, `show_error`, `_fit_to_content`, `showEvent`, `refresh()`
   skeleton; abstract `setup_boxes()`, `fetch()`, `populate(model)`. Also holds
   the `FieldValue` renderers `update_label` and `make_item` (reused by the
   publication widgets).
1a. `widgets/info_models.py` – shared display primitives: `FieldValue`,
   `parse_timestamp`, `parse_username`, `InfoRow`, `InfoSection`. Imported by both
   `file_info_models.py` and `publication_info_models.py`; imports nothing from them.
2. `widgets/file_info_dialog.py` – `FileInfoDialog`/`SchematisationFileInfoDialog`
   subclass it, behaviour unchanged.
3. `widgets/publication_info_dialog.py` – `PublicationInfoDialog`,
   `PublicationGeneralWidget`, `PublicationMapsWidget` (read-only tree, Name/Type).
4. `widgets/publication_info_models.py` – `PublicationInfoModel`,
   `PublicationGeneralInfo`, `MapNode`.
5. `data_items/publication_items.py` – `PUBLICATION_INFO` opens
   `PublicationInfoDialog(publication, project, error_signals, loader, parent).exec()`.

## Data Model

`PublicationInfoModel(publication, version | None, files_by_id, maps_failed=False)` ->
`get_general_info()` (name, created, description, creator, avatar_user, updated) and
`get_map_tree()` -> `list[MapNode(name, kind: map|folder|layer, data_type, children, file_missing)]`.
Fields use `FieldValue` (from `widgets/info_models.py`) so missing data renders as
red N/A. The model follows the same pattern as `FileInfoModel`, but does not
subclass or import from it; the shared primitives live in `info_models.py`.

## InfoDialog skeleton

```python
class InfoDialog(QDialog):
    """Read-only modal: scroll area of boxes, Refresh button, error label."""

    def __init__(self, error_signals, loader, title: str, parent=None):
        # Subclasses set their own attributes BEFORE calling super().__init__,
        # because setup_ui() -> setup_boxes() and refresh() run from here.
        super().__init__(parent)
        self.error_signals = error_signals
        self.loader = loader
        self.setWindowTitle(title)
        self.setup_ui()          # scroll area + container, Refresh, error label
        self.refresh()

    def setup_ui(self): ...      # moved as-is; adds the boxes from setup_boxes()

    # --- to implement in subclasses ---
    def setup_boxes(self) -> list[QWidget]:
        """Create the section boxes/widgets (kept as attributes); return them in order."""
        raise NotImplementedError

    def fetch(self):
        """Return the model to show, or None if loading failed.

        Must report failures itself (error_signals + show_error). A subclass may
        show_error for a partial failure and still return a model.
        """
        raise NotImplementedError

    def populate(self, model) -> None:
        raise NotImplementedError

    # --- shell, unchanged behaviour ---
    def refresh(self):
        self.error_label.hide()
        self.refresh_button.setEnabled(False)
        model = self.fetch()
        if model is not None:
            self.populate(model)
        self.refresh_button.setEnabled(True)
        if self.isVisible():
            QTimer.singleShot(0, self._fit_to_content)

    def show_error(self, message: str): ...
    def _fit_to_content(self): ...
    def showEvent(self, event): ...
```

Mapping of existing code: `_fetch_descriptor` + model construction becomes
`FileInfoDialog.fetch()`; `_populate_widgets` becomes `populate()`; the avatar slot
stays in `FileInfoDialog`. `SchematisationFileInfoDialog.refresh()` is replaced by a
`fetch()` override (descriptor failure -> None; schematisation / HCC failures call
`show_error` and continue with partial data, exactly as today).

## Error handling

Same pattern as `FileInfoDialog`: every failure emits to `error_signals` and calls
`show_error`; the primary call aborts, secondary calls degrade (like the schematisation
dialog continuing with partial data). Messages mirror the file dialog.

- Publication details (primary):
  - `NetworkUnavailableError` -> `connection_lost.emit()` + "No connection to Rana"; fetch returns None.
  - `RanaFetchError` -> `fetch_error_occurred.emit(str(error), False)` + "Failed to load publication information: {error}"; None.
- Version and files (secondary, maps only; General still shown):
  - `RanaFetchError` with `status_code == 404` on the version call is not an error:
    `version=None`, files not fetched, maps box shows "No published version", no error label.
  - `NetworkUnavailableError` -> `connection_lost.emit()` + "No connection to Rana while loading maps".
  - Other `RanaFetchError` -> `fetch_error_occurred.emit(str(error), False)` + "Failed to load publication maps".
  - In both failure cases the model is built with `maps_failed=True` (empty tree); the
    maps box shows "Maps could not be loaded" and Refresh stays enabled.

## Out of scope

Thumbnail, open/save-style actions, More-information box, per-layer descriptors.

## Manual UI testing

Publication > Publication information: with/without description, nested folders, no
version, refresh offline; plus file info dialog (incl. schematisation) for regressions.
