import tempfile
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import frames
from frames import CheckError


class Validation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix=".test-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / "output"
        self.expected = frames.planes(640, 480, 0, False)

    def save(self, frame, count=1):
        self.output.write_bytes(b"".join(p.tobytes() for p in frame) * count)

    def rejected(self, frame, reason, count=1):
        self.save(frame, count)
        with self.assertRaisesRegex(CheckError, reason):
            frames.compare(self.output, "h264", 640, 480, count)

    def test_verbatim_and_nv12(self):
        self.save(self.expected)
        self.assertEqual(frames.compare(self.output, "h264", 640, 480, 1), [99.0] * 3)
        y, u, v = self.expected
        buf = self.root / "raw"
        frames.write_nv12(buf, 640, 480, 1, False)
        source = buf.read_bytes()
        self.assertEqual(source[:y.size], y.tobytes())
        self.assertEqual(source[y.size::2], u.tobytes())
        self.assertEqual(source[y.size + 1::2], v.tobytes())

    def test_duplicate(self):
        self.rejected(self.expected, "ID", 2)

    def test_swap_uv(self):
        y, u, v = self.expected
        self.rejected((y, v, u), "PSNR|bias")

    def test_shift_color(self):
        self.expected[1][:] += 7
        self.rejected(self.expected, "bias")

    def test_padding(self):
        self.expected[0][-8:] = 0
        self.rejected(self.expected, "bottom stripe")

    def test_blanked_rows(self):
        self.expected[0][84:87] = 128
        self.rejected(self.expected, "PSNR|bad pixels")

    def test_blanked_column(self):
        self.expected[0][:, 5] = 128
        self.rejected(self.expected, "PSNR|bad pixels")

    def test_short_read(self):
        self.output.write_bytes(b"")
        with self.assertRaisesRegex(CheckError, "length"):
            frames.compare(self.output, "hevc", 640, 480, 1)

    def test_metadata(self):
        info = dict(width=640, height=480, codec_name="hevc", key_frame=1, color_range="tv",
                    color_space="bt709", color_primaries="bt709", color_transfer="bt709",
                    pix_fmt="yuv420p")
        for changes in ({}, {"pts_time": "0.0"}, {"pts_time": "0.034"}, {"width": 648},
                        {"pix_fmt": "yuv422p"}, {"color_range": "pc"}, {"color_space": "smpte170m"}):
            with self.subTest(changes=changes):
                output = dict(streams=[info], frames=[dict(info, pts_time="0.000"),
                                                      dict(info, pts_time="0.033") | changes])
                if changes:
                    with self.assertRaises(CheckError):
                        frames.metadata(output, "hevc", 640, 480, 2)
                else:
                    frames.metadata(output, "hevc", 640, 480, 2)
        with self.assertRaisesRegex(CheckError, "expected"):
            frames.metadata(output, "hevc", 640, 480, 3)

    def test_jpeg(self):
        info = dict(width=640, height=480, codec_name="mjpeg", key_frame=1,
                    color_range="pc", pix_fmt="yuvj420p")
        output = dict(streams=[info], frames=[dict(info, pts_time="0.000")])
        frames.metadata(output, "mjpeg", 640, 480, 1)
        info["color_range"] = "tv"
        with self.assertRaisesRegex(CheckError, "full range"):
            frames.metadata(output, "mjpeg", 640, 480, 1)


if __name__ == '__main__':
    unittest.main()
