"""Regression for the exact upstream Pillow ImageMath security fix."""

import subprocess
import sys


def test_pillow_imagemath_overflow_is_handled() -> None:
    """Run the upstream edge-case invariant in a disposable interpreter."""
    probe = """
from PIL import Image, ImageMath

minimum = Image.new("I", (1, 1), -(2**31))
negative_one = Image.new("I", (1, 1), -1)
values = {"m": minimum, "n": negative_one}
division = ImageMath.lambda_eval(lambda a: a["m"] / a["n"], **values)
modulo = ImageMath.lambda_eval(lambda a: a["m"] % a["n"], **values)
assert division.getpixel((0, 0)) == -(2**31)
assert modulo.getpixel((0, 0)) == 0
"""
    subprocess.run(
        [sys.executable, "-I", "-c", probe],
        check=True,
        timeout=15,
        capture_output=True,
    )
