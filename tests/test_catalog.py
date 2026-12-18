import unittest

from liru_app.catalog import CatalogScanner, catalog_totals, recalculate_course
from liru_app.moodle import MoodleClient, parse_view, m3u8_duration, playlist_variant


class FakeCatalogClient:
    def __init__(self):
        self.video_url_calls = 0
        self.moodle = MoodleClient("MoodleSession=unused", base_url="https://example.invalid")
        self.moodle.sesskey = "test"

    def get_enrolled_courses(self):
        return [
            {"id": 101, "fullname": "含视频课程", "coursecategory": "测试学院", "progress": 10, "visible": True},
            {"id": 102, "fullname": "纯课件课程", "coursecategory": "通识", "progress": 0, "visible": True},
        ]

    def get_course_state(self, course_id):
        if course_id == 102:
            return {"section": [], "cm": [{"id": "900", "module": "fsresource", "name": "讲义.pptx", "visible": True, "uservisible": True}]}
        return {
            "section": [
                {"id": "1", "title": "第一章"},
                {"id": "2", "title": "测试章节"},
            ],
            "cm": [
                {"id": "201", "module": "fsresource", "name": "第一集.mp4", "visible": True, "uservisible": True, "sectionid": "2", "sectionnumber": 1},
                {"id": "202", "module": "fsresource", "name": "背景音乐.mp3", "visible": True, "uservisible": True, "sectionid": "2", "sectionnumber": 1},
                {"id": "203", "module": "quiz", "name": "小测", "visible": True, "uservisible": True, "sectionid": "2"},
                {"id": "204", "module": "fsresource", "name": "课件.pptx", "visible": True, "uservisible": True, "sectionid": "2", "sectionnumber": 1},
                {"id": "205", "module": "fsresource", "name": "视频无扩展名", "visible": True, "uservisible": True, "sectionid": "2", "sectionnumber": 1},
                {"id": "206", "module": "fsresource", "name": "隐藏视频", "visible": False, "uservisible": False, "sectionid": "2", "sectionnumber": 1},
                {"id": "207", "module": "fsresource", "name": "损坏视频", "visible": True, "uservisible": True, "sectionid": "2", "sectionnumber": 1},
            ],
        }

    def fetch_view(self, cmid):
        # Real Moodle path is used; delegate to a deterministic local response.
        return {
            201: '<h1 class="fsresource-media-title">第一集.mp4</h1><div class="tips">需要达到<span>100%</span>的观看进度，当前状态为<span class="tips-completion">已完成</span></div><p class="number num-bfjd"><span>100</span>%</p><p class="number num-gksc"><span>125</span>秒</p><script>var playerdata = {\'fsresourceid\':5001,\'source\':\'{"OD":"https://fs.example/a/index.m3u8?token=redacted"}\'};</script>',
            202: '<h1 class="fsresource-media-title">背景音乐.mp3</h1><p class="number num-bfjd"><span>0</span>%</p><script>var playerdata = {\'fsresourceid\':5002,\'source\':\'{"OD":"https://fs.example/audio.m3u8"}\'};</script>',
            204: '<h1 class="fsresource-media-title">课件.pptx</h1><iframe class="fsresource-iframe"></iframe>',
            205: '<h1 class="fsresource-media-title">视频无扩展名</h1><p class="number num-bfjd"><span>50</span>%</p><p class="number num-gksc"><span>12</span>秒</p><script>var playerdata = {\'fsresourceid\':5005,\'source\':\'{"SD":"https://fs.example/m/index.m3u8"}\'};</script>',
            207: '<h1 class="fsresource-media-title">损坏视频.mp4</h1><script>var playerdata = {\'fsresourceid\':5007,\'source\':\'{}\'};</script>',
            900: '<h1 class="fsresource-media-title">讲义.pptx</h1><iframe></iframe>',
        }[cmid]

    def fetch_text(self, url, timeout=20.0):
        self.video_url_calls += 1
        if "fs.example/m/" in url:
            return "#EXTM3U\n#EXTINF:20.0,\na.ts\n#EXTINF:40.0,\nb.ts\n"
        return "#EXTM3U\n#EXTINF:120.0,\na.ts\n"


class CatalogTests(unittest.TestCase):
    def test_scan_filters_media_and_computes_progress(self):
        client = FakeCatalogClient()
        updates = []
        logs = []
        cache = {}
        scanner = CatalogScanner(client, duration_cache=cache, on_status=updates.append,
                                 on_log=lambda l, m: logs.append((l, m)), workers=4)
        catalog = scanner.scan()
        self.assertEqual(len(catalog["courses"]), 2)
        course = catalog["courses"][0]
        self.assertEqual(course["id"], 101)
        self.assertEqual(course["video_count"], 2)
        self.assertEqual(course["completed_count"], 1)
        self.assertEqual([v["cmid"] for v in course["videos"]], [201, 205])
        self.assertEqual([v["order"] for v in course["videos"]], [1, 2])
        self.assertEqual(course["videos"][0]["section_title"], "测试章节")
        self.assertEqual(course["videos"][0]["duration"], 120.0)
        self.assertEqual(course["videos"][0]["target_seconds"], 121)
        self.assertTrue(course["videos"][0]["done"])
        self.assertTrue(course["videos"][0]["tracked"])
        second = course["videos"][1]
        self.assertFalse(second["tracked"])
        self.assertEqual(second["duration"], 60.0)
        self.assertEqual(second["watched"], 12)
        self.assertFalse(second["done"])
        self.assertEqual(course["duration"], 180.0)
        self.assertEqual(course["watched_capped"], 121 + 12)
        other = catalog["courses"][1]
        self.assertTrue(other["scanned"])
        self.assertFalse(other["has_videos"])
        self.assertEqual(other["videos"], [])
        self.assertTrue(any("207" in e for e in catalog["errors"]))
        totals = catalog_totals(catalog["courses"])
        self.assertEqual(totals["total_courses"], 2)
        self.assertEqual(totals["video_courses"], 1)
        self.assertEqual(totals["total_videos"], 2)
        self.assertEqual(totals["completed_videos"], 1)
        self.assertAlmostEqual(totals["overall_percent"], round(100 * 133 / 182, 1))
        self.assertEqual(len(cache), 2)  # durations memoised for next refresh
        self.assertTrue(any(p.get("files_done") == 6 for p in updates))
        self.assertFalse(updates[-1]["active"])
        self.assertTrue(all("token" not in str(x).lower() for x in (catalog, updates, logs)))

    def test_second_scan_uses_duration_cache(self):
        client = FakeCatalogClient()
        cache = {}
        CatalogScanner(client, duration_cache=cache, workers=4).scan()
        first_calls = client.video_url_calls
        Client2 = FakeCatalogClient()
        CatalogScanner(Client2, duration_cache=cache, workers=4).scan()
        self.assertEqual(first_calls, 2)
        self.assertEqual(Client2.video_url_calls, 0)


if __name__ == "__main__":
    unittest.main()
