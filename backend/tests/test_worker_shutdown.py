"""Stage 2 (5.2, IN1): the background worker stops when told to (SIGTERM / `docker stop`).

As PID 1 in its container, Python ignores SIGTERM unless a handler is installed, so `docker stop`
used to wait out the grace period and then kill it.  The worker now finishes the job it is on and
exits; a job that outlives the grace period is still requeued by the stale-job reaper.
"""

import signal
import threading
import time

import pytest

from app import worker


@pytest.fixture(autouse=True)
def _fresh_flag():
    worker._stopping.clear()
    yield
    worker._stopping.clear()


def test_the_loop_exits_soon_after_a_stop_is_requested(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker.job_service, "run_once", lambda db, **_: False)
    monkeypatch.setattr(worker, "run_ai_lane_forever", lambda: None)
    monkeypatch.setattr(worker.settings, "worker_poll_interval_seconds", 30.0)  # would hang a sleep
    monkeypatch.setattr(worker, "run_sweeps_forever", lambda: None)
    thread = threading.Thread(target=worker.run_forever)
    thread.start()
    time.sleep(0.3)
    worker.request_stop()
    thread.join(timeout=5)
    assert not thread.is_alive(), "worker kept running after a stop was requested"


def test_a_job_in_progress_finishes_before_the_loop_exits(monkeypatch: pytest.MonkeyPatch) -> None:
    started, release, finished = threading.Event(), threading.Event(), threading.Event()
    calls: list[int] = []

    def run_once(db, **_) -> bool:
        calls.append(1)
        started.set()
        release.wait(5)
        finished.set()
        return True  # claimed a job, so the loop would immediately ask for another

    monkeypatch.setattr(worker.job_service, "run_once", run_once)
    monkeypatch.setattr(worker, "run_sweeps_forever", lambda: None)
    monkeypatch.setattr(worker, "run_ai_lane_forever", lambda: None)
    thread = threading.Thread(target=worker.run_forever)
    thread.start()
    assert started.wait(5)
    worker.request_stop()  # asked to stop while the job is running
    release.set()
    thread.join(timeout=5)
    assert finished.is_set()
    assert not thread.is_alive()
    assert len(calls) == 1, "claimed another job after being asked to stop"


def test_sigterm_and_sigint_ask_the_worker_to_stop() -> None:
    previous = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT)}
    try:
        worker.install_signal_handlers()
        assert signal.getsignal(signal.SIGTERM) == worker.request_stop
        assert signal.getsignal(signal.SIGINT) == worker.request_stop
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def test_the_sweeps_thread_also_stops(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worker, "_run_sweep", lambda *a, **k: None)
    thread = threading.Thread(target=worker.run_sweeps_forever)
    thread.start()
    time.sleep(0.2)
    worker.request_stop()
    thread.join(timeout=8)  # one 5 s wait at most, and it is cut short by the flag
    assert not thread.is_alive()
