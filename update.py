"""每天一次：从 OpenDota 的公开比赛表统计《迷乱奇境》的全服数据，写成网页读的 stats.json。

    python update.py          补上还没有的日子（最近一天会重查一次），再重做 stats.json
    python update.py --make   不联网，只用 days/ 里已有的文件重做 stats.json

days/2026-12-21.tsv   那一天（UTC）每种四人阵容一行：英雄编号、满 1 分钟的局数、满 10 分钟的局数、其中通关的局数
days.json             每一天的比赛编号上限、每小时局数、什么时候取的
stats.json            网页读的文件：每天和每个英雄的局数、通关数，最近 7 天的热门阵容

没有新数据时一个文件都不改。活动结束后就不会再有新的日子。

只用 Python 自带的库，不需要密钥。OpenDota 免费额度是每分钟 60 点、每天 3,000 点，一次查询 10 点；平常一天用 30 点。
"""
import datetime as dt, json, pathlib, re, statistics, sys, time, urllib.error, urllib.parse, urllib.request
from collections import defaultdict

HERE = pathlib.Path(__file__).resolve().parent
DAYS, META, OUT = HERE / "days", HERE / "days.json", HERE / "stats.json"
API = "https://api.opendota.com/api/explorer?"
FIRST_DAY, FIRST_ID = "2026-12-03", 9110000000   # the event opened on 2026-12-03 00:27 UTC; an id well before that
MIN_RUN = 600        # the page counts runs of ten minutes and more (won in less: one or two broken runs a day at most)
RARE = 1000          # heroes in fewer runs than this are not in the event: a handful of broken runs show others
WINDOW = 7           # days the line-ups are summed over
PAUSE = 10.5         # seconds between two queries: six a minute is the free limit
LAG = 2 * 3600       # a day is taken once the table reaches this far past its end (a run lasts up to an hour or so)
TOP, TOP_HERO, MIN_TEAM = 50, 10, 1000   # line-ups kept: overall, per hero; runs a line-up needs to be ranked by win rate

utc = dt.timezone.utc
epoch = lambda day: int(dt.datetime.fromisoformat(day).replace(tzinfo=utc).timestamp())
after = lambda day, n=1: (dt.date.fromisoformat(day) + dt.timedelta(days=n)).isoformat()
now = lambda: dt.datetime.now(utc).strftime("%Y-%m-%dT%H:%M:%SZ")
last_call = 0.0


def ask(sql):
    """one explorer query; waits for the free limit and tries again when the service is busy"""
    global last_call
    url = API + urllib.parse.urlencode({"sql": " ".join(sql.split())})
    for turn in range(6):
        time.sleep(max(0.0, last_call + PAUSE - time.time()))
        last_call = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "midway-stats/1.0"}), timeout=120) as r:
                d = json.loads(r.read())
            if d.get("err") or not isinstance(d.get("rows"), list):
                raise ValueError(f"the query failed: {d.get('err')}")
            return d["rows"]
        except urllib.error.HTTPError as e:
            why = f"HTTP {e.code} {e.read()[:200]!r}"
            wait = 65 if e.code == 429 else 20
        except (OSError, ValueError) as e:
            why, wait = str(e), 20
        print(f"  try {turn + 1}: {why}; again in {wait} s", flush=True)
        time.sleep(wait)
    sys.exit("OpenDota did not answer; nothing more was changed")


def ladder(start, days):
    """[match id, start time] every 250,000 ids: turns days into ranges of ids, the only filter the table is fast on.
    The last step is the newest run in the table: the steps are two to five hours apart, too far to tell that a day is over"""
    top = start + 3_500_000 * days + 2_000_000
    rows = ask(f"""(select x, (select start_time from public_matches where match_id >= x order by match_id limit 1) t
                    from generate_series({start}::bigint, {top}::bigint, 250000) x)
                   union all (select match_id, start_time from public_matches order by match_id desc limit 1)""")
    return sorted((int(r["x"]), int(r["t"])) for r in rows if r["t"] is not None)


def fetch(day, lo, hi):
    a = epoch(day)
    rows = ask(f"""
        select t, h, count(*)::int n, (count(*) filter (where duration >= {MIN_RUN}))::int m, (count(*) filter (where radiant_win and duration >= {MIN_RUN}))::int w,
               case when grouping(t) = 1 then max(match_id) end hi
        from (select (select string_agg(x::text, ',' order by x) from unnest(radiant_team) x) t,
                     (start_time - {a}) / 3600 h, duration, radiant_win, match_id
              from public_matches where game_mode = 19 and array_length(radiant_team, 1) = 4 and duration >= 60
              and match_id between {lo} and {hi} and start_time >= {a} and start_time < {a + 86400}) q
        group by grouping sets ((t), (h))""")
    teams = sorted((tuple(map(int, r["t"].split(","))), r["n"], r["m"], r["w"]) for r in rows if r["t"] is not None)
    hours = {r["h"]: r for r in rows if r["t"] is None}
    for i, k in ((1, "n"), (2, "m"), (3, "w")):
        if sum(x[i] for x in teams) != sum(r[k] for r in hours.values()):
            sys.exit(f"{day}: the line-ups and the hours do not add up ({k}); the answer was cut short")
    if any(len(t) != 4 or not n >= m >= w >= 0 for t, n, m, w in teams):
        sys.exit(f"{day}: a row makes no sense")
    return teams, [hours[h]["n"] if h in hours else 0 for h in range(24)], max((int(r["hi"]) for r in hours.values()), default=0)


def thin(hours):
    """hours in which hardly any runs were recorded: the source had a gap"""
    mid = statistics.median(hours)
    return [h for h, n in enumerate(hours) if n < mid * .25]


def collect():
    meta = json.loads(META.read_text(encoding="utf-8")) if META.exists() else {}
    have = sorted(meta)
    # the newest day once more: a few of its runs may have arrived late
    todo = have[-1] if have else FIRST_DAY
    before = [d for d in have if d < todo]
    start = meta[before[-1]]["hi"] - 500_000 if before else FIRST_ID
    today = dt.datetime.now(utc).date().isoformat()
    span = (dt.date.fromisoformat(today) - dt.date.fromisoformat(todo)).days + 1
    steps = ladder(start, span)
    newest = steps[-1][1]
    while epoch(todo) + 86400 + LAG <= newest:
        a = epoch(todo)
        lo = max((x for x, t in steps if t < a - 1800), default=None)
        hi = min((x for x, t in steps if t > a + 86400 + 1800), default=None)
        if lo is None or hi is None:
            sys.exit(f"{todo}: its range of match ids was not found")
        t0 = time.time()
        teams, hours, top = fetch(todo, lo, hi)
        n, m, w = (sum(x[i] for x in teams) for i in (1, 2, 3))
        if not n:
            print(f"{todo}: no runs at all, so nothing to add (the event is over, or OpenDota has stopped recording it)")
            break
        was, new = meta.get(todo), {"n": n, "m": m, "w": w, "hi": top, "hours": hours}
        old = was and was["n"]
        if was and (n < old * .98 or {**was, "got": 0} == {**new, "got": 0}):
            print(f"{todo}: " + ("nothing new" if n == old else f"{n:,} runs now, {old:,} before; the earlier count stays"), flush=True)
            todo = after(todo)
            continue
        (DAYS / f"{todo}.tsv").write_text("".join(f"{','.join(map(str, t))}\t{a}\t{b}\t{c}\n" for t, a, b, c in teams), encoding="ascii", newline="\n")
        meta[todo] = {**new, "got": now()}
        META.write_text("{\n" + ",\n".join(f'"{d}": {json.dumps(meta[d], separators=(",", ":"))}' for d in sorted(meta)) + "\n}\n", encoding="ascii", newline="\n")
        print(f"{todo}: {n:,} runs, {m:,} of 10+ min, {w:,} won, {len(teams):,} line-ups, {time.time() - t0:.0f} s"
              + (f" (was {old:,})" if old not in (None, n) else "") + (f", thin hours {thin(hours)}" if thin(hours) else ""), flush=True)
        todo = after(todo)


def make():
    meta = json.loads(META.read_text(encoding="utf-8"))
    days = sorted(meta)
    if days != [after(days[0], i) for i in range(len(days))]:
        sys.exit("a day is missing")
    heroes = defaultdict(lambda: [[0] * len(days), [0] * len(days)])
    week = defaultdict(lambda: [0, 0])
    for i, day in enumerate(days):
        for line in (DAYS / f"{day}.tsv").read_text(encoding="ascii").splitlines():
            t, n, m, w = line.split("\t")
            m, w = int(m), int(w)
            for x in t.split(","):
                heroes[x][0][i] += m
                heroes[x][1][i] += w
            if i >= len(days) - WINDOW and "0" not in t.split(","):
                week[t][0] += m
                week[t][1] += w
    heroes.pop("0", None)       # an empty seat
    for x in [x for x in heroes if sum(heroes[x][0]) < RARE]:
        del heroes[x]
    rows = [[*map(int, t.split(",")), n, w] for t, (n, w) in week.items() if n]
    by_runs = lambda r: (-r[4], r[:4])
    by_wins = lambda r: (-r[5] / r[4], -r[4], r[:4])
    keep = {}
    def take(name, some, order, k):
        for r in sorted(some, key=order)[:k]:
            keep.setdefault(tuple(r[:4]), r)
    big = [r for r in rows if r[4] >= MIN_TEAM]
    take("all", rows, by_runs, TOP)
    take("all", big, by_wins, TOP)
    for x in map(int, heroes):
        take(x, [r for r in rows if x in r[:4]], by_runs, TOP_HERO)
        take(x, [r for r in big if x in r[:4]], by_wins, TOP_HERO)
    out = {"v": 1, "made": now(), "min": MIN_RUN, "days": days,
           "runs": [meta[d]["m"] for d in days], "wins": [meta[d]["w"] for d in days], "all": [meta[d]["n"] for d in days],
           "gaps": [d for d in days if d != FIRST_DAY and thin(meta[d]["hours"])],
           "heroes": {k: heroes[k] for k in sorted(heroes, key=int)},
           "teams": {"from": days[-WINDOW:][0], "to": days[-1], "kinds": len(rows), "min": MIN_TEAM, "big": len(big), "list": sorted(keep.values(), key=by_runs)}}
    if OUT.exists() and {**json.loads(OUT.read_text(encoding="ascii")), "made": 0} == {**out, "made": 0}:
        print("stats.json: nothing new")
        return
    OUT.write_text(json.dumps(out, separators=(",", ":")) + "\n", encoding="ascii", newline="\n")
    print(f"stats.json: {len(days)} days, {days[0]} to {days[-1]}, {len(heroes)} heroes, {len(keep)} line-ups of {len(rows):,}, {OUT.stat().st_size:,} bytes")


if __name__ == "__main__":
    DAYS.mkdir(exist_ok=True)
    if "--make" not in sys.argv:
        collect()
    make()
