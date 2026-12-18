"Reading statistics endpoints."

from datetime import date

from sqlalchemy import select

from lute.db import db
from lute.models.language import Language
from lute.stats.service import get_chart_data, get_reading_streak, get_table_data
from lute.api.blueprint import api_blueprint
from lute.api.stats.schemas import StatsOut

bp = api_blueprint("Stats", __name__, url_prefix="/stats")


def _reading_days(chart_data):
    # The chart data starts with a zero day before the first read.
    return [
        {
            "date": date.fromisoformat(d["readdate"]),
            "words": d["wordcount"],
            "running_total": d["runningTotal"],
        }
        for d in chart_data[1:]
    ]


@bp.route("", methods=["GET"])
@bp.response(200, StatsOut)
def get_stats():
    "Words read per language, by period and by day, and the reading streak."
    session = db.session
    ids = dict(session.execute(select(Language.name, Language.id)).all())
    counts = {t["name"]: t["counts"] for t in get_table_data(session)}
    chart = get_chart_data(session)
    languages = [
        {
            "language_id": ids[name],
            "name": name,
            "words_read": {
                "today": c["day"],
                "week": c["week"],
                "month": c["month"],
                "year": c["year"],
                "total": c["total"],
            },
            "days": _reading_days(chart[name]),
        }
        for name, c in sorted(counts.items())
    ]
    return {"reading_streak": get_reading_streak(session), "languages": languages}
