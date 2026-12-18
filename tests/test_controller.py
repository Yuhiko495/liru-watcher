import tempfile
import time
import unittest
from pathlib import Path

from liru_app.controller import AppController
from liru_app.engine import EngineConfig
from liru_app.session import SessionStore

from tests.test_engine import FakeServer


def small_catalog():
    video = {
        "order": 1, "cmid": 1001, "fsresourceid": 5001, "title": "测试视频.mp4",
        "section": 1, "section_title": "第一章", "duration": 10.0, "target_seconds": 11,
        "watched": 0, "progress": 0.0, "completion": "未完成", "tracked": True, "done": False,
    }
    return {
        "schema": 2, "updated_at": time.time(), "courses": [
            {"id": 1, "fullname": "测试视频课", "category": "测试", "has_videos": True, "video_count": 1,
             "completed_count": 0, "duration": 10.0, "watched": 0, "target_seconds": 11, "watched_capped": 0,
             "videos": [video]},
            {"id": 2, "fullname": "无视频课", "category": "测试", "has_videos": False, "video_count": 0,
             "completed_count": 0, "duration": 0.0, "watched": 0, "target_seconds": 0, "watched_capped": 0, "videos": []},
        ],
    }


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.data = Path(self.td.name)
        self.ctrl = AppController(self.data, auto_boot=False, engine_config=EngineConfig(chunk_max=59, safety=0.2))
        self.server = FakeServer(None, tracked=True, duration=10.0)
        self.server.register(5001)
        self.ctrl.client = self.server
        self.ctrl.auth.update(authenticated=True, checking=False, user_id=100001, message="会话有效")
        self.ctrl.catalog = small_catalog()

    def tearDown(self):
        self.ctrl.shutdown()
        self.td.cleanup()

    def test_idle_snapshot_contract(self):
        snap = self.ctrl.get_snapshot()
        self.assertEqual(snap["app"]["version"], "2.0.0")
        self.assertEqual(snap["runtime"]["status"], "idle")
        self.assertEqual(snap["catalog"]["total_courses"], 2)
        self.assertEqual(snap["catalog"]["video_courses"], 1)
        self.assertEqual(snap["catalog"]["total_videos"], 1)
        self.assertEqual(snap["catalog"]["overall_percent"], 0.0)
        self.assertEqual(snap["runtime"]["items"], {})
        self.assertTrue(snap["auth"]["authenticated"])
        self.assertTrue(any("已启动" in x["message"] for x in snap["logs"]))

    def test_rejects_bad_selection(self):
        self.assertFalse(self.ctrl.start_task([])["ok"])
        self.assertFalse(self.ctrl.start_task([2])["ok"])  # no videos
        self.assertFalse(self.ctrl.start_task([999])["ok"])
        self.assertEqual(self.ctrl.get_snapshot()["runtime"]["status"], "idle")

    def test_start_progress_snapshot_complete_and_persist(self):
        result = self.ctrl.start_task([1])
        self.assertTrue(result["ok"], result)
        deadline = time.time() + 5
        snap = self.ctrl.get_snapshot()
        while time.time() < deadline and snap["runtime"]["status"] not in {"completed", "error", "partial", "auth_required"}:
            time.sleep(0.03)
            snap = self.ctrl.get_snapshot()
        self.assertEqual(snap["runtime"]["status"], "completed", snap["runtime"].get("message"))
        self.assertEqual(snap["runtime"]["completed"], 1)
        self.assertEqual(snap["runtime"]["total"], 1)
        self.assertEqual(snap["runtime"]["pending"], 0)
        self.assertEqual(snap["runtime"]["percent"], 100.0)
        self.assertEqual(snap["runtime"]["accepted_reports"], 1)
        item = snap["runtime"]["items"]["1001"]
        self.assertTrue(item["done"])
        self.assertEqual(item["server_total"], 11)
        self.assertEqual(snap["runtime"]["focus_cmid"], 1001)
        # catalog snapshot is overlaid live and final state persisted for next launch
        video = snap["catalog"]["courses"][0]["videos"][0]
        self.assertTrue(video["done"])
        self.assertEqual(snap["catalog"]["completed_videos"], 1)
        self.assertEqual(snap["catalog"]["overall_percent"], 100.0)
        stored = AppController(self.data, auto_boot=False)
        try:
            saved = stored.get_snapshot()["catalog"]["courses"][0]["videos"][0]
            self.assertTrue(saved["done"])
            self.assertEqual(saved["watched"], 11)
        finally:
            stored.shutdown()
        self.assertFalse(self.ctrl.start_task([1])["ok"])  # already complete

    def test_second_task_rejected_while_running_and_auth_loss(self):
        self.assertEqual(self.ctrl.pause_task()["ok"], False)
        self.assertEqual(self.ctrl.stop_task()["ok"], False)
        store = SessionStore(self.data / "session.dpapi")
        store.save("MoodleSession=test-value")
        self.ctrl.auth.update(authenticated=False)
        result = self.ctrl.clear_session()
        self.assertTrue(result["ok"])
        self.assertFalse(store.exists())
        self.assertFalse(self.ctrl.refresh_courses()["ok"])


if __name__ == "__main__":
    unittest.main()
