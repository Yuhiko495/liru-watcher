import unittest

from liru_app.moodle import is_done, m3u8_duration, parse_view, playlist_variant


def video_html(*, tracked=True, progress="42.5", watched="59", completion="未完成"):
    mark = (
        f'<div class="tips">需要达到<span>100%</span>的观看进度，当前状态为'
        f'<span class="tips-completion">{completion}</span></div>'
        if tracked else ""
    )
    return f"""
    <h1 class="fsresource-media-title">  测试视频 &amp; 第一节.mp4 </h1>
    {mark}
    <p class="number num-bfjd"><span>{progress}</span>%</p>
    <p class="number num-gksc"><span>{watched}</span>秒</p>
    <script>
    var playerdata = {{'userid':1,'source':'{{\\"OD\\":\\"https://media.example/v/index.m3u8?token=secret\\"}}','width':800,'fsresourceid':35500,'sesskey':'x'}};
    </script>
    """


class ParserTests(unittest.TestCase):
    def test_parse_tracked_video(self):
        p = parse_view(video_html(), 887299)
        self.assertEqual(p["cmid"], 887299)
        self.assertEqual(p["title"], "测试视频 & 第一节.mp4")
        self.assertTrue(p["has_player"])
        self.assertEqual(p["fsresourceid"], 35500)
        self.assertEqual(p["watched"], 59)
        self.assertEqual(p["progress"], 42.5)
        self.assertEqual(p["completion"], "未完成")
        self.assertTrue(p["tracked"])
        self.assertFalse(is_done(p))
        self.assertIn("OD", p["sources"])
        self.assertNotIn("token", p)  # signed URLs are never exposed in model fields

    def test_tracked_completion_requires_status_not_only_percentage(self):
        p = parse_view(video_html(progress="100", completion="未完成"), 1)
        self.assertEqual(p["progress"], 100.0)
        self.assertFalse(is_done(p))
        p = parse_view(video_html(progress="100", completion="已完成"), 1)
        self.assertTrue(is_done(p))

    def test_untracked_course_without_completion_marker(self):
        p = parse_view(video_html(tracked=False, progress="0", watched="0"), 2)
        self.assertFalse(p["tracked"])
        self.assertIsNone(p["completion"])
        self.assertFalse(is_done(p))
        p = parse_view(video_html(tracked=False, progress="100", watched="123"), 2)
        self.assertTrue(p["tracked"] is False)
        self.assertTrue(is_done(p))

    def test_non_video_resource_has_no_player(self):
        html = '<h1 class="fsresource-media-title">第一课课件.pptx</h1><iframe class="fsresource-iframe"></iframe>'
        p = parse_view(html, 3)
        self.assertEqual(p["title"], "第一课课件.pptx")
        self.assertFalse(p["has_player"])
        self.assertEqual(p["sources"], {})
        self.assertFalse(is_done(p))

    def test_duration(self):
        playlist = "#EXTM3U\n#EXTINF:6.733289,\na.ts\n#EXTINF:7.266667,\nb.ts\n#EXTINF:10,\nc.ts\n"
        self.assertAlmostEqual(m3u8_duration(playlist), 24.0, places=3)
        master = "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nlow/index.m3u8\n"
        self.assertEqual(m3u8_duration(master), 0.0)
        self.assertEqual(
            playlist_variant(master, "https://media.example/hls/master.m3u8?token=t"),
            "https://media.example/hls/low/index.m3u8",
        )


if __name__ == "__main__":
    unittest.main()
