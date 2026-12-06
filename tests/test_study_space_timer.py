"""ماشین‌حالت تایمر (خالص؛ بدون DB). ساعت با datetime تزریق می‌شود."""
import importlib.util
import pathlib
from datetime import datetime, timedelta
from types import SimpleNamespace

_p = pathlib.Path(__file__).resolve().parents[1] / "app/modules/impl/study_space/timer.py"
_spec = importlib.util.spec_from_file_location("ss_timer", _p)
T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(T)

T0 = datetime(2026, 12, 6, 10, 0, 0)


def mk(**kw):
    d = dict(phase="idle", phase_started_at=None, phase_seconds=0, paused_left=None,
             focus_s=600, short_s=120, long_s=300, cycles=3, cycle_no=1)
    d.update(kw)
    return SimpleNamespace(**d)


def at(sec):
    return T0 + timedelta(seconds=sec)


def test_normalize_clamps():
    n = T.normalize(1, 99999, "x", 99)
    assert n == {"focus_s": 300, "short_s": 1800, "long_s": 900, "cycles": 12}


def test_full_cycle_and_no_break_after_last_focus():
    t = mk()
    T.apply(t, "start", T0)
    assert T.view(t, at(0))["phase"] == "focus" and T.view(t, at(0))["left"] == 600
    v = T.view(t, at(600)); assert v["phase"] == "short" and v["cycle"] == 1
    v = T.view(t, at(720)); assert v["phase"] == "focus" and v["cycle"] == 2
    v = T.view(t, at(1320)); assert v["phase"] == "short" and v["cycle"] == 2
    v = T.view(t, at(1440)); assert v["phase"] == "focus" and v["cycle"] == 3
    assert T.view(t, at(1440 + 599))["phase"] == "focus"
    assert T.view(t, at(1440 + 600))["phase"] == "done"          # بعد از دور آخر استراحت نیست


def test_long_break_after_fourth_focus():
    t = mk(cycles=5)
    T.apply(t, "start", T0)
    seq, now = [], 0
    for _ in range(8):
        v = T.view(t, at(now)); seq.append(v["phase"]); now += v["duration"]
    assert seq == ["focus", "short", "focus", "short", "focus", "short", "focus", "long"]


def test_view_does_not_mutate_and_settle_logs_completed_focus():
    t = mk()
    T.apply(t, "start", T0)
    T.view(t, at(99999))
    assert t.phase == "focus" and t.cycle_no == 1                  # view فقط‌خواندنی است
    done = T.settle(t, at(1440 + 600))
    assert [d.seconds for d in done] == [600, 600, 600] and t.phase == "done"
    assert done[1].start == at(720) and done[1].end == at(1320)    # مرزها از پایان فاز قبل، نه ساعت پرسش


def test_pause_resume_preserves_remaining():
    t = mk()
    T.apply(t, "start", T0)
    T.apply(t, "pause", at(100))
    assert T.view(t, at(5000))["left"] == 500 and T.view(t, at(5000))["paused"]      # در مکث، زمان نمی‌گذرد
    T.apply(t, "resume", at(5000))
    assert T.view(t, at(5100))["left"] == 400
    assert T.view(t, at(5500))["phase"] == "short"


def test_skip_and_reset_report_partial_focus_only():
    t = mk()
    T.apply(t, "start", T0)
    done, partial = T.apply(t, "skip", at(250))
    assert done == [] and round(partial) == 250 and t.phase == "short"
    done, partial = T.apply(t, "skip", at(260))                     # رد کردن استراحت: partial صفر
    assert partial == 0 and t.phase == "focus" and t.cycle_no == 2
    done, partial = T.apply(t, "reset", at(300))
    assert round(partial) == 40 and t.phase == "idle" and t.cycle_no == 1


def test_invalid_transitions():
    t = mk()
    for a in ("pause", "resume", "skip"):
        try:
            T.apply(t, a, T0); assert False, a
        except ValueError:
            pass
    try:
        T.apply(t, "explode", T0); assert False
    except ValueError:
        pass
    T.apply(t, "start", T0)
    try:
        T.apply(t, "start", at(1)); assert False                      # شروع دوباره‌ی تایمر در حال اجرا
    except ValueError:
        pass


def test_start_applies_clamped_params():
    t = mk()
    T.apply(t, "start", T0, {"focus_s": 10, "cycles": 2})
    assert t.focus_s == 300 and t.cycles == 2 and t.phase_seconds == 300


def test_idle_after_done_can_restart():
    t = mk(cycles=1)
    T.apply(t, "start", T0)
    assert T.view(t, at(600))["phase"] == "done"
    T.settle(t, at(600))
    T.apply(t, "start", at(700))
    assert t.phase == "focus" and t.cycle_no == 1
