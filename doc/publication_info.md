# Publication Information Documentation

## Overview

The publication information feature presents read-only metadata for one Rana
publication in a Qt dialog. `PublicationInfoDialog` uses the shared
`InfoDialog` shell from `widgets/info_dialog.py`, including the scroll area,
Refresh button, error display, and content sizing.

The dialog shows the publication's name, description, creator, avatar, and
dates, followed by the maps, folders, and layers in its latest
version. It is opened from the publication context menu.

## Presentation models

`PublicationInfoModel` in `widgets/publication_info_models.py` converts API
responses into display-oriented data:

- `PublicationGeneralInfo` contains the name, creation and update dates,
  description, creator, and avatar user.
- `MapNode` represents a map, folder, or layer. Layer nodes include the file
  data type when available and mark missing files.

The model uses the shared `FieldValue` and timestamp/user parsing helpers from
`widgets/info_models.py`. Missing or invalid values can therefore be shown as
`N/A` with an error indication without breaking the dialog.

## Widget composition

`PublicationInfoDialog` contains two sections:

1. `PublicationGeneralWidget` displays the publication metadata and creator
   avatar.
2. `PublicationMapsWidget` displays a read-only tree with **Name** and
   **Type** columns for maps, folders, and layers.

```mermaid
classDiagram
    class InfoDialog {
        refresh()
        fetch()
        populate(model)
    }
    class PublicationInfoDialog {
        publication
        project
        fetch()
        populate(model)
    }
    class PublicationGeneralWidget {
        set_general_info(PublicationGeneralInfo)
        set_avatar()
    }
    class PublicationMapsWidget {
        set_map_tree(list~MapNode~)
    }
    InfoDialog <|-- PublicationInfoDialog
    PublicationInfoDialog o-- PublicationGeneralWidget
    PublicationInfoDialog o-- PublicationMapsWidget
```

## Refresh and data flow

The dialog fetches publication details, the latest version details, and the
files belonging to that version when it opens and whenever **Refresh** is
clicked. A successful response builds a `PublicationInfoModel` and populates
both sections.

If the publication details cannot be loaded, the dialog reports the error and
does not populate. If the publication has no version (the API returns 404),
this is not an error: the general information is shown and the maps table is
simply empty. Failures
while loading version details or files still show the general information and
report that the maps could not be loaded.

## Error and missing-data behavior

- Missing scalar fields become `N/A` and retain an error indication.
- A missing layer file is shown in the map tree with no file data type.
- Connection failures emit `connection_lost` through `ApiErrorSignals`.
- Other API failures emit `fetch_error_occurred`.
- The **Refresh** button remains available after an error so the user can
  retry.
