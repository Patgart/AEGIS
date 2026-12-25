# SPDX-License-Identifier: AGPL-3.0-only
"""gunicorn settings of the web service (``gunicorn -c python:aegis.ops.gunicorn_conf``).

F-064 / DEC-033: gunicorn writes **no access log**; the application logs one bounded JSON event
per request instead (``aegis.api.request_id``). gunicorn's own error log uses the same JSON
formatter, which keeps only start-up and shutdown templates and never request text or
exception text. Standard library only (loaded by the master before Django).
"""

from aegis.ops.logs import logging_config

accesslog = None
disable_redirect_access_to_syslog = True
errorlog = "-"
loglevel = "info"

_base = logging_config()
logconfig_dict = {
    **_base,
    "root": {"handlers": [], "level": "WARNING"},
    "loggers": {
        "gunicorn.error": {"handlers": ["console"], "level": "INFO", "propagate": False},
        "gunicorn.access": {"handlers": [], "level": "CRITICAL", "propagate": False},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json",
            "stream": "ext://sys.stderr",
        }
    },
}
