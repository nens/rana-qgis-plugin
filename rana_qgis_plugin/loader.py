"""Central loader: owns background workers and the avatar cache."""

import traceback
from collections.abc import Callable, Sequence
from dataclasses import replace
from enum import Enum
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, cast

from qgis.core import (
    QgsApplication,
    QgsMapLayer,
    QgsProject,
    QgsRasterLayer,
    QgsTask,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import (
    QCoreApplication,
    QObject,
    QSettings,
    Qt,
    QThreadPool,
    pyqtSignal,
    pyqtSlot,
)
from qgis.PyQt.QtGui import QImage, QPixmap
from qgis.PyQt.QtWidgets import (
    QDialog,
    QDockWidget,
    QFileDialog,
    QMessageBox,
)
from threedi_api_client import ThreediApi
from threedi_api_client.openapi import (
    ApiException,
    Organisation,
    SchematisationRevision,
)
from threedi_mi_utils import LocalSchematisation

from rana_qgis_plugin.api_error_signals import ApiErrorSignals
from rana_qgis_plugin.communication import (
    finish_progress,
    resolve_parent,
    update_progress,
    update_step_progress,
)
from rana_qgis_plugin.layer_management.layer_dirty_flags import (
    DATA_SYNC_STATE_PROPERTY,
    STYLE_DIRTY_PROPERTY,
    clear_dirty,
    set_data_sync_state,
)
from rana_qgis_plugin.layer_management.layer_manager import (
    RanaFileLayerRef,
    RanaPublicationLayerRef,
    clear_rana_file_ref,
    collect_open_file_layers,
    find_publication_root_groups,
    find_schematisation_group,
    get_vector_layer_names,
    open_rana_file_raster,
    open_rana_file_vector_layer,
    open_rana_file_wms,
    open_rana_publication_raster,
    open_rana_publication_vector_layer,
    open_rana_publication_wms,
    open_rana_schematisation,
    open_rana_vector_layers,
    open_scenario_results_in_results_analysis,
    publication_layer_path_and_ref,
    set_opened_publication_version,
)
from rana_qgis_plugin.layer_management.layer_sync_state import (
    LayerSyncState,
    has_unsynced_style,
    layer_sync_state,
)
from rana_qgis_plugin.layer_management.raster_dirty_evaluator import (
    capture_raster_baseline,
    evaluate_raster_data_dirty,
    finish_raster_upload,
)
from rana_qgis_plugin.layer_management.sync_lock import (
    LayerLockRegistry,
    SyncKey,
    sync_key,
)
from rana_qgis_plugin.layer_management.upload_lock import FileLock, lock_jobs
from rana_qgis_plugin.network_manager import NetworkUnavailableError
from rana_qgis_plugin.simulation.model_selection import ModelSelectionDialog
from rana_qgis_plugin.simulation.simulation_init import SimulationInit
from rana_qgis_plugin.simulation.simulation_wizard import SimulationWizard
from rana_qgis_plugin.simulation.threedi_calls import ThreediCalls
from rana_qgis_plugin.simulation.upload_wizard.upload_wizard import UploadWizard
from rana_qgis_plugin.simulation.utils import (
    CACHE_PATH,
    UploadFileStatus,
    UploadFileType,
    extract_error_message,
    get_simulation_data_from_template,
    resolve_schematisation_download_dir,
)
from rana_qgis_plugin.simulation.utils_ui import get_filepath
from rana_qgis_plugin.simulation.workers import (
    SchematisationUploadTask,
    SimulationRunner,
)
from rana_qgis_plugin.utils.api import (
    ConflictError,
    FileDescriptorStatus,
    RanaFetchError,
    RanaPostError,
    copy_threedi_schematisation,
    create_tenant_project_directory,
    delete_tenant_project_directory,
    delete_tenant_project_file,
    get_default_result,
    get_latest_file_ref,
    get_process_id_for_tag,
    get_project_file_details,
    get_publication_version_details,
    get_tenant_file_descriptor,
    get_tenant_project_file,
    get_tenant_project_files,
    get_threedi_schematisation,
    map_result_to_file_name,
    move_directory,
    move_file,
    start_tenant_process,
    upload_publication_version,
)
from rana_qgis_plugin.utils.data_models import (
    DataType,
    OpenFileRequest,
    OpenFolderRequest,
    OpenPublicationLayerRequest,
    OpenScenarioRequest,
    OpenScenarioWmsRequest,
    OpenSchematisationRequest,
    OpenVectorFileRequest,
    PublicationOpenKind,
    PublicationSyncContext,
    RanaPublicationFileData,
    StyleUploadItem,
    UploadableLayerItem,
    VectorLayerRef,
    VectorTableRef,
)
from rana_qgis_plugin.utils.filesystem import ensure_writable_directory
from rana_qgis_plugin.utils.generic import (
    busy_cursor,
    get_editable_layers_for_file,
    get_threedi_api,
    get_threedi_organisations,
    save_layer_changes,
)
from rana_qgis_plugin.utils.publication_version import (
    copy_publication_version_with_style_ids,
)
from rana_qgis_plugin.utils.qgis import find_duplicate_rana_layer_names
from rana_qgis_plugin.utils.scenario import ScenarioInfo
from rana_qgis_plugin.utils.settings import hcc_working_dir
from rana_qgis_plugin.utils.time import convert_timestamp_str_to_relative_time
from rana_qgis_plugin.widgets.commit_message_dialog import CommitMessageDialog
from rana_qgis_plugin.widgets.processes_panel import ProcessesPanel
from rana_qgis_plugin.widgets.result_browser import ResultBrowser
from rana_qgis_plugin.widgets.schematisation_browser import SchematisationBrowser
from rana_qgis_plugin.widgets.schematisation_new_wizard import (
    NewSchematisationWizard,
    SchematisationWizardBase,
    UploadExistingSchematisationWizard,
)
from rana_qgis_plugin.widgets.utils_avatars import AvatarCache
from rana_qgis_plugin.workers.avatars import AvatarWorker
from rana_qgis_plugin.workers.download import (
    AbstractDownloadContext,
    BaseDownloader,
    DownloadTask,
    FileDownloadContext,
    PublicationFileDownloadContext,
    RanaFileDownloader,
    RanaRawResultsDownloader,
    RanaResultDownloader,
    ResultsDownloadContext,
    SchematisationRevisionDownloadContext,
    SchematisationRevisionDownloader,
)
from rana_qgis_plugin.workers.styling import (
    StyleUploadTask,
    discard_layer_sources,
    prepare_style_items,
)
from rana_qgis_plugin.workers.threedi_resolve import ScenarioResolveTask
from rana_qgis_plugin.workers.upload import (
    ExistingUploadStatus,
    FileUploadTask,
    ShapefileUploadJob,
    UploadJob,
    UploadPreparationResult,
    prepare_existing_file_upload,
    prepare_new_file_upload,
)
from rana_qgis_plugin.workers.upload_handlers import (
    InitialRevisionUploadHandler,
    RevisionUploadHandler,
)

if TYPE_CHECKING:
    from rana_qgis_plugin.communication import UICommunication

PUBLICATION_OPEN_CONFIRM_THRESHOLD = 10


class UploadChoice(Enum):
    """Choices presented while resolving an upload conflict."""

    SKIP = "Skip"
    OVERWRITE = "Overwrite"
    OVERWRITE_ALL = "Overwrite all conflicts"
    ABORT = "Cancel"


class Loader(QObject):
    """Signal-based orchestrator for background work.

    Widgets connect to Loader signals rather than managing threads themselves.
    Currently handles avatar fetching; designed to grow with future background tasks.
    """

    avatar_updated = pyqtSignal(str, QPixmap)
    simulations_initialized = pyqtSignal(list)
    simulation_initialization_failed = pyqtSignal(str)
    item_renamed = pyqtSignal(
        str, str, str, bool
    )  # old_path, new_path, project_id, is_folder
    item_deleted = pyqtSignal(str, str, bool)  # path, project_id, is_folder
    publication_version_synced = pyqtSignal(
        str, int, int, dict
    )  # publication_id, opened_version, version, style_ids_by_node_path

    def __init__(self, communication: "UICommunication", parent=None):
        super().__init__(parent)
        self.avatar_cache = AvatarCache()
        self.avatar_cache.avatar_changed.connect(self.on_avatar_changed)
        self.communication = communication
        self.layer_lock_registry = LayerLockRegistry()
        self.avatar_pool = QThreadPool()
        self.avatar_pool.setMaxThreadCount(1)
        self.avatar_workers: list[AvatarWorker] = []
        self.active_tasks: set[QgsTask] = set()
        self._revision_uploads_in_progress: set[int] = set()
        self._accept_async_callbacks = True
        self.scenario_action_busy = False
        self.scenario_action_pending = 0
        self.results_analysis_queue: list[tuple[str, dict, dict]] = []
        self.results_analysis_loading = False
        self.process_docks: dict[str, QDockWidget] = {}

    def shutdown(self) -> None:
        """Cancel pending work and drain the pool. Call on plugin unload."""
        self._accept_async_callbacks = False
        for dock in list(self.process_docks.values()):
            panel = dock.widget()
            if panel is not None:
                panel.stop_polling()
            if self.communication.iface is not None:
                self.communication.iface.removeDockWidget(dock)
            dock.deleteLater()
        self.process_docks.clear()
        for task in list(self.active_tasks):
            task.cancel()
        for worker in self.avatar_workers:
            worker.cancel()
        self.avatar_pool.waitForDone(3000)

    def open_processes_dock(
        self,
        project: dict,
        error_signals: ApiErrorSignals,
    ) -> QDockWidget:
        """Open or raise the Processes dock for a Rana project."""
        project_id = str(project["id"])
        dock = self.process_docks.get(project_id)
        if dock is not None:
            dock.show()
            dock.raise_()
            dock.activateWindow()
            return dock

        iface = self.communication.iface
        if iface is None:
            raise RuntimeError("Cannot open Processes without a QGIS interface")
        main_window = iface.mainWindow()
        dock = QDockWidget(f"Processes: {project['name']}", main_window)
        dock.setObjectName(f"rana_processes_{project_id}")
        dock.setAllowedAreas(
            cast(
                Qt.DockWidgetAreas,
                Qt.DockWidgetArea.LeftDockWidgetArea
                | Qt.DockWidgetArea.RightDockWidgetArea,
            )
        )
        dock.setFeatures(
            cast(
                QDockWidget.DockWidgetFeatures,
                QDockWidget.DockWidgetFeature.DockWidgetMovable
                | QDockWidget.DockWidgetFeature.DockWidgetClosable
                | QDockWidget.DockWidgetFeature.DockWidgetFloatable,
            )
        )
        dock.setWidget(
            ProcessesPanel(
                project,
                error_signals,
                loader=self,
                parent=dock,
            )
        )
        self.process_docks[project_id] = dock

        def remove_dock(_object=None) -> None:
            if self.process_docks.get(project_id) is dock:
                self.process_docks.pop(project_id, None)

        dock.destroyed.connect(remove_dock)
        iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        dock.setFloating(True)
        dock.show()
        dock.raise_()
        dock.activateWindow()
        return dock

    def point_user_to_processes(
        self,
        project: dict,
        job_ids: list[str],
        error_signals: ApiErrorSignals,
        question: str = "Track progress in the Processes window?",
        info_message: str = "See the Processes panel for progress.",
    ) -> None:
        """Raise or offer the project's Processes dock and highlight jobs."""
        dock = self.process_docks.get(str(project["id"]))
        if dock is None or not dock.isVisible():
            if not self.communication.ask(None, "Processes", question):
                return
            if dock is None:
                dock = self.open_processes_dock(project, error_signals)
            else:
                dock.show()

        dock.show()
        dock.raise_()
        if dock.isFloating():
            dock.activateWindow()
        self.communication.bar_info(info_message)

        panel = dock.widget()
        if panel is not None:
            panel.highlight_jobs(job_ids)

    def track_task(self, task: QgsTask) -> None:
        """Public entry point for dialogs that start tasks owned by the loader."""
        self._track_task(task)

    def _track_task(self, task: QgsTask) -> None:
        """Keep a Python reference to a task until it completes or terminates."""
        self.active_tasks.add(task)
        task.taskCompleted.connect(lambda task=task: self._untrack_task(task))
        task.taskTerminated.connect(lambda task=task: self._untrack_task(task))

    def _untrack_task(self, task: QgsTask) -> None:
        self.active_tasks.discard(task)

    def start_simulations(
        self,
        threedi_api,
        simulations_to_run: list,
        project: dict | None = None,
        file_item: dict | None = None,
        *,
        error_signals: ApiErrorSignals,
    ) -> SimulationRunner | None:
        """Create and submit the simulation initialization task.

        The task manager owns execution of the runner, while Loader owns the
        signal receiver and task references so the wizard can close safely.
        """
        task_manager = QgsApplication.taskManager()
        if task_manager is None:
            self._handle_simulation_initialization_failed(
                "Could not start simulation initialization."
            )
            return None

        upload_timeout = QSettings().value("threedi/timeout", 900, type=int)
        task = SimulationRunner(
            threedi_api, simulations_to_run, upload_timeout=upload_timeout
        )
        self._track_task(task)
        task.signals.initializing_simulations_progress.connect(
            self._handle_simulation_initialization_progress
        )
        task.signals.initializing_simulations_failed.connect(
            self._handle_simulation_initialization_failed
        )
        task.signals.initializing_simulations_finished.connect(
            self._handle_simulation_initialization_finished
        )
        if project is not None and file_item is not None:
            task.signals.initializing_simulations_finished.connect(
                lambda _message, simulations: self.start_simulation_tracker_process(
                    project, file_item, simulations, error_signals
                )
            )
        task_manager.addTask(task)
        return task

    def _handle_simulation_initialization_progress(
        self,
        new_simulation,
        new_simulation_initialized,
        current_progress,
        total_progress,
    ) -> None:
        """Report simulation initialization progress after the wizard closes."""
        if not self._accept_async_callbacks:
            return
        msg = f'Initializing simulation "{new_simulation.name}"...'
        self.communication.progress_bar(
            msg, 0, total_progress, current_progress, clear_msg_bar=True
        )
        if new_simulation_initialized:
            self.communication.bar_info(
                f"Simulation {new_simulation.name} added to queue!"
            )

    def _handle_simulation_initialization_failed(self, error_message: str) -> None:
        """Report a simulation initialization failure and expose it to callers."""
        if not self._accept_async_callbacks:
            return
        self.communication.clear_message_bar()
        self.communication.bar_error(error_message)
        self.simulation_initialization_failed.emit(error_message)

    def _handle_simulation_initialization_finished(
        self, message: str, simulations: list
    ) -> None:
        """Report completion and expose simulations for tracker integration."""
        if not self._accept_async_callbacks:
            return
        self.communication.clear_message_bar()
        self.communication.bar_info(message)
        self.simulations_initialized.emit(simulations)

    def _start_simulations_from_wizard(
        self,
        threedi_api,
        simulations: list,
        project: dict,
        file_item: dict,
        error_signals: ApiErrorSignals,
    ) -> None:
        """Submit simulations prepared by the wizard to the task manager."""
        self.start_simulations(
            threedi_api,
            simulations,
            project,
            file_item,
            error_signals=error_signals,
        )

    def import_schematisation_from_hcc(
        self,
        project: dict,
        folder_path: str,
        refresh_callback: Callable[[], None],
    ) -> None:
        """Copy the selected HCC revision into the invoking project folder."""
        threedi_api = get_threedi_api()
        if threedi_api is None:
            self.communication.show_warn(
                "Not authenticated with HCC API — cannot import from HCC."
            )
            return

        dialog = SchematisationBrowser(threedi_api, resolve_parent())
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        schematisation = dialog.selected_schematisation
        revision = dialog.selected_revision
        if not schematisation or not revision:
            self.communication.show_error(
                "No schematisation revision was selected for import."
            )
            return

        destination = f"{folder_path}{schematisation['name']}_#{revision.number}"
        try:
            copy_threedi_schematisation(
                project_id=project["id"],
                schematisation_id=schematisation["id"],
                revision_id=revision.id,
                path=destination,
            )
        except (NetworkUnavailableError, RanaPostError) as error:
            self.communication.show_error(str(error))
            return

        self.communication.bar_info("Schematisation imported from HCC.")
        refresh_callback()

    def run_new_schematisation_wizard(
        self,
        project: dict,
        refresh_callback: Callable[[], None],
        error_signals: ApiErrorSignals,
        wizard_factory: Callable[[ThreediApi, dict], SchematisationWizardBase],
        action_verb: str,
        schematisation_kind: str,
    ) -> SchematisationUploadTask | None:
        """Run common setup and upload orchestration for a creation wizard."""
        working_dir = hcc_working_dir()
        writable, error = ensure_writable_directory(working_dir)
        if not writable:
            self.communication.show_error(
                f"Cannot write to working directory '{working_dir}': {error}"
            )
            return None

        threedi_api = get_threedi_api()
        if threedi_api is None:
            self.communication.show_warn(
                f"Not authenticated with HCC API — cannot {action_verb} a schematisation."
            )
            return None

        try:
            organisations = Loader.get_allowed_threedi_organisations(threedi_api)
        except (ApiException, RanaFetchError, NetworkUnavailableError) as error:
            self.communication.show_error(
                f"Could not retrieve HCC organisations: {error}"
            )
            return None

        if not organisations:
            self.communication.show_error(
                "No HCC organisations are available for this Rana tenant."
            )
            return None

        wizard = wizard_factory(threedi_api, organisations)
        if wizard.exec() != QDialog.DialogCode.Accepted:
            return None
        if wizard.new_schematisation is None or wizard.new_local_schematisation is None:
            self.communication.show_error(
                f"Could not prepare the {schematisation_kind} schematisation for upload."
            )
            return None

        return self.save_initial_revision(
            project,
            wizard.new_schematisation,
            wizard.new_local_schematisation,
            wizard.raster_paths or {},
            refresh_callback,
            wizard.progress_bar,
            error_signals,
            wizard.schematisation_name_page.name,
        )

    def upload_existing_schematisation(
        self,
        project: dict,
        folder_path: str,
        refresh_callback: Callable[[], None],
        error_signals: ApiErrorSignals,
    ) -> SchematisationUploadTask | None:
        """Run Upload existing and hand its registered result to the upload task."""
        source_path = get_filepath(
            resolve_parent(),
            dialog_title="Select Schematisation file",
            extension_filter="GeoPackage/SQLite (*.gpkg *.GPKG *.sqlite *.SQLITE)",
        )
        if source_path is None:
            return None

        return self.run_new_schematisation_wizard(
            project,
            refresh_callback,
            error_signals,
            wizard_factory=lambda api, organisations: (
                UploadExistingSchematisationWizard(
                    api,
                    hcc_working_dir(),
                    self.communication,
                    organisations,
                    source_path,
                    project["id"],
                    folder_path,
                )
            ),
            action_verb="upload",
            schematisation_kind="existing",
        )

    def create_schematisation_from_scratch(
        self,
        project: dict,
        folder_path: str,
        refresh_callback: Callable[[], None],
        error_signals: ApiErrorSignals,
    ) -> SchematisationUploadTask | None:
        """Run the From scratch wizard and upload its initial revision."""
        return self.run_new_schematisation_wizard(
            project,
            refresh_callback,
            error_signals,
            wizard_factory=lambda api, organisations: NewSchematisationWizard(
                api,
                hcc_working_dir(),
                self.communication,
                organisations,
                project["id"],
                folder_path,
            ),
            action_verb="create",
            schematisation_kind="new",
        )

    def start_simulation(
        self,
        project: dict,
        file_item: dict,
        schematisation_id: int,
        revision_id: int,
        error_signals: ApiErrorSignals,
    ) -> None:
        """Open the simulation setup dialogs after validating prerequisites."""
        if not hcc_working_dir():
            self.communication.show_warn(
                "Working directory not yet set, please configure this in the plugin settings."
            )
            return

        threedi_api = get_threedi_api()
        if threedi_api is None:
            self.communication.show_warn(
                "Not authenticated with HCC API — cannot start simulation."
            )
            return

        try:
            CACHE_PATH.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            self.communication.show_error(
                f"Could not create simulation cache directory: {error}"
            )
            return

        try:
            tc = ThreediCalls(threedi_api)
            organisations = Loader.get_allowed_threedi_organisations(threedi_api)
            if len(organisations) == 0:
                self.communication.show_warn(
                    "No organisation available for this simulation"
                )
                return
            models = tc.fetch_schematisation_revision_3di_models(
                schematisation_id, revision_id
            )
        except ApiException as error:
            self.communication.show_warn(
                f"Could not retrieve simulation prerequisites: {extract_error_message(error)}"
            )
            return
        except (RanaFetchError, NetworkUnavailableError) as error:
            self.communication.show_warn(
                f"Could not retrieve simulation prerequisites: {error}"
            )
            return

        current_model = next(
            (model for model in models if not model.disabled and model.is_valid), None
        )
        if current_model is None:
            self.communication.show_warn(
                "No enabled valid model for this schematisation revision"
            )
            return

        try:
            template_dialog = ModelSelectionDialog(
                self.communication,
                current_model.id,
                threedi_api,
                organisations,
                schematisation_id,
                resolve_parent(),
            )
            if template_dialog.exec() == QDialog.DialogCode.Rejected:
                return

            simulation_template = template_dialog.get_selected_template()
            organisation = template_dialog.get_selected_organisation()
            template_data = get_simulation_data_from_template(tc, simulation_template)
            simulation_init = SimulationInit(
                current_model,
                simulation_template,
                template_data.settings_overview,
                template_data.events,
                template_data.lizard_post_processing_overview,
                organisation,
                api=tc,
                parent=resolve_parent(),
            )
            if simulation_init.exec() == QDialog.DialogCode.Rejected:
                return
            if not simulation_init.open_wizard:
                return

            simulation_wizard = SimulationWizard(
                hcc_working_dir(),
                simulation_template,
                organisation,
                current_model,
                threedi_api,
                self.communication,
                simulation_init,
                project,
                file_item["id"].rpartition("/")[0] + file_item["id"].rpartition("/")[1],
                resolve_parent(),
            )
            if template_data.simulation is not None:
                simulation_wizard.load_template_parameters(
                    template_data.simulation,
                    template_data.settings_overview,
                    template_data.events,
                    template_data.lizard_post_processing_overview,
                )
            simulation_wizard.simulations_prepared.connect(
                lambda simulations: self._start_simulations_from_wizard(
                    threedi_api,
                    simulations,
                    project,
                    file_item,
                    error_signals,
                )
            )
            simulation_wizard.exec()
        except ApiException as error:
            self.communication.show_error(
                f"Could not prepare simulation: {extract_error_message(error)}"
            )
        except (RanaFetchError, NetworkUnavailableError) as error:
            self.communication.show_error(f"Could not prepare simulation: {error}")

    def create_model_for_revision(
        self,
        project: dict,
        schematisation_id: int,
        schematisation_name: str,
        revision_id: int,
        error_signals: ApiErrorSignals,
    ) -> str:
        """Start model creation and return its outcome."""
        try:
            if ThreediCalls(get_threedi_api()).has_generating_model_for_revision(
                revision_id
            ):
                self.point_user_to_processes(
                    project,
                    [],
                    error_signals,
                    "A Rana model is being generated for this revision. Open the Processes window?",
                    "A Rana model is being generated. See the Processes panel for progress.",
                )
                return "generating"
        except Exception as error:
            self.communication.show_error(str(error))
            return "failed"
        response = self.start_model_tracker_process(
            str(project["id"]), schematisation_id, schematisation_name, revision_id
        )
        if response is None:
            return "failed"
        job_id = response.get("job_id") or response.get("id")
        if job_id:
            self.point_user_to_processes(project, [str(job_id)], error_signals)
        return "started"

    def fetch_latest_revision_simulation_prerequisites(
        self, descriptor_id: str
    ) -> dict | None:
        """Fetch validated data needed to handle a simulation request."""
        data = get_threedi_schematisation(descriptor_id)
        schematisation = data["schematisation"]
        schematisation_id = schematisation.get("id")
        if not schematisation_id:
            return None
        api = get_threedi_api()
        if api is None:
            raise RanaFetchError("Not authenticated with 3Di API.", "", {})
        calls = ThreediCalls(api)
        revision = calls.fetch_schematisation_latest_revision(schematisation_id)
        revision_id = getattr(revision, "id", None) if revision is not None else None
        if not revision_id:
            return None
        models = calls.fetch_schematisation_revision_3di_models(
            schematisation_id, revision_id
        )
        generating = calls.fetch_generating_models(schematisation_id)
        return {
            "schematisation": schematisation,
            "schematisation_id": schematisation_id,
            "revision_id": revision_id,
            "models": models,
            "model_is_generating": any(
                model.revision_id == revision_id for model in generating
            ),
            "can_create_model": len(
                {model.revision_id for model in models}
                | {model.revision_id for model in generating}
            )
            < schematisation["threedimodel_limit"],
        }

    def handle_simulation_request_for_latest_revision(
        self,
        project: dict,
        file_item: dict,
        descriptor_id: str,
        error_signals: ApiErrorSignals,
        open_version_history=None,
    ) -> None:
        """Start simulation for the latest revision, creating a model if needed."""
        checking_message = "Checking whether schematisation is ready for simulation…"
        self.communication.progress_bar(
            checking_message, init_value=0, minimum=0, maximum=0
        )
        try:
            prerequisites = self.fetch_latest_revision_simulation_prerequisites(
                descriptor_id
            )
        except (ApiException, RanaFetchError, NetworkUnavailableError) as error:
            self.communication.clear_message_bar()
            if isinstance(error, ApiException):
                try:
                    error_message = extract_error_message(error)
                except (TypeError, AttributeError):
                    error_message = str(error)
            else:
                error_message = str(error)
            self.communication.show_warn(
                f"Could not retrieve simulation prerequisites: {error_message}"
            )
            return
        except BaseException:
            self.communication.clear_message_bar()
            raise
        self.communication.clear_message_bar()

        if prerequisites is None:
            self.communication.show_warn(
                "This schematisation has no revision to simulate."
            )
            return

        schematisation = prerequisites["schematisation"]
        schematisation_id = prerequisites["schematisation_id"]
        revision_id = prerequisites["revision_id"]
        models = prerequisites["models"]
        valid = next((m for m in models if not m.disabled and m.is_valid), None)
        if valid is not None:
            self.start_simulation(
                project,
                file_item,
                schematisation_id,
                revision_id,
                error_signals,
            )
            return
        if prerequisites["model_is_generating"]:
            self.point_user_to_processes(
                project,
                [],
                error_signals,
                "A Rana model is being generated for the latest revision. Open the Processes window?",
                "A Rana model is being generated. See the Processes panel for progress.",
            )
            return
        if not prerequisites["can_create_model"]:
            choice = self.communication.custom_ask(
                None,
                "Start simulation",
                "No model exists and no model can be generated. Manage models in Version history.",
                "Open version history",
                "Close",
            )
            if choice == "Open version history" and open_version_history:
                open_version_history()
            return
        if self.communication.ask(
            None,
            "Start simulation",
            "No model exists for the latest revision. Create one?",
        ):
            self.create_model_for_revision(
                project,
                schematisation_id,
                schematisation["name"],
                revision_id,
                error_signals,
            )

    def start_simulation_tracker_process(
        self,
        project: dict,
        file_item: dict,
        simulations: list,
        error_signals: ApiErrorSignals,
    ) -> None:
        """Start a Rana tracker process for each initialized simulation."""
        try:
            track_process = get_process_id_for_tag("simulation_tracker")
        except RanaFetchError as error:
            self.communication.bar_error(
                f"Failed to retrieve simulation tracker process: {error.msg}"
            )
            self.communication.log_err(str(error))
            return
        if track_process is None:
            self.communication.log_err("No simulation tracker available")
            return

        job_ids = []
        for simulation in simulations:
            simulation_name = simulation.simulation.name
            output_file_path = simulation.results_folder
            params = {
                "project_id": project["id"],
                "inputs": {"simulation_id": simulation.simulation.id_to_start},
                "outputs": {
                    "results": {
                        "id": (
                            f"{output_file_path}{simulation_name}_"
                            f"{simulation.simulation.id}_results.zip"
                        )
                    }
                },
                "name": simulation_name,
            }
            try:
                response = start_tenant_process(track_process, params)
            except RanaPostError as error:
                self.communication.log_err(
                    f"Failed to start simulation tracker: {error.msg}"
                )
                continue
            job_id = (response or {}).get("job_id") or (response or {}).get("id")
            if not job_id:
                self.communication.log_err(
                    f"Simulation tracker started without a job ID for {simulation_name}"
                )
                continue
            job_ids.append(str(job_id))

        if job_ids:
            self.communication.bar_info(f"{len(job_ids)} simulation(s) started.")
            self.point_user_to_processes(project, job_ids, error_signals)

    def begin_scenario_action(self, count: int) -> bool:
        if self.scenario_action_busy:
            if count == 1:
                msg = "A scenario result download is already in progress. Please wait for it to finish before opening another."
                self.communication.show_warn(msg)
            else:
                msg = "A scenario download is still in process, no new scenario downloads will be added to the queue"
                self.communication.bar_warn(msg)
            return False
        self.scenario_action_busy = True
        self.scenario_action_pending = count
        return True

    def release_scenario_action(self, count: int = 1) -> None:
        self.scenario_action_pending = max(0, self.scenario_action_pending - count)
        if self.scenario_action_pending == 0:
            self.scenario_action_busy = False
            self.communication.clear_message_bar()

    def enqueue_results_analysis_open(
        self, target_dir: str, project: dict, file_item: dict
    ) -> None:
        self.results_analysis_queue.append((target_dir, project, file_item))
        self.process_results_analysis_queue()

    def process_results_analysis_queue(self) -> None:
        if self.results_analysis_loading:
            return
        self.results_analysis_loading = True
        try:
            while self.results_analysis_queue:
                target_dir, project, file_item = self.results_analysis_queue.pop(0)
                self.set_progress_bar_busy(
                    f"Opening {PurePosixPath(file_item['id']).name} in "
                    "Rana Results Analysis…"
                )
                try:
                    open_scenario_results_in_results_analysis(
                        target_dir,
                        project,
                        file_item,
                        self.communication,
                    )
                except Exception as error:
                    self.communication.bar_error(
                        f"Could not open scenario results: {error}"
                    )
                finally:
                    self.release_scenario_action()
        finally:
            self.results_analysis_loading = False

    def save_revision(
        self,
        project_id: str,
        schematisation_id: int,
        revision_number: int,
        schematisation_db_filepath: str,
        error_signals: ApiErrorSignals,
        project: dict | None = None,
    ) -> SchematisationUploadTask | None:
        """Prepare a local schematisation revision for upload."""
        if self.is_revision_upload_in_progress(schematisation_id):
            self.communication.bar_error(
                "A revision of this schematisation is already being uploaded. "
                "Wait until it has finished."
            )
            return None
        progress_bar = self.communication.progress_bar(
            "Preparing revision upload", 0, 0, 0
        )
        QCoreApplication.processEvents()
        try:
            # TODO: this takes quite some time and progress bar is blocked during that time
            api = get_threedi_api()
            if api is None:
                finish_progress(self.communication.iface, progress_bar)
                self.communication.bar_error(
                    "Not authenticated with HCC API — cannot save schematisation revision."
                )
                return None
            tc = ThreediCalls(api)
            schematisation = tc.fetch_schematisation(schematisation_id)
            organisations = {org.unique_id: org for org in tc.fetch_organisations()}
            organisation = organisations.get(schematisation.owner)
        except (RanaFetchError, NetworkUnavailableError) as error:
            finish_progress(self.communication.iface, progress_bar)
            self.communication.bar_error(
                f"Could not retrieve schematisation details: {error}"
            )
            return None
        if organisation is None:
            finish_progress(self.communication.iface, progress_bar)
            self.communication.bar_error(
                "Could not determine the schematisation organisation."
            )
            return None
        try:
            local = LocalSchematisation(
                hcc_working_dir(),
                schematisation.id,
                schematisation.name,
                create=False,
                parent_revision_number=revision_number,
            )
            upload = UploadWizard(
                local,
                schematisation,
                schematisation_db_filepath,
                organisation,
                self.communication,
                tc,
                resolve_parent(),
            )
            finish_progress(self.communication.iface, progress_bar)
            if upload.exec() == QDialog.DialogCode.Accepted and upload.new_upload:
                task_manager = QgsApplication.taskManager()
                if task_manager is None:
                    self.communication.bar_error(
                        "Could not start schematisation upload."
                    )
                    return None
                task = SchematisationUploadTask(api, local, upload.new_upload)
                self.wire_revision_upload(
                    task,
                    project_id,
                    schematisation_id,
                    schematisation.name,
                    error_signals,
                    project,
                )
                self._revision_uploads_in_progress.add(schematisation_id)
                self._track_task(task)
                task_manager.addTask(task)
                return task
            return None
        except (OSError, ValueError) as error:
            finish_progress(self.communication.iface, progress_bar)
            self.communication.bar_error(
                f"Could not open the local schematisation: {error}"
            )
            return None

    def wire_revision_upload(
        self,
        task: SchematisationUploadTask,
        project_id: str,
        schematisation_id: int,
        schematisation_name: str,
        error_signals: ApiErrorSignals,
        project: dict | None = None,
    ) -> None:
        """Wire progress and terminal messages for a revision upload task."""
        progress_bar = self.communication.progress_bar("Uploading revision", 0, 100, 0)
        handler = RevisionUploadHandler(
            self,
            task,
            progress_bar,
            project_id,
            schematisation_id,
            schematisation_name,
            error_signals,
            project,
            on_finished=lambda: self._revision_uploads_in_progress.discard(
                schematisation_id
            ),
        )
        handler.attach()

    def commit_opened_revision(
        self,
        group,
        error_signals: ApiErrorSignals,
        project: dict | None = None,
    ) -> SchematisationUploadTask | None:
        """Prepare and upload a revision represented by an open layer group."""
        project_id = group.customProperty("rana/project_id")
        schematisation_id = group.customProperty("rana/schematisation_id")
        revision_number = group.customProperty("rana/revision_number")
        filepath = group.customProperty("rana/schematisation_db_filepath")
        if schematisation_id is None or revision_number is None:
            return None
        if self.is_revision_upload_in_progress(schematisation_id):
            self.communication.bar_error(
                "A revision of this schematisation is already being uploaded. "
                "Wait until it has finished."
            )
            return None
        try:
            editable = get_editable_layers_for_file(filepath)
            if editable:
                choice = self.communication.custom_ask(
                    None,
                    "Unsaved Changes Detected",
                    "There are unsaved changes in the revision layers. What would you like to do?",
                    "Save Changes",
                    "Discard Changes",
                    "Cancel Upload",
                )
                if choice == "Cancel Upload":
                    return None
                if choice == "Save Changes":
                    progress_bar = self.communication.progress_bar(
                        "Saving layer changes", 0, 0, 0
                    )
                    try:
                        for layer in editable:
                            ok, save_error = save_layer_changes(layer)
                            if not ok:
                                self.communication.bar_error(
                                    f"Failed to save changes in layer '{layer.name()}': {save_error}"
                                )
                                return None
                    finally:
                        finish_progress(self.communication.iface, progress_bar)
        except (OSError, ValueError) as error:
            self.communication.bar_error(f"Could not save layer changes: {error}")
            return None
        task = self.save_revision(
            project_id,
            schematisation_id,
            revision_number,
            filepath,
            error_signals,
            project,
        )
        return task

    def commit_stored_revision(
        self,
        project: dict,
        file_item: dict,
        descriptor_id: str,
        error_signals: ApiErrorSignals,
    ) -> SchematisationUploadTask | None:
        """Find and upload a local WIP revision without opening it first."""
        api = get_threedi_api()
        if api is None:
            self.communication.bar_error(
                "Not authenticated with HCC API — cannot save schematisation revision."
            )
            return None
        try:
            metadata = get_threedi_schematisation(descriptor_id)
        except (RanaFetchError, NetworkUnavailableError) as error:
            self.communication.show_warn(str(error))
            return None
        schematisation = metadata["schematisation"]
        schematisation_id = schematisation["id"]
        if self.is_revision_upload_in_progress(schematisation_id):
            self.communication.bar_error(
                "A revision of this schematisation is already being uploaded. "
                "Wait until it has finished."
            )
            return None
        try:
            candidate = LocalSchematisation(
                hcc_working_dir(), schematisation_id, schematisation["name"]
            )
            local = LocalSchematisation.initialize_from_location(candidate.main_dir)
            wip_revision = local.wip_revision if local is not None else None
            db_filepath = (
                wip_revision.schematisation_db_filepath
                if wip_revision is not None
                else None
            )
        except OSError:
            db_filepath = None
            wip_revision = None
        if wip_revision is None or db_filepath is None:
            self.communication.show_warn(
                f"No local work in progress found for '{schematisation['name']}'. "
                "Open the schematisation first to create one."
            )
            return None
        wip_path = Path(wip_revision.main_dir)
        try:
            display_path = f"your home folder:\n  {wip_path.relative_to(Path.home())}"
        except ValueError:
            display_path = str(wip_path)
        if not self.communication.ask(
            None,
            "Upload local revision",
            f"Upload local work in progress from {display_path} as a new revision?",
            QMessageBox.Icon.Question,
        ):
            return None
        group = find_schematisation_group(db_filepath)
        if group is not None:
            return self.commit_opened_revision(group, error_signals, project)
        return self.save_revision(
            project["id"],
            schematisation_id,
            wip_revision.number,
            db_filepath,
            error_signals,
            project,
        )

    def is_revision_upload_in_progress(self, schematisation_id: int) -> bool:
        """Return whether a revision upload is running for a schematisation."""
        return schematisation_id in self._revision_uploads_in_progress

    @staticmethod
    def select_initial_revision_files(
        geopackage_path: str,
        raster_dir: str,
        raster_paths: dict,
    ) -> tuple[dict, list[tuple[str, str]]]:
        """Return the files for an initial revision upload and the rasters that are missing."""
        selected_files = {
            "geopackage": {
                "filepath": geopackage_path,
                "make_action": True,
                "remote_raster": None,
                "status": UploadFileStatus.NEW,
                "type": UploadFileType.DB,
            }
        }
        missing_rasters = []
        for raster_fields in raster_paths.values():
            for raster_name, relative_path in raster_fields.items():
                if not relative_path:
                    continue
                raster_path = Path(raster_dir) / relative_path
                if not raster_path.is_file():
                    missing_rasters.append((raster_name, relative_path))
                selected_files[raster_name] = {
                    "filepath": str(raster_path),
                    "make_action": True,
                    "remote_raster": None,
                    "status": UploadFileStatus.NEW,
                    "type": UploadFileType.RASTER,
                }
        return selected_files, missing_rasters

    def save_initial_revision(
        self,
        project: dict,
        schematisation,
        local_schematisation: LocalSchematisation,
        raster_paths: dict,
        refresh_callback: Callable[[], None],
        progress_bar,
        error_signals: ApiErrorSignals,
        display_name: str,
    ) -> SchematisationUploadTask | None:
        """Submit the initial revision; on failure to start, close the progress item."""
        task = self.build_initial_revision_task(
            project,
            schematisation,
            local_schematisation,
            raster_paths,
            refresh_callback,
            progress_bar,
            error_signals,
            display_name,
        )
        if task is None:
            finish_progress(self.communication.iface, progress_bar)
            self.communication.bar_error(
                f"Schematisation {display_name} was created, but its initial "
                "revision was not uploaded.",
                dur=0,
            )
        return task

    def build_initial_revision_task(
        self,
        project: dict,
        schematisation,
        local_schematisation: LocalSchematisation,
        raster_paths: dict,
        refresh_callback: Callable[[], None],
        progress_bar,
        error_signals: ApiErrorSignals,
        display_name: str,
    ) -> SchematisationUploadTask | None:
        """Build and submit the initial revision through the current upload task."""
        api = get_threedi_api()
        if api is None:
            self.communication.show_warn(
                "Not authenticated with HCC API — cannot upload the initial revision."
            )
            return None

        wip_revision = local_schematisation.wip_revision
        if wip_revision is None:
            self.communication.show_error(
                "The local schematisation has no working revision."
            )
            return None

        selected_files, missing_rasters = self.select_initial_revision_files(
            local_schematisation.schematisation_db_filepath,
            wip_revision.raster_dir,
            raster_paths,
        )
        if missing_rasters:
            missing = "\n".join(
                f"{name}: {path}" for name, path in sorted(missing_rasters)
            )
            self.communication.show_error(
                f"The following raster files were not found:\n{missing}"
            )
            return None

        upload_specification = {
            "schematisation": schematisation,
            "latest_revision": SchematisationRevision(number=0),
            "selected_files": selected_files,
            "commit_message": "Initial commit",
            "create_revision": True,
            "make_3di_model": True,
            "cb_inherit_templates": False,
        }
        task_manager = QgsApplication.taskManager()
        if task_manager is None:
            self.communication.bar_error("Could not start schematisation upload.")
            return None

        task = SchematisationUploadTask(api, local_schematisation, upload_specification)
        update_step_progress(progress_bar, 1, 0, detail="Uploading initial revision")
        handler = InitialRevisionUploadHandler(
            self,
            task,
            project,
            schematisation,
            progress_bar,
            error_signals,
            display_name,
            refresh_callback,
        )
        handler.attach()
        self._track_task(task)
        task_manager.addTask(task)
        return task

    def handle_initial_model_requested(
        self,
        project: dict,
        schematisation,
        revision_id: int,
        inherit_from_previous_revision: bool,
        progress_bar,
        error_signals: ApiErrorSignals,
        display_name: str,
    ) -> None:
        """Start model creation, complete the progress item and point to the Processes panel."""
        update_step_progress(progress_bar, 2, 0, detail="Starting model creation")
        response = self.start_model_tracker_process(
            project["id"],
            schematisation.id,
            schematisation.name,
            revision_id,
            inherit_from_previous_revision,
        )
        if response is not None:
            update_progress(progress_bar, 100)
        finish_progress(self.communication.iface, progress_bar)
        if response is None:
            return
        job_id = response.get("job_id") or response.get("id")
        self.point_user_to_model_creation(project, job_id, error_signals, display_name)

    def point_user_to_model_creation(
        self,
        project: dict | None,
        job_id: str | None,
        error_signals: ApiErrorSignals,
        display_name: str,
    ) -> None:
        """Offer to track a started model creation in the Processes panel.

        Without a job id or project there is nothing to highlight, so only an
        info message points to the Processes panel.
        """
        if not job_id or project is None:
            self.communication.bar_info(
                "Model creation started. See the Processes panel for progress."
            )
            return
        self.point_user_to_processes(
            project,
            [str(job_id)],
            error_signals,
            question=f"Track model creation for {display_name} in the Processes window?",
        )

    def handle_initial_revision_upload_failure(
        self, task: SchematisationUploadTask, progress_bar
    ) -> None:
        """Report cancellation or failure of an initial revision upload."""
        finish_progress(self.communication.iface, progress_bar)
        if task.isCanceled():
            self.communication.bar_warn("Initial schematisation upload cancelled.")
        else:
            self.communication.show_error(
                task.error_message or "Initial schematisation upload failed."
            )

    def start_model_tracker_process(
        self,
        project_id: str,
        schematisation_id: int,
        schematisation_name: str,
        revision_id: int,
        inherit_from_previous_revision: bool = True,
    ) -> dict | None:
        """Start server-side model creation for an uploaded revision."""
        try:
            track_process = get_process_id_for_tag("model_tracker")
        except RanaFetchError as error:
            self.communication.bar_error(
                f"Failed to retrieve model tracker process: {error.msg}"
            )
            self.communication.log_err(str(error))
            return None
        if track_process is None:
            self.communication.log_err("No model tracker available")
            return None

        params = {
            "project_id": project_id,
            "inputs": {
                "schematisation_id": schematisation_id,
                "revision_id": revision_id,
                "inherit_from_previous_model": True,
                "inherit_from_previous_revision": inherit_from_previous_revision,
            },
            "name": f"{schematisation_name}_rev{revision_id}",
        }
        try:
            return start_tenant_process(track_process, params)
        except RanaPostError as e:
            self.communication.bar_error("Failed to start model tracker process")
            self.communication.log_err(f"{e.msg}")
            return None

    def delete_schematisation_revision_3di_model(
        self, schematisation_id: int, revision_id: int
    ) -> str | None:
        """Delete the HCC model belonging to a schematisation revision."""
        threedi_api = get_threedi_api()
        if threedi_api is None:
            return "Not authenticated with HCC API — cannot delete the Rana model."
        try:
            calls = ThreediCalls(threedi_api)
            models = calls.fetch_schematisation_revision_3di_models(
                schematisation_id, revision_id
            )
            if not models:
                return "No Rana model found for this revision."
            calls.delete_3di_model(models[0].id)
        except ApiException as error:
            return extract_error_message(error)
        return None

    def rename_item(
        self, project_id: str, old_path: str, new_name: str, is_folder: bool
    ) -> str | None:
        """Rename a file or folder on Rana.

        Returns None on success, or an error message string on failure.
        """
        if not new_name or not new_name.strip():
            return "Name cannot be empty."

        # Rana directory paths have a trailing /; strip it for path manipulation
        source = old_path.rstrip("/")
        try:
            new_path = PurePosixPath(source).with_name(new_name).as_posix()
        except ValueError:
            return f"'{new_name}' is not a valid name."

        try:
            if is_folder:
                parent = PurePosixPath(source).parent
                parent_path = (
                    parent.as_posix() + "/" if parent != PurePosixPath(".") else ""
                )
                if Loader.folder_exists_in(project_id, parent_path, new_name):
                    return f"Folder '{new_name}' already exists."
                move_directory(
                    project_id,
                    params={
                        "source_path": source + "/",
                        "destination_path": new_path + "/",
                    },
                )
            else:
                if get_tenant_project_file(project_id, {"path": new_path}) is not None:
                    return f"File '{new_name}' already exists."
                move_file(
                    project_id,
                    params={"source_path": old_path, "destination_path": new_path},
                )
        except NetworkUnavailableError:
            return "No connection to Rana."
        except (RanaFetchError, RanaPostError) as e:
            return e.msg

        self.item_renamed.emit(old_path, new_path, project_id, is_folder)
        return None

    def delete_file(self, project_id: str, path: str) -> str | None:
        """Delete a file on Rana.

        Returns None on success, or an error message string on failure.
        """
        try:
            delete_tenant_project_file(project_id, params={"path": path})
        except NetworkUnavailableError:
            return "No connection to Rana."
        except RanaPostError as e:
            return e.msg

        self.item_deleted.emit(path, project_id, False)
        return None

    def delete_folder(self, project_id: str, path: str) -> str | None:
        """Delete a folder on Rana.

        Returns None on success, or an error message string on failure.
        """
        try:
            success = delete_tenant_project_directory(project_id, params={"path": path})
        except NetworkUnavailableError:
            return "No connection to Rana."
        if not success:
            return "Failed to delete folder."

        self.item_deleted.emit(path, project_id, True)
        return None

    def create_folder(self, project_id: str, parent_path: str, name: str) -> str | None:
        """Create a folder on Rana. Emits folder_created on success.

        Returns None on success, or an error message string on failure.
        """
        full_path = f"{parent_path}{name}/" if parent_path else f"{name}/"
        try:
            if Loader.folder_exists_in(project_id, parent_path, name):
                return f"Folder '{name}' already exists."
            success = create_tenant_project_directory(project_id, full_path)
        except NetworkUnavailableError:
            return "No connection to Rana."
        except RanaFetchError as e:
            return e.msg
        if not success:
            return "Failed to create folder."

        return None

    @staticmethod
    def folder_exists_in(project_id: str, parent_path: str, name: str) -> bool:
        """Check whether a folder with *name* already exists inside *parent_path*."""
        params = {"path": parent_path} if parent_path else None
        children = get_tenant_project_files(project_id, params=params)
        return any(
            child["type"] == "directory"
            and child["id"].rstrip("/").rsplit("/", 1)[-1] == name
            for child in children
        )

    def fetch_avatars(self, users: list[dict]) -> None:
        """Queue a background fetch of real avatars for the given users."""
        if not users:
            return None
        worker = AvatarWorker(self.communication, users)
        self.avatar_workers.append(worker)
        worker.signals.avatar_ready.connect(self.on_avatar_ready)
        worker.signals.avatar_failed.connect(self.on_avatar_fetch_failed)
        worker.signals.finished.connect(self._on_avatar_worker_finished)
        self.avatar_pool.start(worker)

    def get_avatar_for_user(self, user: dict) -> QPixmap:
        """Return the cached avatar or create a placeholder and queue its fetch."""
        return self.get_avatars_for_users([user])[user["id"]]

    def get_avatars_for_users(self, users: list[dict]) -> dict[str, QPixmap]:
        """Return cached/placeholders and queue one batch for cache misses."""
        avatars = {}
        missing_users = {}
        for user in users:
            user_id = user["id"]
            avatar = self.avatar_cache.get_avatar_from_cache(user_id)
            if avatar is None:
                avatar = self.avatar_cache.get_avatar_for_user(user)
                missing_users[user_id] = user
            avatars[user_id] = avatar
        self.fetch_avatars(list(missing_users.values()))
        return avatars

    @pyqtSlot(object)
    def _on_avatar_worker_finished(self, worker: AvatarWorker) -> None:
        if worker in self.avatar_workers:
            self.avatar_workers.remove(worker)

    @pyqtSlot(str, QImage)
    def on_avatar_ready(self, user_id: str, image: QImage) -> None:
        if self._accept_async_callbacks:
            self.avatar_cache.update_avatar(user_id, image)

    @pyqtSlot(str, str)
    def on_avatar_fetch_failed(self, user_id: str, _error: str) -> None:
        if self._accept_async_callbacks:
            self.avatar_cache.remove_avatar(user_id)

    @pyqtSlot(str)
    def on_avatar_changed(self, user_id: str) -> None:
        avatar = self.avatar_cache.get_avatar_from_cache(user_id)
        if avatar:
            self.avatar_updated.emit(user_id, avatar)

    def upload_files(
        self,
        project: dict,
        folder_path: str,
        refresh_callback: Callable[[], None] | None = None,
    ) -> None:
        """Select, prepare, and submit uploads for a project folder."""
        last_dir = QSettings().value("Rana/last_upload_folder", "")
        local_paths, _ = QFileDialog.getOpenFileNames(
            resolve_parent(),
            "Open file(s)",
            last_dir,
            "All supported files (*.tif *.tiff *.gpkg *.sqlite *.geojson *.shp);;"
            "Rasters (*.tif *.tiff);;"
            "Vector files (*.gpkg *.sqlite *.geojson *.shp)",
        )
        if not local_paths:
            return
        QSettings().setValue(
            "Rana/last_upload_folder", str(Path(local_paths[0]).parent)
        )
        message_dialog = CommitMessageDialog(resolve_parent())
        message_dialog.exec()
        message = message_dialog.message()

        jobs: list[UploadJob] = []
        convert_all = False
        overwrite_all = False
        project_instance = QgsProject.instance()
        transform_context = (
            project_instance.transformContext()
            if project_instance is not None
            else None
        )
        for local_path in local_paths:
            path = Path(local_path)
            source_shp_path = None
            if path.suffix.lower() == ".shp":
                if not convert_all:
                    conversion_choices = [
                        "Cancel",
                        "Convert",
                    ]
                    if len(local_paths) > 1:
                        conversion_choices.append("Convert all shapefiles")
                    choice = self.communication.custom_ask(
                        None,
                        "Shapefile not supported",
                        "Rana does not natively support shapefiles, would you like to convert it before uploading or cancel?",
                        *conversion_choices,
                    )
                    if choice == "Cancel":
                        return
                    convert_all = choice == "Convert all shapefiles"
                source_shp_path = path
                path = path.with_suffix(".gpkg")

            result = prepare_new_file_upload(
                project["id"],
                path,
                folder_path,
                overwrite_exact=False,
                overwrite_case=overwrite_all,
                message=message,
            )
            if (
                result.conflict_path and not result.exact_conflict
            ) and not overwrite_all:
                overwrite_choices = [
                    UploadChoice.SKIP.value,
                    UploadChoice.OVERWRITE.value,
                ]
                if len(local_paths) > 1:
                    overwrite_choices.append(UploadChoice.OVERWRITE_ALL.value)
                overwrite_choices.append(UploadChoice.ABORT.value)
                choice = UploadChoice(
                    self.communication.custom_ask(
                        None,
                        "File conflict",
                        result.error,
                        *overwrite_choices,
                    )
                )
                if choice == UploadChoice.ABORT:
                    return None
                if choice == UploadChoice.SKIP:
                    continue
                if choice == UploadChoice.OVERWRITE_ALL:
                    overwrite_all = True
                if choice in (UploadChoice.OVERWRITE, UploadChoice.OVERWRITE_ALL):
                    result = prepare_new_file_upload(
                        project["id"],
                        path,
                        folder_path,
                        overwrite_exact=False,
                        overwrite_case=True,
                        message=message,
                    )
            if result.error:
                self.communication.show_warn(result.error)
            if result.job:
                if source_shp_path is not None:
                    jobs.append(
                        ShapefileUploadJob.from_upload_job(
                            result.job, source_shp_path, transform_context
                        )
                    )
                else:
                    jobs.append(result.job)

        if not jobs:
            return
        task_manager = QgsApplication.taskManager()
        if task_manager is None:
            self.communication.bar_error("Could not start file upload.")
            return
        task = FileUploadTask(jobs)
        task.file_failed.connect(self.handle_upload_file_failed)
        task.file_started.connect(
            lambda file_name: self.set_progress_bar_busy(f"Uploading {file_name}")
        )
        task.taskCompleted.connect(
            lambda: self.handle_upload_completed(
                True, refresh_callback=refresh_callback
            )
        )
        task.taskTerminated.connect(lambda: self.handle_upload_completed(False, task))
        self._track_task(task)
        task_manager.addTask(task)

    @pyqtSlot(object, str)
    def handle_upload_file_failed(self, local_path: object, error: str) -> None:
        """Log an individual upload failure reported by the task."""
        self.communication.log_err(f"Failed to upload {local_path}: {error}")

    def handle_data_file_completed(
        self, job: UploadJob, task: FileUploadTask, locks: dict
    ) -> None:
        lock = locks.get(job.sync_key)
        if job.sync_key is None:
            return
        try:
            for layer in self.layers_for_keys([job.sync_key]):
                if isinstance(layer, QgsRasterLayer):
                    finish_raster_upload(layer, job.start_fingerprint)
                else:
                    set_data_sync_state(layer, "clean")
                ref = RanaFileLayerRef.from_layer(layer)
                if ref is not None:
                    descriptor_id = task.updated_descriptors.get(ref.file_id)
                    updated_ref = ref
                    if descriptor_id:
                        updated_ref = replace(updated_ref, descriptor_id=descriptor_id)
                    if job.file_ref is not None:
                        updated_ref = replace(updated_ref, file_ref=job.file_ref)
                    if updated_ref != ref:
                        updated_ref.apply_to(layer)
        finally:
            if lock is not None:
                lock.release()

    def handle_data_file_failed(self, job: UploadJob, error: str, locks: dict) -> None:
        try:
            self.communication.log_err(f"Failed to upload {job.local_path}: {error}")
        finally:
            lock = locks.get(job.sync_key)
            if lock is not None:
                lock.release()

    @staticmethod
    def release_file_locks(locks: dict[tuple[str, str], FileLock]) -> None:
        for lock in locks.values():
            lock.release()

    def handle_upload_completed(
        self,
        success: bool,
        task: FileUploadTask | None = None,
        refresh_callback: Callable[[], None] | None = None,
    ) -> None:
        """Report upload completion and call refresh_callback on success."""
        self.communication.clear_message_bar()
        if success:
            self.communication.bar_info("File upload completed.")
            if refresh_callback is not None:
                refresh_callback()
            return
        if task is not None and task.isCanceled():
            self.communication.bar_warn("File upload cancelled.")
        else:
            self.communication.bar_error("File upload failed.")

    def upload_existing_files(
        self, items: list[UploadableLayerItem], message: str | None = None
    ) -> None:
        """Prepare and upload linked Rana files as one background task."""
        # Verify targets exist before preparing uploads. The lazy guard
        # clears refs and warns the user if a file was deleted remotely.
        verified_items: list[UploadableLayerItem] = []
        for item in items:
            layers = self.layers_for_keys(
                [sync_key(item.rana_ref.project_id, item.rana_ref.file_id)]
            )
            if self.verify_data_target(item, layers):
                verified_items.append(item)
        if not verified_items:
            return

        jobs: list[UploadJob] = []
        conflicts: list[tuple[UploadableLayerItem, UploadPreparationResult]] = []
        errors: list[str] = []
        for item in verified_items:
            ref = item.rana_ref
            layers = self.layers_for_keys([sync_key(ref.project_id, ref.file_id)])
            if any(
                isinstance(layer, QgsVectorLayer)
                and layer.isEditable()
                and layer.isModified()
                for layer in layers
            ):
                self.communication.show_warn(
                    f"{item.layer_name}: save or discard your edits first."
                )
                continue
            result = prepare_existing_file_upload(
                {"id": ref.project_id, "name": item.project_name},
                {"id": ref.file_id, "descriptor_id": ref.descriptor_id},
                local_file=item.local_file_path,
                message=message,
            )
            if result.status == ExistingUploadStatus.REMOTE_NEWER:
                conflicts.append((item, result))
                continue
            if result.error:
                errors.append(f"{item.layer_name}: {result.error}")
            if result.job is not None:
                result.job.sync_key = sync_key(ref.project_id, ref.file_id)
                jobs.append(result.job)
        for error in errors:
            self.communication.log_err(error)
        if errors:
            if len(items) == 1:
                warning_message = errors[0]
            else:
                warning_message = f"{len(errors)} files could not be uploaded due to errors, check the logs for details."
            self.communication.show_warn(warning_message)
        overwrite_all = False
        for item, result in conflicts:
            conflict = result.conflict
            if not overwrite_all:
                if conflict is None:
                    continue
                choices = [UploadChoice.SKIP.value, UploadChoice.OVERWRITE.value]
                if len(conflicts) > 1:
                    choices.append(UploadChoice.OVERWRITE_ALL.value)
                choices.append(UploadChoice.ABORT.value)
                choice = UploadChoice(
                    self.communication.custom_ask(
                        None, "File conflict", conflict, *choices
                    )
                )
                if choice == UploadChoice.ABORT:
                    return
                if choice == UploadChoice.SKIP:
                    continue
                overwrite_all = choice == UploadChoice.OVERWRITE_ALL
            ref = item.rana_ref
            result = prepare_existing_file_upload(
                {"id": ref.project_id, "name": item.project_name},
                {"id": ref.file_id, "descriptor_id": ref.descriptor_id},
                local_file=item.local_file_path,
                overwrite=True,
                message=message,
            )
            if result.job is not None:
                result.job.sync_key = sync_key(ref.project_id, ref.file_id)
                jobs.append(result.job)
        if not jobs:
            return
        task_manager = QgsApplication.taskManager()
        if task_manager is None:
            self.communication.bar_error("Could not start file sync.")
            return
        locks, warnings = lock_jobs(jobs, self.layer_lock_registry)
        for warning in warnings:
            self.communication.show_warn(warning)
        jobs = [job for job in jobs if job.sync_key in locks]
        if not jobs:
            return

        task = FileUploadTask(jobs)
        task.file_failed.connect(
            lambda job, error: self.handle_data_file_failed(job, error, locks)
        )
        task.file_completed.connect(
            lambda job: self.handle_data_file_completed(job, task, locks)
        )
        task.file_started.connect(
            lambda name: self.set_progress_bar_busy(f"Uploading {name}")
        )
        task.file_started.connect(
            lambda name: self.communication.log_msg(f"uploading {name}")
        )
        task.taskCompleted.connect(lambda: self.handle_upload_completed(True, task))
        task.taskCompleted.connect(lambda: self.release_file_locks(locks))
        task.taskTerminated.connect(lambda: self.release_file_locks(locks))
        task.taskTerminated.connect(lambda: self.handle_data_sync_terminated(task))
        self._track_task(task)
        try:
            task_manager.addTask(task)
        except Exception:
            self.release_file_locks(locks)
            raise

    def upload_styles(self, items: list[StyleUploadItem]) -> StyleUploadTask | None:
        """Submit a background task for the supplied style uploads.

        Returns the started task, or None when no task was started.
        """
        if not items:
            return None
        task_manager = QgsApplication.taskManager()
        if task_manager is None:
            self.communication.bar_error("Could not start style upload.")
            discard_layer_sources(items)
            return None
        for item in items:
            if item.data_type != DataType.vector or item.layer_source is None:
                continue
            duplicates = find_duplicate_rana_layer_names(item.layer_source.layers)
            if duplicates:
                names = ", ".join(f"'{name}'" for name in duplicates)
                self.communication.bar_warn(
                    f"Layer {names} of {item.file_ref_str} is in the project more "
                    "than once. Remove the extra copy before syncing its style."
                )
                discard_layer_sources(items)
                return None
        keys = list(
            {
                sync_key(item.project_id, item.file_id)
                for item in items
                if item.project_id is not None and item.file_id is not None
            }
        )
        if not self.acquire_sync_keys(keys):
            self.communication.bar_warn("A sync is already in progress.")
            discard_layer_sources(items)
            return None

        task = StyleUploadTask([])
        task.rana_sync_keys = keys
        style_change_connections = self.watch_style_changes(
            task, self.layers_for_keys(keys)
        )
        for item in items:
            if item.project_id is None or item.file_id is None:
                continue
            layers = self.layers_for_keys([sync_key(item.project_id, item.file_id)])
            if not self.verify_style_target(item, layers):
                self.stop_watching_style_changes(style_change_connections)
                self.release_sync_keys(keys)
                discard_layer_sources(items)
                return None
        # Preparing converts live layers on the main thread and blocks the UI, so
        # only a wait cursor is shown: a message bar would not repaint before the block.
        try:
            with busy_cursor():
                prepared = prepare_style_items(items)
        except Exception:
            self.communication.log_err(
                f"Style preparation failed:\n{traceback.format_exc()}"
            )
            self.communication.bar_error("Could not prepare styles for upload.")
            self.stop_watching_style_changes(style_change_connections)
            self.release_sync_keys(keys)
            discard_layer_sources(items)
            return None
        task.items = prepared
        task.item_started.connect(
            lambda name: self.set_progress_bar_busy(f"Uploading style {name}")
        )
        task.item_failed.connect(
            lambda name, error: self.communication.log_err(
                f"Style upload failed for {name}: {error}"
            )
        )
        task.taskCompleted.connect(
            lambda: self.stop_watching_style_changes(style_change_connections)
        )
        task.taskCompleted.connect(
            lambda: self.handle_sync_completed(
                task, STYLE_DIRTY_PROPERTY, "Styles saved to Rana.", task.failed_items
            )
        )
        task.taskTerminated.connect(
            lambda: self.stop_watching_style_changes(style_change_connections)
        )
        task.taskTerminated.connect(lambda: self.release_sync_keys(task.rana_sync_keys))
        task.taskTerminated.connect(lambda: self.handle_style_sync_terminated(task))
        self._track_task(task)
        try:
            task_manager.addTask(task)
        except Exception:
            self.stop_watching_style_changes(style_change_connections)
            self.release_sync_keys(task.rana_sync_keys)
            raise
        return task

    def sync_publication_styles(self, items: list[StyleUploadItem]) -> None:
        """Start one style sync per publication for the supplied style items.

        Publications are handled independently: a conflict that is cancelled or
        an error for one publication does not stop the others.
        """
        by_publication: dict[tuple[str, str], list[StyleUploadItem]] = {}
        for item in items:
            if item.publication is None or item.project_id is None:
                continue
            key = (item.project_id, item.publication.publication_id)
            by_publication.setdefault(key, []).append(item)
        for (project_id, publication_id), publication_items in by_publication.items():
            self.start_publication_style_sync(
                project_id, publication_id, publication_items
            )

    def start_publication_style_sync(
        self,
        project_id: str,
        publication_id: str,
        items: list[StyleUploadItem],
    ) -> StyleUploadTask | None:
        """Check for a newer version, then start the style upload of a publication.

        Returns the started task, or None when nothing was started. The sync
        mark and the item snapshots are always released in that case.
        """
        task_manager = QgsApplication.taskManager()
        if task_manager is None:
            self.communication.bar_error("Could not start style upload.")
            discard_layer_sources(items)
            return None
        key = sync_key(project_id, publication_id)
        if not self.acquire_sync_keys([key]):
            self.communication.bar_warn("A sync is already in progress.")
            discard_layer_sources(items)
            return None
        task_shell = StyleUploadTask([])
        task_shell.rana_sync_keys = [key]
        node_paths = [item.publication.node_path for item in items if item.publication]
        style_change_connections = self.watch_style_changes(
            task_shell,
            self.publication_layers_for(project_id, publication_id, node_paths),
        )
        task = None
        try:
            task = self.build_publication_style_task(
                project_id, publication_id, items, key, task_shell
            )
        except NetworkUnavailableError:
            self.communication.bar_warn("Could not reach Rana — try again.")
        except Exception:
            self.communication.log_err(
                f"Publication style sync failed:\n{traceback.format_exc()}"
            )
            self.communication.bar_error("Could not start the publication style sync.")
        if task is None:
            self.stop_watching_style_changes(style_change_connections)
            self.release_sync_keys([key])
            discard_layer_sources(items)
            return None
        task.item_started.connect(
            lambda name: self.set_progress_bar_busy(f"Uploading style {name}")
        )
        task.item_failed.connect(
            lambda name, error: self.communication.log_err(
                f"Style upload failed for {name}: {error}"
            )
        )
        task.taskCompleted.connect(
            lambda: self.stop_watching_style_changes(style_change_connections)
        )
        task.taskCompleted.connect(lambda: self.handle_publication_sync_completed(task))
        task.taskTerminated.connect(
            lambda: self.stop_watching_style_changes(style_change_connections)
        )
        task.taskTerminated.connect(lambda: self.release_sync_keys(task.rana_sync_keys))
        task.taskTerminated.connect(lambda: self.handle_style_sync_terminated(task))
        self._track_task(task)
        try:
            task_manager.addTask(task)
        except Exception:
            self.stop_watching_style_changes(style_change_connections)
            self.release_sync_keys(task.rana_sync_keys)
            raise
        return task

    def build_publication_style_task(
        self,
        project_id: str,
        publication_id: str,
        items: list[StyleUploadItem],
        key: SyncKey,
        task: StyleUploadTask,
    ) -> StyleUploadTask | None:
        """Build the upload task of a publication; None when the user cancels."""
        first = items[0].publication if items else None
        if first is None:
            return None
        opened = first.opened_version
        target = opened + 1
        # Network calls and style preparation block the UI, so only a wait cursor
        # is shown; it is restored while the conflict prompt is open.
        with busy_cursor():
            latest = get_publication_version_details(publication_id, latest=True)
        if latest["version"] > opened:
            creator = latest.get("creator") or {}
            conflict = {
                "version": latest["version"],
                "created_at": latest.get("created_at"),
                "created_by_name": " ".join(
                    part
                    for part in (creator.get("given_name"), creator.get("family_name"))
                    if part
                ),
            }
            if not self.confirm_publication_overwrite(
                project_id, publication_id, opened, conflict
            ):
                return None
            target = latest["version"] + 1
        with busy_cursor():
            base = get_publication_version_details(publication_id, opened, latest=False)
            prepared = prepare_style_items(items)
        task.items = prepared
        task.rana_sync_keys = [key]
        task.publication_sync = PublicationSyncContext(
            project_id=project_id,
            publication_id=publication_id,
            opened_version=opened,
            target_version=target,
            base=base,
            node_paths=[
                item.publication.node_path for item in items if item.publication
            ],
        )
        return task

    def confirm_publication_overwrite(
        self,
        project_id: str,
        publication_id: str,
        opened: int,
        conflict: dict,
    ) -> bool:
        """Ask whether to overwrite a newer publication version; True to overwrite.

        ``conflict`` has the fields of a ``PublicationVersionConflict``:
        ``version``, ``created_at`` and ``created_by_name`` of the newer version.
        """
        creator = conflict.get("created_by_name") or "unknown"
        created_at = conflict.get("created_at")
        created = (
            convert_timestamp_str_to_relative_time(created_at)
            if created_at
            else "unknown"
        )
        groups = find_publication_root_groups(project_id, publication_id)
        name = groups[0].name() if groups else publication_id
        choice = self.communication.custom_ask(
            None,
            "Newer publication version",
            f'Publication "{name}" has a newer version (by {creator}, '
            f"{created}) than the one you opened. Do you want to overwrite that version or cancel?",
            "Overwrite",
            "Cancel",
        )
        return choice == "Overwrite"

    def handle_publication_sync_completed(self, task: StyleUploadTask) -> None:
        """Post the new publication version once all its styles are uploaded."""
        try:
            self.communication.clear_message_bar()
            self.post_publication_version(task)
        except ConflictError:
            self.communication.log_err(
                f"Publication style sync failed:\n{traceback.format_exc()}"
            )
            self.communication.bar_error(
                "Could not create the new publication version: the publication was "
                "changed again while saving. Try again."
            )
        except Exception:
            self.communication.log_err(
                f"Publication style sync failed:\n{traceback.format_exc()}"
            )
            self.communication.bar_error(
                "Could not create the new publication version."
            )
        finally:
            self.release_sync_keys(task.rana_sync_keys)

    def post_publication_version(self, task: StyleUploadTask) -> None:
        """Post the version with the uploaded style ids and update the layers.

        Nothing is posted when a style failed to upload, so all layers stay
        dirty. A conflict is resolved by the user: Overwrite posts one above the
        newest version, Cancel stops. A version number is never posted twice.

        Emits ``publication_version_synced`` so a live Browser item for this
        publication can patch its cached style ids and built version in place,
        without a network refresh.
        """
        context = task.publication_sync
        assert context is not None
        if task.failed_items or len(task.results) != len(context.node_paths):
            self.communication.bar_error(
                "Not all styles could be uploaded; no new publication version was created."
            )
            return
        style_ids = {
            node_path: task.results[index]
            for index, node_path in enumerate(context.node_paths)
        }
        target = context.target_version
        posted = False
        while not posted:
            payload = copy_publication_version_with_style_ids(
                context.base, style_ids, target
            )
            try:
                with busy_cursor():
                    upload_publication_version(context.publication_id, payload)
                posted = True
            except ConflictError as error:
                if not self.confirm_publication_overwrite(
                    context.project_id,
                    context.publication_id,
                    context.opened_version,
                    error.detail,
                ):
                    self.communication.bar_warn("Style sync cancelled.")
                    return
                with busy_cursor():
                    latest = get_publication_version_details(
                        context.publication_id, latest=True
                    )
                if latest["version"] + 1 <= target:
                    raise
                target = latest["version"] + 1
        set_opened_publication_version(
            context.project_id, context.publication_id, target
        )
        layers = self.publication_layers_for(
            context.project_id, context.publication_id, list(style_ids)
        )
        self.clear_unchanged_style_dirty(task, layers)
        self.publication_version_synced.emit(
            context.publication_id, context.opened_version, target, style_ids
        )
        self.communication.bar_info(f"Styles saved to Rana as version {target}.")

    def acquire_sync_keys(self, keys: list[tuple[str, str]]) -> bool:
        acquired: list[tuple[str, str]] = []
        for key in keys:
            if not self.layer_lock_registry.acquire(key):
                self.release_sync_keys(acquired)
                return False
            acquired.append(key)
        return True

    def verify_data_target(self, item: UploadableLayerItem, layers: list) -> bool:
        """Verify that a data-upload target still exists in Rana."""
        try:
            get_tenant_project_file(
                item.rana_ref.project_id,
                {"path": item.rana_ref.file_id},
                raise_on_error=True,
            )
        except NetworkUnavailableError:
            self.communication.bar_warn(
                "Could not verify file exists in Rana — try again."
            )
            return False
        except RanaFetchError as error:
            if error.status_code in (404, 410):
                self.clear_layer_refs(layers)
                self.communication.bar_warn(
                    f"The file '{PurePosixPath(item.rana_ref.file_id).name}' no longer "
                    "exists in Rana — syncing has been disabled for this layer/group."
                )
            else:
                self.communication.bar_warn(
                    "Could not verify file exists in Rana — try again."
                )
            return False
        return True

    def verify_style_target(self, item: StyleUploadItem, layers: list) -> bool:
        """Verify that a style-upload target still exists in Rana."""
        if item.descriptor_id is None:
            return False
        try:
            descriptor = get_tenant_file_descriptor(item.descriptor_id)
            if descriptor is not None:
                status = FileDescriptorStatus.from_fd_response(descriptor)
                if status is not None and not status.is_ready:
                    self.communication.bar_warn(
                        "The file is still being processed by Rana — try again in a moment."
                    )
                    return False
        except NetworkUnavailableError:
            self.communication.bar_warn(
                "Could not verify file exists in Rana — try again."
            )
            return False
        except RanaFetchError as error:
            if error.status_code in (404, 410):
                self.clear_layer_refs(layers)
                self.communication.bar_warn(
                    f"The file '{PurePosixPath(item.file_ref_str.removeprefix('file ')).name}' "
                    "no longer exists in Rana — syncing has been disabled for this layer/group."
                )
            else:
                self.communication.bar_warn(
                    "Could not verify file exists in Rana — try again."
                )
            return False
        return True

    def release_sync_keys(self, keys) -> None:
        for key in keys:
            self.layer_lock_registry.release(key)

    @staticmethod
    def clear_layer_refs(layers: list) -> None:
        for layer in layers:
            clear_rana_file_ref(layer)

    @staticmethod
    def layers_for_keys(keys: list[tuple[str, str]]) -> list:
        layers: list = []
        project = QgsProject.instance()
        if project is None:
            return layers
        for layer in project.mapLayers().values():
            ref = RanaFileLayerRef.from_layer(layer)
            if ref is not None and sync_key(ref.project_id, ref.file_id) in keys:
                layers.append(layer)
        return layers

    @staticmethod
    def publication_layers_for(
        project_id: str, publication_id: str, node_paths: list[str]
    ) -> list:
        layers: list = []
        project = QgsProject.instance()
        if project is None:
            return layers
        node_path_set = set(node_paths)
        for layer in project.mapLayers().values():
            ref = RanaPublicationLayerRef.from_layer(layer)
            if (
                ref is not None
                and ref.project_id == project_id
                and ref.publication_id == publication_id
                and ref.node_path in node_path_set
            ):
                layers.append(layer)
        return layers

    @staticmethod
    def watch_style_changes(task: StyleUploadTask, layers: list) -> list:
        connections = []
        for layer in layers:
            handler = lambda layer_id=layer.id(): task.style_changed_ids.add(layer_id)
            layer.styleChanged.connect(handler)
            task.style_watched_ids.add(layer.id())
            connections.append((layer, handler))
        return connections

    @staticmethod
    def stop_watching_style_changes(connections: list) -> None:
        for layer, handler in connections:
            try:
                layer.styleChanged.disconnect(handler)
            except (TypeError, RuntimeError):
                pass

    @staticmethod
    def clear_unchanged_style_dirty(task: StyleUploadTask, layers: list) -> None:
        # Only layers watched for the whole sync are known to be unchanged; a
        # layer opened mid-sync may hold edits that were never observed.
        for layer in layers:
            try:
                layer_id = layer.id()
                if (
                    layer_id in task.style_watched_ids
                    and layer_id not in task.style_changed_ids
                ):
                    clear_dirty(layer, STYLE_DIRTY_PROPERTY)
            except RuntimeError:
                # The layer may have been removed from the project during sync.
                continue

    def handle_sync_completed(
        self, task, dirty_property: str, message: str, failures: list
    ) -> None:
        if not failures and not task.isCanceled():
            layers = self.layers_for_keys(task.rana_sync_keys)
            if dirty_property == STYLE_DIRTY_PROPERTY and isinstance(
                task, StyleUploadTask
            ):
                self.clear_unchanged_style_dirty(task, layers)
            else:
                for layer in layers:
                    if dirty_property == DATA_SYNC_STATE_PROPERTY and isinstance(
                        layer, QgsRasterLayer
                    ):
                        capture_raster_baseline(layer)
                    elif dirty_property == DATA_SYNC_STATE_PROPERTY:
                        set_data_sync_state(layer, "clean")
                    else:
                        clear_dirty(layer, dirty_property)
        self.release_sync_keys(task.rana_sync_keys)
        self.communication.clear_message_bar()
        self.communication.bar_info(message)

    def update_descriptor_ids(self, task: FileUploadTask) -> None:
        """Update descriptor_id on linked layers after a successful data upload.

        The Rana backend assigns a new descriptor_id when a file is re-uploaded.
        Without this update, subsequent style uploads would target the stale
        descriptor and be rejected by the server.
        """
        if not task.updated_descriptors:
            return
        for layer in self.layers_for_keys(task.rana_sync_keys):
            ref = RanaFileLayerRef.from_layer(layer)
            if ref is None:
                continue
            new_descriptor_id = task.updated_descriptors.get(ref.file_id)
            if new_descriptor_id and new_descriptor_id != ref.descriptor_id:
                layer.setCustomProperty("rana/descriptor_id", new_descriptor_id)

    def handle_data_sync_terminated(self, task) -> None:
        self.handle_upload_completed(False, task)

    def handle_style_sync_terminated(self, task) -> None:
        if task.publication_sync is not None and not task.isCanceled():
            self.communication.clear_message_bar()
            self.communication.bar_error(
                "Not all styles could be uploaded; no new publication version was created."
            )
            return
        self.handle_style_upload_terminated(task)

    def handle_style_upload_terminated(self, task) -> None:
        """Report whether a style task was cancelled or failed."""
        self.communication.clear_message_bar()
        if task.isCanceled():
            self.communication.bar_warn("Style upload cancelled.")
        else:
            self.communication.bar_error("Style upload failed.")

    def open_items(
        self,
        requests: Sequence[
            OpenFileRequest
            | OpenSchematisationRequest
            | OpenScenarioRequest
            | OpenVectorFileRequest
            | OpenFolderRequest
        ],
    ) -> None:
        """Resolve, download and open Rana resources.

        Phase 1: flatten all requests into actionable items (expanding folders).
        Phase 2: dispatch each item by type, with one DownloadTask per item.
        """
        # Phase 1: resolve into a flat list of actionable requests
        resolved: list[
            OpenFileRequest
            | OpenSchematisationRequest
            | OpenScenarioRequest
            | OpenVectorFileRequest
        ] = []
        for request in requests:
            if isinstance(request, OpenFolderRequest):
                resolved += self._resolve_folder(request.project, request.folder_path)
            else:
                resolved.append(request)
        # Remove duplicates and subsumed requests (e.g. if a whole file is requested, ignore any selected layers).
        requests_by_file: dict[
            tuple[str, str],
            OpenFileRequest
            | OpenSchematisationRequest
            | OpenScenarioRequest
            | OpenVectorFileRequest,
        ] = {}
        for request in resolved:
            key = (request.project["id"], request.file_item["id"])
            existing_request = requests_by_file.get(key)
            if existing_request is None:
                requests_by_file[key] = request
                continue
            if isinstance(existing_request, OpenVectorFileRequest) and isinstance(
                request, OpenVectorFileRequest
            ):
                children = list(existing_request.children)
                children.extend(
                    child for child in request.children if child not in children
                )
                requests_by_file[key] = OpenVectorFileRequest(
                    project=existing_request.project,
                    file_item=existing_request.file_item,
                    children=tuple(children),
                )
                continue
            if isinstance(existing_request, OpenFileRequest):
                # Opening the whole file subsumes any selected child requests.
                continue
            if isinstance(request, OpenFileRequest):
                # A whole-file request subsumes previously selected children.
                requests_by_file[key] = request
        resolved = list(requests_by_file.values())
        # Warn the user if they are about to download a lot of files, and allow them to cancel.
        download_count = len(resolved)
        if download_count > 50:
            self.communication.bar_error("Selection contains more than 50 files.")
            return
        if download_count > 10:
            answer = QMessageBox.question(
                None,
                "Open in QGIS",
                f"This will download {download_count} files. Continue?",
                QMessageBox.StandardButton.Yes,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return None
        # Prevent multiple scenario actions from being started at the same time. If there are any scenario requests, try to begin a scenario action (only possible when there is no other scenario action in progress). If the user cancels, clear the scenario requests so they are not processed.
        scenario_requests = [
            request for request in resolved if isinstance(request, OpenScenarioRequest)
        ]
        skip_scenario_requests = False
        # If there are any scenario requests; try to begin a scenario action (only possible when there is no other scenario action in progress).
        # If the user cancels, clear the scenario requests so they are not processed.
        if scenario_requests:
            skip_scenario_requests = not self.begin_scenario_action(
                len(scenario_requests)
            )

        skipped_locked = 0
        available: list[
            OpenFileRequest
            | OpenSchematisationRequest
            | OpenScenarioRequest
            | OpenVectorFileRequest
        ] = []
        for request in resolved:
            if isinstance(
                request, (OpenFileRequest, OpenVectorFileRequest)
            ) and self.layer_lock_registry.is_locked(
                sync_key(request.project["id"], request.file_item["id"])
            ):
                skipped_locked += 1
                continue
            available.append(request)
        if skipped_locked:
            self.communication.bar_warn(
                f"Skipped {skipped_locked} file(s) that are currently being uploaded."
            )
        resolved = available
        confirmed = self.confirm_changed_files(resolved)
        if confirmed is None:
            return None
        resolved = confirmed

        # Phase 2: dispatch by type
        for request in resolved:
            if isinstance(request, OpenSchematisationRequest):
                self.resolve_schematisation(request)
            elif (
                isinstance(request, OpenScenarioRequest) and not skip_scenario_requests
            ):
                self.open_scenario_results_batch(request)
            elif isinstance(request, OpenFileRequest):
                self.download_and_open_file(request)
            elif isinstance(request, OpenVectorFileRequest):
                self.download_and_open_vector_file(request)

    @staticmethod
    def unsynced_layer_names(layers: list[QgsMapLayer]) -> list[str]:
        """Names of the layers with unsynced data or style changes."""
        names = []
        for layer in layers:
            if isinstance(layer, QgsRasterLayer):
                evaluate_raster_data_dirty(layer)
            if (
                has_unsynced_style(layer)
                or layer_sync_state(layer) is LayerSyncState.DIRTY
            ):
                names.append(layer.name())
        return names

    def classify_reopen_request(
        self, request, root
    ) -> tuple[Any, list[str], list[QgsMapLayer] | None]:
        """Return (pinned request, names of unsynced layers, changed layers).

        Changed layers are None when the request needs no confirmation.
        """
        layers = collect_open_file_layers(
            root, request.project["id"], request.file_item["id"]
        )
        if not layers:
            return request, [], None
        request = self._pin_project_file_request(request)
        ref = request.file_item.get("ref")
        if not ref:
            return request, [], None
        open_refs = {
            cast(RanaFileLayerRef, RanaFileLayerRef.from_layer(layer)).file_ref
            for layer in layers
        }
        if open_refs != {ref}:
            dirty = self.unsynced_layer_names(layers)
            return request, dirty, None if dirty else layers
        if isinstance(request, OpenVectorFileRequest):
            requested = {child.name for child in request.children}
            layers = [layer for layer in layers if layer.name() in requested]
        return request, self.unsynced_layer_names(layers), None

    def confirm_changed_files(self, requests: list) -> list | None:
        """Block or confirm project-file requests whose open layers may be outdated.

        Files are pinned to their latest ref here. A layer with unsynced changes
        is never silently kept and never replaced: its file's request is dropped
        with one warning (sync or discard first). For a changed file (open layers
        carry another or no ref) any unsynced open layer blocks it. For a file at
        the same version only the layers the request would reopen count: all open
        layers for a whole-file request, the requested ones for a vector request.
        Changed files without unsynced layers are confirmed in one question: No
        returns None (abort everything), Yes adds the open layers to the
        requests. Requests without open layers or without a looked-up ref are
        left alone.
        """
        qgis_project = QgsProject.instance()
        assert qgis_project is not None
        root = qgis_project.layerTreeRoot()
        assert root is not None
        blocked: dict[str, list[str]] = {}
        changed: dict[int, list[QgsMapLayer]] = {}
        kept: list = []
        for request in requests:
            if isinstance(request, (OpenFileRequest, OpenVectorFileRequest)):
                request, dirty, layers = self.classify_reopen_request(request, root)
                if dirty:
                    blocked[request.file_item["id"]] = dirty
                    continue
                if layers:
                    changed[len(kept)] = layers
            kept.append(request)
        if blocked:
            details = "; ".join(
                f"{file_id} ({', '.join(names)})" for file_id, names in blocked.items()
            )
            self.communication.bar_warn(
                f"Skipped {len(blocked)} file(s) with unsynced changes: {details}. "
                "Sync or discard these changes first."
            )
        if not changed:
            return kept
        layers_by_file = {
            kept[index].file_item["id"]: [layer.name() for layer in layers]
            for index, layers in changed.items()
        }
        confirmation_text_lines = [
            "These files may have a different version on Rana. Reloading replaces "
            "the open layers with the Rana version. Any changes that were not "
            "uploaded to Rana will be lost.",
            "",
        ]
        for file_name, layer_names in layers_by_file.items():
            confirmation_text_lines.append(file_name)
            confirmation_text_lines.extend(
                f"    {layer_name}" for layer_name in layer_names
            )
        confirmation_text = "\n".join(confirmation_text_lines)
        box = QMessageBox(
            QMessageBox.Icon.Warning,
            "Reload changed files",
            confirmation_text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if box.exec() != QMessageBox.StandardButton.Yes:
            return None
        for index, layers in changed.items():
            request = kept[index]
            if isinstance(request, OpenVectorFileRequest):
                kept[index] = self.get_vector_request_with_open_layers(request, layers)
        return kept

    @staticmethod
    def get_vector_request_with_open_layers(
        request: OpenVectorFileRequest, layers: list[QgsMapLayer]
    ) -> OpenVectorFileRequest:
        """Add the already open layers of the file to the requested children.

        Tables are named after their layer id. Layers opened as a whole file
        have no layer id, so their name stands in for it.
        """
        children = list(request.children)
        names = {child.name for child in children}
        for layer in layers:
            if layer.name() in names:
                continue
            layer_id = (
                cast(RanaFileLayerRef, RanaFileLayerRef.from_layer(layer)).layer_id
                or layer.name()
            )
            if isinstance(layer, QgsVectorLayer) and not layer.isSpatial():
                children.append(VectorTableRef(layer.name(), layer_id))
            else:
                children.append(VectorLayerRef(layer.name(), layer_id))
        return replace(request, children=tuple(children))

    def _resolve_folder(
        self, project: dict, folder_path: str
    ) -> list[
        OpenFileRequest
        | OpenSchematisationRequest
        | OpenScenarioRequest
        | OpenVectorFileRequest
    ]:
        """Resolve a folder into individual open requests via the API (single level)."""
        params = {"path": folder_path} if folder_path else None
        try:
            files = get_tenant_project_files(project["id"], params=params)
        except (NetworkUnavailableError, RanaFetchError) as e:
            self.communication.bar_error(f"Could not list folder contents: {e}")
            return []
        result: list[
            OpenFileRequest
            | OpenSchematisationRequest
            | OpenScenarioRequest
            | OpenVectorFileRequest
        ] = []
        for item in files:
            if item.get("type") == "directory":
                continue
            data_type = item.get("data_type", "")
            if data_type == "threedi_schematisation":
                result.append(
                    OpenSchematisationRequest(project=project, file_item=item)
                )
            elif data_type == "scenario":
                result.append(OpenScenarioRequest(project=project, file_item=item))
            elif data_type in ("vector", "raster"):
                result.append(OpenFileRequest(project=project, file_item=item))
        return result

    def download_and_open_file(self, request: OpenFileRequest) -> None:
        request = self._pin_project_file_request(request)
        project = request.project
        file_item = request.file_item
        context = FileDownloadContext(
            project_slug=project.get("slug", ""),
            file_id=file_item["id"],
            file_descriptor_id=file_item.get("descriptor_id") or "",
            file_data_type=file_item.get("data_type", ""),
        )
        self.download_and_open(request, self.open_file, context)

    def download_and_open_vector_file(self, request: OpenVectorFileRequest) -> None:
        request = self._pin_project_file_request(request)

        def open_children(local_path, project, file_item):
            for child in request.children:
                if isinstance(child, VectorLayerRef):
                    self.open_layer(
                        local_path, project, file_item, child.name, child.id
                    )
                elif isinstance(child, VectorTableRef):
                    self.open_table(
                        local_path, project, file_item, child.name, child.id
                    )

        project = request.project
        file_item = request.file_item
        context = FileDownloadContext(
            project_slug=project.get("slug", ""),
            file_id=file_item["id"],
            file_descriptor_id=file_item.get("descriptor_id") or "",
            file_data_type=file_item.get("data_type", ""),
        )
        self.download_and_open(request, open_children, context)

    def _pin_project_file_request(
        self, request: OpenFileRequest | OpenVectorFileRequest
    ):
        file_item = request.file_item
        if file_item.get("ref"):
            return request
        try:
            ref = get_latest_file_ref(request.project["id"], file_item["id"])
            if not ref:
                return request
            details = get_project_file_details(
                request.project["id"], file_item["id"], ref
            )
            if not details:
                return request
        except (NetworkUnavailableError, RanaFetchError):
            return request
        updated_file_item = {**file_item, **details, "ref": ref}
        return replace(request, file_item=updated_file_item)

    @staticmethod
    def can_open_local_copy(project: dict, file_item: dict, local_path: Path) -> bool:
        """Return whether the local copy is the pinned version of an open file.

        True only if the file has open layers, all of them are stamped with the
        pinned ``file_item["ref"]``, and the local file exists.
        """
        ref = file_item.get("ref")
        if not ref or not local_path.exists():
            return False
        qgis_project = QgsProject.instance()
        if qgis_project is None:
            return False
        file_refs = []
        for layer in qgis_project.mapLayers().values():
            layer_ref = RanaFileLayerRef.from_layer(layer)
            if (
                layer_ref is not None
                and layer_ref.project_id == project["id"]
                and layer_ref.file_id == file_item["id"]
            ):
                file_refs.append(layer_ref.file_ref)
        return bool(file_refs) and all(file_ref == ref for file_ref in file_refs)

    def download_and_open(
        self,
        request,
        callback,
        context: AbstractDownloadContext,
        lock_key: SyncKey | None = None,
    ) -> None:
        """Download ``request``'s file and call ``callback`` once it is on disk.

        The download holds ``lock_key``, by default the file's own key, so it
        cannot overlap an upload of the same file or a second download.
        """
        project = request.project
        file_item = request.file_item
        if lock_key is None and self.can_open_local_copy(
            project, file_item, context.local_file_path
        ):
            callback(str(context.local_file_path), project, file_item)
            return
        try:
            downloader = RanaFileDownloader(
                project, file_item, context, ref=file_item.get("ref")
            )
            downloader.resolve_url()
        except (NetworkUnavailableError, RanaFetchError) as error:
            self.communication.bar_error(
                f"Could not resolve download URL for "
                f"{PurePosixPath(file_item['id']).name}: {error}"
            )
            return

        task_manager = QgsApplication.taskManager()
        if task_manager is None:
            self.communication.bar_error("Could not start file download.")
            return

        key = lock_key or sync_key(project["id"], file_item["id"])
        if not self.layer_lock_registry.acquire(key):
            file_name = PurePosixPath(file_item["id"]).name
            if lock_key is None:
                self.communication.bar_warn(
                    f"{file_name} is being uploaded. "
                    "Open it again when the upload has finished."
                )
            else:
                self.communication.bar_warn(f"{file_name} is already being opened.")
            return
        download_lock = FileLock(key, self.layer_lock_registry, [])

        task = DownloadTask([downloader])
        task.file_started.connect(
            lambda file_id: self.set_progress_bar_busy(
                f"Downloading {PurePosixPath(file_id).name}"
            )
        )
        task.file_failed.connect(self.handle_download_file_failed)
        # Release before opening the downloaded layer.  This is the primary
        # success-path release; the task signals below remain safety nets for
        # cancellation and unusual task-manager termination ordering.
        task.file_downloaded.connect(lambda _path: download_lock.release())
        task.file_downloaded.connect(
            lambda local_path: callback(local_path, project, file_item)
        )
        task.file_downloaded.connect(
            lambda local_path: self.communication.log_msg(f"downloaded {local_path}")
        )
        task.taskCompleted.connect(self.communication.clear_message_bar)
        task.taskCompleted.connect(download_lock.release)
        task.taskTerminated.connect(download_lock.release)
        task.taskTerminated.connect(lambda: self.handle_download_terminated(task))
        self._track_task(task)
        try:
            task_manager.addTask(task)
        except Exception:
            download_lock.release()
            raise

    def open_publication_layers(
        self, requests: Sequence[OpenPublicationLayerRequest]
    ) -> None:
        """Open publication layers, downloading each file only once.

        Requests are grouped by download target: layers of one file in one
        publication share a single download, wherever they sit in its maps and
        folders, and open together once it finishes. Scenario layers stream from WMS and are not
        downloaded. Requests whose open kind cannot be handled are reported as
        not supported. A user confirmation is asked above
        ``PUBLICATION_OPEN_CONFIRM_THRESHOLD`` downloads.
        """
        downloads: dict[tuple, list[OpenPublicationLayerRequest]] = {}
        wms_requests: list[OpenPublicationLayerRequest] = []
        for request in requests:
            if request.open_kind is PublicationOpenKind.SCENARIO_WMS:
                wms_requests.append(request)
            elif request.open_kind in (
                PublicationOpenKind.RASTER,
                PublicationOpenKind.VECTOR_LAYER,
            ):
                key = (
                    request.project["id"],
                    request.publication["id"],
                    request.file_data.file["id"],
                )
                downloads.setdefault(key, []).append(request)
            else:
                self.communication.bar_warn(
                    f"Opening {request.file_data.display_name} from a publication "
                    "is not supported."
                )
        if len(downloads) > PUBLICATION_OPEN_CONFIRM_THRESHOLD and (
            not self.communication.ask(
                None,
                "Open files",
                f"Open {len(downloads)} files from the publication?",
            )
        ):
            return
        for request in wms_requests:
            self.open_publication_scenario_wms(
                request.project,
                request.publication,
                request.publication_version,
                request.file_data,
            )
        for group in downloads.values():
            self.download_and_open_publication_layers(group)

    def download_and_open_publication_layers(
        self, group: list[OpenPublicationLayerRequest]
    ) -> None:
        """Download the file shared by ``group`` once and open all its layers.

        The lock is keyed by the local path, because that is the resource a
        download writes; it does not conflict with uploads of the same file.
        """
        first = group[0]
        project = first.project
        context = PublicationFileDownloadContext(
            project.get("slug", ""),
            first.publication_version,
            [request.file_data for request in group],
            first.publication["name"],
        )

        def open_layers(local_path, project, file_item) -> None:
            for request in group:
                self.open_downloaded_publication_layer(
                    local_path,
                    request,
                    context.style_path(request.file_data),
                    context.get_rana_layer_name(request.file_data),
                )

        self.download_and_open(
            OpenFileRequest(project=project, file_item=first.file_data.file),
            open_layers,
            context=context,
            lock_key=sync_key(project["id"], str(context.local_file_path)),
        )

    def open_downloaded_publication_layer(
        self,
        local_path: str,
        request: OpenPublicationLayerRequest,
        qml_path: Path,
        rana_layer_name: str | None,
    ) -> None:
        """Open one downloaded publication layer, reporting a failure to the user.

        ``qml_path`` is where the download wrote the layer's style, if it has one.
        ``rana_layer_name`` is the layer name inside the file as resolved by the
        download; a vector layer without one is not opened and the user is warned.
        """
        file_data = request.file_data
        parents, ref = publication_layer_path_and_ref(
            request.project, request.publication, file_data
        )
        layer: QgsMapLayer | None
        if request.open_kind is PublicationOpenKind.RASTER:
            layer = open_rana_publication_raster(
                local_path,
                file_data.display_name,
                parents,
                file_data.layer_segment,
                request.publication_version["version"],
                ref,
                qml_path,
            )
        elif rana_layer_name:
            layer = open_rana_publication_vector_layer(
                local_path,
                file_data.display_name,
                parents,
                file_data.layer_segment,
                request.publication_version["version"],
                ref,
                rana_layer_name,
                qml_path,
            )
        else:
            self.communication.bar_warn(
                f"Layer {file_data.display_name} not found in file {file_data.file['id']}."
            )
            return
        if layer is None:
            self.communication.bar_error(f"Could not open {file_data.display_name}.")

    def open_scenario_results(self, request: OpenScenarioRequest) -> None:
        """Open one scenario with interactive result selection."""
        if not self.begin_scenario_action(1):
            return
        self.resolve_scenario_results(request, self.start_scenario_result_download)

    def open_scenario_wms(self, request: OpenScenarioWmsRequest) -> None:
        """Open one scenario's WMS layers without downloading its results."""
        self._open_scenario_wms(request)

    def open_scenario_wms_batch(self, requests: list[OpenScenarioWmsRequest]) -> None:
        """Open each requested scenario's WMS layers independently."""
        opened = 0
        for request in requests:
            if self._open_scenario_wms(request):
                opened += 1
        if requests:
            self.communication.bar_info(
                f"Opened WMS for {opened} of {len(requests)} scenario(s)."
            )

    def _open_scenario_wms(self, request: OpenScenarioWmsRequest) -> bool:
        fetched = self._fetch_scenario_wms(request)
        if fetched is None:
            return False
        descriptor, _wms_link, layers = fetched
        parents = (
            [request.project["name"], "files"]
            + list(PurePosixPath(request.file_item["id"]).parts)
            + ["wms"]
        )
        try:
            return bool(
                open_rana_file_wms(
                    descriptor,
                    layers,
                    parents,
                    request.project["id"],
                )
            )
        except (KeyError, TypeError, ValueError) as error:
            scenario_name = PurePosixPath(request.file_item["id"]).name
            self.communication.log_err(
                f"Could not open WMS layers for scenario {scenario_name}: {error}"
            )
            self.communication.bar_error(
                f"Could not open WMS for scenario {scenario_name}."
            )
            return False

    def _fetch_scenario_wms(
        self, request: OpenScenarioWmsRequest
    ) -> tuple[dict, dict, list[dict]] | None:
        """Return the descriptor, its WMS link and its valid WMS layers.

        Returns None, after reporting why, when the scenario has no usable WMS.
        """
        descriptor_id = request.file_item.get("descriptor_id")
        if not descriptor_id:
            self.communication.bar_error("Scenario descriptor is missing.")
            return None
        try:
            descriptor = get_tenant_file_descriptor(descriptor_id)
        except (NetworkUnavailableError, RanaFetchError) as error:
            scenario_name = PurePosixPath(request.file_item["id"]).name
            self.communication.log_err(
                f"Could not retrieve metadata for scenario {scenario_name}: {error}"
            )
            self.communication.bar_error(
                f"Could not open WMS for scenario {scenario_name}."
            )
            return None
        if not descriptor:
            self.communication.bar_error(
                "Could not open WMS: scenario metadata is unavailable."
            )
            self.communication.log_warn(
                f"No metadata returned for scenario {PurePosixPath(request.file_item['id']).name}."
            )
            return None
        links = descriptor.get("links")
        wms_link = next(
            (
                link
                for link in links or []
                if isinstance(link, dict) and link.get("rel") == "wms"
            ),
            None,
        )
        metadata = descriptor.get("meta")
        layers = metadata.get("layers") if isinstance(metadata, dict) else None
        layers = [
            layer
            for layer in layers or []
            if isinstance(layer, dict)
            and all(layer.get(key) for key in ("code", "name", "label"))
        ]
        if not wms_link or not layers:
            if not wms_link:
                self.communication.log_warn(
                    f"No WMS link found for scenario {PurePosixPath(request.file_item['id']).name}."
                )
            if not layers:
                self.communication.log_warn(
                    f"No valid WMS layers found for scenario {PurePosixPath(request.file_item['id']).name}."
                )
            self.communication.bar_warn(
                f"No WMS layers available for {PurePosixPath(request.file_item['id']).name}."
            )
            return None
        return descriptor, wms_link, layers

    def open_publication_scenario_wms(
        self,
        project: dict,
        publication: dict,
        publication_version: dict,
        file_data: RanaPublicationFileData,
    ) -> bool:
        """Open the publication scenario's WMS layer matching its layer name.

        Nothing is downloaded. The descriptor layer whose code equals
        ``layer_in_file`` is added read-only to its publication group.
        """
        layer_in_file = file_data.layer_in_file
        file_item = file_data.file
        if not layer_in_file:
            self.communication.bar_warn(
                f"Could not open WMS for {file_data.display_name}: no layer name."
            )
            return False
        fetched = self._fetch_scenario_wms(
            OpenScenarioWmsRequest(project=project, file_item=file_item)
        )
        if fetched is None:
            return False
        _descriptor, wms_link, layers = fetched
        layer_info = next(
            (layer for layer in layers if layer["code"] == layer_in_file), None
        )
        if layer_info is None:
            self.communication.bar_warn(
                f"No WMS layer {layer_in_file} found for {file_data.display_name}."
            )
            return False
        parents, ref = publication_layer_path_and_ref(project, publication, file_data)
        layer = open_rana_publication_wms(
            wms_link["href"],
            layer_info,
            parents,
            file_data.layer_segment,
            publication_version["version"],
            ref,
        )
        if layer is None:
            self.communication.bar_error(
                f"Could not open WMS for {file_data.display_name}."
            )
            return False
        return True

    def open_scenario_results_batch(self, request: OpenScenarioRequest) -> None:
        """Open one scenario from a batch using fixed result defaults."""
        self.resolve_scenario_results(
            request, self.start_batch_scenario_result_download
        )

    def resolve_scenario_results(
        self,
        request: OpenScenarioRequest,
        continuation: Callable[[OpenScenarioRequest, ScenarioInfo], None],
    ) -> None:
        """Resolve descriptor and optional HCC metadata before opening results."""
        file_item = request.file_item
        descriptor_id = file_item.get("descriptor_id")
        if not descriptor_id:
            self.communication.bar_error("Scenario descriptor is missing.")
            self.release_scenario_action()
            return

        try:
            descriptor = get_tenant_file_descriptor(descriptor_id)
        except (NetworkUnavailableError, RanaFetchError) as error:
            self.communication.bar_error(
                f"Could not retrieve scenario metadata: {error}"
            )
            self.release_scenario_action()
            return
        if not descriptor:
            self.communication.bar_error("Could not retrieve scenario metadata.")
            self.release_scenario_action()
            return

        scenario_info = ScenarioInfo(descriptor)
        if not scenario_info.ready:
            self.communication.bar_warn(
                "Post-processing results cannot be retrieved yet."
            )
            self.release_scenario_action()
            return

        if scenario_info.needs_threedi_resolution:
            threedi_api = get_threedi_api()
            if threedi_api is None:
                scenario_info.has_3di_simulation = False
                self.communication.bar_warn(
                    "HCC API is unavailable. Only raw results will be downloaded."
                )
                continuation(request, scenario_info)
                return

            task_manager = QgsApplication.taskManager()
            if task_manager is None:
                self.communication.bar_error("Could not resolve scenario details.")
                self.release_scenario_action()
                return

            task = ScenarioResolveTask(scenario_info, threedi_api)
            self._track_task(task)
            task.taskCompleted.connect(
                lambda: self.finish_scenario_resolution(
                    task, continuation, request, scenario_info
                )
            )
            task.taskTerminated.connect(
                lambda: self.handle_scenario_resolution_terminated(task)
            )
            self.set_progress_bar_busy("Resolving scenario details…")
            task_manager.addTask(task)
            return

        continuation(request, scenario_info)

    def finish_scenario_resolution(
        self,
        task: ScenarioResolveTask,
        continuation: Callable[[OpenScenarioRequest, ScenarioInfo], None],
        request: OpenScenarioRequest,
        scenario_info: ScenarioInfo,
    ) -> None:
        if not self._accept_async_callbacks:
            return
        continuation(request, scenario_info)

    def handle_scenario_resolution_terminated(self, task: ScenarioResolveTask) -> None:
        if not self._accept_async_callbacks:
            return
        if task.isCanceled():
            self.communication.bar_warn("Scenario resolution cancelled.")
        else:
            self.communication.log_err("Scenario resolution terminated unexpectedly.")
            self.communication.bar_error("Scenario resolution terminated unexpectedly.")
        self.release_scenario_action()

    def start_scenario_result_download(
        self, request: OpenScenarioRequest, scenario_info: ScenarioInfo
    ) -> None:
        if scenario_info.has_lizard_results and scenario_info.has_3di_simulation:
            result_browser = ResultBrowser(
                parent=self.parent(),
                results=scenario_info.lizard_results,
            )
            if result_browser.exec() != QDialog.DialogCode.Accepted:
                self.release_scenario_action()
                return
            result_ids = result_browser.get_selected_results()
            download_raw = result_browser.get_download_raw_result()
            if not result_ids and not download_raw:
                self.communication.bar_warn("No scenario results selected.")
                self.release_scenario_action()
                return
            downloaders = self.build_scenario_result_downloaders(
                request,
                scenario_info,
                result_ids,
                download_raw,
            )
        else:
            if not scenario_info.has_3di_simulation:
                self.communication.bar_info(
                    "This scenario is not linked to a HCC simulation. Only raw results "
                    "will be downloaded to the cache directory."
                )
            else:
                self.communication.bar_info(
                    "There is no post-processing data available. Only raw results "
                    "will be downloaded."
                )
            downloaders = self.build_scenario_result_downloaders(
                request,
                scenario_info,
                [],
                True,
            )

        if not downloaders:
            self.communication.bar_warn("No scenario results selected.")
            self.release_scenario_action()
            return
        self.submit_scenario_result_download(
            request,
            downloaders,
            can_open_in_results_analysis=scenario_info.has_3di_simulation,
        )

    def start_batch_scenario_result_download(
        self, request: OpenScenarioRequest, scenario_info: ScenarioInfo
    ) -> None:
        """Build fixed defaults for one scenario in a batch and submit them."""
        if not hcc_working_dir():
            self.communication.bar_warn(
                "Skipping scenario because no HCC working directory is configured."
            )
            self.release_scenario_action()
            return
        if not scenario_info.has_3di_simulation:
            self.communication.bar_warn(
                "Skipping scenario because it is not linked to a HCC simulation."
            )
            self.release_scenario_action()
            return
        default_result = get_default_result(scenario_info.lizard_results)
        if default_result is None:
            self.communication.bar_warn(
                "Skipping scenario because the default result is unavailable."
            )
            self.release_scenario_action()
            return
        downloaders = self.build_batch_scenario_result_downloaders(
            request, scenario_info, default_result
        )
        if not downloaders:
            self.release_scenario_action()
            return
        self.submit_scenario_result_download(request, downloaders)

    def build_scenario_result_downloaders(
        self,
        request: OpenScenarioRequest,
        scenario_info: ScenarioInfo,
        result_ids: list[int],
        download_raw: bool,
    ) -> list[BaseDownloader]:
        project = request.project
        file_item = request.file_item
        downloaders: list[BaseDownloader] = []
        if download_raw:
            context = ResultsDownloadContext(
                scenario_info,
                project.get("slug", ""),
                file_item["id"],
                filename="results.zip",
            )
            raw_downloader = RanaRawResultsDownloader(project, file_item, context)
            try:
                raw_downloader.resolve_url()
            except (NetworkUnavailableError, RanaFetchError) as error:
                self.communication.bar_error(
                    f"Could not resolve scenario download URL: {error}"
                )
                return []
            downloaders.append(raw_downloader)

        for result_id in result_ids:
            result = next(
                result
                for result in scenario_info.lizard_results
                if result["id"] == result_id
            )
            filename = map_result_to_file_name(result)
            context = ResultsDownloadContext(
                scenario_info,
                project.get("slug", ""),
                file_item["id"],
                filename=filename,
            )
            if context.local_file_path.exists():
                choice = self.communication.custom_ask(
                    self.parent(),
                    "File exists",
                    f"Scenario file ({filename}) has already been downloaded before. "
                    "Do you want to download again and overwrite existing data?",
                    "Cancel",
                    "Download again",
                    "Continue",
                )
                if choice == "Cancel":
                    return []
                if choice == "Continue":
                    continue
            downloaders.append(RanaResultDownloader(context, result))
        return downloaders

    def build_batch_scenario_result_downloaders(
        self,
        request: OpenScenarioRequest,
        scenario_info: ScenarioInfo,
        default_result: dict,
    ) -> list[BaseDownloader]:
        """Build raw and default attached-result downloaders without prompts."""
        project = request.project
        file_item = request.file_item
        raw_context = ResultsDownloadContext(
            scenario_info,
            project.get("slug", ""),
            file_item["id"],
            filename="results.zip",
        )
        raw_downloader = RanaRawResultsDownloader(project, file_item, raw_context)
        try:
            raw_downloader.resolve_url()
        except (NetworkUnavailableError, RanaFetchError) as error:
            self.communication.bar_error(
                f"Could not resolve scenario download URL: {error}"
            )
            return []

        result_context = ResultsDownloadContext(
            scenario_info,
            project.get("slug", ""),
            file_item["id"],
            filename=map_result_to_file_name(default_result),
        )
        return [raw_downloader, RanaResultDownloader(result_context, default_result)]

    def submit_scenario_result_download(
        self,
        request: OpenScenarioRequest,
        downloaders: list[BaseDownloader],
        can_open_in_results_analysis: bool = True,
    ) -> None:
        task_manager = QgsApplication.taskManager()
        if task_manager is None:
            self.communication.bar_error("Could not start scenario download.")
            self.release_scenario_action()
            return
        target_dir = str(downloaders[0].download_context.local_dir)
        task = DownloadTask(downloaders)
        task.file_started.connect(
            lambda file_id: self.set_progress_bar_busy(
                f"Downloading {PurePosixPath(file_id).name}"
            )
        )
        task.file_failed.connect(self.handle_download_file_failed)

        def handle_download_completed() -> None:
            if not can_open_in_results_analysis:
                self.communication.show_info(
                    "This is not a Rana simulation result and cannot be "
                    "opened in Rana Results Analysis."
                )
                self.release_scenario_action()
                return
            self.enqueue_results_analysis_open(
                target_dir, request.project, request.file_item
            )

        task.taskCompleted.connect(handle_download_completed)
        task.taskTerminated.connect(
            lambda: self.handle_scenario_result_download_terminated(task)
        )
        self._track_task(task)
        task_manager.addTask(task)

    def handle_scenario_result_download_terminated(self, task: DownloadTask) -> None:
        """Report a scenario download failure or cancellation without opening it."""
        if task.isCanceled():
            self.communication.bar_warn("Scenario results download cancelled.")
        elif task.failed_files:
            for file_id, error in task.failed_files:
                self.communication.log_err(
                    f"Scenario results download failed - {file_id}: {error}"
                )
            failed_files = ", ".join(file_id for file_id, _ in task.failed_files)
            self.communication.bar_error(
                f"Scenario results download failed for: {failed_files}"
            )
        else:
            self.communication.bar_error("Scenario results download failed.")
        self.release_scenario_action()

    def resolve_schematisation(self, request: OpenSchematisationRequest) -> None:
        """Open a schematisation, guarding against concurrent opens of the same file.

        The lock is taken before any interactive dialog (which spins a nested
        event loop, so repeated clicks would otherwise start a second open) and
        is held until the download completes or terminates.
        """
        key = sync_key(request.project["id"], request.file_item["id"])
        if not self.layer_lock_registry.acquire(key):
            self.communication.bar_warn("This schematisation is already being opened.")
            return
        submitted = False
        try:
            submitted = self.prepare_and_submit_schematisation(request, key)
        finally:
            if not submitted:
                self.layer_lock_registry.release(key)

    def prepare_and_submit_schematisation(
        self, request: OpenSchematisationRequest, key: SyncKey
    ) -> bool:
        """Fetch metadata and resolve the local download directory for a schematisation.

        Calls the interactive Replace/Store/Cancel decision tree when an
        existing local WIP conflicts with the requested revision.  Does
        nothing (and shows no error) when the user cancels.

        Returns True when a download task was submitted; the lock *key* is then
        released by the task's completion/termination signals.
        """
        try:
            metadata = get_threedi_schematisation(request.file_item["descriptor_id"])
            schematisation = metadata["schematisation"]
            latest_revision = metadata["latest_revision"]
            revision = latest_revision
            if request.revision_id is not None:
                threedi_api = get_threedi_api()
                if threedi_api is None:
                    self.communication.bar_error(
                        "Not authenticated with HCC API — cannot open schematisation."
                    )
                    return False
                revision = (
                    ThreediCalls(threedi_api)
                    .fetch_schematisation_revision(
                        schematisation["id"], request.revision_id
                    )
                    .to_dict()
                )
            if not all(field in schematisation for field in ("id", "name")):
                raise ValueError("schematisation is missing required fields")
            if not all(
                field in revision for field in ("id", "number", "sqlite", "rasters")
            ):
                raise ValueError("latest revision is missing required fields")
        except (
            KeyError,
            TypeError,
            ValueError,
            NetworkUnavailableError,
            RanaFetchError,
            ApiException,
        ) as exc:
            self.communication.bar_error(f"Invalid schematisation metadata: {exc}")
            return False

        threedi_api = get_threedi_api()
        if threedi_api is None:
            self.communication.bar_error(
                "Not authenticated with HCC API — cannot open schematisation."
            )
            return False

        working_dir = hcc_working_dir()
        if not working_dir:
            self.communication.bar_error(
                "No working directory configured — set it in the HCC settings."
            )
            return False

        result = resolve_schematisation_download_dir(
            self.communication,
            schematisation,
            revision,
            revision == metadata["latest_revision"],
            working_dir,
            threedi_api,
        )
        if result is None:
            return False  # user cancelled

        target_dir, local_schematisation, wip_replace_requested = result
        writable, error = ensure_writable_directory(target_dir)
        if not writable:
            self.communication.bar_error(
                f"Cannot write to schematisation directory '{target_dir}': {error}"
            )
            return False
        # Build the downloader
        download_context = SchematisationRevisionDownloadContext(Path(target_dir))
        downloader = SchematisationRevisionDownloader(
            download_context,
            schematisation,
            revision,
            local_schematisation,
            wip_replace_requested,
        )

        # Submit via DownloadTask
        task_manager = QgsApplication.taskManager()
        if task_manager is None:
            self.communication.bar_error("Could not start schematisation download.")
            return False

        revision_number = int(revision.get("number"))
        project_name = request.project.get("name", "")
        wip_suffix = ""
        if target_dir == local_schematisation.wip_revision.schematisation_dir:
            wip_suffix = " WIP"
        group_name = f"{PurePosixPath(request.file_item['id']).name} (#{revision_number}{wip_suffix})"

        def on_downloaded(_local_path: str) -> None:
            parents = [project_name, "files"] + list(
                PurePosixPath(request.file_item["id"]).parts[:-1]
            )
            open_rana_schematisation(
                self.communication,
                request.project["id"],
                download_context.local_schematisation,
                revision_number,
                download_context.wip_replace_requested,
                geopackage_filepath=download_context.geopackage_filepath,
                parents=parents,
                group_name=group_name,
            )

        task = DownloadTask([downloader])
        task.file_started.connect(
            lambda _: self.set_progress_bar_busy("Downloading schematisation…")
        )
        task.file_failed.connect(self.handle_download_file_failed)
        task.taskCompleted.connect(
            lambda: on_downloaded(str(download_context.local_file_path))
        )
        task.file_downloaded.connect(
            lambda _: self.communication.bar_info("Schematisation downloaded!", dur=10)
        )
        task.taskCompleted.connect(self.communication.clear_message_bar)
        task.taskCompleted.connect(lambda: self.layer_lock_registry.release(key))
        task.taskTerminated.connect(lambda: self.layer_lock_registry.release(key))
        task.taskTerminated.connect(lambda: self.handle_download_terminated(task))
        self._track_task(task)
        task_manager.addTask(task)
        return True

    def open_file(self, local_file_path: str, project: dict, file_item: dict) -> None:
        ref = RanaFileLayerRef(
            project_id=project["id"],
            file_id=file_item["id"],
            descriptor_id=file_item.get("descriptor_id"),
            project_name=project["name"],
            file_ref=file_item.get("ref"),
        )
        parents = [project["name"], "files"] + file_item["id"].split("/")

        if file_item.get("data_type") == "vector":
            layer_names = get_vector_layer_names(local_file_path)
            open_rana_vector_layers(local_file_path, layer_names, parents, ref)
        else:
            project_instance = QgsProject.instance()
            assert project_instance is not None
            open_ids = set(project_instance.mapLayers())
            layer = open_rana_file_raster(local_file_path, parents, ref)
            # A kept same-version layer may hold edits, so its baseline stays.
            if layer is not None and layer.id() not in open_ids:
                capture_raster_baseline(layer)

        self._store_server_timestamp(project["name"], file_item)

    def open_layer(
        self,
        local_file_path: str,
        project: dict,
        file_item: dict,
        layer_name: str,
        layer_id: str | None = None,
    ) -> None:
        ref = RanaFileLayerRef(
            project_id=project["id"],
            file_id=file_item["id"],
            descriptor_id=file_item.get("descriptor_id"),
            layer_id=layer_id,
            project_name=project["name"],
            file_ref=file_item.get("ref"),
        )
        parents = [project["name"], "files"] + file_item["id"].split("/")
        open_rana_file_vector_layer(local_file_path, layer_name, parents, ref)
        self._store_server_timestamp(project["name"], file_item)

    def open_table(
        self,
        local_file_path: str,
        project: dict,
        file_item: dict,
        table_name: str,
        table_id: str,
    ) -> None:
        """Open one selected table and record the file server timestamp."""
        ref = RanaFileLayerRef(
            project_id=project["id"],
            file_id=file_item["id"],
            descriptor_id=file_item.get("descriptor_id"),
            layer_id=table_id,
            project_name=project["name"],
            file_ref=file_item.get("ref"),
        )
        parents = [project["name"], "files"] + file_item["id"].split("/")
        open_rana_file_vector_layer(local_file_path, table_name, parents, ref)
        self._store_server_timestamp(project["name"], file_item)

    @staticmethod
    def _store_server_timestamp(project_name: str, file_item: dict) -> None:
        """Record the server's last_modified so conflict detection works on upload."""
        last_modified = file_item.get("last_modified")
        if last_modified is not None:
            key = f"{project_name}/{file_item['id']}/last_modified"
            QSettings().setValue(key, last_modified)

    def _on_file_downloaded(
        self,
        local_file_path: str,
        open_callbacks: dict[str, list[Callable[[str], None]]],
    ) -> None:
        """Called per file when download completes. Invokes all matching callbacks."""
        callbacks = open_callbacks.get(local_file_path, [])
        for callback in callbacks:
            callback(local_file_path)

    @pyqtSlot(str)
    def set_progress_bar_busy(self, message: str) -> None:
        """Show a marquee progress bar with the given message."""
        self.communication.progress_bar(message, minimum=0, maximum=0)

    @pyqtSlot(str, str)
    def handle_download_file_failed(self, file_id: str, error: str) -> None:
        filename = PurePosixPath(file_id).name
        self.communication.bar_error(f"Failed to download {filename}: {error}")

    def handle_download_terminated(self, task: DownloadTask) -> None:
        if task.isCanceled():
            self.communication.bar_warn("File download cancelled.")
        elif task.failed_files:
            for file_id, error in task.failed_files:
                self.communication.log_err(f"Download terminated - {file_id}: {error}")
            self.communication.bar_error("File download failed.")
        else:
            self.communication.bar_error("File download failed (unknown reason).")

    @staticmethod
    def get_allowed_threedi_organisations(
        threedi_api: ThreediApi,
    ) -> dict[str, Organisation]:
        allowed_organisation_ids = get_threedi_organisations()
        tc = ThreediCalls(threedi_api)
        return {
            organisation.unique_id: organisation
            for organisation in tc.fetch_organisations(allowed_organisation_ids)
        }
