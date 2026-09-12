import pytest

import agent.service as service


def test_help_exits_successfully(capsys):
    with pytest.raises(SystemExit) as error:
        service.main(["--help"])
    assert error.value.code == 0
    output = capsys.readouterr().out
    assert "install" in output
    assert "headless" in output
    assert "interactive UI" in output


@pytest.mark.parametrize("command", ("install", "uninstall", "start", "stop"))
def test_service_command_mapping(monkeypatch, command):
    calls = []

    class FakeUtil:
        @staticmethod
        def HandleCommandLine(service_class, argv):
            calls.append((service_class, argv))

    monkeypatch.setattr(service, "win32serviceutil", FakeUtil)
    assert service.main([command]) == 0
    assert calls[0][0] is service.SmartLabGuardianService
    assert calls[0][1][1] == {"uninstall": "remove"}.get(command, command)


def test_status_command_is_mapped(monkeypatch, capsys):
    class FakeUtil:
        @staticmethod
        def QueryServiceStatus(name):
            assert name == "SmartLabGuardian"
            return (None, 4, 0, 0, 0, 0, 0)

    monkeypatch.setattr(service, "win32serviceutil", FakeUtil)
    assert service.main(["status"]) == 0
    assert "RUNNING" in capsys.readouterr().out


def test_missing_command_returns_usage(capsys):
    assert service.main([]) == 2
    assert "usage:" in capsys.readouterr().err


def test_invalid_command_returns_parser_error(capsys):
    with pytest.raises(SystemExit) as error:
        service.main(["invalid"])
    assert error.value.code == 2
    assert "invalid choice" in capsys.readouterr().err