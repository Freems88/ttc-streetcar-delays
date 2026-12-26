"""Daily trend series for the Trends page: one value per route per day, for several measures
and time-of-day bands, all measured against the SAME baseline (the current window's clean
runs and signal-approach clean times) so days compare fairly. Rebuilt in full every night,
so past days shift a little while the baseline settles.

Bands: "all" (everything but overnight), "am" (weekday 6-10) and "pm" (weekday 3-7 pm).
Weekends only have "all".

Measures, per route:
  delay  minutes a typical trip loses to delays: the sum over the route's usual track of the
         day's mean time minus the clean run, averaged over its directions. The usual track is
         the pattern's slices measured on at least REGULAR_SHARE of the days it ran in the window,
         so a long-running change (a branch turning back early) is measured on the track common
         to before and after rather than scaled up from a different trip. A day that measured
         under PARTIAL_SHARE of the usual track (a detour) is scaled up from what it did measure
         (needs half) and listed in "partial" so the page can mark it.
  sig    average seconds a streetcar loses per signal it approaches, beyond that approach's
         clean time; and held, the share held 90 s+. Approaches with a stop in them are left
         out (boarding time would count as signal delay). Every day is measured on the same
         signals in the same proportions (_signals), so a branch turning back early doesn't
         move the line just by dropping signals. Split by transit priority: "tsp",
         "notsp", "any". The two splits are different signals, so compare each with itself
         over time rather than with each other.
  ewt    excess wait at stops, minutes (as the waits view, over all the route's stops)
  short  share of trips short-turned (all day only)
  fleet  vehicle-hours of streetcars run as a share of those scheduled
"""
from datetime import date

BANDS = {"all": None, "am": (6, 10), "pm": (15, 19)}
SLOTS = {"all": ("am", "mid", "pm", "eve", "wkend"), "am": ("am",), "pm": ("pm",)}
MIN_PASSES = 3        # a slice needs this many passes in a band to count that day
MIN_COVERAGE = 0.5    # share of a direction's usual track measured for its delay to count
REGULAR_SHARE = 2 / 3  # a slice is on a pattern's usual track if measured on this share of its days
PARTIAL_SHARE = 0.9   # a route-day measuring less of its usual track than this is marked
HELD_S = 90
MIN_APPROACH = 20     # signal passes a route needs in a band for its held share to count
MIN_SIGNAL_DAY = 20   # passes in a day for a signal approach to count as measured (not a few yard moves)
MIN_SIGNAL_BAND = 5   # and in the band itself
SIGNAL_SHARE = 0.8    # a signal is one of a route's usual ones if measured on this share of its days
MIN_HEADWAYS = 20
FLEET_BUCKET_S = 600  # fleet.py buckets, from 04:00


def _hours(band, weekend):
    """Hour keys (0-23 weekday, 24-47 weekend) in a band, or None if the band doesn't apply."""
    if band == "all":
        return [h + (24 if weekend else 0) for h in range(24)]
    if weekend:
        return None
    a, b = BANDS[band]
    return list(range(a, b))


def _r(x, n=2):
    return None if x is None else round(x, n)


def day_rows(d, network, clean, approaches, on_route=None):
    """{route: {measure: {band or split: value}}} for one day's processed results `d`."""
    weekend = date.fromisoformat(d["day"]).weekday() >= 5
    pid_of = [p["id"] for p in network["pieces"]]
    out = {}

    def put(route, measure, key, value):
        if value is not None:
            out.setdefault(route, {}).setdefault(measure, {})[key] = value

    # Delay: each pattern's time lost per slice measured that day, kept raw for build(),
    # which picks each pattern's usual track once it has seen every day.
    lost_by = {}
    for pat in network.get("patterns", []):
        for band, slots in SLOTS.items():
            if band != "all" and weekend:
                continue
            lost = {}
            for k, (pi, b) in enumerate(pat["slices"]):
                pid = pid_of[pi]
                c = (clean.get(pid) or [])
                if b >= len(c) or c[b] is None:
                    continue
                s = n = 0
                for slot in slots:
                    s += d["sums"].get(pid, {}).get(slot, {}).get(str(b), 0)
                    n += d["cnts"].get(pid, {}).get(slot, {}).get(str(b), 0)
                if n >= MIN_PASSES:
                    lost[k] = s / n - c[b]
            if lost:
                lost_by[(pat["id"], band)] = lost
    out["_lost"] = lost_by

    # Held at signals: each approach's counts, kept raw for build() like the delay above.
    sig = {}
    zones = d.get("zones", {})
    for band in BANDS:
        hours = _hours(band, weekend)
        if hours is None:
            continue
        for ai, a in enumerate(approaches):
            if a["stop_in_zone"]:
                continue
            hist = zones.get(f"{a['piece']}|{a['px']}")
            if not hist:
                continue
            held = passes = extra = 0
            for h in hours:
                for bucket, n in hist.get(str(h), {}).items():
                    lost = (int(bucket) + 0.5) * 10 - a["clean_s"]
                    passes += n
                    extra += n * max(0.0, lost)
                    if lost >= HELD_S:
                        held += n
            if passes:
                sig[(ai, band)] = (held, extra, passes)
    out["_sig"] = sig

    # Excess wait at stops. Waits count every vehicle (riders take whatever comes); a stop-day
    # run mostly by replacement buses is already left out per stop (headways.MIN_CAR_SHARE),
    # so a route with buses on part of it (the 509 from Nov 2026) keeps its streetcar stops.
    heads = d.get("heads") or {}
    for band in BANDS:
        hours = _hours(band, weekend)
        if hours is None:
            continue
        sums = {}
        for stop, routes in heads.items():
            for route, by_hour in routes.items():
                if on_route is not None and stop not in on_route.get(route, ()):
                    continue  # a stop off the route's streetcar path (build_site.route_stops)
                acc = sums.setdefault(route, [0] * 10)
                for h in hours:
                    row = by_hour.get(str(h))
                    if row:
                        for i in range(10):
                            acc[i] += row[i]
        for route, (n, sh, sh2, _, _, _, _, ns, shs, shs2) in sums.items():
            if n >= MIN_HEADWAYS and ns >= MIN_HEADWAYS and sh and shs:
                put(route, "ewt", band, _r((sh2 / (2 * sh) - shs2 / (2 * shs)) / 60))

    # Short turns (all day).
    for route, c in ((d.get("short_turns") or {}).get("routes") or {}).items():
        if c["runs"] >= 20:
            put(route, "short", "all", _r(c["short"] / c["runs"], 3))

    # Streetcars run vs scheduled.
    fl = d.get("fleet") or {}
    act, sch = fl.get("actual") or {}, fl.get("sched") or {}
    for band in BANDS:
        if band != "all" and weekend:
            continue
        a, b = (4, 28) if band == "all" else BANDS[band]
        lo, hi = (a - 4) * 3600 // FLEET_BUCKET_S, (b - 4) * 3600 // FLEET_BUCKET_S
        for route in set(act) & set(sch):
            ran = schd = 0.0
            for i in range(lo, min(hi, len(act[route]["car"]))):
                v, s = act[route]["car"][i], sch[route]["car"][i] if i < len(sch[route]["car"]) else None
                if v is None or s is None:
                    continue  # not logged then
                ran += v
                schd += s
            if schd >= 6:  # at least an hour of one scheduled car
                put(route, "fleet", band, _r(ran / schd, 3))
    return out


def _delay(days_lost, patterns):
    """Per-day delay per route and band, on each pattern's usual track, from day_rows' raw
    per-slice losses. Returns ({route: {band: [value per day]}}, {route: {day index: share}})."""
    usual = {}
    for pat in patterns:
        seen = [lost.get((pat["id"], "all")) for lost in days_lost]
        ran = [x for x in seen if x]
        if not ran:
            continue
        hits = [0] * len(pat["slices"])
        for x in ran:
            for k in x:
                hits[k] += 1
        usual[pat["id"]] = {k for k, h in enumerate(hits) if h >= REGULAR_SHARE * len(ran)}
    vals, partial = {}, {}
    for i, lost in enumerate(days_lost):
        by_route = {}
        for pat in patterns:
            core = usual.get(pat["id"])
            if not core:
                continue
            for band in BANDS:
                x = lost.get((pat["id"], band))
                if not x:
                    continue
                got = [v for k, v in x.items() if k in core]
                share = len(got) / len(core)
                if share < MIN_COVERAGE:
                    continue
                by_route.setdefault((pat["route"], band), []).append((sum(got) / share / 60, share))
        for (route, band), xs in by_route.items():
            vals.setdefault(route, {}).setdefault(band, [None] * len(days_lost))[i] = \
                _r(sum(v for v, _ in xs) / len(xs))
            share = min(sh for _, sh in xs)
            if band == "all" and share < PARTIAL_SHARE:
                partial.setdefault(route, {})[i] = round(share, 2)
    return vals, partial


def _signals(days_sig, approaches):
    """Per-day "held" and "sig" per route, from day_rows' raw counts per approach, on each
    route's usual signals: those measured on SIGNAL_SHARE of the days the route ran. Each
    signal keeps a fixed weight (its share of the route's passes over the window), and one not
    measured that day counts at its own window average, so neither a signal dropping out nor a
    change in how many cars reach it moves the line. A day needs half the weight measured.
    Returns ({route: {measure: {key: [value per day]}}}, {route: {day index: share}})."""
    by_route = {}
    for ai, a in enumerate(approaches):
        if not a["stop_in_zone"]:
            for route in a["routes"]:
                by_route.setdefault(route, []).append(ai)
    measured = [{ai for (ai, band), t in d.items() if band == "all" and t[2] >= MIN_SIGNAL_DAY} for d in days_sig]
    tot = {}  # (approach, band) -> window totals (held, extra, passes)
    for d in days_sig:
        for k, t in d.items():
            tot[k] = [x + y for x, y in zip(tot.get(k, (0, 0, 0)), t)]
    vals, partial = {}, {}
    for route, ais in by_route.items():
        ran = [m for m in measured if m.intersection(ais)]
        usual = [ai for ai in ais if ran and sum(ai in m for m in ran) >= SIGNAL_SHARE * len(ran)]
        for split in ("any", "tsp", "notsp"):
            core = [ai for ai in usual if split == "any" or bool(approaches[ai]["tsp"]) == (split == "tsp")]
            for band in BANDS:
                use = [(ai, tot[(ai, band)]) for ai in core if (ai, band) in tot]
                weight = sum(t[2] for _, t in use)
                if not weight:
                    continue
                for i, d in enumerate(days_sig):
                    held = extra = 0.0
                    seen = passes = 0
                    for ai, t in use:
                        x = d.get((ai, band))
                        if ai in measured[i] and x and x[2] >= MIN_SIGNAL_BAND:
                            seen += t[2]
                            passes += x[2]
                        else:
                            x = t
                        held += t[2] * x[0] / x[2]
                        extra += t[2] * x[1] / x[2]
                    share = seen / weight
                    if share < MIN_COVERAGE or passes < MIN_APPROACH:
                        continue
                    for m, v in (("held", _r(held / weight, 3)), ("sig", _r(extra / weight, 1))):
                        vals.setdefault(route, {}).setdefault(m, {}).setdefault(
                            f"{split}-{band}", [None] * len(days_sig))[i] = v
                    if split == "any" and band == "all" and share < PARTIAL_SHARE:
                        partial.setdefault(route, {})[i] = round(share, 2)
    return vals, partial


def build(days, load, network, clean, approaches, on_route=None):
    """days: sorted day strings; load(day) -> that day's processed results.
    Returns {"days": [...], "routes": {route: {measure: {key: [value per day]}}},
    "partial": {route: {day: share of the usual track measured}},
    "partial_sig": the same for the usual signals}."""
    series, days_lost, days_sig = {}, [], []
    for i, day in enumerate(days):
        rows = day_rows(load(day), network, clean, approaches, on_route)
        days_lost.append(rows.pop("_lost"))
        days_sig.append(rows.pop("_sig"))
        for route, measures in rows.items():
            for m, vals in measures.items():
                for k, v in vals.items():
                    series.setdefault(route, {}).setdefault(m, {}).setdefault(k, [None] * len(days))[i] = v
    delay, partial = _delay(days_lost, network.get("patterns", []))
    for route, bands in delay.items():
        series.setdefault(route, {})["delay"] = bands
    held, partial_sig = _signals(days_sig, approaches)
    for route, measures in held.items():
        series.setdefault(route, {}).update(measures)
    return {"days": days, "routes": series,
            "partial": {r: {days[i]: sh for i, sh in p.items()} for r, p in partial.items()},
            "partial_sig": {r: {days[i]: sh for i, sh in p.items()} for r, p in partial_sig.items()}}
