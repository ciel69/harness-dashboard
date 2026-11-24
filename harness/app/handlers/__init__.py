"""`app/handlers/` - one module per route family (W4b).

The carrier's `DashboardHandler` was one 139-line class that parsed the request,
built the payload, read the static files and started the eval processes. That is
four reasons to change in one place, so the routing stays in `app/server.py`
(what a path *is*) and each module here answers what a route *does*:

* `state.py`     - `GET /api/state`, `?sections=` and the `ETag`/304 contract;
* `static.py`    - `GET /`, `/index.html`, `/styles.css`, `/dist/*`, `/src/*`;
* `health.py`    - `GET /health`;
* `events.py`    - `GET /api/events`, the SSE stream (realtime task 3);
* `otel.py`      - `GET /api/otel/<upstream>/<rest>`, one prefix onto the stack;
* `eval_runs.py` - `POST /api/eval-run`, `GET /api/eval-job/<id>`.

Every handler receives the request (the `BaseHTTPRequestHandler` instance) and
the request's `RequestContext`; none of them reads an attribute off its own
class, and none of them names a module-level mutable. That is what makes the
"no handler globals" rule (requirement 3.3 of the backend-structure spec) a
property of the code rather than a discipline: there is nothing to set.

Read-only by construction except `eval_runs.py`, which is the one route that may
spawn a process and does so only through the carrier's `EvalJobs`, which the
server is constructed with.
"""
