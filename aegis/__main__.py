import logging
import os
import warnings

import uvicorn

# dnspython mentions an outdated algorithm that AEGIS does not choose itself.
warnings.filterwarnings("ignore", message="DSA is deprecated")

from .web import create_app  # noqa: E402

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # Forwarded headers are not evaluated; AEGIS_HTTPS=1 tells AEGIS that a proxy provides HTTPS.
    uvicorn.run(create_app(), host=os.environ.get("AEGIS_BIND", "0.0.0.0"), port=8080,
                proxy_headers=False, server_header=False, access_log=False)
