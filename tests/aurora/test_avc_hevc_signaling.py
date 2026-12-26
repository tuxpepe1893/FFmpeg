from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from avc_hevc_signaling import CheckError, check_signaling


class Validation(unittest.TestCase):
    def test_vui(self):
        payload = ("video_signal_type_present_flag 1 = 1\nvideo_full_range_flag 0 = 0\n"
                   "colour_description_present_flag 1 = 1\ncolour_primaries 00000001 = 1\n"
                   "transfer_characteristics 00000001 = 1\nmatrix_coefficients 00000001 = 1\n")
        for codec, marker in (("h264", "00111 = 7"), ("hevc", "100001 = 33")):
            sps = "nal_unit_type " + marker + "\n"
            valid = sps + payload
            missing = sps + "video_signal_type_present_flag 0 = 0\n"
            check_signaling(valid, codec)
            check_signaling(valid * 2, codec)
            for bad in ["", payload, valid + missing, missing + valid,
                        valid + "video_full_range_flag 1 = 1", valid.replace("matrix", "missing"),
                        valid + "matrix_coefficients 00000001 = 1\n"]:
                with self.assertRaisesRegex(CheckError, "bitstream field"):
                    check_signaling(bad, codec)


if __name__ == '__main__':
    unittest.main()
