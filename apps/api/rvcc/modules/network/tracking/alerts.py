"""Alert conditions for internet usage. The alerts module raises/clears them and never repeats a
notification while the same key stays reported (see AlertCondition).

Keys carry what makes them unique, so each threshold notifies once:
  network:plan:<provider>:<cycle start>:<pct>   highest plan threshold reached this cycle
  network:daily:<provider|all>:<date>           more than the daily limit today
  network:device:<id>:<date>                    a device far above its usual daily use today
  network:collector:wan / :devices              WAN collection stale / device data stale
  network:archive / network:sync                archive unreadable / import failing
"""

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rvcc.core.contract import AlertCondition

from ..settings import NetworkSettings
from . import report as r
from .models import DeviceDaily, NetDevice
from . import timeline
from .zones import local_day

MODULE = "network"


def _gb(b: float) -> str:
    return f"{b / 1e9:.1f} GB"


async def alert_conditions(session: AsyncSession, registry) -> list[AlertCondition]:
    try:
        s = NetworkSettings.model_validate(registry.settings_for("network") if registry is not None else {})
    except Exception:
        s = NetworkSettings()
    return await conditions(session, s, r.utcnow())


async def conditions(session: AsyncSession, s: NetworkSettings, now) -> list[AlertCondition]:
    out: list[AlertCondition] = []
    st = await r.collector_status(session)
    if not st:
        return out  # the archive was never imported: nothing to say
    z = await timeline.load(session, s)
    today = local_day(now, z)

    # Collection, archive and import health
    h = r.health(st, now, s)
    if s.alert_collector_minutes:
        if h["archive"]["state"] == "error":
            out.append(AlertCondition("network:archive", "warning", "Network archive unavailable",
                                      f"{h['archive']['error'] or ''} Usage history is kept; new usage is not imported "
                                      "until the archive is readable again.".strip(), MODULE))
        elif h["sync"]["state"] == "error":
            out.append(AlertCondition("network:sync", "warning", "Network usage import failing",
                                      h["sync"]["error"] or "", MODULE))
        if h["wan_collection"]["state"] == "stale":
            at = h["wan_collection"]["at"]
            out.append(AlertCondition("network:collector:wan", "warning", "Internet usage not being collected",
                                      f"The archive's newest WAN statistics are from {at.astimezone(z.zone_at(at)):%b %d %H:%M}. "
                                      "Check the rvcc-archive container.", MODULE))
    if s.alert_stale_minutes and h["device_collection"]["state"] == "stale":
        at = h["device_collection"]["at"]
        out.append(AlertCondition("network:collector:devices", "info", "Device traffic data is stale",
                                  f"Newest device data is from {at.astimezone(z.zone_at(at)):%b %d %H:%M}. WAN totals are not affected.",
                                  MODULE))

    # Plans: thresholds and daily limits per provider
    plans = await r.plan_status(session, s, now)
    ifaces = r.interfaces(s)
    days = await r.wan_by_day(session, list(ifaces.values()), today, today, z)
    today_by = {prov: sum(days.get(today, {}).get(i, [0, 0])) for prov, i in ifaces.items()}
    for p in plans:
        if p["pct"] is not None:
            reached = [t for t in p["warn_pcts"] if p["pct"] >= t]
            if reached:
                top = max(reached)
                sev = "critical" if top >= 100 else "warning"
                out.append(AlertCondition(
                    f"network:plan:{p['provider']}:{p['cycle_start']}:{top}", sev,
                    f"{p['display_name']}: {p['pct']:.0f}% of the data plan used",
                    f"{p['used_gb']:.1f} of {p['allowance_gb']:g} GB this cycle, {p['days_remaining']:.0f} days left. "
                    + (f"Projected {p['projected_gb']:.0f} GB by {p['cycle_end']}." if p.get("projected_gb") is not None
                     else "Not enough monitored history yet for a projection."), MODULE))
        if p["daily_alert_gb"] and today_by[p["provider"]] > p["daily_alert_gb"] * 1e9:
            out.append(AlertCondition(f"network:daily:{p['provider']}:{today}", "warning",
                                      f"{p['display_name']}: heavy use today",
                                      f"{_gb(today_by[p['provider']])} today (limit {p['daily_alert_gb']:g} GB).", MODULE))
    total_today = sum(today_by.values())
    if s.alert_daily_gb and total_today > s.alert_daily_gb * 1e9:
        out.append(AlertCondition(f"network:daily:all:{today}", "warning", "Heavy internet use today",
                                  f"{_gb(total_today)} today on Starlink and Cellular (limit {s.alert_daily_gb:g} GB).", MODULE))

    # Unusual device usage: today vs its average over the previous 14 days
    if s.alert_device_factor:
        tot = await r.device_totals(session, today, today, z)
        hist = {k: (v, n) for k, v, n in (await session.execute(
            select(DeviceDaily.device_key, func.sum(DeviceDaily.rx_bytes + DeviceDaily.tx_bytes),
                   func.count(func.distinct(DeviceDaily.day)))
            .where(DeviceDaily.day >= today - timedelta(days=14), DeviceDaily.day < today)
            .group_by(DeviceDaily.device_key))).all()}
        cov = await r.day_coverage(session, today - timedelta(days=14), today - timedelta(days=1), z)
        monitored_days = sum(float(c) for c in cov.values()) / 100  # only monitored days count towards "usual"
        names = {d.id: d for d in (await session.execute(select(NetDevice))).scalars()}
        for key, (rx, tx, dev_id, _ip) in tot.items():
            if dev_id is None or dev_id not in names or names[dev_id].hidden:
                continue
            used = rx + tx
            past, _n = hist.get(key) or (0, 0)
            avg = float(past or 0) / monitored_days if monitored_days >= 3 else 0  # needs a few days of history first
            if used >= s.alert_device_min_gb * 1e9 and avg > 0 and used >= s.alert_device_factor * avg:
                out.append(AlertCondition(f"network:device:{dev_id}:{today}", "info",
                                          f"Unusual usage: {r.display_name(names[dev_id])}",
                                          f"{_gb(used)} today, about {used / avg:.0f}× its usual {_gb(avg)} a day (estimated).",
                                          MODULE))
    return out
