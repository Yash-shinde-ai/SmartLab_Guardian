from getpass import getpass

from agent.app.communication.secure_storage import write_restricted_secret_file
from agent.app.core.config import AgentConfig


def main() -> int:
    config = AgentConfig.from_environment()
    code = getpass("Paste the one-time workstation enrollment code (input hidden): ").strip()
    if not code:
        print("No enrollment code was entered.")
        return 2
    try:
        write_restricted_secret_file(config.enrollment_code_path or config.buffer_path.parent / "enrollment.code", code)
    except OSError:
        print("Could not securely store the enrollment code. Check the Agent account and file permissions.")
        return 1
    print("Enrollment code stored with restrictive file permissions. Start the SmartLab Guardian Agent to complete enrollment.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
