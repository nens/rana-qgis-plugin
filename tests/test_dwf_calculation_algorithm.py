import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from rana_qgis_plugin.processing.dwf_calculation_algorithm import (
    DWFCalculatorAlgorithm,
)

# Factor equals the hour of the day, so the expected values show which hour was picked
HOURLY_DISTRIBUTION = [float(hour) for hour in range(24)]


@pytest.fixture
def algorithm():
    return DWFCalculatorAlgorithm()


@pytest.fixture
def session():
    with Session(create_engine("sqlite://")) as session:
        session.execute(
            text(
                """
                CREATE TABLE dry_weather_flow (
                    id INTEGER PRIMARY KEY,
                    daily_total REAL,
                    multiplier REAL,
                    interpolate BOOLEAN,
                    dry_weather_flow_distribution_id INTEGER
                )
                """
            )
        )
        session.execute(
            text(
                """
                CREATE TABLE dry_weather_flow_map (
                    id INTEGER PRIMARY KEY,
                    connection_node_id INTEGER,
                    dry_weather_flow_id INTEGER,
                    percentage REAL
                )
                """
            )
        )
        session.execute(
            text(
                "CREATE TABLE dry_weather_flow_distribution (id INTEGER PRIMARY KEY, distribution TEXT)"
            )
        )
        yield session


def add_dwf(session, dry_weather_flows, maps, distributions):
    session.execute(
        text(
            "INSERT INTO dry_weather_flow VALUES (:id, :daily_total, :multiplier, :interpolate, :distribution_id)"
        ),
        dry_weather_flows,
    )
    session.execute(
        text(
            "INSERT INTO dry_weather_flow_map VALUES (:id, :connection_node_id, :dry_weather_flow_id, :percentage)"
        ),
        maps,
    )
    session.execute(
        text("INSERT INTO dry_weather_flow_distribution VALUES (:id, :distribution)"),
        [
            {"id": id, "distribution": ",".join(str(value) for value in values)}
            for id, values in distributions
        ],
    )


def parse_values(values):
    return [
        (int(timestep), float(value))
        for timestep, value in (line.split(",") for line in values.splitlines())
    ]


def test_generate_dwf_lateral_json(algorithm, session):
    add_dwf(
        session,
        dry_weather_flows=[
            # daily_total in l/d
            dict(
                id=1, daily_total=120, multiplier=10, interpolate=0, distribution_id=1
            ),
            dict(
                id=2, daily_total=120, multiplier=10, interpolate=0, distribution_id=1
            ),
            dict(
                id=3, daily_total=120, multiplier=10, interpolate=0, distribution_id=99
            ),
            dict(
                id=4, daily_total=120, multiplier=10, interpolate=0, distribution_id=2
            ),
        ],
        maps=[
            dict(id=1, connection_node_id=7, dry_weather_flow_id=1, percentage=50),
            dict(id=2, connection_node_id=7, dry_weather_flow_id=2, percentage=100),
            dict(id=3, connection_node_id=8, dry_weather_flow_id=3, percentage=100),
            dict(id=4, connection_node_id=9, dry_weather_flow_id=4, percentage=100),
        ],
        distributions=[(1, HOURLY_DISTRIBUTION), (2, [1.0] * 23)],
    )

    laterals = algorithm._generate_dwf_lateral_json(session=session)

    # Node 8 has a missing distribution, node 9 a distribution without 24 values
    assert [lateral["connection_node"] for lateral in laterals] == [7]
    values = parse_values(laterals[0]["values"])
    assert [timestep for timestep, _ in values] == [3600 * h for h in range(25)]
    # 1.8 m3/d, the first value is repeated at midnight of the next day
    assert [value for _, value in values] == pytest.approx(
        [1.8 * factor / 100 / 3600 for factor in HOURLY_DISTRIBUTION + [0.0]]
    )


def test_generate_dwf_lateral_json_splits_on_distribution(algorithm, session):
    add_dwf(
        session,
        dry_weather_flows=[
            dict(
                id=1, daily_total=120, multiplier=10, interpolate=0, distribution_id=1
            ),
            dict(
                id=2, daily_total=120, multiplier=10, interpolate=0, distribution_id=2
            ),
        ],
        maps=[
            dict(id=1, connection_node_id=7, dry_weather_flow_id=1, percentage=100),
            dict(id=2, connection_node_id=7, dry_weather_flow_id=2, percentage=100),
        ],
        distributions=[(1, HOURLY_DISTRIBUTION), (2, [100 / 24] * 24)],
    )

    laterals = algorithm._generate_dwf_lateral_json(session=session)

    assert [lateral["connection_node"] for lateral in laterals] == [7, 7]
    # Compare the 01:00 value of both laterals
    assert sorted(
        parse_values(lateral["values"])[1][1] for lateral in laterals
    ) == pytest.approx([1.2 * 1.0 / 100 / 3600, 1.2 * (100 / 24) / 100 / 3600])
