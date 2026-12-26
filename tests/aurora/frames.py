"""Known input and independent decoded-frame checks for the J715 encoder trial."""
from math import log10

import numpy as np

SIZES = {"480": (640, 480), "1080": (1920, 1080), "2160": (3840, 2160)}
CODECS = ("h264", "hevc", "mjpeg")
FPS = 30


class CheckError(Exception):
    pass


def require(condition, detail):
    if not condition:
        raise CheckError(detail)


def planes(w, h, number, jpeg):
    """Y, Cb and Cr test planes with a four-bit ID and a crop witness."""
    require((w, h) in SIZES.values() and 0 <= number < 16, "unexpected pattern size or ID")
    low, high = (2, 253) if jpeg else (16, 235)
    y = np.empty((h, w), np.uint8)
    u = np.empty((h // 2, w // 2), np.uint8)
    v = np.empty_like(u)
    for n, (luma, cb, cr) in enumerate((
            (low, 128, 128), (52, 176, 110), (85, 96, 189), (107, 86, 80),
            (135, 178, 154), (169, 83, 146), (195, 136, 89), (high, 128, 128))):
        x = slice(n * w // 8, (n + 1) * w // 8)
        uvx = slice(n * w // 16, (n + 1) * w // 16)
        y[:, x], u[:, uvx], v[:, uvx] = luma, cb, cr
    # A moving box checks temporal order independently of the ID.
    x = ((number * 37) % (w // 16 - 8)) * 16
    y[h // 2:h // 2 + 96, x:x + 128] = np.arange(64, 192, dtype=np.uint8)
    for bit in range(4):
        y[:64, bit * w // 4:(bit + 1) * w // 4] = high if number & (1 << bit) else low
    y[-8:] = high if number % 2 else low
    return y, u, v


def write_nv12(path, w, h, count, jpeg):
    with path.open("xb") as raw:
        for i in range(count):
            y, u, v = planes(w, h, i, jpeg)
            y.tofile(raw)
            np.stack((u, v), axis=2).tofile(raw)


def metadata(report, codec, w, h, count):
    streams, frames = report["streams"], report["frames"]
    require(len(streams) == 1 and streams[0]["codec_name"] == codec, "stream count or codec")
    require(len(frames) == count, f"expected {count} frames, got {len(frames)}")
    require(frames[0]["key_frame"] == 1, "missing initial key frame")
    for i, entry in enumerate([streams[0]] + frames):
        require((entry["width"], entry["height"]) == (w, h), "visible dimensions")
        if codec == "mjpeg":
            require(entry["pix_fmt"] in ("yuvj420p", "yuv420p"), "JPEG pixel format")
            require(entry.get("color_range") == "pc", "JPEG full range")
            if i:
                require(entry["key_frame"] == 1, "JPEG non-key frame")
        else:
            require(entry["pix_fmt"] == "yuv420p", "video pixel format")
            require(entry.get("color_range") == "tv", "video limited range")
            for attr in ("color_space", "color_transfer", "color_primaries"):
                require(entry.get(attr) == "bt709", f"missing or incorrect {attr}")
        if i:
            expected = (i - 1) / FPS
            require(abs(float(entry["pts_time"]) - expected) <= .00051, "timestamp discontinuity")


def compare(path, codec, w, h, count):
    require(path.stat().st_size == count * w * h * 3 // 2, "raw decoded length")
    worst = [99.0] * 3
    with path.open("rb") as raw:
        for i in range(count):
            ref = planes(w, h, i, codec == "mjpeg")
            for channel, expected in enumerate(ref):
                data = raw.read(expected.size)
                require(len(data) == expected.size, "short read")
                actual = np.frombuffer(data, np.uint8).reshape(expected.shape)
                if not channel:
                    identifier = sum((int(actual[8:56, k*w//4+8:(k+1)*w//4-8].mean() > 125) << k)
                                     for k in range(4))
                    require(identifier == i, f"decoded frame {i} carried ID {identifier}")
                    delta = abs(float(actual[-6:].mean()) - int(expected[-1, 0]))
                    require(delta < 8, "bottom stripe missing or incorrectly cropped")
                err = actual.astype(np.float32)
                err -= expected
                require(abs(float(err.mean())) < 5, "plane bias")
                np.square(err, out=err)
                mse = float(err.mean(dtype=np.float64))
                psnr = 10 * log10(255**2 / mse) if mse else 99.0
                require(psnr >= (32 if channel == 0 else 30),
                        f"frame {i} plane {channel} PSNR {psnr:.2f} dB")
                bad = err > 32**2
                require(bad.mean() < .005, "too many bad pixels")
                # A few blank scan lines can pass aggregate PSNR and bad-pixel tests.
                require(max(bad.mean(axis=0).max(), bad.mean(axis=1).max()) < .25,
                        "bad pixels concentrated in one row or column")
                worst[channel] = min(psnr, worst[channel])
    return [round(x, 2) for x in worst]
