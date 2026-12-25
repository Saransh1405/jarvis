"""HTTP API for the Usage screen: tokens and cost per day and per step type."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel

from jarvis_ai.user_settings.tz import resolve_zone

router = APIRouter()


class UsageDay(BaseModel):
    date: str
    calls: int = 0
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


class UsageStep(BaseModel):
    step_type: str
    calls: int
    tokens: int
    cost_usd: float


class UsageSummary(BaseModel):
    days: list[UsageDay]
    by_step: list[UsageStep]
    today: UsageDay
    total: UsageDay
    unpriced_calls: int


def _user_id(request: Request, x_user_id: str | None) -> str:
    if getattr(request.app.state, "db_pool", None) is None:
        return x_user_id or ""
    if not x_user_id:
        raise HTTPException(status_code=401, detail="user_id required")
    return x_user_id


def _empty_days(n: int, zone: ZoneInfo) -> list[UsageDay]:
    today = datetime.now(zone).date()
    return [UsageDay(date=(today - timedelta(days=i)).isoformat()) for i in range(n - 1, -1, -1)]


@router.get("/api/v1/usage", response_model=UsageSummary)
async def usage_summary(
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
    days: int = Query(default=14, ge=1, le=90),
    tz: str = Query(default="UTC", max_length=64),
) -> UsageSummary:
    user_id = _user_id(request, x_user_id)
    zone = resolve_zone(tz)
    series = _empty_days(days, zone)
    pool = getattr(request.app.state, "db_pool", None)
    if pool is None or not user_id:
        empty = UsageDay(date=series[-1].date)
        return UsageSummary(days=series, by_step=[], today=empty, total=UsageDay(date=""), unpriced_calls=0)

    # Days are worked out here: Postgres may not know the older zone names browsers send (Asia/Calcutta).
    starts = [datetime.combine(date.fromisoformat(d.date), time(), tzinfo=zone) for d in series]
    since = starts[0]
    rows = await pool.fetch(
        """
        SELECT width_bucket(created_at, $3::timestamptz[]) AS day,
               COUNT(*) AS calls,
               COALESCE(SUM(input_tokens), 0) AS input_tokens,
               COALESCE(SUM(cached_tokens), 0) AS cached_tokens,
               COALESCE(SUM(output_tokens), 0) AS output_tokens,
               COALESCE(SUM(cost_usd), 0) AS cost_usd
        FROM llm_usage
        WHERE user_id = $1 AND created_at >= $2
        GROUP BY day
        """,
        user_id,
        since,
        starts,
    )
    by_day = {r["day"]: r for r in rows}  # 1 is the first day
    for number, d in enumerate(series, 1):
        r = by_day.get(number)
        if r:
            d.calls = int(r["calls"])
            d.input_tokens = int(r["input_tokens"])
            d.cached_tokens = int(r["cached_tokens"])
            d.output_tokens = int(r["output_tokens"])
            d.cost_usd = float(r["cost_usd"])

    steps = await pool.fetch(
        """
        SELECT step_type, COUNT(*) AS calls,
               COALESCE(SUM(input_tokens + output_tokens), 0) AS tokens,
               COALESCE(SUM(cost_usd), 0) AS cost_usd,
               COUNT(*) FILTER (WHERE cost_usd IS NULL) AS unpriced
        FROM llm_usage
        WHERE user_id = $1 AND created_at >= $2
        GROUP BY step_type
        ORDER BY tokens DESC
        """,
        user_id,
        since,
    )
    total = UsageDay(
        date="",
        calls=sum(d.calls for d in series),
        input_tokens=sum(d.input_tokens for d in series),
        cached_tokens=sum(d.cached_tokens for d in series),
        output_tokens=sum(d.output_tokens for d in series),
        cost_usd=round(sum(d.cost_usd for d in series), 8),
    )
    return UsageSummary(
        days=series,
        by_step=[
            UsageStep(step_type=s["step_type"], calls=int(s["calls"]), tokens=int(s["tokens"]), cost_usd=float(s["cost_usd"]))
            for s in steps
        ],
        today=series[-1],
        total=total,
        unpriced_calls=sum(int(s["unpriced"]) for s in steps),
    )
