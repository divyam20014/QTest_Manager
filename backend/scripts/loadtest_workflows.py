"""End-to-end workflow load / stress test for the Q-Vera API. NOT part of pytest.

Complements loadtest_api.py (read-only endpoint latency) by driving whole user workflows,
including the write paths, with many concurrent virtual users (closed loop, one signed-in
session each), and by ramping the user count to find where the system degrades.

Workflows (weights in MIX):
  browse   dashboard, project/case lists, search, defects, notifications, reports
  author   create a test case -> submit for review -> approve -> open -> edit
  execute  create a run -> open run -> context/steps -> open + pass every step of a case
  defect   create a defect -> change status -> comment -> open
  login    password sign-in + MFA verify (argon2 hashing; measured in its own stage)

Modes:
  --mode load    fixed --vus for --duration seconds with --think seconds between workflows
  --mode stress  ramp through --ramp user counts (default 10,25,50,100,200), --duration each
  --mode login   sign-in throughput at concurrency 1,5,10,20
  --mode smoke   one pass of every workflow, prints failures (use first to validate payloads)

Writes data into the target tenant (cases, runs, defects). Point it ONLY at a throwaway
database seeded with seed_loadtest.py (never the real qtesthub database). Needs
MFA_DELIVERY_MODE=simulated and a relaxed AUTH_RATE_LIMIT_MULTIPLIER. Only httpx + stdlib.

    python backend/scripts/loadtest_workflows.py --tenant-id <uuid> --mode load --vus 20 \
        --duration 60 --out perf_load.md
"""

import argparse
import asyncio
import os
import random
import time
from collections import defaultdict

import httpx

PASSWORD = os.environ.get("LOADTEST_PASSWORD", "LoadTest#Perf2024xyz")  # throwaway perf tenant only
# One pending MFA code exists per account, so concurrent sign-ins of the SAME account
# invalidate each other; VUs rotate over several accounts and sign in one at a time per account.
ACCOUNTS = [
    "lt-admin@loadtest-perf.com",
    "lt-manager@loadtest-perf.com",
    "lt-manager2@loadtest-perf.com",
    "lt-manager3@loadtest-perf.com",
    "lt-manager4@loadtest-perf.com",
]
_LOCKS: dict[str, asyncio.Lock] = {}
MIX = {"browse": 50, "execute": 20, "author": 15, "defect": 10, "report": 5}
STEPS = [
    {"action": "Open the policy screen", "expected": "Screen loads"},
    {"action": "Enter the claim amount", "expected": "Amount accepted"},
    {"action": "Submit the claim", "expected": "Confirmation shown"},
]


class Stats:
    """Latency samples by request name, plus errors and per-workflow wall time."""

    def __init__(self) -> None:
        self.lat: dict[str, list[float]] = defaultdict(list)
        self.err: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        self.flows: dict[str, list[float]] = defaultdict(list)
        self.flow_err: dict[str, int] = defaultdict(int)
        self.requests = 0
        self.errors = 0

    def add(self, name: str, ms: float, status) -> None:
        self.requests += 1
        if status == "ok":
            self.lat[name].append(ms)
        else:
            self.errors += 1
            self.err[name][str(status)] += 1


def pct(v: list[float], q: float) -> float:
    s = sorted(v)
    return s[min(len(s) - 1, int(len(s) * q))] if s else 0.0


class VU:
    def __init__(self, base: str, tenant: str, email: str, st: Stats, ctx: dict) -> None:
        self.c = httpx.AsyncClient(
            base_url=base, timeout=120, limits=httpx.Limits(max_connections=4)
        )
        self.tenant, self.email, self.st, self.ctx = tenant, email, st, ctx
        self.errs = 0

    async def login(self) -> None:
        lock = _LOCKS.setdefault(self.email, asyncio.Lock())
        async with lock:
            r = await self.c.post(
                "/auth/login",
                json={"tenant_id": self.tenant, "email": self.email, "password": PASSWORD},
            )
            r.raise_for_status()
            r = await self.c.post("/auth/mfa/verify", json={"code": r.json()["data"]["debug_code"]})
            r.raise_for_status()

    async def call(self, name: str, method: str, path: str, ok_codes: tuple = (), **kw):
        t = time.perf_counter()
        try:
            r = await self.c.request(method, path, **kw)
            ms = (time.perf_counter() - t) * 1000
            ok = r.status_code < 400 or r.status_code in ok_codes
            self.st.add(name, ms, "ok" if ok else r.status_code)
            self.errs += 0 if ok else 1
            if not ok:
                return None
            try:
                return r.json().get("data")
            except Exception:  # noqa: BLE001
                return True
        except Exception as exc:  # noqa: BLE001
            self.st.add(name, (time.perf_counter() - t) * 1000, type(exc).__name__)
            self.errs += 1
            return None

    async def close(self) -> None:
        await self.c.aclose()

    # ---- workflows -------------------------------------------------------------------
    async def browse(self) -> None:
        pid = random.choice(self.ctx["pids"])
        await self.call("GET dashboard/summary", "GET", "/dashboard/summary")
        await self.call("GET projects", "GET", "/projects")
        await self.call("GET test-cases (project)", "GET", f"/projects/{pid}/test-cases")
        await self.call(
            "GET test-cases search",
            "GET",
            "/test-cases",
            params={"search": random.choice(["payment", "claim", "policy"])},
        )
        await self.call("GET defects", "GET", "/defects", params={"page_size": 20})
        await self.call("GET notifications/unread-count", "GET", "/notifications/unread-count")
        await self.call("GET search", "GET", "/search", params={"q": "renewal"})
        await self.call("GET test-runs (project)", "GET", f"/projects/{pid}/test-runs")

    async def report(self) -> None:
        pid = random.choice(self.ctx["pids"])
        await self.call("GET reports/execution-trend", "GET", "/reports/execution-trend")
        await self.call(
            "GET reports/aggregate",
            "GET",
            "/reports/aggregate",
            params={"metric": "run_status", "group_by": "project"},
        )
        await self.call(
            "GET reports/release-readiness",
            "GET",
            "/reports/release-readiness",
            params={"project_id": pid},
        )

    async def author(self) -> None:
        pid, mid = self.ctx["author_project"], self.ctx["author_module"]
        body = {
            "title": f"LT case {random.randrange(10**9)}",
            "priority": random.choice(["High", "Medium", "Low"]),
            "module_id": mid,
            "preconditions": "User is signed in",
            "test_data": "Policy 123",
            "expected_result": "Claim is accepted",
            "description": "Created by the workflow load test",
            "steps": STEPS,
        }
        case = await self.call(
            "POST test-case (create)", "POST", f"/projects/{pid}/test-cases", json=body
        )
        if not case:
            return
        cid = case["id"]
        await self.call("POST test-case submit-review", "POST", f"/test-cases/{cid}/submit-review")
        # Maker-checker: the author cannot approve their own case (403 is the product rule).
        await self.call(
            "POST test-case approve", "POST", f"/test-cases/{cid}/approve", ok_codes=(403,)
        )
        await self.call("GET test-case", "GET", f"/test-cases/{cid}")
        await self.call(
            "PATCH test-case", "PATCH", f"/test-cases/{cid}", json={"title": body["title"] + " v2"}
        )

    async def execute(self) -> None:
        pid = self.ctx["author_project"]
        ids = random.sample(self.ctx["pool"], 2)
        run = await self.call(
            "POST test-run (create)",
            "POST",
            f"/projects/{pid}/test-runs",
            json={
                "name": f"LT run {random.randrange(10**9)}",
                "run_type": "Smoke",
                "test_case_ids": ids,
            },
        )
        if not run:
            return
        run = await self.call("GET test-run", "GET", f"/test-runs/{run['id']}")
        if not run or not run.get("cases"):
            return
        rc = run["cases"][0]["id"]
        await self.call("GET run-case context", "GET", f"/test-run-cases/{rc}/context")
        steps = await self.call("GET run-case steps", "GET", f"/test-run-cases/{rc}/steps")
        steps = steps if isinstance(steps, list) else (steps or {}).get("items", [])
        for s in steps:
            await self.call("POST step open", "POST", f"/execution-steps/{s['id']}/open")
            await self.call(
                "POST step verdict",
                "POST",
                f"/execution-steps/{s['id']}/verdict",
                json={"verdict": "pass"},
            )
        await self.call(
            "GET my-work run-cases", "GET", "/my-work/run-cases", params={"project_id": pid}
        )

    async def defect(self) -> None:
        pid = self.ctx["author_project"]
        body = {
            "project_id": pid,
            "title": f"LT defect {random.randrange(10**9)}",
            "description": "Created by the workflow load test",
            "steps_to_reproduce": "1. Open the screen\n2. Submit",
            "expected_result": "Accepted",
            "actual_result": "Error shown",
            "environment": "QA",
            "severity": random.choice(["Critical", "High", "Medium", "Low"]),
            "priority": "Medium",
        }
        d = await self.call("POST defect (create)", "POST", "/defects", json=body)
        if not d:
            return
        did = d["id"]
        await self.call(
            "PATCH defect status", "PATCH", f"/defects/{did}/status", json={"status": "Open"}
        )
        await self.call(
            "POST defect comment",
            "POST",
            f"/defects/{did}/comments",
            json={"body": "Looking into it"},
        )
        await self.call("GET defect", "GET", f"/defects/{did}")

    async def run_flow(self, flow: str) -> None:
        t = time.perf_counter()
        before = self.errs
        await getattr(self, flow)()
        self.st.flows[flow].append((time.perf_counter() - t) * 1000)
        if self.errs > before:
            self.st.flow_err[flow] += 1


async def setup(base: str, tenant: str) -> dict:
    """Pick projects, a module, and a pool of approved 3-step cases for runs."""
    v = VU(base, tenant, ACCOUNTS[0], Stats(), {})
    await v.login()
    projects = (await v.c.get("/projects")).json()["data"]["items"]
    pids = [p["id"] for p in projects]
    pid = pids[0]
    mod = (await v.c.get(f"/projects/{pid}/modules")).json()["data"][0]["id"]
    pool = []
    for i in range(30):
        r = await v.c.post(
            f"/projects/{pid}/test-cases",
            json={
                "title": f"LT pool case {i}",
                "priority": "High",
                "module_id": mod,
                "preconditions": "p",
                "test_data": "d",
                "expected_result": "e",
                "steps": STEPS,
            },
        )
        r.raise_for_status()
        cid = r.json()["data"]["id"]
        await v.c.post(f"/test-cases/{cid}/submit-review")
        await v.c.post(f"/test-cases/{cid}/approve")
        pool.append(cid)
    await v.close()
    return {"pids": pids[:10], "author_project": pid, "author_module": mod, "pool": pool}


async def vu_loop(vu: VU, until: float, think: float) -> None:
    flows, weights = zip(*MIX.items(), strict=False)
    while time.time() < until:
        await vu.run_flow(random.choices(flows, weights)[0])
        if think:
            await asyncio.sleep(random.uniform(0.5 * think, 1.5 * think))


async def stage(args, ctx: dict, vus: int, duration: int, think: float):
    st = Stats()
    users = [
        VU(args.base, args.tenant_id, ACCOUNTS[i % len(ACCOUNTS)], st, ctx) for i in range(vus)
    ]
    sem = asyncio.Semaphore(8)

    async def li(u):
        async with sem:
            await u.login()

    t0 = time.perf_counter()
    await asyncio.gather(*[li(u) for u in users])
    login_s = time.perf_counter() - t0
    until = time.time() + duration
    t0 = time.perf_counter()
    await asyncio.gather(*[vu_loop(u, until, think) for u in users])
    wall = time.perf_counter() - t0
    await asyncio.gather(*[u.close() for u in users])
    return st, wall, login_s


def summarize(title: str, st: Stats, wall: float, vus: int) -> list[str]:
    allv = [x for v in st.lat.values() for x in v]
    out = [
        f"### {title}",
        "",
        f"{vus} VUs, {wall:.0f}s: **{st.requests / wall:.1f} req/s**, {st.requests} requests, "
        f"**{st.errors} errors ({100 * st.errors / max(1, st.requests):.1f}%)**, "
        f"overall p50 {pct(allv, .5):.0f} ms / p95 {pct(allv, .95):.0f} ms / p99 {pct(allv, .99):.0f} ms",
        "",
        "| Workflow | runs | p50 s | p95 s | flows w/ error |",
        "|---|---:|---:|---:|---:|",
    ]
    for f, v in sorted(st.flows.items()):
        out.append(
            f"| {f} | {len(v)} | {pct(v, .5) / 1000:.2f} | {pct(v, .95) / 1000:.2f} | {st.flow_err[f]} |"
        )
    out += [
        "",
        "| Request | n | p50 ms | p95 ms | max ms | errors |",
        "|---|---:|---:|---:|---:|---|",
    ]
    names = sorted(set(st.lat) | set(st.err), key=lambda n: -pct(st.lat.get(n, []), 0.95))
    for n in names:
        v = st.lat.get(n, [])
        errs = ", ".join(f"{k}x{c}" for k, c in st.err.get(n, {}).items())
        out.append(
            f"| {n} | {len(v) + sum(st.err.get(n, {}).values())} | {pct(v, .5):.0f} | {pct(v, .95):.0f} "
            f"| {max(v) if v else 0:.0f} | {errs} |"
        )
    return out + [""]


async def login_mode(args) -> list[str]:
    out = [
        "### Sign-in throughput (password + MFA verify)",
        "",
        "| concurrency | n | req/s | p50 ms | p95 ms | errors |",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    for conc in (1, 5, 10, 20):
        n = max(20, conc * 4)
        st = Stats()
        sem = asyncio.Semaphore(conc)

        async def one(st=st, sem=sem):  # bound now: awaited within this iteration anyway
            async with sem:
                u = VU(
                    args.base,
                    args.tenant_id,
                    ACCOUNTS[len(st.lat["login"]) % len(ACCOUNTS)],
                    st,
                    {},
                )
                t = time.perf_counter()
                try:
                    await u.login()
                    st.add("login", (time.perf_counter() - t) * 1000, "ok")
                except Exception as exc:  # noqa: BLE001
                    st.add("login", (time.perf_counter() - t) * 1000, type(exc).__name__)
                await u.close()

        t0 = time.perf_counter()
        await asyncio.gather(*[one() for _ in range(n)])
        w = time.perf_counter() - t0
        v = st.lat["login"]
        out.append(
            f"| {conc} | {n} | {n / w:.1f} | {pct(v, .5):.0f} | {pct(v, .95):.0f} | {st.errors} |"
        )
    return out + [""]


async def smoke(args, ctx) -> None:
    st = Stats()
    u = VU(args.base, args.tenant_id, ACCOUNTS[0], st, ctx)
    await u.login()
    for f in ("browse", "report", "author", "execute", "defect"):
        await u.run_flow(f)
    for n, e in st.err.items():
        print("FAIL", n, dict(e))
    print("requests", st.requests, "errors", st.errors)
    await u.close()


async def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--base", default="http://localhost:8100/api/v1")
    p.add_argument("--tenant-id", required=True)
    p.add_argument("--mode", choices=["load", "stress", "login", "smoke"], default="load")
    p.add_argument("--vus", type=int, default=20)
    p.add_argument("--duration", type=int, default=60)
    p.add_argument("--think", type=float, default=1.0, help="mean seconds between workflows")
    p.add_argument("--ramp", default="10,25,50,100,200")
    p.add_argument("--out", default="")
    args = p.parse_args()
    out = ["# Workflow load test", ""]
    if args.mode == "login":
        out += await login_mode(args)
    else:
        ctx = await setup(args.base, args.tenant_id)
        if args.mode == "smoke":
            await smoke(args, ctx)
            return
        if args.mode == "load":
            st, wall, ls = await stage(args, ctx, args.vus, args.duration, args.think)
            out += summarize(f"Load: {args.vus} VUs, think {args.think}s", st, wall, args.vus)
        else:
            summary = [
                "| VUs | req/s | errors % | p50 ms | p95 ms | p99 ms |",
                "|---:|---:|---:|---:|---:|---:|",
            ]
            body = []
            for n in [int(x) for x in args.ramp.split(",")]:
                st, wall, ls = await stage(args, ctx, n, args.duration, args.think)
                allv = [x for v in st.lat.values() for x in v]
                summary.append(
                    f"| {n} | {st.requests / wall:.1f} | {100 * st.errors / max(1, st.requests):.1f} | "
                    f"{pct(allv, .5):.0f} | {pct(allv, .95):.0f} | {pct(allv, .99):.0f} |"
                )
                print(summary[-1], flush=True)
                body += summarize(f"Stage {n} VUs (sign-in of all VUs took {ls:.0f}s)", st, wall, n)
            out += ["### Ramp summary", ""] + summary + [""] + body
    text = "\n".join(out)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
    print(text[:3000])


if __name__ == "__main__":
    asyncio.run(main())
