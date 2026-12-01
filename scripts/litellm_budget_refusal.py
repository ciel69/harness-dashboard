"""litellm_budget_refusal.py - one log line per budget refusal, naming the model.

Requirement 1.4 asks the proxy journal for a line with the lane, the model, the spend
and the exceeded `max_budget`. LiteLLM 1.111.1 prints the first, third and fourth in
its own line

    Budget has been exceeded! Key=lane-pv-flash (sk-...53eA) Current cost: 1.9e-06, Max budget: 1e-06

but not the model: a key budget is checked in `user_api_key_auth` before the request
reaches the route, so the route's own log (which knows the model) is never written.
This callback runs on exactly that failure path - `proxy_logging_obj.post_call_failure_hook`
in `litellm/proxy/auth/auth_exception_handler.py` - where the request body is still
available, and adds:

    PB budget refusal lane=pv-flash model=deepseek-v4.1-flash-1017 spend=... max_budget=... status=429

Registration is in `litellm.config.yaml`: `litellm_settings.callbacks:
["litellm_budget_refusal.proxy_handler_instance"]`. LiteLLM resolves a callback module
against the config file's own directory (`get_instance_fn`, 1.111.1), so this file must
sit next to `litellm.config.yaml`; `litellm-budget-sync.py --install-callback` copies
it there, and the sync fails loudly when the callback named in the config is missing.

The hook never raises and never changes a response: a logging failure must not turn a
429 into a 500.
"""
from __future__ import annotations

from litellm._logging import verbose_proxy_logger
from litellm.exceptions import BudgetExceededError
from litellm.integrations.custom_logger import CustomLogger


def refusal_line(request_data, exception, user_api_key_dict):
    """The one line requirement 1.4 asks for, built from what the failure path knows."""
    lane = (
        getattr(user_api_key_dict, "budget_id", None)
        or getattr(user_api_key_dict, "key_alias", None)
        or "-"
    )
    model = (request_data or {}).get("model") or "-"
    return "PB budget refusal lane=%s model=%s spend=%s max_budget=%s status=%s" % (
        lane,
        model,
        getattr(exception, "current_cost", None),
        getattr(exception, "max_budget", None),
        getattr(exception, "status_code", 429),
    )


class BudgetRefusalLogger(CustomLogger):
    async def async_post_call_failure_hook(
        self,
        request_data,
        original_exception,
        user_api_key_dict,
        traceback_str=None,
    ):
        try:
            if not isinstance(original_exception, BudgetExceededError):
                return None
            verbose_proxy_logger.warning(
                refusal_line(request_data, original_exception, user_api_key_dict)
            )
        except Exception:  # a logging hook must never fail the request it reports on
            return None
        return None


proxy_handler_instance = BudgetRefusalLogger()
