import math
import threading
import time
import unittest
from types import SimpleNamespace

from liru_app import engine as engine_module
from liru_app.engine import EngineConfig, LearningEngine, compute_runtime_progress, new_unique
from liru_app.moodle import AuthError


def html_for(total, duration, tracked, completion):
    mark = (
        f'<div class="tips"><span class="tips-completion">{completion}</span></div>'
        if tracked else ""
    )
    pct = round(min(100.0, 100.0 * total / duration), 1) if duration else 0.0
    return (
        f'<h1 class="fsresource-media-title">视频.mp4</h1>{mark}'
        f'<p class="number num-bfjd"><span>{pct}</span>%</p>'
        f'<p class="number num-gksc"><span>{total}</span>秒</p>'
    )


class FakeServer:
    """Emulates the live service's 59s cap, per-video cooldown and finish flag."""

    def __init__(self, clock=None, *, tracked=True, duration=120.0, ignore_next=0):
        self.lock = threading.Lock()
        self.clock = clock
        self.tracked = tracked
        self.duration = duration
        self.ignore_next = ignore_next
        self.videos = {}
        self.cmid_by_fsrid = {}
        self.calls = []
        self.fail_auth_after = None

    def now(self):
        return self.clock.time() if self.clock else time.time()

    def register(self, fsrid, duration=None, tracked=None):
        with self.lock:
            self.videos[fsrid] = {
                "duration": duration if duration is not None else self.duration,
                "tracked": self.tracked if tracked is None else tracked,
                "total": 0, "ready": 0.0, "completion": "未完成" if self.tracked else "",
                "last_accept": None, "requests": 0, "accepted": 0,
            }

    def set_time(self, cmid, fsresourceid, seconds, *, finish, progress, unique):
        with self.lock:
            if self.fail_auth_after is not None and len(self.calls) >= self.fail_auth_after:
                raise AuthError("模拟会话过期")
            self.calls.append((cmid, fsresourceid, seconds, finish, progress, unique))
            self.cmid_by_fsrid[fsresourceid] = cmid
            st = self.videos[fsresourceid]
            st["requests"] += 1
            now = self.now()
            duration = st["duration"]
            if self.ignore_next > 0:
                self.ignore_next -= 1
                return {"status": True, "warnings": [], "progress": str(round(100 * st["total"] / duration, 1)),
                        "totaltime": str(st["total"]), "completion": st["completion"]}
            if seconds > 59 or now < st["ready"]:
                return {"status": True, "warnings": [], "progress": str(round(100 * st["total"] / duration, 1)),
                        "totaltime": str(st["total"]), "completion": st["completion"]}
            st["total"] += seconds
            st["accepted"] += 1
            st["last_accept"] = now
            st["ready"] = now + seconds
            if st["tracked"]:
                st["completion"] = "已完成" if finish == 1 and progress >= 100 else "未完成"
            return {
                "status": True,
                "warnings": [],
                "progress": str(round(min(100.0, 100 * st["total"] / duration), 1)),
                "totaltime": str(st["total"]),
                "completion": st["completion"],
            }

    def fetch_view(self, cmid):
        with self.lock:
            for fsrid, st in self.videos.items():
                duration = st["duration"]
                pct = round(min(100.0, 100 * st["total"] / duration), 1)
                mark = (
                    f'<div class="tips"><span class="tips-completion">{st["completion"]}</span></div>'
                    if st["tracked"] else ""
                )
                if cmid == self.cmid_by_fsrid.get(fsrid):
                    return (
                        f'<h1 class="fsresource-media-title">视频.mp4</h1>{mark}'
                        f'<p class="number num-bfjd"><span>{pct}</span>%</p>'
                        f'<p class="number num-gksc"><span>{st["total"]}</span>秒</p>'
                    )
        raise RuntimeError("unknown cmid")


class VirtualClock:
    def __init__(self):
        self.t = 1_000_000.0

    def time(self):
        return self.t

    def monotonic(self):
        return self.t

    def sleep(self, seconds):
        self.t += max(0.0, seconds)


def make_runtime(videos, *, tracked=True, duration=120.0):
    now = engine_module.time.time()
    items = {}
    for i, (cmid, fsrid) in enumerate(videos, 1):
        items[str(cmid)] = {
            "order": i, "cmid": cmid, "course_id": 1, "course_title": "测试课程",
            "fsresourceid": fsrid, "title": f"视频 {i}.mp4", "duration": duration,
            "target_seconds": math.ceil(duration) + 1, "unique": new_unique(),
            "server_total": 0, "progress": 0.0, "completion": "未完成" if tracked else "",
            "tracked": tracked, "done": False, "last_required": None, "next_ready": now,
            "accepted_reports": 0, "rejected_reports": 0, "consecutive_rejects": 0,
        }
    return {
        "status": "starting", "message": "", "selected_course_ids": [1], "started_at": now,
        "finished_at": None, "accepted_reports": 0, "rejected_reports": 0, "focus_cmid": None,
        "items": items,
    }


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.virtual = VirtualClock()
        self._orig_time = engine_module.time
        engine_module.time = self.virtual

    def tearDown(self):
        engine_module.time = self._orig_time

    def _run_virtual(self, server, runtime, logs):
        done = []
        eng = LearningEngine(server, runtime, log=lambda l, m: logs.append((l, m)),
                             on_finished=done.append, config=EngineConfig(chunk_max=59, safety=1.0))
        eng.start()
        eng.join(8)
        self.assertFalse(eng.is_running(), "engine thread did not finish in time")
        return eng.snapshot(), done

    def test_tracked_course_reaches_100_percent_and_done(self):
        server = FakeServer(self.virtual, tracked=True, duration=120.0)
        server.register(5001)
        logs = []
        runtime = make_runtime([(1001, 5001)], tracked=True, duration=120.0)
        snap, finished = self._run_virtual(server, runtime, logs)
        self.assertEqual(snap["status"], "completed")
        self.assertTrue(snap["items"]["1001"]["done"])
        self.assertEqual(snap["items"]["1001"]["progress"], 100.0)
        self.assertEqual(server.videos[5001]["total"], 121)
        self.assertEqual(len(server.calls), 3)
        self.assertEqual([c[2] for c in server.calls], [59, 59, 3])
        self.assertEqual([c[3] for c in server.calls], [0, 0, 1])
        self.assertEqual(snap["accepted_reports"], 3)
        self.assertEqual(snap["rejected_reports"], 0)
        self.assertEqual(len(finished), 1)

    def test_untracked_course_finishes_on_final_flag(self):
        server = FakeServer(self.virtual, tracked=False, duration=100.0)
        server.register(5002)
        logs = []
        runtime = make_runtime([(1002, 5002)], tracked=False, duration=100.0)
        snap, _ = self._run_virtual(server, runtime, logs)
        self.assertEqual(snap["status"], "completed")
        self.assertTrue(snap["items"]["1002"]["done"])
        self.assertEqual(snap["items"]["1002"]["completion"], "已完成")
        self.assertEqual(server.videos[5002]["total"], 101)
        self.assertEqual(server.calls[-1][3], 1)

    def test_multiple_videos_advance_independently(self):
        server = FakeServer(self.virtual, tracked=True, duration=70.0)
        for fsrid in (6001, 6002, 6003):
            server.register(fsrid)
        runtime = make_runtime([(2001, 6001), (2002, 6002), (2003, 6003)], tracked=True, duration=70.0)
        logs = []
        snap, _ = self._run_virtual(server, runtime, logs)
        self.assertEqual(snap["status"], "completed")
        self.assertEqual(snap["accepted_reports"], 6)  # 2 rounds * 3 videos (59 + 12)
        for fsrid in (6001, 6002, 6003):
            self.assertEqual(server.videos[fsrid]["total"], 71)

    def test_throttled_report_is_retried_not_counted_as_progress(self):
        server = FakeServer(self.virtual, tracked=True, duration=65.0, ignore_next=2)
        server.register(5003)
        runtime = make_runtime([(1003, 5003)], tracked=True, duration=65.0)
        logs = []
        snap, _ = self._run_virtual(server, runtime, logs)
        self.assertEqual(snap["status"], "completed")
        self.assertEqual(snap["rejected_reports"], 2)
        self.assertEqual(snap["accepted_reports"], 2)
        self.assertEqual(server.videos[5003]["total"], 66)

    def test_auth_loss_stops_task_with_auth_required(self):
        server = FakeServer(self.virtual, tracked=True, duration=200.0)
        server.register(5004)
        server.fail_auth_after = 1
        runtime = make_runtime([(1004, 5004)], tracked=True, duration=200.0)
        logs = []
        snap, _ = self._run_virtual(server, runtime, logs)
        self.assertEqual(snap["status"], "auth_required")
        self.assertIn("过期", snap["message"])
        self.assertEqual(snap["accepted_reports"], 1)
        self.assertFalse(snap["items"]["1004"]["done"])

    def test_real_time_pause_resume_stop(self):
        engine_module.time = self._orig_time  # use real time for coordination
        server = FakeServer(None, tracked=True, duration=300.0)
        server.register(7001)
        runtime = make_runtime([(3001, 7001)], tracked=True, duration=300.0)
        logs = []
        eng = LearningEngine(server, runtime, log=lambda l, m: logs.append((l, m)),
                             config=EngineConfig(chunk_max=59, safety=0.2))
        eng.start()
        deadline = time.time() + 3
        while time.time() < deadline and len(server.calls) < 1:
            time.sleep(0.02)
        self.assertEqual(len(server.calls), 1)
        ok, _ = eng.pause()
        self.assertTrue(ok)
        self.assertEqual(eng.snapshot()["status"], "paused")
        total_at_pause = server.videos[7001]["total"]
        time.sleep(0.35)
        self.assertEqual(server.videos[7001]["total"], total_at_pause)
        ok, _ = eng.resume()
        self.assertTrue(ok)
        self.assertEqual(eng.snapshot()["status"], "running")
        ok, _ = eng.stop()
        self.assertTrue(ok)
        eng.join(3)
        self.assertFalse(eng.is_running())
        snap = eng.snapshot()
        self.assertEqual(snap["status"], "cancelled")
        self.assertIsNotNone(snap["finished_at"])
        completed, total, _ = compute_runtime_progress(snap)
        self.assertLess(completed, total)


if __name__ == "__main__":
    unittest.main()
