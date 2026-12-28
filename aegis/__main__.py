import logging
import os
import sys
import warnings

import uvicorn

# dnspython mentions an outdated algorithm that AEGIS does not choose itself.
warnings.filterwarnings("ignore", message="DSA is deprecated")

from . import command  # noqa: E402
from .web import create_app  # noqa: E402

if __name__ == "__main__":
    if sys.argv[1:]:
        sys.exit(command.main(sys.argv[1:]))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    running = command.lock(command.folders()[0])  # held until the process ends
    # Forwarded headers are not evaluated; AEGIS_HTTPS=1 tells AEGIS that a proxy provides HTTPS.
    uvicorn.run(create_app(), host=os.environ.get("AEGIS_BIND", "0.0.0.0"), port=8080,
                proxy_headers=False, server_header=False, access_log=False)
