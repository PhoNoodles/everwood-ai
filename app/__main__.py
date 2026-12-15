"""Run the server: `python -m app`."""

import sys

import uvicorn

from app.core.config import ConfigurationError, load_settings
from app.main import create_app

# Stays below the 10 seconds Docker waits before killing a container.
_SHUTDOWN_TIMEOUT_SECONDS = 8


def main() -> None:
    try:
        settings = load_settings()
    except ConfigurationError as error:
        sys.exit(str(error))

    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        log_config=None,  # Logging is configured by the application factory.
        loop="asyncio:SelectorEventLoop" if sys.platform == "win32" else "auto",
        server_header=False,
        timeout_graceful_shutdown=_SHUTDOWN_TIMEOUT_SECONDS,
    )


if __name__ == "__main__":
    main()
