History
=======


1.2.27 (unreleased)
-------------------

- Nothing changed yet.


1.2.26 (2026-12-18)
-------------------

- Remove Lizard download option from results browser (nens/rana#5361)
- Remove "Project" field from Simulation Wizard (nens/rana#3121)
- Let user set folder for simulation results (nens/rana#3121)
- Use file as added to publication instead of latest (nens/rana-qgis-plugin#568)
- Fix bug that placed exported gpkg's in subfolders (nens/rana#5473)


1.2.25 (2026-11-19)
-------------------

- Refer to Rana Water Intelligence in metadata and docs (nens/rana#4914)
- Fixed simulations not being started due to signal destruction (nens/rana#5314, nens/rana#5258)
- Filter projects based on contributor instead of project user id (nens/rana#4908)


1.2.24 (2026-11-12)
-------------------

- Fix word order of a message so it matches the buttons of a dialog
  used when opening schematisations (nens/rana#4928)
- Fetch all tenants in one go (nens/rana#5047)
- Reject CSV files for boundary conditions and substance concentrations if they have any columns
  besides the required 'id' and 'timeseries' (nens/rana#4840).
- Point "Open in web viewer" for schematisation to Rana preview instead of management page
- Add option to log API calls (nens/rana#5343)
- Change "Import from HCC" to "Import from catalogue" and change "Remove from project" to "Delete" (nens/rana#5332)


1.2.23 (2026-10-15)
-------------------

- Fix the long list of organisations in the tenant switcher by using a ComboBox (nens/rana#5047).
- Rename software for scenario from 3Di to Rana (nens/rana#3771)


1.2.22 (2026-09-25)
-------------------

- Bumped required Dependency Loader plugin.


1.2.21 (2026-09-25)
-------------------

- Properly handle long path names on Windows when downloading a scenario. (nens/rana#5008)
- Added button to reset authentication and settings (nens/rana#4985)
- Extend dialog for importing schematisation from HCC with revision picker. (nens/rana#5035)


1.2.20 (2026-09-23)
-------------------

- Gridadmins no longer downloaded to revision folder when schematisation replaces wip version. (nens/rana#4926)
- In case the file descriptor contains tables, all tables from the geopackage are loaded (nens/rana#4925)


1.2.19 (2026-08-11)
-------------------

- Revert fix for nens/rana#4720 becuase it completely breaks opening schematisations on windows


1.2.18 (2026-08-06)
-------------------

- Prevent auto-refresh on closing dialogs, wizards, etc in qgis
- Prevent crashes on loading file view with missing data (nens/rana#4676)
- Properly handle failure to retrieve schematisation from Rana (nens/rana-qgis-plugin#430)
- Use Rana to create and copy schematisations (nens/rana#3999)
- Add missing mapbox styling (used for gpkg export) for culvert, exchange_line and potential_breach (nens/rana#4606)
- Handle schematisations where sqlite endpoint does not return a zip (nens/rana#4720)
- Remove trailing / in backend URL so links to rana work properly (nens/rana-qgis-plugin#447)


1.2.17 (2026-07-16)
-------------------

- Append plugin version to "user_agent" in requests for improved logging (#338)
- Fixed default ordering of folders in FilesBrowser (nens/rana#4574)
- Fixed bug that only last entry of initial concentrations allows upload (nens/rana#4622)
- Reverted: Schematisation is first committed, then added to rana (nens/rana#4584)

1.2.16 (2026-07-08)
-------------------

- Add filters for relevant columns to all list views (nens/rana#3947)
- Fixed bug that web browser is not opened when "Open Web Viewer" is pressed in File view (nens/rana#4577)
- Fixed bug that raster bin styling did not take first bin into account (nens/rana#4521)
- Added workflow dispatch
- Schematisation is first committed, then added to rana (nens/rana#4584)

1.2.15 (2026-06-29)
-------------------

- Set custom colors for the progress bar (nens/rana-qgis-plugin#294)
- Remove unnecessary back and next buttons from upload schematisation wizard (nens/rana#4408)
- Remove adding max waterdepth which is now handled by the results analysis plugin (nens/rana#4349)
- Added process name table to Processes table and improved names of tracker processes (#295)


1.2.14 (2026-06-17)
-------------------
- Fix problem with last_schematiation_dir that caused downstream crashes when selected schematisation (nens/rana-qgis-plugin#409)


1.2.13 (2026-06-01)
-------------------

- Add default values for AggregationSettings (nens/rana#3537)
- Retain collapse status of boxes in FileView (nens/rana#4073)
- Add button / context menu item to open schematisation or revision HCC management page (nens/rana#3195)
- Change layer name for max waterdepth to "max wd <simulation_name>" and directly place under Waterdepth group in simulation results (nens/rana#3861)
- Support batch download and delete operations (nens/rana#372)
- Show user that created the last commit in de FileView next to the commit message (nens/rana#4169)
- Optionally clear cache on close and remove downloaded results zip from cache (nens/rana#3975)
- Remove results download folder on canceling download (nens/rana-qgis-plugin#323)
- e2e: use tenant token (to add and remove a unique project at the start of tests) (#345)
- Split new schematisation from scratch and new schematisation from file functionality (nens/rana#4224)
- Add open in browser functionality to files (context menu), file view (button) and revivisions view (context menu) (nens/rana#3732)
- Organize add schematisation actions in files in menu and move "create new folder" to context menu on empty space (nens/rana#4254)
- Fix error on requesting context menu for files view on non-filename column
- Add ellipsis button to file view and reorganize buttons (nens/rana#4165)
- Add icons and tooltips to most buttons (nens/rana#4166)
- Fix failure to open schematisation when schematisation from the same location is already opened (nens/rana-qgis-plugin#291)
- Added fix for exporting the same schematisation twice.
- Fixed bug in general box update
- Make column in processes view resizable and show tooltop for long process names (nens/rana-qgis-plugin#292)
- Changed some icons into Rana style (#403)
- Fixed that Select button was visible in File View (nens/rana#4366)
- UX improvements (nens/rana#4375)
- Show warning when a result does not contain WMS layers (nens/rana#4387)
- Projection of raster is now properly shown in file view (nens/rana#4365)
- Schematisation revision can now also be loaded by right-clicking on event column in Revisions View (#405)
- Add "Open in Web Viewer" options to vectors and rasters (#4341)
- Auto-refresh is now suspended when a file is being renamed in the Files view (nens/rana#4372)


1.2.12 (2026-05-06)
-------------------

- Fix styling for geopackage export


1.2.11 (2026-05-06)
-------------------

- Add publications browser (nens/rana-qgis-plugin#302)
- Add publication view (nens/rana-qgis-plugin#303)
- Support opening layers in maps from vector and raster files (nens/rana-qgis-plugin#304)
- Support saving style from map layers to Rana (nens/rana-qgis-plugin#305)
- Support opening layers in maps from scenarios (WMS) (nens/rana-qgis-plugin#332)
- Export revisions gpkg to Rana (nens/rana-qgis-plugin#351)
- Warn users about unsaved changes when uploading a revision (nens/rana#3651)
- Group vector layers under filename (nens/rana#3889)
- Add create_debug_results field to simulation wizard simulation output settings (nens/rana#3857)
- Prevent locking of layers based on gpkg metadata (nens/rana#3942)
- Fix bug with renaming files in folders (nens/rana#3080)
- Fix crashes after file rename via file browser
- Replace layers that are already opened instead of opening duplicates (nens/rana#3890)
- Fix returning to FilesBrowser after delete via FileView
- Improve FilesBrowser column resizing for long filenames (nens/rana#3874)
- Remove pagination buttons in template selector (nens/rana#3849)
- Disable UI elements when no 3Di authorization (nens/rana#3758)
- Remove usage of deprecated raster/vector specific styling endpoints (nens/rana-qgis-plugin#320)
- Fix warnings upon logout (nens/rana#3813)
- Fix broken buttons after open in qgis via context menu (nens/rana#4050)
- Convert publication description markdown to html using mistune (nens/#4076)
- Set default sorting of files browser to newest to latest (nens/rana#4063)
- Fix sorting by data type in files browser
- Fix crash on retrieving results while lizard is still processing (nens/rana#4091)
- Fix sorting of processes (nens/rana#4099)
- Support physical quantity styling generated by rana (nens/rana#4105)
- Fix warnings upon logout (nens/rana#3813)
- Properly handle errers during revision upload and inform user about model creation (nens/rana#3741)
- Properly load qml files when layer name contains special characters (nens/rana#4142)
- Style now maintained when saving data (#331)


1.2.10 (2026-04-14)
-------------------

- Add create_debug_results field to simulation wizard simulation output settings (nens/rana#3857)


1.2.9 (2026-03-30)
------------------

- Handle uncaught errors via custom excepthook (nens/rana-qgis-plugin#254)
- Modified some (user facing) texts (nens/rana#3136)
- Remove 3Di authentication when logging out (nens/rana-qgis-plugin#337)
- Reset rana widget on logout (nens/rana-qgis-plugin#336)
- Fix bug where incorrect layer style was saved (nens/rana#3615)
- Fix bug with saving style when same gpkg was opened as vector and via results-analysis (nens/rana#3850)
- Model limit now correctly retrieved so user can delete models (nens/rana#3716)
- Added support for atan2 in styling (GeoCat/bridge-style#126)


1.2.8 (2026-03-13)
------------------

- Proper loading of downloaded geopackages (nens/rana#3781)


1.2.7 (2026-03-13)
------------------

- Automatically open file detail when opening file in qgis via context menu (nens/rana-qgis-plugin#275)
- Prevent deleting results replacing an existing revision (nens/rana-qgis-plugin#259)
- Create model when creating new schematisation (nens/rana#3533)
- Add cancel button for running simulations (nens/rana-qgis-plugin#235)
- Remove confirmation dialog on opening downloaded schematisations (nens/rana-qgis-plugin#289)
- Take buttons in the file view out of the scroll area (nens/rana#3630)
- Make creating avatars safe for users without given and/or family name
- Download results folder "<simulation name> (<simulation id>)" (nens/rana#3678)
- Match update interval of project monitoring to update interval in rana
- Enable results downloading for results without lizard data and results not linked to a simulation (nens/rana#3710)
- Organize opened layers under Rana projects (nens/rana-qgis#57)
- Basic setup for end-to-end testing (nens/rana-plugin#3196)
- Match update interval of project monitoring to update interval in rana


1.2.6 (2026-02-19)
------------------

- Fix incorrect enabling of breadcrumbs when automatically switching tabs (nens/rana#3612)


1.2.5 (2026-02-18)
------------------

- Added raster styling (nens/rana#2524)
- Add downloaded waterdepth map to QGIS project as maplayer (nens/rana#3125)
- Add option to convert shapefile to geopackage when uploading (nens/rana#3445)
- Fixed that uploaded vector or raster file is loaded twice into QGIS (#267)
- Disable moving of columns in projects and files browsers (nens/rana3444)
- Limit list of organisations shown in simulation wizard to the threedi organisations linked to the rana organisations (nens/rana-qgis-plugin#243)
- Several improvements to information shown for a rana schematisation file (nens/rana-qgis-plugin#253)
- Added status to file detail view (red for failed processing) and added additional checks (nens/rana-qgis-plugin#3496)
- Reset RanaBrowser on switching organisation (nens/rana#3438)
- Disable breadcrumbs when RanaBrowser is disabled
- Create threedi models via rana process (nens/rana-qgis-plugin#258)
- Download styling for raster and vector files (nens/rana-qgis-plugin#274)
- Fix broken file upload for existing files (nens/rana#3592)


1.2.4 (2026-01-28)
------------------

- Show a link to creating a new project when no projects are available (#3398)


1.2.3 (2026-01-23)
------------------

- Show warning when M&S plugin is enabled when Rana plugin is started (#3320)
- Add numerical diffusion limiter option to substance (#241)
- Confirm downloading of already downloaded results
- Reorganize FileView widget with collapsible groups
- Add option to filter by contributor and show contributors in project view
- Add option to login via other SSO identity providers (#3303)
- Show Created at column for projects (#3025)
- Ensured Results Analysis Tool window remains visible when scenarios are loaded. (#3350)
- Don't show authentication related menu items on startup.
- Increase limit for fetching files in file view to 1000


1.2.2 (2026-01-12)
------------------

- Added missing import for Breaches widget.
- Copy processing algorithms from Models and Simulations plugin to Rana desktop client
- Add remove from project file action that shadows delete
- Show relative timestamps in files browser, file view and revisions view
- Add context menu to projects browser
- Group folders on top in files browser
- Sort folder and file names case insensitive
- Use pixel size from results as default pixel size in results downloader
- Check specific results by default for downloading
- Replace search box in import schematisation search with DebouncedSearchBox which applies the search with a delay
- Reintroduce headers in settings page of new schematisation wizard
- Run auto refresh on regaining window focus
- Make breadcrumbs widget clearer with dropdown for long paths
- Show revision number in RevisionView
- Use `show_authentication` option in activating Rana menu to show authentification related settings
- Scenario: zip file containing log files now properly extracted (#3302)
- Templates are now created and cloned to be compatible with external start by Rana (#3247)


1.2.1 (2026-01-05)
------------------

- Bump nens-dependency-loader to 1.2.10.


1.2.0 (2026-01-05)
------------------

- Add revision view and new simulation button
- Replace file interaction buttons with context menu
- Download generated postprocessing rasters.
- Add button to generate threedimodel when missing
- Replace page specific refresh buttons with single refresh button
- Refresh files browser, file view and revisions view every 60 seconds
- Add rename functionality
- Add support for selecting and uploading multiple files to Rana
- Add option to create a new folder
- Add button and dialog from M&S plugin to generate/upload new schematisation to 3Di and Rana
- Allow user to set file cache directory
- Rename tenant to organisation in user interfaces
- Reactivate plugin when workdir is not set
- Dynamically fetch client cognito ids from Rana API endpoint
- Add option to delete models and disable model creation when the max number of models is reached
- Add file actions to detail view
- Show dialogs pointing the user to the Rana HCC when creating a model, uploading a revision and starting a simulation
- Only ask user for revision when saving a revision to Rana that does not have a WIP
- Only show 3Di organisation dropdown if more than 1 organisation is available per tenant
- Add confirmation for delete
- Create new revision after uploading new schematisation to Rana
- Handle 0 available organisations with nice error message
- Copy processing algorithms from Models and Simulations plugin to Rana desktop client
- Decrease minimum allowed value for Convergence EPS in simulation wizard settings (#220)
- Remove threedimodel limit for schematisations in Rana (#3079)
- Toggle simulation results manager when opening results in the results manager


1.1.20 (2025-11-18)
-------------------

- Bump dependency loader to 1.2.6.


1.1.19 (2025-11-18)
-------------------

- Bump dependency loader to 1.2.5.


1.1.18 (2025-10-01)
-------------------

- Added and removed workaround for proper sprite naming (until this is fixed in frontend (nens/rana#2621))
- Remove duplicates from bridgestyle warnings about non-supported styling options (#93)
- Preparation for Qt/QGIS4.0
- New bridgestyle version: added support for conversion of fill line patterns (#2324)
- New bridgestyle version: added support for conversion of Else filter (#2326)
- New bridgestyle version: Added support for conversion of IF (NOT) TRUE in styling filter (#2326)


1.1.17 (2025-09-08)
-------------------

- Bumped dependency loader.


1.1.16 (2025-09-01)
-------------------

- Workaround for proper conversion of text-halo-width and newlines (until this is fixed in bridge-style) (nens/rana#2323)
- Rana plugin hangs when aborting an upload (#89)


1.1.15 (2025-08-28)
-------------------

- Prevent N&S Dependency Loader from getting disabled (nens/nens-dependency-loader#19)


1.1.14 (2025-07-31)
-------------------

- Fix loading of layers in QGIS.


1.1.13 (2025-07-23)
-------------------

- Fix broken layout in settings dialog.


1.1.12 (2025-07-18)
-------------------

- Fetch file download url and descriptor from dedicated endpoints instead of File object (#53)
- Added UML diagram (#72)
- Separate browsing (RanaBrowser) and loading (Loader) (#70)


1.1.11 (2025-07-16)
-------------------

Bump Dependency Loader plugin version to 1.2.1 (nens/nens-dependency-loader#14)


1.1.10 (2025-07-15)
-------------------

- Next to SSO login, allow username-password option (#82)


1.1.9 (2025-07-08)
------------------

- Added "Add File to Rana" button (nens/rana#1951)
- Upload new file: set last used directory in settings (nens/rana#2058)
- Reload local file url and other metadata after uploading to Rana.
- Show "Latest revision number" field in 3Di schematisation file details. (nens/rana#1874)
- Show description field.
- Add option to pass Rana URL to QGIS. (nens/rana-qgis-plugin#61)
- Add option to load WMS layers of 3Di scenarios (nens/rana-qgis-plugin#51)
- Add option to download scenario zip (nens/rana-qgis-plugin#51)
- Reload file ui after uploading file. (nens/rana#41)
- Add refresh button to project and file overview to allow manual reloading.
- Add option to download individual scenario results and store in 3Di working directory (#51)
- Add feature that downloaded scenario result can be loaded in 3Di Results Analysis Tool (#51)
- Remove GeoCat/bridgestyle from the plugin since it is now on PyPI. (nens/rana-qgis-plugin#71)
- Fix update_breadcrumbs; refresh file details after loading file from Rana. (nens/rana-qgis-plugin#80)


1.1.8 (2025-06-16)
------------------

- Adapt file details retrieval due to backend change. nens/rana#1691
- Added progress bar when downloading schematisation via M&S plugin. nens/rana#1745
- Added Settings menu to configure authentication. nens/rana#1252


1.1.7 (2025-06-10)
------------------

- Fixed symbol compatibility test and warning in bridge-style code. #1681
- Desktop client crashes when opening a vector file that isn't "Complete" in processing. #1731
- Only retrieve vector style file for vector files. nens/rana#1541
- Add lint workflow with pre-commit and ruff. nens/rana#1795
- Run linter.
- Add build and release workflow. nens/rana#1794
- Use dict to show user-friendly data type name. nens/rana#1872
- Split Rana save button into style save and data save button. nens/rana#1840


1.1.6 (2025-04-15)
------------------

- Show warning messages when converting vector files fails
- Logging out does not open web browser anymore


1.1.5 (2025-04-14)
------------------

- Add bridgestyle package to libs: #24
- Save and sync vector styling files to Rana: #25
- Fix wrong key name in sprites.json in bridgestyle: #27
- Fix local_dir_structure name to exclude file extension
- Make table cells not editable in the file details table
- Add technical documentation for Rana Desktop Client
- Sort projects by last activity in ascending order
- Include the vector style upload in the file upload process: #28
- Fix simple markers not showing in the Web Client: #29


1.1.4 (2025-02-28)
------------------

- Fix QGIS crash caused by add_rana_menu method: #23
- Revert PR #22 to fix QGIS crash.


1.1.3 (2025-02-25)
------------------

- Fix QGIS crash due to https://github.com/nens/rana/issues/1390: #22


1.1.2 (2025-02-18)
------------------

- Fix vector file with multiple layers cannot be opened in QGIS: #21


1.1.1 (2025-01-23)
------------------

- Use project slug instead of project name for local directory name.


1.1.0 (2025-01-17)
------------------

- Fix bug getting 3Di personal API key failed.


1.0.0 (2025-01-14)
------------------

- Change cognito client ID and base URL to production: #20


0.1.14 (2024-12-23)
------------------

- Hide vertical header in the File table widget.
- Show progress bar when navigating using the breadcrumbs.
- Set and select a tenant: #19
- Show scenario details: #19


0.1.13 (2024-12-17)
------------------

- Fix datetime ISO format bug with python 3.9.


0.1.12 (2024-12-16)
------------------

- Fix datetime ISO format bug with python 3.9.


0.1.11 (2024-12-16)
------------------

- Apply sorting to all projects, not only paginated ones: #17
- Show progress bar and use workers for long running tasks: #18


0.1.10 (2024-12-09)
------------------

- Change 3Di personal API keys endpoint (backend change).


0.1.9 (2024-12-03)
------------------

- Fix sorting on last modified for files


0.1.8 (2024-12-03)
------------------

- Sorting for all columns: #16
- Login to 3Di from Rana using a personal API key: #15


0.1.7 (2024-11-29)
------------------

- Fix f-string syntax error: #14


0.1.6 (2024-11-29)
------------------

- Login/logout actions and rana menu: #13
- About Rana dialog: #13
- Improvements for Rana QGIS plugin: #12
- Persist authentication token between QGIS sessions
- Use QGIS 3.40 in Dockerfile


0.1.5 (2024-11-12)
------------------

- Show and open 3Di schematisation: #9


0.1.4 (2024-10-14)
------------------

- Fix bug with file conflict check: #8
- Dock the plugin to the right side panel, add pagination, search bar for projects: #10
- Add UI communication system: #11


0.1.1 (2024-10-08)
------------------

- Add Rana icon to the plugin: #7


0.1.0 (2024-10-07)
------------------

- First release.
