"""`POST /api/eval-run` and `GET /api/eval-job/<id>` - the one running job family.

Everything that can become argv is whitelisted - a mode, a validated task id, a
boolean - so a request can never smuggle command text: `eval_argv` refuses an
unknown mode and `TASK_ID` refuses an id that is not one. Both live in the
carrier with `EvalJobs` until W4c moves the runner into `app/jobs.py`; this
module is only the HTTP face of them.

Two refusals come before any process is considered, and both are what keeps the
dashboard read-only by default:

* runs disabled (`--no-run`, or a bind outside loopback that the CLI already
  turned into `allow_run=False`) -> **403**, nothing started;
* no runner on the context -> **503**, because a route that cannot run must say
  so rather than pretend.

The runner itself is the `ServerContext.evals` object, so a test can hand a
context a recorder and prove that a 403 never reached `start`.

Read-only by construction: this module opens no file; the only side effect is
through the runner, and only when `allow_run` is true.
"""
from __future__ import annotations

import json
import os

from harness.app import jobs as eval_jobs

# The routes this module owns.
RUN_ROUTE = "/api/eval-run"
CONTROL_ROUTE = "/api/eval-control"
JOB_PREFIX = "/api/eval-job/"
CANCEL_SUFFIX = "/cancel"

DISABLED = "runs are disabled; start serve.py without --no-run"
NO_RUNNER = "no eval runner is attached to this server"


def handles(route):
    """True when `route` is an eval-job read this module answers."""
    return route.startswith(JOB_PREFIX)


def _job_id(route):
    """The job id a `/api/eval-job/<id>[/cancel]` route names."""
    tail = route[len(JOB_PREFIX):]
    return tail[:-len(CANCEL_SUFFIX)] if tail.endswith(CANCEL_SUFFIX) else tail


def handle_get(request, ctx, route):
    """Answer `GET /api/eval-job/<id>`: one job's public record, or 404."""
    job = ctx.evals.get(_job_id(route)) if ctx.evals is not None else None
    if job is None:
        request.send_json(404, {"error": "no such job"})
        return
    # `process` is a live pipe, not JSON: everything else is the record.
    request.send_json(200, {key: value for key, value in job.items() if key != "process"})


def handle_post(request, ctx, route):
    """Answer `POST /api/eval-run`, `/api/eval-control` or a job cancel."""
    if route.startswith(JOB_PREFIX) and route.endswith(CANCEL_SUFFIX):
        _cancel(request, ctx, _job_id(route))
        return
    if route not in (RUN_ROUTE, CONTROL_ROUTE):
        request.send_json(404, {"error": "not found: %s" % route})
        return
    if not ctx.allow_run:
        request.send_json(403, {"error": DISABLED})
        return
    if ctx.evals is None:
        request.send_json(503, {"error": NO_RUNNER})
        return
    if not _script_present():
        request.send_json(500, {"error": "eval script not found: %s"
                                % eval_jobs.EVAL_SCRIPT})
        return

    payload, problem = _payload(request)
    if problem:
        request.send_json(400, {"error": problem})
        return
    mode = payload.get("mode") or ("control" if route == CONTROL_ROUTE else "")
    task = str(payload.get("task") or "")
    try:
        argv, timeout, writes = eval_jobs.eval_argv(mode, task,
                                                    payload.get("record") is True)
    except ValueError as exc:
        request.send_json(400, {"error": str(exc)})
        return

    record = ctx.evals.start(argv, timeout, {"mode": mode, "task": task,
                                             "writes": writes})
    request.send_json(202, {
        "jobId": record["id"],
        "argv": record["argv"],
        "mode": mode,
        "task": task or None,
        "writes": writes,
    })


def _cancel(request, ctx, job_id):
    """Stop one job's whole process tree; 404 when it is not known."""
    job = ctx.evals.cancel(job_id) if ctx.evals is not None else None
    if job is None:
        request.send_json(404, {"error": "no such job"})
        return
    request.send_json(202, {"jobId": job_id, "cancelling": True})


def _script_present():
    """True when the eval script the runner would spawn exists on disk."""
    import os

    return os.path.isfile(eval_jobs.EVAL_SCRIPT)


def _payload(request):
    """(body dict, problem): an absent body is `{}`, a broken one a message."""
    text, problem = request.read_body()
    if problem:
        return {}, problem
    if not text:
        return {}, None
    try:
        body = json.loads(text)
    except ValueError:
        return {}, "body is not JSON"
    if not isinstance(body, dict):
        return {}, "body is not a JSON object"
    return body, None
