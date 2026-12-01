from abc import ABC, abstractmethod
import logging
import os
import subprocess


logger = logging.getLogger("shutdown_provider")


class ShutdownProvider(ABC):
    @abstractmethod
    def request_shutdown(self) -> bool:
        """Executes the final OS shutdown command. Returns True if successful."""
        pass


class WindowsShutdownProvider(ShutdownProvider):
    def request_shutdown(self) -> bool:
        try:
            logger.info("WindowsShutdownProvider: Executing Windows shutdown command")
            # /s (shutdown), /t 0 (zero seconds timeout).
            # /t 0 ensures Windows does NOT imply the /f flag, preventing forced application termination.
            # Never include /f per institutional safety policy: do not force-close user applications.
            # All user warnings and interactive countdowns are managed by SmartLab Guardian prior to execution.
            subprocess.run(["shutdown", "/s", "/t", "0"], check=True)
            return True
        except subprocess.CalledProcessError as e:
            logger.error(f"Failed to execute shutdown command: {e}")
            return False
        except Exception as e:
            logger.error(f"Unexpected error executing shutdown: {e}")
            return False


class MockShutdownProvider(ShutdownProvider):
    def request_shutdown(self) -> bool:
        logger.info("MockShutdownProvider: SHUTDOWN_SIMULATED. (Actual shutdown bypassed for development/testing).")
        return True
