from pathlib import Path
from unittest.mock import Mock, PropertyMock, patch

import pytest
from qgis.core import Qgis, QgsLayerTreeGroup, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QCoreApplication

import rana_qgis_plugin.layer_management.layer_manager as lm
from rana_qgis_plugin.layer_management.layer_dirty_flags import (
    is_data_dirty,
    is_style_dirty,
)
from rana_qgis_plugin.utils.data_models import PathSegment
from rana_qgis_plugin.utils.qgis import get_qml_name_for_layer

# --- Test rana refs ---


def test_rana_refs_round_trip():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")

    lm.set_rana_refs(
        layer,
        lm.RanaFileLayerRef("project", "folder/file.gpkg", "descriptor", "layer"),
    )

    assert lm.RanaFileLayerRef.from_layer(layer) == lm.RanaFileLayerRef(
        project_id="project",
        file_id="folder/file.gpkg",
        descriptor_id="descriptor",
        layer_id="layer",
    )
    assert lm.is_rana_file_linked(layer)


def test_unlinked_layer_has_no_rana_refs():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")

    assert lm.RanaFileLayerRef.from_layer(layer) is None
    assert not lm.is_rana_file_linked(layer)


def test_project_name_round_trips_through_layer_property():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    ref = lm.RanaFileLayerRef("project", "file.gpkg", project_name="Project Alpha")

    lm.set_rana_refs(layer, ref)

    assert layer.customProperty("rana/project_name") == "Project Alpha"
    assert lm.RanaFileLayerRef.from_layer(layer) == ref


def test_file_ref_round_trips_through_layer_property():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    ref = lm.RanaFileLayerRef("project", "file.gpkg", file_ref="ref-123")

    lm.set_rana_refs(layer, ref)

    assert layer.customProperty("rana/file_ref") == "ref-123"
    assert lm.RanaFileLayerRef.from_layer(layer) == ref


def test_layer_without_file_ref_is_still_rana_linked():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    lm.set_rana_refs(layer, lm.RanaFileLayerRef("project", "file.gpkg"))

    ref = lm.RanaFileLayerRef.from_layer(layer)

    assert ref is not None and ref.file_ref is None
    assert lm.is_rana_file_linked(layer)


def test_clear_rana_file_ref_removes_file_ref():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    lm.set_rana_refs(layer, lm.RanaFileLayerRef("project", "file.gpkg", file_ref="ref"))

    lm.clear_rana_file_ref(layer)

    assert layer.customProperty("rana/file_ref") is None
    assert not lm.is_rana_file_linked(layer)


def test_publication_ref_round_trips_and_is_not_a_file_ref():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    ref = lm.RanaPublicationLayerRef(
        project_id="proj-1",
        publication_id="pub-1",
        file_id="file-1",
        node_path="folder/file.gpkg",
        layer_in_file="points",
    )

    ref.apply_to(layer)

    assert lm.RanaPublicationLayerRef.from_layer(layer) == ref
    assert lm.RanaFileLayerRef.from_layer(layer) is None


def test_collect_open_file_layers_matches_only_requested_file(qgis_application):
    project = QgsProject()
    root = project.layerTreeRoot()
    matching = [
        QgsVectorLayer("Point?crs=EPSG:4326", name, "memory")
        for name in ("first", "second")
    ]
    other_file = QgsVectorLayer("Point?crs=EPSG:4326", "other", "memory")
    other_project = QgsVectorLayer("Point?crs=EPSG:4326", "other-project", "memory")
    publication = QgsVectorLayer("Point?crs=EPSG:4326", "publication", "memory")
    unlinked = QgsVectorLayer("Point?crs=EPSG:4326", "unlinked", "memory")
    for layer in matching:
        lm.set_rana_refs(layer, lm.RanaFileLayerRef("project", "file.gpkg"))
    lm.set_rana_refs(other_file, lm.RanaFileLayerRef("project", "other.gpkg"))
    lm.set_rana_refs(other_project, lm.RanaFileLayerRef("other", "file.gpkg"))
    lm.set_rana_refs(
        publication,
        lm.RanaPublicationLayerRef("project", "pub", "file.gpkg", "publication"),
    )
    for layer in (*matching, other_file, other_project, publication, unlinked):
        project.addMapLayer(layer, False)
        group = root.addGroup(layer.name())
        assert group is not None
        group.addLayer(layer)

    assert set(lm.collect_open_file_layers(root, "project", "file.gpkg")) == set(
        matching
    )
    assert lm.collect_open_file_layers(root, "project", "missing.gpkg") == []


@pytest.mark.parametrize(
    "ref",
    [
        lm.RanaFileLayerRef("project", "file.gpkg"),
        lm.RanaPublicationLayerRef("project", "pub", "file.gpkg", "0:Map/0:Layer"),
    ],
)
def test_base_ref_factory_returns_reference_subtype(ref):
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    lm.set_rana_refs(layer, ref)

    parsed = lm.RanaLayerRef.from_layer(layer)

    assert type(parsed) is type(ref)
    assert parsed == ref


def test_base_ref_factory_ignores_unknown_and_incomplete_references():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    assert lm.RanaLayerRef.from_layer(layer) is None

    layer.setCustomProperty("rana/ref_kind", "publication")
    layer.setCustomProperty("rana/publication_id", "pub")
    assert lm.RanaLayerRef.from_layer(layer) is None


def test_layer_without_project_name_still_has_a_valid_ref():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    layer.setCustomProperty("rana/ref_kind", "file")
    layer.setCustomProperty("rana/project_id", "project")
    layer.setCustomProperty("rana/file_id", "file.gpkg")

    ref = lm.RanaFileLayerRef.from_layer(layer)

    assert ref == lm.RanaFileLayerRef("project", "file.gpkg")
    assert ref.project_name is None


def test_clear_rana_file_ref_removes_project_name():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    lm.set_rana_refs(layer, lm.RanaFileLayerRef("project", "f", project_name="A"))

    lm.clear_rana_file_ref(layer)

    assert layer.customProperty("rana/project_name") is None


def test_clear_rana_file_ref():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    lm.set_rana_refs(layer, lm.RanaFileLayerRef("project", "file.gpkg"))

    lm.clear_rana_file_ref(layer)

    assert lm.RanaFileLayerRef.from_layer(layer) is None


def test_clear_rana_file_ref_removes_kind():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    lm.set_rana_refs(layer, lm.RanaFileLayerRef("project", "file.gpkg"))

    lm.clear_rana_file_ref(layer)

    assert layer.customProperty("rana/ref_kind") is None


def test_file_ref_stores_file_kind():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")

    lm.set_rana_refs(layer, lm.RanaFileLayerRef("project", "file.gpkg"))

    assert layer.customProperty("rana/ref_kind") == "file"


def test_publication_layer_is_not_read_as_file_ref():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    lm.set_rana_refs(
        layer,
        lm.RanaPublicationLayerRef(
            project_id="proj-1",
            publication_id="pub-1",
            file_id="file-1",
            node_path="node",
            layer_in_file="points",
        ),
    )

    assert lm.RanaFileLayerRef.from_layer(layer) is None
    assert not lm.is_rana_file_linked(layer)


def test_file_layer_is_not_read_as_publication_ref():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    lm.set_rana_refs(layer, lm.RanaFileLayerRef("project", "file.gpkg"))

    assert lm.RanaPublicationLayerRef.from_layer(layer) is None
    assert lm.is_rana_file_linked(layer)


def test_publication_ref_round_trips_project_id():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    ref = lm.RanaPublicationLayerRef(
        project_id="proj-1",
        publication_id="pub-1",
        file_id="file-1",
        node_path="node",
    )

    lm.set_rana_refs(layer, ref)

    assert layer.customProperty("rana/project_id") == "proj-1"
    assert lm.RanaPublicationLayerRef.from_layer(layer) == ref


def test_publication_ref_without_project_id_is_not_linked():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    layer.setCustomProperty("rana/ref_kind", "publication")
    layer.setCustomProperty("rana/publication_id", "pub-1")
    layer.setCustomProperty("rana/file_id", "file-1")
    layer.setCustomProperty("rana/publication_node_path", "node")

    assert lm.RanaPublicationLayerRef.from_layer(layer) is None


def test_publication_layer_is_publication_linked():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    lm.set_rana_refs(
        layer,
        lm.RanaPublicationLayerRef(
            project_id="proj-1",
            publication_id="pub-1",
            file_id="file-1",
            node_path="node",
        ),
    )

    assert lm.is_rana_publication_linked(layer)
    assert not lm.is_rana_file_linked(layer)


def test_file_layer_is_not_publication_linked():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    lm.set_rana_refs(layer, lm.RanaFileLayerRef("project", "file.gpkg"))

    assert not lm.is_rana_publication_linked(layer)


def test_incomplete_publication_ref_is_not_publication_linked():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    layer.setCustomProperty("rana/ref_kind", "publication")
    layer.setCustomProperty("rana/publication_id", "pub-1")

    assert not lm.is_rana_publication_linked(layer)


def test_unknown_kind_is_not_linked():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    layer.setCustomProperty("rana/ref_kind", "something-else")

    assert not lm.is_rana_file_linked(layer)


def test_missing_kind_is_not_linked_even_with_file_properties():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    layer.setCustomProperty("rana/project_id", "project")
    layer.setCustomProperty("rana/file_id", "file.gpkg")

    assert lm.RanaFileLayerRef.from_layer(layer) is None
    assert not lm.is_rana_file_linked(layer)


def test_find_schematisation_group_matches_normalized_path(tmp_path):
    root = QgsProject.instance().layerTreeRoot()
    group = root.addGroup("Schematisation")
    db_filepath = tmp_path / "schema.gpkg"
    group.setCustomProperty("rana/schematisation_db_filepath", str(db_filepath))

    assert (
        lm.find_schematisation_group(str(tmp_path / "folder" / ".." / "schema.gpkg"))
        == group
    )


def test_find_schematisation_group_returns_none_when_not_found(tmp_path):
    assert lm.find_schematisation_group(str(tmp_path / "missing.gpkg")) is None


# --- Test layer management ---


def _create_test_gpkg(
    tmp_path: Path, name: str, *layer_names: str, tables: tuple[str, ...] = ()
) -> Path:
    """Create a minimal GeoPackage with named point layers."""
    from osgeo import ogr, osr

    gpkg_path = tmp_path / name
    drv = ogr.GetDriverByName("GPKG")
    ds = drv.CreateDataSource(str(gpkg_path))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    for layer_name in layer_names:
        geom_type = ogr.wkbLineString if "line" in layer_name else ogr.wkbPoint
        ds.CreateLayer(layer_name, srs, geom_type)
    for table_name in tables:
        ds.CreateLayer(table_name, geom_type=ogr.wkbNone)
    ds = None
    return gpkg_path


def _create_test_raster(tmp_path: Path, name: str) -> Path:
    """Create a minimal GeoTIFF raster."""
    from osgeo import gdal, osr

    path = tmp_path / name
    driver = gdal.GetDriverByName("GTiff")
    ds = driver.Create(str(path), 4, 4, 1, gdal.GDT_Byte)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    ds.SetProjection(srs.ExportToWkt())
    ds.SetGeoTransform([0, 1, 0, 0, 0, -1])
    ds.GetRasterBand(1).WriteRaster(0, 0, 4, 4, b"\x00" * 16)
    ds = None
    return path


@pytest.fixture(autouse=True)
def clean_project(qgis_application):
    """Start each test with an empty QGIS project."""
    QgsProject.instance().clear()
    yield
    QgsProject.instance().clear()


REF = lm.RanaFileLayerRef(
    project_id="proj-1",
    file_id="folder/sub/data.gpkg",
    descriptor_id="desc-1",
)
PARENTS = ["Project A", "files", "folder", "sub", "data.gpkg"]


def segments(*names: str) -> list[PathSegment]:
    return [PathSegment.from_name(name) for name in names]


def publication_path(publication: str, *tail: PathSegment) -> list[PathSegment]:
    return [*segments("Project A", "publications", publication), *tail]


MAP_SEGMENT = PathSegment("map:map-1", "Map")


class TestFindOrCreateGroups:
    def test_creates_nested_groups(self):
        root = QgsProject.instance().layerTreeRoot()
        group = root
        for segment in segments("Project A", "files", "folder"):
            group = lm.find_or_create_group(
                group, segment, {"rana/project_id": "proj-1"}, None
            )
        assert group.name() == "folder"
        root_group = root.findGroup("Project A")
        assert root_group.customProperty("rana/project_id") == "proj-1"

    def test_reuses_existing_groups(self):
        def walk():
            root = QgsProject.instance().layerTreeRoot()
            group = root
            for segment in segments(*PARENTS):
                group = lm.find_or_create_group(
                    group, segment, {"rana/project_id": "proj-1"}, None
                )
            return group

        first = walk()
        second = walk()
        assert first is second

    def test_different_identity_creates_separate_groups(self):
        root = QgsProject.instance().layerTreeRoot()
        first = lm.find_or_create_group(
            root, segments("Project A")[0], {"rana/id": "one"}, None
        )
        second = lm.find_or_create_group(
            root, segments("Project A")[0], {"rana/id": "two"}, None
        )
        assert first is not second

    def test_creates_and_stores_metadata(self):
        root = QgsProject.instance().layerTreeRoot()
        project_group = lm.find_or_create_group(
            root, segments("Project A")[0], {"rana/project_id": "proj-1"}, None
        )
        group = lm.find_or_create_group(
            project_group, segments("files")[0], {"rana/project_id": "proj-1"}, None
        )
        assert group.name() == "files"
        assert group.customProperty("rana/path_segment") == "files"
        assert group.customProperty("rana/project_id") == "proj-1"

    def test_shows_name_and_stores_key(self):
        root = QgsProject.instance().layerTreeRoot()
        project_group = lm.find_or_create_group(
            root, segments("Project A")[0], {"rana/project_id": "proj-1"}, None
        )
        group = lm.find_or_create_group(
            project_group,
            PathSegment("0:folder", "folder"),
            {"rana/project_id": "proj-1"},
            None,
        )
        assert group.name() == "folder"
        assert group.customProperty("rana/path_segment") == "0:folder"

    def test_same_name_with_different_keys_creates_sibling_groups(self):
        root = QgsProject.instance().layerTreeRoot()
        project_group = lm.find_or_create_group(
            root, segments("Project A")[0], {"rana/project_id": "proj-1"}, None
        )
        first = lm.find_or_create_group(
            project_group,
            PathSegment("0:foo", "foo"),
            {"rana/project_id": "proj-1"},
            None,
        )
        second = lm.find_or_create_group(
            project_group,
            PathSegment("1:foo", "foo"),
            {"rana/project_id": "proj-1"},
            None,
        )
        assert first is not second
        assert first.parent() is second.parent()
        assert [child.name() for child in first.parent().children()] == ["foo", "foo"]

    def test_reuses_groups_created_by_name_and_tags_them(self):
        root = QgsProject.instance().layerTreeRoot()
        project_group = root.addGroup("Project A")
        files_group = project_group.addGroup("files")
        folder_group = files_group.addGroup("folder")

        group = lm.find_or_create_rana_file_group(
            ["Project A", "files", "folder"], "proj-1"
        )

        assert group is folder_group
        assert len(root.children()) == 1
        assert len(project_group.children()) == 1
        assert len(files_group.children()) == 1
        assert files_group.customProperty("rana/project_id") == "proj-1"
        assert files_group.customProperty("rana/path_segment") == "files"
        assert folder_group.customProperty("rana/project_id") == "proj-1"
        assert folder_group.customProperty("rana/path_segment") == "folder"

    def test_does_not_adopt_untagged_group_owned_by_another_project(self):
        root = QgsProject.instance().layerTreeRoot()
        other = root.addGroup("Project A")
        other.setCustomProperty("rana/project_id", "proj-other")

        group = lm.find_or_create_group(
            root, segments("Project A")[0], {"rana/project_id": "proj-1"}, None
        )

        assert group is not other
        assert len(root.children()) == 2
        assert other.customProperty("rana/project_id") == "proj-other"
        assert other.customProperty("rana/path_segment") is None


class TestCanonicalProjectChildOrder:
    def _project_children(self):
        project_group = QgsProject.instance().layerTreeRoot().findGroup("Project A")
        assert project_group is not None
        return [child.name() for child in project_group.children()]

    def test_publication_opened_first_then_file_puts_files_first(self):
        lm.find_or_create_publication_groups(
            publication_path("Publication A", MAP_SEGMENT),
            "proj-1",
            "pub-a",
            1,
        )
        lm.find_or_create_rana_file_group(PARENTS, "proj-1")
        assert self._project_children() == ["files", "publications"]

    def test_file_opened_first_then_publication_keeps_files_first(self):
        lm.find_or_create_rana_file_group(PARENTS, "proj-1")
        lm.find_or_create_publication_groups(
            publication_path("Publication A", MAP_SEGMENT),
            "proj-1",
            "pub-a",
            1,
        )
        assert self._project_children() == ["files", "publications"]


class TestGroupOrderKeys:
    def names(self, group):
        return [child.name() for child in group.children()]

    def files_group(self):
        return (
            QgsProject.instance().layerTreeRoot().findGroup("Project A").children()[0]
        )

    def test_file_groups_sorted_alphabetically(self):
        lm.find_or_create_rana_file_group(["Project A", "files", "zebra.gpkg"], "p")
        lm.find_or_create_rana_file_group(["Project A", "files", "apple.gpkg"], "p")
        assert self.names(self.files_group()) == ["apple.gpkg", "zebra.gpkg"]

    def test_folder_before_file(self):
        lm.find_or_create_rana_file_group(["Project A", "files", "a.gpkg"], "p")
        lm.find_or_create_rana_file_group(["Project A", "files", "z", "b.gpkg"], "p")
        assert self.names(self.files_group()) == ["z", "a.gpkg"]

    def test_publication_maps_in_manifest_order(self):
        lm.find_or_create_publication_groups(
            publication_path("Pub", PathSegment("1:b", "b")), "p", "pub", 1
        )
        lm.find_or_create_publication_groups(
            publication_path("Pub", PathSegment("0:z", "z")), "p", "pub", 1
        )
        pub = QgsProject.instance().layerTreeRoot().findGroup("Pub")
        assert self.names(pub) == ["z", "b"]

    def test_unkeyed_group_never_moved(self):
        project = QgsProject.instance().layerTreeRoot().addGroup("Project A")
        project.setCustomProperty("rana/project_id", "p")
        files = project.addGroup("files")
        files.setCustomProperty("rana/project_id", "p")
        files.setCustomProperty("rana/path_segment", "files")
        files.addGroup("m.gpkg")
        user = files.addGroup("user group")
        files.addGroup("z.gpkg")
        lm.find_or_create_rana_file_group(["Project A", "files", "a.gpkg"], "p")
        lm.find_or_create_rana_file_group(["Project A", "files", "zz.gpkg"], "p")
        names = self.names(files)
        assert names.index("m.gpkg") < names.index("user group") < names.index("z.gpkg")
        assert files.children()[names.index("user group")] is user


class TestFindOrCreateRanaFileGroup:
    def test_applies_project_identity(self):
        group = lm.find_or_create_rana_file_group(PARENTS, "proj-1")
        assert group.name() == "data.gpkg"
        assert group.customProperty("rana/project_id") == "proj-1"


class TestFindOrCreatePublicationGroups:
    parents = publication_path(
        "Publication", MAP_SEGMENT, PathSegment("0:folder", "folder")
    )

    def test_applies_publication_identity_and_version(self):
        group = lm.find_or_create_publication_groups(self.parents, "proj-1", "pub-1", 3)
        assert group.name() == "folder"
        publication = QgsProject.instance().layerTreeRoot().findGroup("Publication")
        assert publication is not None
        assert publication.customProperty("rana/publication_version") == 3
        assert publication.customProperty("rana/publication_id") == "pub-1"
        assert publication.customProperty("rana/project_id") == "proj-1"
        assert group.customProperty("rana/project_id") == "proj-1"
        assert group.customProperty("rana/publication_id") == "pub-1"

    def test_version_only_on_publication_group(self):
        group = lm.find_or_create_publication_groups(self.parents, "proj-1", "pub-1", 3)
        publication = QgsProject.instance().layerTreeRoot().findGroup("Publication")
        map_group = publication.children()[0]
        assert map_group.customProperty("rana/publication_version") is None
        assert map_group.customProperty("rana/publication_id") == "pub-1"
        assert map_group.customProperty("rana/project_id") == "proj-1"
        assert group.customProperty("rana/publication_version") is None
        assert group.customProperty("rana/publication_id") == "pub-1"
        assert group.customProperty("rana/project_id") == "proj-1"

    def test_path_ending_at_publication_returns_publication_with_version(self):
        group = lm.find_or_create_publication_groups(
            publication_path("Publication"), "proj-1", "pub-1", 5
        )
        publication = QgsProject.instance().layerTreeRoot().findGroup("Publication")
        assert group is publication
        assert group.customProperty("rana/publication_version") == 5
        assert group.customProperty("rana/publication_id") == "pub-1"

    def test_publications_share_project_and_publications_root(self):
        first = lm.find_or_create_publication_groups(
            publication_path("Publication A", MAP_SEGMENT),
            "proj-1",
            "pub-a",
            1,
        )
        second = lm.find_or_create_publication_groups(
            publication_path("Publication B", MAP_SEGMENT),
            "proj-1",
            "pub-b",
            2,
        )
        root = QgsProject.instance().layerTreeRoot()
        project_groups = [g for g in root.children() if g.name() == "Project A"]
        assert len(project_groups) == 1
        publications_groups = [
            g for g in project_groups[0].children() if g.name() == "publications"
        ]
        assert len(publications_groups) == 1
        assert first.parent().parent() is publications_groups[0]
        assert second.parent().parent() is publications_groups[0]
        assert first is not second

    def test_same_publication_reuses_group(self):
        first = lm.find_or_create_publication_groups(self.parents, "proj-1", "pub-1", 3)
        second = lm.find_or_create_publication_groups(
            self.parents, "proj-1", "pub-1", 4
        )
        assert first is second
        assert second.customProperty("rana/publication_id") == "pub-1"
        publication = QgsProject.instance().layerTreeRoot().findGroup("Publication")
        assert publication.customProperty("rana/publication_version") == 4
        assert second.customProperty("rana/publication_version") is None

    def test_publications_with_same_name_stay_separate(self):
        first = lm.find_or_create_publication_groups(self.parents, "proj-1", "pub-1", 3)
        second = lm.find_or_create_publication_groups(
            self.parents, "proj-1", "pub-2", 3
        )
        assert first is not second
        assert first.customProperty("rana/publication_id") == "pub-1"
        assert second.customProperty("rana/publication_id") == "pub-2"


def test_open_vector_layer(tmp_path):
    gpkg = _create_test_gpkg(tmp_path, "test.gpkg", "points")
    layer = lm.open_rana_file_vector_layer(str(gpkg), "points", PARENTS, REF)
    assert layer is not None
    assert layer.isValid()
    assert layer.name() == "points"
    refs = lm.RanaFileLayerRef.from_layer(layer)
    assert refs == REF
    group = lm.find_or_create_rana_file_group(PARENTS, "proj-1")
    child_names = [
        c.layer().name() for c in group.children() if hasattr(c, "layer") and c.layer()
    ]
    assert ["points"] == child_names
    # check repeat open does not create a new layer
    lm.open_rana_file_vector_layer(str(gpkg), "points", PARENTS, REF)
    group = lm.find_or_create_rana_file_group(PARENTS, "proj-1")
    child_names = [
        c.layer().name() for c in group.children() if hasattr(c, "layer") and c.layer()
    ]
    assert ["points"] == child_names


def test_open_vector_layer_invalid(tmp_path):
    layer = lm.open_rana_file_vector_layer(
        str(tmp_path / "nonexistent.gpkg"), "nope", PARENTS, REF
    )
    assert layer is None


def test_open_rana_vector_table_invalid(tmp_path):
    gpkg = _create_test_gpkg(tmp_path, "test.gpkg", "points")

    table = lm.open_rana_file_vector_layer(str(gpkg), "missing_table", PARENTS, REF)

    assert table is None


def test_open_rana_vector_layers(tmp_path):
    gpkg = _create_test_gpkg(tmp_path, "test.gpkg", "points", "lines")
    layers = lm.open_rana_vector_layers(str(gpkg), ["points", "lines"], PARENTS, REF)
    assert len(layers) == 2
    assert {l.name() for l in layers} == {"points", "lines"}


def test_open_raster(tmp_path):
    tif = _create_test_raster(tmp_path, "dem.tif")
    layer = lm.open_rana_file_raster(str(tif), PARENTS, REF)
    assert layer is not None
    assert layer.isValid()
    assert layer.name() == "dem.tif"
    assert lm.RanaFileLayerRef.from_layer(layer) == REF
    assert lm.get_order_key(layer) == (0, "dem.tif")


def test_open_vector_layer_ignores_dirty_flags_stored_in_the_qml(tmp_path):
    """A style synced while dirty carries rana/style_dirty inside its QML.

    Reopening such a file must not restore that flag, or the layer looks
    dirty before the user has touched it (KI-004).
    """
    gpkg = _create_test_gpkg(tmp_path, "styled.gpkg", "points")
    layer_name = "points"
    styled = QgsVectorLayer(f"{gpkg}|layername={layer_name}", layer_name, "ogr")
    styled.setCustomProperty("rana/style_dirty", True)
    styled.setCustomProperty("rana/data_sync_state", "dirty")
    styled.setCustomProperty("rana/file_id", "stale/other.gpkg")
    qml_path = gpkg.parent / get_qml_name_for_layer(layer_name)
    styled.saveNamedStyle(str(qml_path))

    layer = lm.open_rana_file_vector_layer(str(gpkg), layer_name, PARENTS, REF)

    assert layer is not None
    assert not is_style_dirty(layer)
    assert not is_data_dirty(layer)
    # The stale reference in the QML must not override the real one.
    assert lm.RanaFileLayerRef.from_layer(layer) == REF


def test_open_raster_invalid(tmp_path):
    layer = lm.open_rana_file_raster(str(tmp_path / "nonexistent.tif"), PARENTS, REF)
    assert layer is None


def test_open_rana_file_wms():
    descriptor = {
        "links": [{"rel": "wms", "href": "https://example.test/wms"}],
    }
    layers = [{"code": "depth", "name": "Depth", "label": "Maximum depth"}]

    with patch.object(lm, "QgsRasterLayer") as raster_layer:
        with patch.object(lm, "add_layer_to_group") as add_layer:
            raster_layer.return_value.isValid.return_value = True
            raster_layer.return_value.name.return_value = "Depth (Maximum depth)"
            opened = lm.open_rana_file_wms(
                descriptor, layers, PARENTS + ["wms"], "proj-1"
            )

    raster_layer.assert_called_once()
    uri, name, provider = raster_layer.call_args.args
    assert "layers=depth" in uri
    assert "url=https%3A%2F%2Fexample.test%2Fwms" in uri
    assert name == "Depth (Maximum depth)"
    assert provider == "wms"
    assert opened == [raster_layer.return_value]
    group = lm.find_or_create_rana_file_group(PARENTS + ["wms"], "proj-1")
    add_layer.assert_called_once_with(
        raster_layer.return_value, group, (0, "depth (maximum depth)")
    )


@pytest.mark.parametrize(
    "descriptor, layers",
    [
        ({}, [{"code": "depth", "name": "Depth", "label": "Depth"}]),
        ({"links": [{"rel": "other", "href": "https://example.test"}]}, []),
        ({"links": [{"rel": "wms", "href": "https://example.test/wms"}]}, []),
    ],
)
def test_open_rana_file_wms_without_openable_layers(descriptor, layers):
    assert lm.open_rana_file_wms(descriptor, layers, PARENTS, "proj-1") == []


@pytest.mark.parametrize(
    "wip_replace_requested, expected_filename",
    [(True, "wip.gpkg"), (False, "schema.gpkg")],
)
def test_open_rana_schematisation_tags_loaded_group(
    wip_replace_requested: bool, expected_filename: str
):
    revision = Mock()
    type(revision).schematisation_db_filepath = PropertyMock(
        return_value="/tmp/schema.gpkg"
    )
    type(revision).schematisation_dir = PropertyMock(return_value="/tmp")
    wip_revision = Mock()
    type(wip_revision).schematisation_db_filepath = PropertyMock(
        return_value="/tmp/wip.gpkg"
    )
    type(wip_revision).schematisation_dir = PropertyMock(return_value="/tmp")

    local_schematisation = type(
        "LocalSchematisation",
        (),
        {
            "id": 42,
            "revisions": {7: revision},
            "wip_revision": wip_revision,
        },
    )()
    with patch.object(lm, "load_local_schematisation") as load:
        load.return_value = "Rana schematisation: schema"
        lm.open_rana_schematisation(
            Mock(),
            "project-id",
            local_schematisation,
            7,
            wip_replace_requested=wip_replace_requested,
            parents=["Project", "files", "folder"],
            group_name="schema",
        )

    group = lm.find_or_create_rana_file_group(
        ["Project", "files", "folder"], "project-id"
    )
    group = group.findGroup("Rana schematisation: schema")
    assert group is not None
    assert group.customProperty("rana/schematisation_id") == 42
    assert group.customProperty("rana/revision_number") == 7
    assert (
        group.customProperty("rana/schematisation_db_filepath")
        == "/tmp/" + expected_filename
    )
    assert load.call_args.kwargs["parents"] == [
        "Project",
        "files",
        "folder",
    ]
    assert load.call_args.kwargs["group_name"] == "schema"


def make_editor_load(
    removes_existing_named=None,
    honours_group_index=True,
    clears_empty_parents=False,
):
    """Mimic the schematisation editor's layer tree changes in ``load_schematisation``.

    ``clears_empty_parents`` mimics the editor's ``clear_root``: after removing the
    existing group it removes parent groups that became empty and recreates them,
    matched by name, at the end of their parent.
    """
    layers = []

    def editor_load(communication, parents, group_name, group_index=None, **kwargs):
        parent = lm.find_or_create_rana_file_group(parents, "project-id")
        if removes_existing_named is not None:
            existing = parent.findGroup(removes_existing_named)
            if existing is not None:
                parent.removeChildNode(existing)
        if clears_empty_parents:
            node = parent
            for _ in parents:
                above = node.parent()
                if node.children():
                    break
                above.removeChildNode(node)
                node = above
            parent = QgsProject.instance().layerTreeRoot()
            for name in parents:
                child = next(
                    (
                        c
                        for c in parent.children()
                        if isinstance(c, QgsLayerTreeGroup) and c.name() == name
                    ),
                    None,
                )
                parent = child if child is not None else parent.addGroup(name)
        group = QgsLayerTreeGroup(group_name)
        children = parent.children()
        parent.insertChildNode(
            len(children)
            if group_index is None or not honours_group_index
            else min(group_index, len(children)),
            group,
        )
        layer = QgsVectorLayer("Point?crs=EPSG:4326", "editor layer", "memory")
        QgsProject.instance().addMapLayer(layer, False)
        group.addLayer(layer)
        layers.append(layer)
        return group_name

    return editor_load, layers


def open_with_editor(editor_load):
    revision = Mock()
    type(revision).schematisation_db_filepath = PropertyMock(
        return_value="/tmp/schema.gpkg"
    )
    local_schematisation = type(
        "LocalSchematisation",
        (),
        {"id": 42, "revisions": {7: revision}, "wip_revision": None},
    )()
    with patch.object(lm, "load_local_schematisation", side_effect=editor_load):
        lm.open_rana_schematisation(
            Mock(),
            "project-id",
            local_schematisation,
            7,
            wip_replace_requested=False,
            parents=["Project", "files", "folder"],
            group_name="mmm.gpkg",
        )
    QCoreApplication.processEvents()
    return lm.find_or_create_rana_file_group(
        ["Project", "files", "folder"], "project-id"
    )


def test_open_rana_schematisation_is_ordered_among_file_groups():
    folder = ["Project", "files", "folder"]
    lm.find_or_create_rana_file_group(folder, "project-id")
    for name in ["aaa", "zzz"]:
        lm.find_or_create_rana_file_group([*folder, name], "project-id")
    editor_load, layers = make_editor_load()

    folder_group = open_with_editor(editor_load)

    names = [child.name() for child in folder_group.children()]
    assert names == ["aaa", "mmm.gpkg", "zzz"]
    group = folder_group.findGroup("mmm.gpkg")
    assert group is not None
    assert QgsProject.instance().mapLayer(layers[0].id()) is not None
    assert [node.layer() for node in group.findLayers()] == layers


def test_open_rana_schematisation_reopen_ignores_group_the_editor_removes():
    folder = ["Project", "files", "folder"]
    lm.find_or_create_rana_file_group(folder, "project-id")
    for name in ["aaa", "bbb", "zzz"]:
        lm.find_or_create_rana_file_group([*folder, name], "project-id")
    parent = lm.find_or_create_rana_file_group(folder, "project-id")
    parent.insertChildNode(1, QgsLayerTreeGroup("mmm.gpkg"))
    editor_load, layers = make_editor_load(removes_existing_named="mmm.gpkg")

    folder_group = open_with_editor(editor_load)

    names = [child.name() for child in folder_group.children()]
    assert names == ["aaa", "bbb", "mmm.gpkg", "zzz"]
    assert QgsProject.instance().mapLayer(layers[0].id()) is not None


def test_open_rana_schematisation_new_folder_is_keyed_as_folder():
    revision = Mock()
    type(revision).schematisation_db_filepath = PropertyMock(
        return_value="/tmp/schema.gpkg"
    )
    local_schematisation = type(
        "LocalSchematisation",
        (),
        {"id": 42, "revisions": {7: revision}, "wip_revision": None},
    )()
    lm.find_or_create_rana_file_group(["Project", "files", "aaa.gpkg"], "project-id")

    def editor_load(communication, parents, group_name, **kwargs):
        parent = lm.find_or_create_rana_file_group(
            parents, "project-id", leaf_is_file=False
        )
        parent.addGroup(group_name)
        return group_name

    with patch.object(lm, "load_local_schematisation", side_effect=editor_load):
        lm.open_rana_schematisation(
            Mock(),
            "project-id",
            local_schematisation,
            7,
            wip_replace_requested=False,
            parents=["Project", "files", "zzz_folder"],
            group_name="mmm.gpkg",
        )

    files_group = lm.find_or_create_rana_file_group(["Project", "files"], "project-id")
    names = [child.name() for child in files_group.children()]
    assert names == ["zzz_folder", "aaa.gpkg"]


def test_open_rana_schematisation_group_misplaced_by_old_editor_gets_no_key():
    folder = ["Project", "files", "folder"]
    for name in ["aaa", "zzz"]:
        lm.find_or_create_rana_file_group([*folder, name], "project-id")
    editor_load, _ = make_editor_load(honours_group_index=False)

    folder_group = open_with_editor(editor_load)

    assert layer_names(folder_group) == ["aaa", "zzz", "mmm.gpkg"]
    assert lm.get_order_key(folder_group.findGroup("mmm.gpkg")) is None


def test_open_rana_schematisation_reopen_keeps_parent_groups_in_place():
    lm.find_or_create_publication_groups(
        [*segments("Project", "publications", "Pub"), MAP_SEGMENT],
        "project-id",
        "pub",
        1,
    )
    editor_load, layers = make_editor_load(
        removes_existing_named="mmm.gpkg", clears_empty_parents=True
    )
    open_with_editor(editor_load)

    folder_group = open_with_editor(editor_load)

    project = QgsProject.instance().layerTreeRoot().findGroup("Project")
    assert layer_names(project) == ["files", "publications"]
    assert lm.get_order_key(project.findGroup("files")) == (0, "files")
    assert layer_names(folder_group) == ["mmm.gpkg"]
    assert QgsProject.instance().mapLayer(layers[-1].id()) is not None


def test_open_rana_schematisation_without_database_warns_and_loads_nothing():
    revision = Mock()
    type(revision).schematisation_db_filepath = PropertyMock(return_value=None)
    local_schematisation = type(
        "LocalSchematisation",
        (),
        {"id": 42, "revisions": {7: revision}, "wip_revision": None},
    )()
    communication = Mock()

    with patch.object(lm, "load_local_schematisation") as load:
        lm.open_rana_schematisation(
            communication,
            "project-id",
            local_schematisation,
            7,
            wip_replace_requested=False,
            parents=["Project", "files", "folder"],
            group_name="mmm.gpkg",
        )

    load.assert_not_called()
    communication.bar_warn.assert_called_once()
    assert QgsProject.instance().layerTreeRoot().findGroup("Project") is None


def test_open_publication_vector_layer_is_read_only_with_metadata(tmp_path):
    gpkg = _create_test_gpkg(tmp_path, "pub.gpkg", "pipes")
    ref = lm.RanaPublicationLayerRef(
        project_id="proj-1",
        publication_id="pub-1",
        file_id="file-1",
        node_path="node",
        descriptor_id="desc-1",
        layer_in_file="id-1",
        project_name="Flood study",
    )

    layer = lm.open_rana_publication_vector_layer(
        str(gpkg),
        "Pub points",
        publication_path("Publication", MAP_SEGMENT, PathSegment("0:folder", "folder")),
        PathSegment("2:points", "points"),
        3,
        ref,
        "pipes",
        tmp_path / "no-style.qml",
    )

    assert layer is not None
    assert layer.name() == "Pub points"
    assert layer.readOnly()
    assert layer.customProperty("rana/publication_id") == "pub-1"
    assert layer.customProperty("rana/layer_in_file") == "id-1"
    assert "layername=pipes" in layer.source()
    assert layer.customProperty("rana/project_name") == "Flood study"
    assert lm.get_order_key(layer) == (2, "points")


def test_reopening_publication_vector_layer_replaces_existing_layer(tmp_path):
    project = QgsProject.instance()
    gpkg = _create_test_gpkg(tmp_path, "pub.gpkg", "points")
    ref = lm.RanaPublicationLayerRef(
        project_id="proj-1",
        publication_id="pub-1",
        file_id="f",
        node_path="node",
        layer_in_file="points",
    )
    args = (
        str(gpkg),
        "Pub points",
        publication_path("Publication", MAP_SEGMENT, PathSegment("0:folder", "folder")),
        PathSegment("2:points", "points"),
        3,
        ref,
        "points",
        tmp_path / "no-style.qml",
    )

    first = lm.open_rana_publication_vector_layer(*args)
    first_id = first.id()
    second = lm.open_rana_publication_vector_layer(*args)

    assert second is not first
    assert first_id not in project.mapLayers()


def test_open_publication_vector_layer_without_layer_name_creates_no_group(tmp_path):
    gpkg = _create_test_gpkg(tmp_path, "pub.gpkg", "points")
    ref = lm.RanaPublicationLayerRef(
        project_id="proj-1",
        publication_id="pub-1",
        file_id="file-1",
        node_path="node",
        layer_in_file="id-1",
    )

    layer = lm.open_rana_publication_vector_layer(
        str(gpkg),
        "Pub points",
        publication_path("Publication", MAP_SEGMENT),
        PathSegment("0:points", "points"),
        3,
        ref,
        None,
        tmp_path / "no-style.qml",
    )

    assert layer is None
    assert QgsProject.instance().layerTreeRoot().findGroup("Project A") is None


def publication_layer(node_path: str, publication_id: str = "pub-1") -> QgsVectorLayer:
    layer = QgsVectorLayer("Point?crs=EPSG:4326", node_path, "memory")
    lm.RanaPublicationLayerRef(
        project_id="proj-1",
        publication_id=publication_id,
        file_id=f"file-{node_path}",
        node_path=node_path,
    ).apply_to(layer)
    QgsProject.instance().addMapLayer(layer, False)
    return layer


def stamped_publication_layer(node_path: str, version: int = 2) -> QgsVectorLayer:
    layer = publication_layer(node_path)
    lm.stamp_publication_version(layer, version)
    return layer


def open_publication_group(publication_id: str = "pub-1", version: int = 2):
    return lm.find_or_create_publication_groups(
        publication_path("Publication", MAP_SEGMENT, PathSegment("0:folder", "folder")),
        "proj-1",
        publication_id,
        version,
    )


def test_opened_version_reads_layer_property_without_tree():
    layer = stamped_publication_layer("map-1/folder/a")
    assert layer.customProperty("rana/publication_version") == 2
    assert lm.opened_publication_version(layer) == 2


def test_opened_version_survives_move_into_other_group():
    layer = stamped_publication_layer("map-1/folder/a")
    group = QgsProject.instance().layerTreeRoot().addGroup("Elsewhere")
    lm.add_layer_to_group(layer, group, (0, "a"))
    assert lm.opened_publication_version(layer) == 2


def test_opened_version_is_none_without_stamp():
    layer = publication_layer("map-1/folder/a")
    assert lm.opened_publication_version(layer) is None


def test_opened_version_is_none_for_non_integer_stamp():
    layer = publication_layer("map-1/folder/a")
    layer.setCustomProperty("rana/publication_version", "not-a-number")
    assert lm.opened_publication_version(layer) is None


def test_open_publication_vector_layer_stamps_layer_and_group_version(tmp_path):
    gpkg = _create_test_gpkg(tmp_path, "pub.gpkg", "points")
    ref = lm.RanaPublicationLayerRef(
        project_id="proj-1",
        publication_id="pub-1",
        file_id="file-1",
        node_path="node",
        layer_in_file="points",
    )

    layer = lm.open_rana_publication_vector_layer(
        str(gpkg),
        "Pub points",
        publication_path("Publication", MAP_SEGMENT),
        PathSegment("0:points", "points"),
        4,
        ref,
        "points",
        tmp_path / "no-style.qml",
    )

    assert layer is not None
    assert lm.opened_publication_version(layer) == 4
    publication = QgsProject.instance().layerTreeRoot().findGroup("Publication")
    assert publication.customProperty("rana/publication_version") == 4


def test_set_version_updates_all_matching_layers_after_reparenting():
    first = stamped_publication_layer("map-1/folder/a")
    second = publication_layer("map-1/folder/b")
    group = QgsProject.instance().layerTreeRoot().addGroup("Moved")
    lm.add_layer_to_group(second, group, (0, "b"))
    lm.set_opened_publication_version("proj-1", "pub-1", 7)
    assert lm.opened_publication_version(first) == 7
    assert lm.opened_publication_version(second) == 7


def test_set_version_updates_publication_group_by_metadata_not_name():
    open_publication_group(version=2)
    publication = QgsProject.instance().layerTreeRoot().findGroup("Publication")
    publication.setName("Renamed by user")
    lm.set_opened_publication_version("proj-1", "pub-1", 5)
    assert publication.customProperty("rana/publication_version") == 5


def test_set_version_skips_other_publications_and_plain_layers():
    other = stamped_publication_layer("map-1/folder/a", version=2)
    other_pub = publication_layer("map-1/folder/a", "pub-2")
    lm.stamp_publication_version(other_pub, 2)
    plain = QgsVectorLayer("Point?crs=EPSG:4326", "loose", "memory")
    QgsProject.instance().addMapLayer(plain, False)
    lm.set_opened_publication_version("proj-1", "pub-1", 9)
    assert lm.opened_publication_version(other) == 9
    assert lm.opened_publication_version(other_pub) == 2
    assert lm.opened_publication_version(plain) is None


def test_set_version_for_unopened_publication_is_noop():
    layer = stamped_publication_layer("map-1/folder/a")
    lm.set_opened_publication_version("proj-1", "other", 9)
    assert lm.opened_publication_version(layer) == 2


def test_find_publication_layers_includes_layer_moved_out_of_group():
    in_group = stamped_publication_layer("map-1/folder/a")
    moved = stamped_publication_layer("map-1/folder/b")
    open_publication_group()
    publication = QgsProject.instance().layerTreeRoot().findGroup("Publication")
    lm.add_layer_to_group(in_group, publication, (0, "a"))
    elsewhere = QgsProject.instance().layerTreeRoot().addGroup("Elsewhere")
    lm.add_layer_to_group(moved, elsewhere, (0, "b"))
    found = lm.find_publication_layers("proj-1", "pub-1")
    assert {layer.id() for layer in found} == {in_group.id(), moved.id()}


def test_find_publication_layers_is_empty_when_nothing_open():
    stamped_publication_layer("map-1/folder/a", version=2)
    assert lm.find_publication_layers("proj-1", "other") == []


def test_find_publication_layers_ignores_other_publications_and_projects():
    wanted = stamped_publication_layer("map-1/folder/a")
    other_publication = publication_layer("map-1/folder/b", "pub-2")
    other_project = publication_layer("map-1/folder/c")
    lm.RanaPublicationLayerRef(
        project_id="proj-2",
        publication_id="pub-1",
        file_id="file-c",
        node_path="map-1/folder/c",
    ).apply_to(other_project)
    found = lm.find_publication_layers("proj-1", "pub-1")
    assert [layer.id() for layer in found] == [wanted.id()]
    assert other_publication.id() not in {layer.id() for layer in found}


def test_opened_versions_returns_all_distinct_versions():
    stamped_publication_layer("map-1/folder/a", version=2)
    stamped_publication_layer("map-1/folder/b", version=3)
    stamped_publication_layer("map-1/folder/c", version=3)
    assert lm.opened_publication_versions("proj-1", "pub-1") == {2, 3}


def test_opened_versions_skips_unstamped_layers():
    stamped_publication_layer("map-1/folder/a", version=5)
    publication_layer("map-1/folder/b")
    assert lm.opened_publication_versions("proj-1", "pub-1") == {5}


def test_opened_versions_is_empty_when_nothing_open():
    stamped_publication_layer("map-1/folder/a", version=2)
    assert lm.opened_publication_versions("proj-1", "other") == set()


def test_opened_versions_ignores_other_publications():
    stamped_publication_layer("map-1/folder/a", version=2)
    other = publication_layer("map-1/folder/b", "pub-2")
    lm.stamp_publication_version(other, 9)
    assert lm.opened_publication_versions("proj-1", "pub-1") == {2}


def test_publication_order_key_falls_back_to_name_for_plain_key():
    assert lm.publication_order_key(PathSegment("Folder", "Folder B")) == (
        0,
        "folder b",
    )


@pytest.mark.parametrize(
    "siblings, key, expected_index",
    [
        ([], (1, "a"), 0),
        ([(0, "a"), (2, "c"), (3, "d")], (1, "b"), 1),
        ([(0, "a"), (2, "c"), (3, "d")], (0, "z"), 1),
        ([(0, "a"), (2, "c"), (3, "d")], (9, "z"), 3),
        ([None, (5, "e"), None], (1, "b"), 1),
        ([(0, "a"), None, None], (1, "b"), 3),
    ],
)
def test_order_key_insert_index(siblings, key, expected_index):
    assert lm.order_key_insert_index(siblings, key) == expected_index


def test_order_key_round_trips_through_group():
    group = QgsLayerTreeGroup("files")
    lm.set_order_key(group, (1, "publications"))
    assert lm.get_order_key(group) == (1, "publications")


def test_order_key_round_trips_through_layer():
    layer = QgsVectorLayer("Point?crs=EPSG:4326", "test", "memory")
    lm.set_order_key(layer, (0, "folder"))
    assert lm.get_order_key(layer) == (0, "folder")


def test_get_order_key_is_none_when_absent():
    assert lm.get_order_key(QgsLayerTreeGroup("g")) is None


@pytest.mark.parametrize(
    "raw",
    ["not json", "[1]", '["a", "b"]', '[1, "a", 2]', '{"a": 1}', "null"],
)
def test_get_order_key_is_none_for_malformed_value(raw):
    group = QgsLayerTreeGroup("g")
    group.setCustomProperty("rana/order_key", raw)
    assert lm.get_order_key(group) is None


def make_memory_layer(name: str) -> QgsVectorLayer:
    return QgsVectorLayer("Point?crs=EPSG:4326", name, "memory")


def layer_names(group) -> list[str]:
    return [child.name() for child in group.children()]


def test_add_layer_to_group_inserts_before_greater_key():
    group = QgsProject.instance().layerTreeRoot().addGroup("G")
    lm.add_layer_to_group(make_memory_layer("b"), group, (0, "b"))
    first = make_memory_layer("a")
    lm.add_layer_to_group(first, group, (0, "a"))
    lm.add_layer_to_group(make_memory_layer("c"), group, (1, "a"))
    assert layer_names(group) == ["a", "b", "c"]
    assert lm.get_order_key(first) == (0, "a")


def test_add_layer_to_group_never_moves_unkeyed_siblings():
    group = QgsProject.instance().layerTreeRoot().addGroup("G")
    unkeyed = make_memory_layer("zzz")
    QgsProject.instance().addMapLayer(unkeyed, False)
    group.addLayer(unkeyed)
    lm.add_layer_to_group(make_memory_layer("b"), group, (0, "b"))
    lm.add_layer_to_group(make_memory_layer("a"), group, (0, "a"))
    assert layer_names(group) == ["zzz", "a", "b"]


def test_add_layer_to_group_replacement_uses_new_key_position(tmp_path):
    gpkg = _create_test_gpkg(tmp_path, "r.gpkg", "points")
    group = QgsProject.instance().layerTreeRoot().addGroup("G")

    def open_points():
        return QgsVectorLayer(f"{gpkg}|layername=points", "x", "ogr")

    lm.add_layer_to_group(open_points(), group, (0, "a"))
    lm.add_layer_to_group(make_memory_layer("y"), group, (0, "b"))
    second = open_points()
    lm.add_layer_to_group(second, group, (0, "c"))
    assert layer_names(group) == ["y", "x"]
    assert lm.get_order_key(second) == (0, "c")


def map_group_with_folder_and_layers(*opened: str):
    """Open folder F (index 1) and layers A (0) and B (2) of one map in the given order."""
    for name in opened:
        if name == "F":
            lm.find_or_create_publication_groups(
                publication_path("Pub", MAP_SEGMENT, PathSegment("1:f", "F")),
                "p",
                "pub",
                1,
            )
            continue
        map_group = lm.find_or_create_publication_groups(
            publication_path("Pub", MAP_SEGMENT), "p", "pub", 1
        )
        key = (0, "a") if name == "A" else (2, "b")
        lm.add_layer_to_group(make_memory_layer(name), map_group, key)
    return QgsProject.instance().layerTreeRoot().findGroup("Map")


@pytest.mark.parametrize(
    "opened",
    [("F", "A", "B"), ("A", "B", "F"), ("B", "F", "A")],
)
def test_layers_and_folders_of_a_map_interleave_by_manifest_index(opened):
    assert layer_names(map_group_with_folder_and_layers(*opened)) == ["A", "F", "B"]


def test_open_file_vector_layer_order_key_is_lowercased_name(tmp_path):
    gpkg = _create_test_gpkg(tmp_path, "k.gpkg", "Points")
    layer = lm.open_rana_file_vector_layer(str(gpkg), "Points", PARENTS, REF)
    assert layer is not None
    assert lm.get_order_key(layer) == (0, "points")


def test_open_publication_raster_with_metadata_and_order_key(tmp_path):
    tif = _create_test_raster(tmp_path, "dem.tif")
    ref = lm.RanaPublicationLayerRef(
        project_id="proj-1",
        publication_id="pub-1",
        file_id="file-1",
        node_path="node",
    )

    layer = lm.open_rana_publication_raster(
        str(tif),
        "DEM",
        publication_path("Publication", MAP_SEGMENT),
        PathSegment("2:dem", "dem"),
        5,
        ref,
        tmp_path / "no-style.qml",
    )

    assert layer is not None
    assert layer.customProperty("rana/publication_id") == "pub-1"
    assert lm.opened_publication_version(layer) == 5
    assert lm.get_order_key(layer) == (2, "dem")
    publication = QgsProject.instance().layerTreeRoot().findGroup("Publication")
    assert publication.findLayer(layer.id()) is not None


def nested_names(node) -> list:
    return [
        (child.name(), nested_names(child))
        if isinstance(child, QgsLayerTreeGroup)
        else child.name()
        for child in node.children()
    ]


def test_out_of_order_arrival_produces_browser_tree_order(tmp_path):
    x_gpkg = _create_test_gpkg(tmp_path, "x.gpkg", "pts")
    y_gpkg = _create_test_gpkg(tmp_path, "y.gpkg", "pts")
    top_tif = _create_test_raster(tmp_path, "top.tif")
    pub_ref = lm.RanaPublicationLayerRef(
        project_id="proj-1",
        publication_id="pub-1",
        file_id="file-1",
        node_path="node",
        layer_in_file="pub",
    )

    lm.open_rana_file_vector_layer(
        str(x_gpkg), "pts", ["Project A", "files", "b", "x.gpkg"], REF
    )
    lm.open_rana_publication_vector_layer(
        str(_create_test_gpkg(tmp_path, "p.gpkg", "pub")),
        "pub",
        publication_path("Publication A", MAP_SEGMENT),
        PathSegment("0:pub", "pub"),
        1,
        pub_ref,
        "pub",
        tmp_path / "no-style.qml",
    )
    lm.open_rana_file_vector_layer(
        str(y_gpkg), "pts", ["Project A", "files", "a", "y.gpkg"], REF
    )
    lm.open_rana_file_raster(str(top_tif), ["Project A", "files", "top.tif"], REF)

    project = QgsProject.instance().layerTreeRoot().findGroup("Project A")
    files = project.findGroup("files")
    assert [child.name() for child in project.children()] == ["files", "publications"]
    assert nested_names(files) == [
        ("a", [("y.gpkg", ["pts"])]),
        ("b", [("x.gpkg", ["pts"])]),
        ("top.tif", ["top.tif"]),
    ]


def test_user_added_layer_stays_put_while_rana_layers_open_around_it(tmp_path):
    gpkg = _create_test_gpkg(tmp_path, "multi.gpkg", "alpha", "bravo", "delta", "zulu")

    def open_layer(name):
        return lm.open_rana_file_vector_layer(
            str(gpkg), name, ["Project A", "files", "multi.gpkg"], REF
        )

    open_layer("alpha")
    open_layer("delta")
    group = QgsProject.instance().layerTreeRoot().findGroup("multi.gpkg")
    user = make_memory_layer("user")
    QgsProject.instance().addMapLayer(user, False)
    group.insertLayer(1, user)

    open_layer("bravo")
    open_layer("zulu")

    assert layer_names(group) == ["alpha", "user", "bravo", "delta", "zulu"]
    assert group.children()[1] is group.findLayer(user.id())


def test_find_opened_publication_layers_skips_unstamped_layers():
    stamped = stamped_publication_layer("map-1/folder/a")
    publication_layer("map-1/folder/b")
    found = lm.find_opened_publication_layers("proj-1", "pub-1")
    assert [layer.id() for layer in found] == [stamped.id()]


def test_remove_publication_groups_removes_emptied_rana_ancestors():
    root = QgsProject.instance().layerTreeRoot()
    unrelated = root.addGroup("Mine")
    open_publication_group()

    lm.remove_publication_groups("proj-1", "pub-1")

    assert root.children() == [unrelated]


def test_remove_publication_groups_keeps_ancestors_shared_with_other_publication():
    open_publication_group()
    other = open_publication_group("pub-2")

    lm.remove_publication_groups("proj-1", "pub-1")

    assert lm.find_publication_root_groups("proj-1", "pub-1") == []
    assert lm.find_publication_root_groups("proj-1", "pub-2") != []
    assert other.parent() is not None
