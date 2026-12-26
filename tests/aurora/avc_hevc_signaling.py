"""Validate trace_headers output for known limited-range BT.709 inputs."""
import re


class CheckError(Exception):
    pass


def require(condition, detail):
    if not condition:
        raise CheckError(detail)


def check_signaling(trace, codec="h264"):
    # Check the declared input of this synthetic trial without retagging the encoder's output.
    require(codec in ("h264", "hevc"), "unsupported color check")
    sps_type = "7" if codec == "h264" else "33"
    pattern = r"\b{}\s+[01]+\s*=\s*(\d+)"
    units = re.split(pattern.format("nal_unit_type"), trace)
    headers = [units[i + 1] for i in range(1, len(units), 2) if units[i] == sps_type]
    require(headers, f"{codec} bitstream field missing sequence parameter set")
    for field, expected in (("colour_primaries", "1"), ("transfer_characteristics", "1"),
                            ("matrix_coefficients", "1"), ("video_full_range_flag", "0")):
        # Retain the original global conflict check, including values outside the SPS.
        found = re.findall(pattern.format(field), trace)
        require(set(found) == {expected}, f"bitstream field {field}")
        for index, sps in enumerate(headers):
            require(re.findall(pattern.format(field), sps) == [expected],
                    f"{codec} SPS {index} bitstream field {field}")
    for index, sps in enumerate(headers):
        for flag in ("video_signal_type_present_flag", "colour_description_present_flag"):
            require(re.findall(pattern.format(flag), sps) == ["1"],
                    f"{codec} SPS {index} bitstream field {flag}")
