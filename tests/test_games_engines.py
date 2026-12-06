"""تست واحد موتورهای بازی (بدون نیاز به برنامه/دیتابیس): بازپخش و رد گزارش‌های نامعتبر."""
from collections import deque
from datetime import datetime
from types import SimpleNamespace as NS

import pytest

from app.modules.impl.games.engines import minesweeper as ms, snake as sn, sudoku as sd
from app.modules.impl.games.registry import EngineError, engine_keys


def sess(i=1):
    return NS(id=i, started_at=datetime(2026, 12, 6, 10, 0, i % 60))


def test_all_engines_registered():
    assert {"reaction", "tictactoe", "memory", "numpuzzle", "minesweeper", "snake", "sudoku", "game2048"} <= engine_keys()


# ---------- Minesweeper ----------
def _safe_taps(s):
    mines, opened, taps = set(ms._mines(s)), set(), []
    for i in range(ms.N * ms.N):
        if i in mines or i in opened:
            continue
        taps.append(i)
        _, n = ms._play(mines, taps)
        opened = set()
        # بازپخش برای به‌دست‌آوردن خانه‌های باز (همان الگوریتم موتور)
        stack = [i for i in taps]
        while stack:
            x = stack.pop()
            if x in opened or x in mines:
                continue
            opened.add(x)
            if not any(y in mines for y in ms._near(x)):
                stack.extend(ms._near(x))
    return taps


def test_minesweeper_win_and_loss():
    for i in range(1, 6):
        s = sess(i)
        assert ms._evaluate(s, {"taps": _safe_taps(s)}, None, 200 * 40).result == "win"
        mine = ms._mines(s)[0]
        assert ms._evaluate(s, {"taps": [mine]}, None, 1000).result == "loss"


def test_minesweeper_rejects_invalid():
    s = sess()
    taps = _safe_taps(s)
    for report, active in (({"taps": taps + [taps[0]]}, 99999), ({"taps": taps}, 100), ({"taps": taps[:-1]}, 99999),
                           ({"taps": [99]}, 9999), (None, 9999)):
        with pytest.raises(EngineError):
            ms._evaluate(s, report, None, active)


# ---------- Snake ----------
def _bot(s):
    order, snk, ptr, dirs, d0, eaten = sn._order(s), list(sn.START), 0, [], 1, 0

    def next_food():
        nonlocal ptr
        while ptr < len(order) and order[ptr] in snk:
            ptr += 1
        ptr += 1
        return order[ptr - 1] if ptr <= len(order) else -1

    food = next_food()
    while eaten < sn.TARGET and len(dirs) < sn.MAX_TICKS:
        body, q, seen, path = set(snk[:-1]), deque([(snk[0], [])]), {snk[0]}, None
        while q:
            c, p = q.popleft()
            if c == food:
                path = p
                break
            r, cc = divmod(c, sn.N)
            for k, (dr, dc) in enumerate(sn.DIRS):
                a, b = r + dr, cc + dc
                n = a * sn.N + b
                if 0 <= a < sn.N and 0 <= b < sn.N and n not in seen and n not in body:
                    seen.add(n)
                    q.append((n, p + [k]))
        if not path or path[0] == (d0 + 2) % 4:
            return None
        d0 = path[0]
        dirs.append(d0)
        r, cc = divmod(snk[0], sn.N)
        n = (r + sn.DIRS[d0][0]) * sn.N + cc + sn.DIRS[d0][1]
        grow = n == food
        snk.insert(0, n)
        if grow:
            eaten += 1
            if eaten < sn.TARGET:
                food = next_food()
        else:
            snk.pop()
    return dirs if eaten >= sn.TARGET else None


def test_snake_win_and_rejections():
    wins = 0
    for i in range(1, 15):
        s = sess(i)
        dirs = _bot(s)
        if dirs is None:       # ربات حریص ممکن است گیر کند؛ فقط حل‌شده‌ها را می‌سنجیم
            continue
        wins += 1
        t = len(dirs) * sn.TICK_MS
        assert sn._evaluate(s, {"dirs": dirs}, None, t).result == "win"
        for report, active in (({"dirs": dirs + [1]}, t * 2), ({"dirs": dirs}, 100), ({"dirs": dirs[:-1]}, t * 2)):
            with pytest.raises(EngineError):
                sn._evaluate(s, report, None, active)
    assert wins >= 8


def test_snake_wall_loss_and_invalid():
    s = sess()
    assert sn._evaluate(s, {"dirs": [0] * 6}, None, 6 * sn.TICK_MS).result == "loss"
    for report in ({"dirs": [0] * 7}, {"dirs": [9]}, {"dirs": []}, None):
        with pytest.raises(EngineError):
            sn._evaluate(s, report, None, 10 ** 6)


# ---------- Sudoku ----------
def test_sudoku_win_and_rejections():
    for i in range(1, 10):
        s = sess(i)
        full, pz = sd._build(s)
        assert sd._valid(full) and pz.count(0) == sd.BLANKS
        fills = [[c, full[c]] for c in range(81) if pz[c] == 0]
        assert sd._evaluate(s, {"fills": fills}, None, 60000).result == "win"
        given = next(c for c in range(81) if pz[c])
        wrong = [f[:] for f in fills]
        wrong[-1][1] = wrong[-1][1] % 9 + 1
        for report, active in (({"fills": fills[:-1]}, 60000), ({"fills": fills}, 1000),
                               ({"fills": fills + [[given, 1]]}, 60000), ({"fills": wrong}, 60000), (None, 60000)):
            with pytest.raises(EngineError):
                sd._evaluate(s, report, None, active)


def test_sudoku_puzzle_is_deterministic_per_session():
    assert sd._build(sess(3)) == sd._build(sess(3))
    assert sd._build(sess(3))[0] != sd._build(sess(4))[0]



# ---------- 2048 ----------
def _effective_moves(g, s, seed, tries=300):
    import random
    rng, eff = random.Random(seed), []
    for _ in range(tries):
        d = rng.randrange(4)
        try:
            g._play(s, eff + [d])
            eff.append(d)
        except EngineError:
            pass
    return eff


def test_2048_replay_scores_and_rejects():
    from app.modules.impl.games.engines import game2048 as g
    for i in range(1, 6):
        s = sess(i)
        moves = _effective_moves(g, s, i)
        score, top = g._play(s, moves)
        ev = g._evaluate(s, {"moves": moves}, None, len(moves) * 100)
        assert ev.score == score and ev.result in ("win", "done") and top >= 8
        for report, active in (({"moves": []}, 9999), ({"moves": [9]}, 9999), ({"moves": moves}, 1), (None, 9999)):
            with pytest.raises(EngineError):
                g._evaluate(s, report, None, active)


def test_2048_noop_move_rejected():
    from app.modules.impl.games.engines import game2048 as g
    s = sess(2)
    first = _effective_moves(g, s, 2, 1)[:1] or [0]
    with pytest.raises(EngineError):
        g._evaluate(s, {"moves": first * 40}, None, 10 ** 6)  # تکرار یک جهت سرانجام بی‌اثر می‌شود


def test_2048_js_matches_python():
    import json, shutil, subprocess, pathlib
    from app.modules.impl.games.engines import game2048 as g
    if not shutil.which("node"):
        pytest.skip("node نصب نیست")
    harness = pathlib.Path(__file__).with_name("js_2048_harness.js")
    s = sess(7)
    moves = _effective_moves(g, s, 7)
    out = json.loads(subprocess.run(["node", str(harness)], text=True, capture_output=True, timeout=30,
                                    input=json.dumps({"config": g._config(s, None), "moves": moves, "script": g.SCRIPT})).stdout)
    score, _ = g._play(s, moves)
    assert out["msg"].endswith(str(score))
