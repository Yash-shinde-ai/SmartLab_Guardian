import os
from pathlib import Path
import tempfile
from uuid import uuid4


def _write_windows_secret_file(path: Path, content: str) -> None:
    try:
        import ntsecuritycon
        import win32api
        import win32con
        import win32file
        import win32security

        process_token = win32security.OpenProcessToken(
            win32api.GetCurrentProcess(),
            win32con.TOKEN_QUERY,
        )
        try:
            current_user_sid = win32security.GetTokenInformation(
                process_token,
                win32security.TokenUser,
            )[0]
        finally:
            win32api.CloseHandle(process_token)

        descriptor = win32security.SECURITY_DESCRIPTOR()
        dacl = win32security.ACL()
        allowed_sids = (
            current_user_sid,
            win32security.CreateWellKnownSid(win32security.WinLocalSystemSid, None),
            win32security.CreateWellKnownSid(win32security.WinBuiltinAdministratorsSid, None),
        )
        for sid in allowed_sids:
            dacl.AddAccessAllowedAce(
                win32security.ACL_REVISION,
                ntsecuritycon.FILE_ALL_ACCESS,
                sid,
            )
        descriptor.SetSecurityDescriptorDacl(1, dacl, 0)
        security_attributes = win32security.SECURITY_ATTRIBUTES()
        security_attributes.SECURITY_DESCRIPTOR = descriptor
        handle = win32file.CreateFile(
            str(path),
            win32file.GENERIC_WRITE,
            win32file.FILE_SHARE_READ | win32file.FILE_SHARE_WRITE | win32file.FILE_SHARE_DELETE,
            security_attributes,
            win32con.CREATE_NEW,
            win32con.FILE_ATTRIBUTE_NORMAL,
            None,
        )
        try:
            win32security.SetFileSecurity(
                str(path),
                win32security.DACL_SECURITY_INFORMATION
                | win32security.PROTECTED_DACL_SECURITY_INFORMATION,
                descriptor,
            )
            win32file.WriteFile(handle, content.encode("utf-8"))
            win32file.FlushFileBuffers(handle)
        finally:
            win32file.CloseHandle(handle)
    except ImportError as exc:
        raise OSError("pywin32 is required to secure Windows credentials") from exc
    except Exception as exc:
        raise OSError("Windows credential ACL could not be applied") from exc


def write_restricted_secret_file(path: str | Path, content: str) -> None:
    """Atomically write a secret file readable only by its owner and Windows administrators."""
    secret_path = Path(path)
    secret_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = secret_path.with_name(f".{secret_path.name}.{uuid4().hex}.tmp")
    try:
        if os.name == "nt":
            _write_windows_secret_file(temporary_path, content)
        else:
            fd, temporary_name = tempfile.mkstemp(
                prefix=f".{secret_path.name}.",
                dir=secret_path.parent,
            )
            temporary_path = Path(temporary_name)
            os.chmod(temporary_path, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as secret_file:
                secret_file.write(content)
                secret_file.flush()
                os.fsync(secret_file.fileno())
        os.replace(temporary_path, secret_path)
    except Exception:
        try:
            temporary_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
