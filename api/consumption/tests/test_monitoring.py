import json
from pathlib import Path

from api.weather.tests.conftest import db_conn  # noqa: F401 (fixture)

GRAFANA = Path(__file__).parents[3] / "monitoring" / "grafana"


def test_every_database_query_of_grafana_runs(db_conn):
    dashboard = json.loads((GRAFANA / "dashboards" / "solarcast.json").read_text(encoding="utf-8"))
    alerts = json.loads((GRAFANA / "provisioning" / "alerting" / "alerts.yml").read_text(encoding="utf-8"))
    queries = [t["rawSql"] for p in dashboard["panels"] for t in p.get("targets", []) if "rawSql" in t]
    queries += [d["model"]["rawSql"] for g in alerts["groups"] for r in g["rules"]
                for d in r["data"] if "rawSql" in d["model"]]
    assert len(queries) == 9
    for sql in queries:
        rows = db_conn.execute(sql).fetchall()
        if not sql.endswith("ORDER BY day"):  # the daily chart has one row per day
            assert len(rows) == 1, sql
