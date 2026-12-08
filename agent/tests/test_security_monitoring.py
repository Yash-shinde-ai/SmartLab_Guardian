from agent.app.core.content_guard import ContentGuard
from agent.app.monitoring.windows_sessions import SessionWatcher


def watcher(frames, locks=None):
    users = iter(frames)
    lock_states = iter(locks or [])
    return SessionWatcher(lambda: next(users), lambda: next(lock_states, None), watch_lock=locks is not None)


def kinds(events):
    return [(event.kind, event.windows_user) for event in events]


def test_logon_logoff_and_concurrent_sign_in():
    w = watcher([{"student"}, {"student"}, {"student", "intruder"}, {"student", "intruder"}, {"student"}, set()])
    assert kinds(w.poll()) == [("USER_LOGON", "student")]
    assert w.poll() == []
    assert kinds(w.poll()) == [("USER_LOGON", "intruder"), ("CONCURRENT_LOGON", "intruder")]
    assert w.poll() == []  # reported once, not every cycle
    assert kinds(w.poll()) == [("USER_LOGOFF", "intruder")]
    assert kinds(w.poll()) == [("USER_LOGOFF", "student")]


def test_unreadable_sessions_do_not_produce_false_logoffs():
    w = watcher([{"student"}, None, {"student"}])
    w.poll()
    assert w.poll() == [] and w.poll() == []


def test_lock_and_unlock():
    w = watcher([{"student"}] * 3, locks=[False, True, False])
    w.poll()
    assert kinds(w.poll()) == [("SESSION_LOCK", "student")]
    assert kinds(w.poll()) == [("SESSION_UNLOCK", "student")]


POLICY = {"restricted_applications": ["game.exe", "explorer.exe"], "enforce_restrictions": True}


def guard(processes, local=True, terminate_ok=True, clock=None):
    killed = []
    def stop(pid):
        killed.append(pid)
        return terminate_ok
    times = iter(clock or [0] * 10)
    return ContentGuard(local, list_processes=lambda: processes, terminate_process=stop, clock=lambda: next(times)), killed


def test_report_only_unless_both_switches_allow_enforcement():
    procs = [(10, "Game.exe", "student"), (11, "notepad.exe", "student")]
    g, killed = guard(procs, local=False)
    violations = g.check(POLICY)
    assert [(v.process_name, v.action_taken) for v in violations] == [("game.exe", "NONE")] and killed == []
    g, killed = guard(procs, local=True)
    assert g.check({**POLICY, "enforce_restrictions": False})[0].action_taken == "NONE" and killed == []


def test_enforcement_closes_app_but_never_system_processes():
    g, killed = guard([(10, "game.exe", "student"), (4, "explorer.exe", "student")])
    assert [(v.pid, v.action_taken) for v in g.check(POLICY)] == [(10, "TERMINATED")]
    assert killed == [10]
    g, _ = guard([(10, "game.exe", None)], terminate_ok=False)
    assert g.check(POLICY)[0].action_taken == "TERMINATE_FAILED"


def test_report_only_mode_deduplicates_until_interval_passes():
    g, _ = guard([(10, "game.exe", "s")], local=False, clock=[0, 100, 400])
    assert len(g.check(POLICY)) == 1
    assert g.check(POLICY) == []
    assert len(g.check(POLICY)) == 1


def test_no_policy_means_no_action():
    g, killed = guard([(10, "game.exe", "s")])
    assert g.check(None) == [] and g.check({"restricted_applications": []}) == [] and killed == []


def test_many_processes_of_one_app_raise_one_alert():
    g, killed = guard([(10, "game.exe", "s"), (11, "game.exe", "s"), (12, "GAME.EXE", "s")], local=False)
    assert len(g.check(POLICY)) == 1 and killed == []
    g, killed = guard([(10, "game.exe", "s"), (11, "game.exe", "s")])
    violations = g.check(POLICY)
    assert len(violations) == 1 and violations[0].action_taken == "TERMINATED" and killed == [10, 11]
