"""DEC-030-f latency: list form of the scope filter at 1,000 domains, 20 groups, 100,000 findings.
Synthetic data in a disposable database. Run: python3 -I bench_scope.py "<admin DSN>"
(the DSN needs CREATE DATABASE; the bench database is dropped at the end)."""
import os
import platform
import sys
import time
import uuid
from pathlib import Path
BACKEND = Path(__file__).resolve().parents[4] / "backend"
sys.path.insert(0, str(BACKEND))
import psycopg
from authz import store
from authz_tests.conftest import TEST_SCHEMA, DB_NAME, _with_dbname
base = sys.argv[1]
LAT = DB_NAME + "_lat"
with psycopg.connect(base, autocommit=True) as admin:
    admin.execute(f"DROP DATABASE IF EXISTS {LAT} WITH (FORCE)")
    admin.execute(f"CREATE DATABASE {LAT}")
target = _with_dbname(base, LAT)
with psycopg.connect(target, autocommit=True) as c:
    store.apply_migration(c, "0001_authz_draft.sql"); c.execute(TEST_SCHEMA)
    store.apply_migration(c, "0002_authz_grants.sql"); store.seed_registry(c)
    c.execute("GRANT SELECT ON authz.principal_user, authz.test_object TO authz_app")
    c.execute("CREATE TEMP TABLE d AS SELECT gen_random_uuid() AS id, (g % 1000) AS n FROM generate_series(1,1000) g")
    c.execute("CREATE TABLE authz.bench_domain AS SELECT id, n FROM d")
    c.execute("INSERT INTO authz.domain_group (id, name) SELECT gen_random_uuid(), 'g'||i FROM generate_series(1,20) i")
    c.execute("INSERT INTO authz.domain_group_member SELECT g.id, b.id FROM (SELECT id, (row_number() OVER (ORDER BY name)) - 1 AS i FROM authz.domain_group) g JOIN authz.bench_domain b ON b.n / 50 = g.i")
    c.execute("INSERT INTO authz.test_account (id, username, is_active, needs_reenrolment) VALUES (gen_random_uuid(), 'bench', true, false)")
    user = c.execute("SELECT id FROM authz.test_account WHERE username='bench'").fetchone()[0]
    groups = [r[0] for r in c.execute("SELECT id FROM authz.domain_group ORDER BY name")]
    for gid in groups[:10]:
        bid = uuid.uuid4()
        c.execute("INSERT INTO authz.binding (id, principal_kind, principal_id, role_id, scope_kind)"
                  " VALUES (%s,'user',%s,%s,'groups')", (bid, user, store.builtin_role_id("security_analyst")))
        c.execute("INSERT INTO authz.binding_group VALUES (%s,%s)", (bid, gid))
    c.execute("CREATE INDEX ON authz.bench_domain (n)")
    c.execute("INSERT INTO authz.test_object (id, anchors) SELECT gen_random_uuid(), ARRAY[(SELECT b.id FROM authz.bench_domain b WHERE b.n = s.k % 1000)]::uuid[] FROM (SELECT g AS k FROM generate_series(1,100000) g) s")
    c.execute("ANALYZE")
with psycopg.connect(target, autocommit=True) as c:
    c.execute("SET ROLE authz_app")
    q = store.LIST_VISIBLE_SQL
    args = ("user", user, "findings.view")
    n = len(c.execute(q, args).fetchall())
    times = []
    for _ in range(30):
        t = time.perf_counter(); c.execute(q, args).fetchall(); times.append(time.perf_counter() - t)
    times.sort()
    print(f"visible={n} of 100000; list p50={times[15]*1000:.1f} ms p95={times[28]*1000:.1f} ms (30 runs)")
    paged = q + " ORDER BY o.id LIMIT 50"
    t3=[]
    for _ in range(30):
        t = time.perf_counter(); c.execute(paged, args).fetchall(); t3.append(time.perf_counter() - t)
    t3.sort()
    print(f"paged list (50 rows) p50={t3[15]*1000:.1f} ms p95={t3[28]*1000:.1f} ms (30 runs)")
    cnt = "SELECT count(*) FROM (" + q + ") v"
    t2=[]
    for _ in range(30):
        t = time.perf_counter(); c.execute(cnt, args).fetchone(); t2.append(time.perf_counter() - t)
    t2.sort()
    print(f"aggregate (count) p50={t2[15]*1000:.1f} ms p95={t2[28]*1000:.1f} ms (30 runs)")
print("host:", platform.machine(), os.cpu_count(), "cpus; postgres:", psycopg.__version__)
with psycopg.connect(base, autocommit=True) as admin:
    admin.execute(f"DROP DATABASE IF EXISTS {LAT} WITH (FORCE)")
