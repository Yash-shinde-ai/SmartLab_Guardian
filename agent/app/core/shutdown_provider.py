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
            # /s (shutdown), /f (force close apps), /t 0 (zero seconds)
            # We don't force close apps by default per the requirement: 
            # "Do not force-close user applications unless explicitly configured by future institutional policy."
            # So we use /s /t 0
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
