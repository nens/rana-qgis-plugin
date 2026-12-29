# -*- coding: utf-8 -*-
import csv
from typing import Dict, List

from qgis.core import (
    QgsProcessingAlgorithm,
    QgsProcessingParameterFile,
    QgsProcessingParameterFileDestination,
)
from qgis.PyQt.QtCore import QCoreApplication
from sqlalchemy.orm import Session
from sqlalchemy.sql import text
from threedi_schema import ThreediDatabase, constants, models


class DWFCalculatorAlgorithm(QgsProcessingAlgorithm):
    OUTPUT = "OUTPUT"
    INPUT = "INPUT"

    def initAlgorithm(self, config):
        """
        Here we define the inputs and output of the algorithm, along
        with some other properties.
        """

        self.addParameter(
            QgsProcessingParameterFile(
                self.INPUT,
                self.tr("Input geopackage (.gpkg)"),
                extension="gpkg",
            )
        )

        self.addParameter(
            QgsProcessingParameterFileDestination(
                self.OUTPUT, self.tr("Output CSV"), "csv(*.csv)"
            )
        )

    def processAlgorithm(self, parameters, context, feedback):
        """
        Here is where the processing itself takes place.
        """

        geopackage_path = self.parameterAsFile(parameters, self.INPUT, context)
        output_csv = self.parameterAsFileOutput(parameters, self.OUTPUT, context)

        threedi_db = ThreediDatabase(geopackage_path)
        session = threedi_db.get_session()

        simulation_template_settings = session.query(
            models.SimulationTemplateSettings
        ).first()
        inflow_type = (
            simulation_template_settings.use_0d_inflow
            if simulation_template_settings
            else None
        )
        if inflow_type in [
            constants.InflowType.SURFACE,
            constants.InflowType.IMPERVIOUS_SURFACE,
        ]:
            dwf_list = self._generate_dwf_lateral_json(session=session)
        else:
            feedback.pushWarning(
                self.tr(
                    "0D inflow is not enabled in the simulation template settings, no dry weather flow is generated"
                )
            )
            dwf_list = []

        self._dwf_json_to_csv(dwf_list=dwf_list, output_csv_file=output_csv)

        session.close()

        return {self.OUTPUT: output_csv}

    def name(self):
        """
        Returns the algorithm name, used for identifying the algorithm. This
        string should be fixed for the algorithm, and must not be localised.
        The name should be unique within each provider. Names should contain
        lowercase alphanumeric characters only and no spaces or other
        formatting characters.
        """
        return "DWFCalculator"

    def displayName(self):
        """
        Returns the translated algorithm name, which should be used for any
        user-visible display of the algorithm name.
        """
        return self.tr("DWF Calculator")

    def group(self):
        return "Pre-process simulation inputs"

    def groupId(self):
        return "pre_process_sim_inputs"

    def shortHelpString(self):
        help_string = """
        Calculate dry weather flow on connection nodes from the dry weather flow and its distributions in a model schematisation. Produces a csv with a 24-hour timeseries per lateral, starting at midnight UTC with hourly values.
        Input geopackage: valid geopackage containing the schematisation of a Rana HCC model. \n
        Output CSV: csv file to which the output 1d laterals are saved. Upload it on the Dry Weather Flow page of the simulation wizard; the timeseries is repeated every day and the simulation start and end time determine which part of it is used.
        """

        return self.tr(help_string)

    def tr(self, string):
        return QCoreApplication.translate("Processing", string)

    def createInstance(self):
        return DWFCalculatorAlgorithm()

    def _read_dfw_distribution(self, session: Session) -> Dict[int, List[float]]:
        """Reads dry weather flow distributions"""
        query = text(
            """
        SELECT id, distribution
        FROM dry_weather_flow_distribution
        """
        )
        dwf_distributions = {}
        for id, distribution in session.execute(query):
            distr_vals = [float(val) for val in distribution.split(",")]
            # Only add distributions with exactly 24 values, the modelchecker should prevent such distributions
            if len(distr_vals) == 24:
                # Calculation core expects 25 values, therefore the first value is added to the end
                dwf_distributions[id] = distr_vals + [distr_vals[0]]
        return dwf_distributions

    def _generate_dwf_lateral_json(self, session):
        dwf_per_node = self._read_dwf_per_node(session)
        dwf_distributions = self._read_dfw_distribution(session)
        # 24-hour timeseries starting at midnight, one timestep per distribution value
        dwf_time = [3600 * h for h in range(0, 25)]

        dwf_laterals = []

        # Generate lateral for each connection node
        for node_id, node_dwf_list in dwf_per_node.items():
            for dwf, interpolate, distribution_id in node_dwf_list:
                # Skip on undefined or missing distribution_id, the modelchecker should prevent this
                if distribution_id not in dwf_distributions:
                    continue

                # factor is defined in percentage, therefore a division by 100 is applied
                values = "\n".join(
                    f"{timestep},{dwf * factor / 100 / 3600}"
                    for timestep, factor in zip(
                        dwf_time, dwf_distributions[distribution_id]
                    )
                )
                dwf_laterals.append(
                    dict(
                        offset=0,
                        values=values,
                        units="m3/s",
                        connection_node=node_id,
                        interpolate=bool(interpolate),
                    )
                )

        return dwf_laterals

    def _dwf_json_to_csv(self, dwf_list, output_csv_file):
        with open(output_csv_file, "w", newline="") as csv_file:
            writer = csv.writer(csv_file)
            writer.writerow(["id", "connection_node_id", "timeseries"])
            for i, row in enumerate(dwf_list):
                lat_id = i
                connection_node_id = row["connection_node"]
                timeseries = row["values"]
                writer.writerow([str(lat_id), str(connection_node_id), timeseries])

    def _read_dwf_per_node(
        self, session: Session
    ) -> dict[int, list[int, float, int, int]]:
        """Obtains the dry weather flow in m3/d per connection node from a Rana model.
        The data is sorted per connection node and split per distribution id
        and interpolation type.
        """
        # First get the unique connection node ids
        unique_ids_query = text(
            """SELECT DISTINCT connection_node_id
        FROM dry_weather_flow_map AS map
        JOIN dry_weather_flow AS surf
        ON surf.id = map.dry_weather_flow_id
        WHERE surf.daily_total IS NOT NULL
            AND surf.multiplier != 0
            AND surf.multiplier IS NOT NULL
            AND map.percentage IS NOT NULL
        ORDER BY connection_node_id
        """
        )
        connection_node_ids = [id for (id,) in session.execute(unique_ids_query)]

        # Get the DWF data
        query = text(
            """
        SELECT map.connection_node_id,
            (surf.daily_total * surf.multiplier * map.percentage / 100) / 1000 AS dwf,
            surf.interpolate AS interpolate,
            surf.dry_weather_flow_distribution_id AS dwf_distribution_id
        FROM dry_weather_flow AS surf
        JOIN dry_weather_flow_map AS map
        ON surf.id = map.dry_weather_flow_id
        WHERE surf.daily_total IS NOT NULL
            AND surf.multiplier != 0
            AND surf.multiplier IS NOT NULL
            AND map.percentage IS NOT NULL
        """
        )

        # Build DWF per node dictionary
        dwf_per_node: dict = {id: [] for id in connection_node_ids}
        for (
            connection_node_id,
            dwf,
            interpolate,
            dwf_distribution_id,
        ) in session.execute(query):
            for i, (_, interp, distribution_id) in enumerate(
                dwf_per_node[connection_node_id]
            ):
                if (interpolate == interp) and (dwf_distribution_id == distribution_id):
                    # Same distribution and interpolation type, add dwf to existing value
                    dwf_per_node[connection_node_id][i][0] += dwf
                    break
            else:
                # New distribution or interpolation type, add new entry to list
                dwf_per_node[connection_node_id].append(
                    [dwf, interpolate, dwf_distribution_id]
                )

        return dwf_per_node
