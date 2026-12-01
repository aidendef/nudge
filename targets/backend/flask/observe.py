"""Run against a pinned Flask tutorial checkout, using only synthetic posts."""
import gc
import hashlib
import json
import statistics
import sys
import tempfile
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "examples/tutorial"))
from flaskr import create_app
from flaskr.db import get_db, init_db

with tempfile.TemporaryDirectory() as folder:
    app = create_app({"TESTING": True, "DATABASE": str(Path(folder) / "test.db")})
    with app.app_context():
        init_db()
        db = get_db()
        db.executescript(Path("examples/tutorial/tests/data.sql").read_text())
        db.executemany("INSERT INTO post(title,body,author_id,created) VALUES (?, ?, 1, ?)",
                       [(str(i), "sample " * 450, f"2020-01-{1+i%28:02d} 00:00:00") for i in range(480)])
        db.commit()
    queries = []
    @app.before_request
    def trace():
        get_db().set_trace_callback(queries.append)
    client = app.test_client()
    client.get("/")
    peaks, hashes, counts = [], [], []
    for _ in range(5):
        queries.clear()
        gc.collect()
        tracemalloc.start()
        response = client.get("/")
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        assert response.status_code == 200
        peaks.append(peak)
        hashes.append(hashlib.sha256(response.data).hexdigest())
        counts.append(len(queries))
        del response
    assert len(set(hashes)) == len(set(counts)) == 1
    print(json.dumps(dict(peak_bytes=statistics.median(peaks), samples=peaks,
                          queries=counts[0], response_sha256=hashes[0], posts=481)))
