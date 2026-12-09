import io
import tempfile
import warnings
import zipfile
from functools import cached_property
from pathlib import Path
from typing import Optional, cast

import requests
from qgis.core import QgsTask
from qgis.PyQt.QtCore import (
    QObject,
    pyqtSignal,
)

from rana_qgis_plugin.simulation.threedi_calls import ThreediCalls
from rana_qgis_plugin.utils.api import (
    get_file_descriptor_style,
    get_publication_style,
    get_tenant_file_descriptor,
    get_tenant_file_url,
)
from rana_qgis_plugin.utils.data_models import DataType, RanaPublicationFileData
from rana_qgis_plugin.utils.generic import (
    get_threedi_api,
)
from rana_qgis_plugin.utils.local_paths import (
    get_local_dir_structure,
    get_local_file_path,
    get_local_publication_file_path,
    get_local_results_dir,
    get_safe_local_path,
)
from rana_qgis_plugin.utils.qgis import (
    get_qml_path_for_raster,
    rescale_qml_file,
    strip_rana_properties_from_qml,
)
from rana_qgis_plugin.utils.scenario import ScenarioInfo
from rana_qgis_plugin.utils.settings import hcc_working_dir
from rana_qgis_plugin.utils.zip import extract_flat

CHUNK_SIZE = 1024 * 1024  # 1 MB


class SchematisationUpgradeError(Exception):
    pass


class SchematisationWithout1DError(Exception):
    pass


class FileDownloadWorkerSignals(QObject):
    progress = pyqtSignal(int, str)
    finished = pyqtSignal()
    failed = pyqtSignal(str)  # Failed signal: emits error messages
    all_finished = pyqtSignal()
    warning = pyqtSignal(str)


class AbstractDownloadContext:
    @property
    def local_dir(self) -> Path:
        raise NotImplementedError

    @property
    def local_file_path(self) -> Path:
        raise NotImplementedError

    def get_style_zip(self):
        raise NotImplementedError

    def get_style_zips(self) -> list[bytes]:
        """Return every style zip to extract next to the downloaded file."""
        style_zip = self.get_style_zip()
        return [style_zip] if style_zip else []


class TempDownloadContext(AbstractDownloadContext):
    def __init__(self, file_name: str):
        self.file_name = file_name

    @cached_property
    def local_dir(self) -> Path:
        target_dir = Path(tempfile.gettempdir()).joinpath("rana_downloads")
        target_dir.mkdir(parents=True, exist_ok=True)
        return target_dir.joinpath(tempfile.mkdtemp(dir=target_dir))

    @property
    def local_file_path(self) -> Path:
        return self.local_dir.joinpath(self.file_name)


class FileDownloadContext(AbstractDownloadContext):
    def __init__(
        self,
        project_slug: str,
        file_id: str,
        file_descriptor_id: str,
        file_data_type: str,
    ):
        self.project_slug = project_slug
        self.file_id = file_id
        self.file_descriptor_id = file_descriptor_id
        self.file_data_type = file_data_type

    @property
    def local_dir(self) -> Path:
        return self.local_file_path.parent

    @property
    def local_file_path(self) -> Path:
        return Path(get_local_file_path(self.project_slug, self.file_id))

    def get_style_zip(self):
        return get_file_descriptor_style(self.file_descriptor_id, "qml.zip")


def select_layer_qml(
    data_type: DataType,
    file_name: str,
    layer_in_file: str | None,
    publication_zip: bytes | None,
    file_zip: bytes | None,
) -> tuple[str, bytes] | None:
    """Pick the QML (entry name, content) to apply to a publication file layer.

    With a publication style zip: the only .qml in it, or else '<layer_in_file>.qml'.
    Without one, vector: '<layer_in_file>.qml' from the file zip.
    Without one, raster: 'physical_quantity.qml', else '<file stem>.qml'.
    Entries are matched by base name; directories and non-.qml entries are ignored.
    """
    if data_type not in (DataType.vector, DataType.raster):
        return None

    def read_qml(zip_bytes: bytes | None, pick) -> tuple[str, bytes] | None:
        """Read only the entry that ``pick`` chooses among the zip's .qml names."""
        if zip_bytes is None or not zipfile.is_zipfile(io.BytesIO(zip_bytes)):
            return None
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zip_file:
            entries = {
                Path(info.filename).name: info
                for info in zip_file.infolist()
                if not info.is_dir() and Path(info.filename).suffix == ".qml"
            }
            name = pick(list(entries))
            return (name, zip_file.read(entries[name])) if name in entries else None

    layer_qml = f"{layer_in_file}.qml" if layer_in_file else None
    if publication_zip is not None:
        return read_qml(
            publication_zip,
            lambda names: names[0] if len(names) == 1 else layer_qml,
        )
    if data_type == DataType.vector:
        return read_qml(file_zip, lambda names: layer_qml)
    return read_qml(
        file_zip,
        lambda names: next(
            (
                name
                for name in ("physical_quantity.qml", f"{Path(file_name).stem}.qml")
                if name in names
            ),
            None,
        ),
    )


class PublicationFileDownloadContext(AbstractDownloadContext):
    def __init__(
        self,
        project_slug: str,
        publication_version: dict,
        layers: list[RanaPublicationFileData],
        publication_name: str,
    ):
        """Describe one downloaded file and the publication layers read from it.

        All ``layers`` come from the same file and folder: that pair decides the
        local path, and the layers share the one download.
        """
        self.project_slug = project_slug
        self.publication_version = publication_version
        self.layers = layers
        self.file_data = layers[0]
        self.publication_name = publication_name

    @property
    def publication_folder(self) -> str:
        """Readable, unique first folder of the publication's cache tree."""
        return f"{self.publication_name}_{self.publication_version['publication_id']}"

    @property
    def local_dir(self) -> Path:
        return self.local_file_path.parent

    @property
    def local_file_path(self) -> Path:
        return Path(
            get_local_publication_file_path(
                self.project_slug,
                self.file_data.file["id"],
                [
                    self.publication_folder,
                    *(segment.key for segment in self.file_data.parent_segments),
                ],
            )
        )

    def get_style_zips(self) -> list[bytes]:
        """Return the style zip of each distinct style, fetched once.

        Layers without a publication style fall back to the file's own style.
        That zip holds a QML for every layer in the file, including layers that
        have their own style, and extracting overwrites same-named files. So the
        fallback comes first and the publication styles after it: a layer's own
        style always wins. Publication styles hold one QML named after their
        layer, so zips of different layers do not collide.
        """
        if self.file_data.data_type not in (DataType.raster, DataType.vector):
            return []
        style_ids = list(dict.fromkeys(layer.style_id for layer in self.layers))
        style_ids.sort(key=lambda style_id: style_id is not None)
        style_zips = [self.get_style_zip_for(style_id) for style_id in style_ids]
        return [style_zip for style_zip in style_zips if style_zip]

    def get_style_zip_for(self, style_id: Optional[str]) -> Optional[bytes]:
        """Fetch the publication style, or the file style when there is none."""
        if style_id:
            return get_publication_style(style_id, "qml.zip")
        file_context = FileDownloadContext(
            self.project_slug,
            file_id=self.file_data.file["id"],
            file_descriptor_id=self.file_data.file["descriptor_id"],
            file_data_type=self.file_data.data_type.value,
        )
        return file_context.get_style_zip()


class ResultsDownloadContext(AbstractDownloadContext):
    """Download context for lizard scenario results (batch downloads).

    Resolves the target folder based on whether a 3Di simulation is linked.
    """

    def __init__(
        self,
        scenario_info: ScenarioInfo,
        project_slug: str,
        file_id: str,
        filename: str = "",
    ):
        self.scenario_info = scenario_info
        self.project_slug = project_slug
        self.file_id = file_id
        self.filename = filename

    @cached_property
    def local_dir(self) -> Path:
        if self.scenario_info.has_3di_simulation:
            return Path(
                get_local_results_dir(
                    hcc_working_dir(),
                    self.scenario_info.schematisation_id,
                    self.scenario_info.schematisation_name,
                    self.scenario_info.revision_number,
                    self.scenario_info.simulation_name,
                    self.scenario_info.simulation_id,
                )
            )
        return Path(get_local_dir_structure(self.project_slug, self.file_id))

    @property
    def local_file_path(self) -> Path:
        return Path(get_safe_local_path(self.local_dir / self.filename))


class BaseDownloader:
    def __init__(self, download_context: AbstractDownloadContext):
        self.download_context = download_context

    @property
    def file_id(self) -> str:
        raise NotImplementedError

    @property
    def url(self) -> str:
        raise NotImplementedError

    @property
    def downloaded_file_path(self) -> Path:
        return self.download_context.local_file_path

    def postprocess(self):
        raise NotImplementedError

    @staticmethod
    def download_url(
        url, target_file: Path, progress_signal, progress_min=0, progress_max=100
    ):
        """Download a URL to a file, emitting progress signals."""
        with requests.get(url, stream=True) as response:
            response.raise_for_status()
            target_file.parent.mkdir(parents=True, exist_ok=True)
            total_size = int(response.headers.get("content-length", 0))
            progress_frac = (
                (progress_max - progress_min) / total_size if total_size > 0 else 0
            )
            downloaded_size = 0
            previous_progress = -1
            with open(target_file, "wb") as f:
                for chunk in response.iter_content(chunk_size=CHUNK_SIZE):
                    f.write(chunk)
                    downloaded_size += len(chunk)
                    progress = progress_min + int(downloaded_size * progress_frac)
                    if progress > previous_progress:
                        progress_signal.emit(progress, str(target_file))
                        previous_progress = progress

    def download_file(self, signals: FileDownloadWorkerSignals, download_file=True):
        """Handles the core logic for downloading a file and emits signals from the worker."""
        self.download_context.local_dir.mkdir(parents=True, exist_ok=True)
        try:
            if download_file:
                self.download_url(
                    self.url,
                    self.download_context.local_file_path,
                    signals.progress,
                )
            self.postprocess()
            # Emit finished signal from the worker
            signals.finished.emit()
        except requests.exceptions.RequestException as e:
            signals.failed.emit(f"Failed to download file: {str(e)}")
        except SchematisationWithout1DError:
            signals.failed.emit(
                "Cancelled export because exporting a pure 2D schematisation will create a geopackage without vector layers"
            )
        except Exception as e:
            # failure to retrieve url will raise a ValueError or FetchError and end up here
            signals.failed.emit(f"An error occurred: {str(e)}")


class RanaDownloader(BaseDownloader):
    """Base downloader for files stored in a Rana project.

    Provides the download URL (via tenant file API) and file_id.
    Subclasses implement postprocess() for file-type-specific handling.
    """

    def __init__(
        self,
        project: dict,
        file: dict,
        download_context: AbstractDownloadContext,
        ref: Optional[str] = None,
    ):
        super().__init__(download_context)
        self.project = project
        self.file = file
        self.ref = ref
        self._resolved_url: Optional[str] = None

    @property
    def url(self) -> Optional[str]:
        if self._resolved_url is not None:
            return self._resolved_url
        return get_tenant_file_url(self.project["id"], self.url_params())

    def url_params(self) -> dict:
        params = {"path": self.file["id"]}
        if self.ref:
            params["ref"] = self.ref
        return params

    def resolve_url(self) -> None:
        """Fetch the download URL eagerly. Must be called on the main thread."""
        self._resolved_url = get_tenant_file_url(self.project["id"], self.url_params())

    @property
    def file_id(self) -> str:
        return self.file["id"]


class RanaFileDownloader(RanaDownloader):
    """Downloads a tenant file and applies QML styling.

    Used for raster and vector files that have associated style data.
    """

    def postprocess(self):
        """Handles the extraction of QML zip file and matching/renaming for rasters."""
        if self.file["data_type"] in ["vector", "raster"]:
            qml_zips = self.download_context.get_style_zips()
            from rana_qgis_plugin.utils.log import plugin_log_info

            plugin_log_info(
                f"Downloaded {len(qml_zips)} QML zip(s) for file {self.file_id}"
            )
            for qml_zip_content in qml_zips:
                stream = io.BytesIO(qml_zip_content)
                if zipfile.is_zipfile(stream):
                    with zipfile.ZipFile(stream, "r") as zip_file:
                        extracted = extract_flat(
                            zip_file, self.download_context.local_dir
                        )
                    self._strip_rana_properties(extracted)

        # For rasters, handle QML file matching and physical_quantity.qml renaming
        if self.file["data_type"] == "raster":
            self._handle_raster_qml_files()

    @staticmethod
    def _strip_rana_properties(extracted_paths: list[Path]) -> None:
        """Remove Rana bookkeeping from freshly downloaded QML styles.

        A style uploaded while its layer was dirty can carry `rana/` custom
        properties, which QGIS would re-apply to every layer that later loads
        it. Stripping here means the file is already safe by the time it is
        on disk, before QGIS can auto-load it as a layer's default style.
        """
        for path in extracted_paths:
            if path.suffix.lower() == ".qml":
                strip_rana_properties_from_qml(path)

    def _handle_raster_qml_files(self):
        # Check if physical_quantity.qml exists, if so rename to match downloaded filename
        pq_path = self.download_context.local_dir / "physical_quantity.qml"
        if pq_path.exists():
            final_qml_path = get_qml_path_for_raster(
                self.download_context.local_file_path
            )
            pq_path.replace(final_qml_path)

            # Attempt to rescale the QML to match the actual raster data range
            self._rescale_qml_to_raster_range(final_qml_path)

    def _rescale_qml_to_raster_range(self, qml_path: Path) -> None:
        """Rescale QML file to match actual raster data range from descriptor.

        Gracefully skips rescaling if descriptor or range data is unavailable.
        """
        # Fetch the file descriptor to get the actual data range
        descriptor = get_tenant_file_descriptor(self.file["descriptor_id"])
        if descriptor is None:
            return

        # Extract min/max from descriptor metadata
        meta = descriptor.get("meta") or {}
        range_data = meta.get("range_type") or {}
        new_min = range_data.get("min")
        new_max = range_data.get("max")
        if new_min is None or new_max is None:
            return

        # Attempt to rescale the QML file
        rescale_qml_file(qml_path, float(new_min), float(new_max))


class RanaRawResultsDownloader(RanaDownloader):
    """Downloads and extracts the raw results zip for a scenario file."""

    def __init__(
        self, project: dict, file: dict, download_context: AbstractDownloadContext
    ):
        super().__init__(project, file, download_context)
        self._warning_signal = None

    def download_file(self, signals: FileDownloadWorkerSignals, download_file=True):
        """Store warning signal for use in postprocess, then delegate to parent."""
        self._warning_signal = signals.warning
        super().download_file(signals, download_file)

    def postprocess(self):
        """Extract zip into local_dir, handle nested log zip, remove zip."""
        zip_path = Path(self.download_context.local_file_path)
        target_dir = Path(self.download_context.local_dir)
        with zipfile.ZipFile(zip_path, "r") as zip_ref:
            zip_ref.extractall(str(target_dir))
        zip_path.unlink()
        descriptor = get_tenant_file_descriptor(self.file["descriptor_id"])
        try:
            sim_id = descriptor["meta"]["simulation"]["id"]
            log_zip_path = target_dir / f"log_files_sim_{sim_id}.zip"
            if log_zip_path.is_file():
                with zipfile.ZipFile(log_zip_path, "r") as log_zip_ref:
                    log_zip_ref.extractall(str(target_dir))
            else:
                self._warning_signal.emit(
                    "Subarchive containing log files not present, ignoring."
                )
        except KeyError:
            self._warning_signal.emit("Subarchive info missing, ignoring.")


class SchematisationGeopackageDownloader(BaseDownloader):
    def __init__(
        self,
        schematisation_id: int,
        revision: dict,
        download_context: AbstractDownloadContext,
    ):
        super().__init__(download_context)
        self.schematisation_id = schematisation_id
        self.revision = revision
        self._downloaded_file_path: Optional[Path] = None
        self.progress_signal: Optional[pyqtSignal] = None
        self.warning_signal: Optional[pyqtSignal] = None

    @property
    def downloaded_file_path(self) -> Path:
        if not self._downloaded_file_path:
            raise ValueError(
                "Schematisation download path cannot be accessed before download is extracted"
            )
        return self._downloaded_file_path

    @cached_property
    def url(self) -> str:
        threedi_api = get_threedi_api()
        tc = ThreediCalls(threedi_api)
        schematisation_pk = self.schematisation_id
        revision_pk = self.revision["id"]
        return tc.download_schematisation_revision_sqlite(
            schematisation_pk, revision_pk
        ).get_url

    def download_file(self, signals: FileDownloadWorkerSignals, download_file=True):
        self.progress_signal = signals.progress
        self.warning_signal = signals.warning
        super().download_file(signals, download_file)

    def postprocess(self):
        zip_file = Path(self.download_context.local_file_path)
        target_dir = Path(self.download_context.local_dir)
        # Extract schematisation from zipped archive
        # If the downloaded file is not a zip, we assume it is already a geopackage and skip extraction
        if zipfile.is_zipfile(zip_file):
            with zipfile.ZipFile(zip_file, "r") as zip_ref:
                zip_ref.extractall(target_dir)
            zip_file.unlink()
        # Assert that there is only one file in the directory
        extracted_files = list(target_dir.iterdir())
        assert len(extracted_files) == 1, (
            f"Expected exactly one file in {target_dir}, found {len(extracted_files)}"
        )
        schematisation_file = extracted_files[0]
        # Upgrade schematisation to latest; on failure warn and continue with original gpkg
        try:
            upgraded_schematisation_path = self._upgrade_schematisation(
                schematisation_file
            )
            if upgraded_schematisation_path:
                schematisation_file = upgraded_schematisation_path
        except SchematisationUpgradeError as e:
            if self.warning_signal is not None:
                # not adding actual schema version here because import failure is one of the triggers of this error
                self.warning_signal.emit(
                    f"Schematisation upgrade failed, continuing with original schematisation version: {e}"
                )
        # Include revision number in file name
        rev_nr = self.revision["number"]
        file_name_with_rev = (
            f"{schematisation_file.stem} (rev{rev_nr}){schematisation_file.suffix}"
        )
        path_with_rev = schematisation_file.parent.joinpath(file_name_with_rev)
        schematisation_file.rename(path_with_rev)
        self._downloaded_file_path = path_with_rev

    def _upgrade_schematisation(self, schematisation_filepath: Path) -> Optional[Path]:
        # Assert signals are set properly
        assert self.progress_signal is not None, "progress signal not set"
        assert self.warning_signal is not None, "warning signal not set"
        try:
            from threedi_schema import ThreediDatabase, errors
            from threedi_schema.domain.models import ConnectionNode
        except ImportError:
            raise SchematisationUpgradeError(
                "Failed to upgrade schematisation: threedi-schema library could not be loaded"
            )
        threedi_db = ThreediDatabase(schematisation_filepath)
        schema = threedi_db.schema
        srid, _ = schema._get_epsg_data()
        if srid is None:
            rasters = self.revision.get("rasters", [])
            dem_raster = next((r for r in rasters if r.get("type") == "dem_file"), None)
            if dem_raster:
                srid = dem_raster.get("epsg_code")
        if srid is None:
            raise SchematisationUpgradeError(
                "Failed to upgrade schematisation: EPSG code could not be determined"
            )
        try:
            with warnings.catch_warnings(record=True) as w:
                warnings.simplefilter("always", UserWarning)
                schema.upgrade(
                    backup=False,
                    epsg_code_override=srid,
                    # Do not bridge threedi-schema progress callbacks to Qt here.
                    # Most likely the previous callback (and signal) is still in the
                    # global logger handler (in threedi-schema). It should be removed at
                    # the end of ModelSchema.upgrade()
                    progress_func=None,
                )
            if w:
                for warning in w:
                    self.warning_signal.emit(
                        f"{warning._category_name}: {warning.message}"
                    )
            # Validate that ConnectionNode table has data after upgrade
            session = threedi_db.get_session()
            connection_node_count = session.query(ConnectionNode).count()
            session.close()
            if connection_node_count > 0:
                return threedi_db.path
            else:
                raise SchematisationWithout1DError
        except errors.UpgradeFailedError as e:
            raise SchematisationUpgradeError(f"Failed to upgrade schematisation: {e}")


class RanaResultDownloader(BaseDownloader):
    """Downloads a pre-generated result raster via attachment_url."""

    def __init__(self, download_context: ResultsDownloadContext, result: dict):
        super().__init__(download_context)
        self.result = result

    @property
    def url(self) -> str:
        return self.result["attachment_url"]

    @property
    def file_id(self) -> str:
        return self.result["id"]

    def postprocess(self):
        pass


class SchematisationRevisionDownloadContext(AbstractDownloadContext):
    """Download context for schematisation revision files."""

    def __init__(self, schematisation_db_dir: Path):
        self.schematisation_db_dir = schematisation_db_dir
        # Populated after download completes
        self.local_schematisation = None
        self.geopackage_filepath = None
        self.wip_replace_requested = False

    @property
    def local_dir(self) -> Path:
        return Path(self.schematisation_db_dir)

    @property
    def local_file_path(self) -> Path:
        return self.local_dir / "schematisation.zip"

    def get_style_zip(self):
        return None


class SchematisationRevisionDownloader(BaseDownloader):
    """Downloads schematisation revision files via download_required_files.

    The dialog to resolve the target directory must happen before constructing
    this downloader (use resolve_schematisation_download_dir on the main thread).
    """

    def __init__(
        self,
        download_context: SchematisationRevisionDownloadContext,
        schematisation,
        revision,
        local_schematisation,
        wip_replace_requested: bool,
    ):
        super().__init__(download_context)
        self.schematisation = schematisation
        self.revision = revision
        self.local_schematisation = local_schematisation
        self.wip_replace_requested = wip_replace_requested

    @property
    def url(self) -> str:
        raise NotImplementedError(
            "SchematisationRevisionDownloader overrides download_file"
        )

    def download_file(self, signals: FileDownloadWorkerSignals, download_file=True):
        """Download schematisation revision files."""
        from rana_qgis_plugin.simulation.utils import download_required_files

        try:
            result = download_required_files(
                self.schematisation,
                self.revision,
                self.download_context.schematisation_db_dir,
                self.local_schematisation,
                self.wip_replace_requested,
                progress_fn=signals.progress.emit,
            )
            self.download_context.local_schematisation = result[0]
            self.download_context.geopackage_filepath = result[1]
            self.download_context.wip_replace_requested = result[2]
            signals.finished.emit()
        except Exception as e:
            signals.failed.emit(f"Failed to download schematisation: {str(e)}")

    def postprocess(self):
        pass

    @property
    def file_id(self) -> str:
        schematisation_id = (
            self.schematisation["id"]
            if isinstance(self.schematisation, dict)
            else self.schematisation.id
        )
        revision_number = (
            self.revision["number"]
            if isinstance(self.revision, dict)
            else self.revision.number
        )
        return f"schematisation-{schematisation_id}-rev{revision_number}"


class DownloadTask(QgsTask):
    """Run one or more downloads sequentially without blocking QGIS."""

    file_started = pyqtSignal(str)
    file_failed = pyqtSignal(str, str)
    file_downloaded = pyqtSignal(str)

    def __init__(self, jobs: list[BaseDownloader]):
        cancel_flag = cast("QgsTask.Flags", getattr(QgsTask, "CanCancel", 0))
        super().__init__("Download files", flags=cancel_flag)
        self.jobs = jobs
        self.failed_files: list[tuple[str, str]] = []
        self.successful_files: list[str] = []

    def run(self) -> bool:
        """Download each job in order, stopping when canceled."""
        for index, downloader in enumerate(self.jobs):
            if self.isCanceled():
                return False
            key = str(downloader.file_id)
            self.file_started.emit(key)
            error: list[Optional[str]] = [None]
            signals = FileDownloadWorkerSignals()
            signals.failed.connect(lambda message: error.__setitem__(0, message))
            downloader.download_file(signals)
            if error[0] is not None:
                self.failed_files.append((key, error[0]))
                self.file_failed.emit(key, error[0])
            else:
                self.successful_files.append(key)
                # QgsTask completion handlers run on the main thread. Keep
                # layer-tree/editor work out of the worker thread.
                self.file_downloaded.emit(
                    str(downloader.download_context.local_file_path)
                )
            self.setProgress((index + 1) * 100 / len(self.jobs))
        return not self.failed_files
