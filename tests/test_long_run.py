"""Tests for long_run.py (throwaway locks and this very process; nothing is stopped)."""
import importlib.util
import os
import pathlib
import threading
import subprocess
import sys
import time

spec = importlib.util.spec_from_file_location("long_run", pathlib.Path(__file__).parents[1] / "long_run.py")
lr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lr)


def finished_pid() -> int:
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid


def test_this_process_has_a_start_time_in_the_past():
    start = lr.process_start(os.getpid())
    assert start is not None and start <= time.time()


def test_a_finished_process_is_gone():
    assert lr.process_start(finished_pid()) is None


def test_impossible_pids_are_gone():
    assert lr.process_start(0) is None
    assert lr.process_start(-1) is None


def test_no_lock_is_free(tmp_path):
    assert lr.lock_state(tmp_path / ".lock") == ("free", None, 0.0)


def test_a_living_holder_holds_at_any_age(tmp_path):
    lock = tmp_path / ".lock"
    lock.write_text(str(os.getpid()))
    state, pid, age = lr.lock_state(lock, now=lambda: lock.stat().st_mtime + 86400)
    assert (state, pid) == ("held", os.getpid()) and age == 86400


def test_a_gone_holder_is_stale_even_when_the_lock_is_new(tmp_path):
    lock = tmp_path / ".lock"
    lock.write_text(str(finished_pid()))
    assert lr.lock_state(lock)[0] == "stale"


def test_a_process_younger_than_the_lock_reuses_the_pid(tmp_path):
    lock = tmp_path / ".lock"
    lock.write_text("14584")
    assert lr.lock_state(lock, started=lambda pid: lock.stat().st_mtime + 3600)[0] == "stale"


def test_an_unreadable_start_time_counts_as_alive(tmp_path):
    lock = tmp_path / ".lock"
    lock.write_text("14584")
    assert lr.lock_state(lock, started=lambda pid: 0.0)[0] == "held"


def test_a_lock_without_a_pid_falls_back_on_age(tmp_path):
    lock = tmp_path / ".lock"
    lock.write_text("")
    assert lr.lock_state(lock)[0] == "held"
    assert lr.lock_state(lock, now=lambda: lock.stat().st_mtime + lr.LOCK_FRESH_SEC + 1)[0] == "stale"


def test_keep_awake_uses_the_continuous_system_flag(monkeypatch):
    seen = []

    class Kernel:
        def SetThreadExecutionState(self, flags):
            seen.append(flags)
            return 1

    monkeypatch.setattr(lr, "_kernel32", Kernel)
    monkeypatch.setattr(lr.os, "name", "nt")
    assert lr.keep_awake() is True
    assert seen == [0x80000001]


def test_only_one_of_many_can_acquire(tmp_path):
    lock = tmp_path / ".lock"
    won = []
    gate = threading.Barrier(8)

    def racer():
        gate.wait()
        won.append(lr.acquire(lock, started=lambda pid: 1.0))

    threads = [threading.Thread(target=racer) for _ in range(8)]
    [x.start() for x in threads]
    [x.join() for x in threads]
    assert won.count(True) == 1


def test_a_dead_holders_lock_is_replaced(tmp_path):
    lock = tmp_path / ".lock"
    lock.write_text("999999", encoding="utf-8")
    assert lr.acquire(lock, started=lambda pid: None) is True
    assert lock.read_text(encoding="utf-8") == str(os.getpid())


def test_a_living_holders_lock_is_kept(tmp_path):
    lock = tmp_path / ".lock"
    lock.write_text("4242", encoding="utf-8")
    assert lr.acquire(lock, started=lambda pid: 1.0) is False
    assert lock.read_text(encoding="utf-8") == "4242"


def test_release_leaves_another_runs_lock(tmp_path):
    lock = tmp_path / ".lock"
    lock.write_text("4242", encoding="utf-8")
    lr.release(lock)
    assert lock.exists()
    lock.write_text(str(os.getpid()), encoding="utf-8")
    lr.release(lock)
    assert not lock.exists()


def test_an_old_lock_on_an_unreadable_process_goes_stale(tmp_path):
    lock = tmp_path / ".lock"
    lock.write_text("4", encoding="utf-8")
    mtime = lock.stat().st_mtime
    assert lr.lock_state(lock, lambda: mtime + 60, lambda pid: 0.0)[0] == "held"
    assert lr.lock_state(lock, lambda: mtime + 30 * 86400, lambda pid: 0.0)[0] == "stale"

