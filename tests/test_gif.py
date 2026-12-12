import io

from PIL import Image

from scripts.gif import frames_to_gif


def png(color, size=(1400, 1000)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def test_three_frames_scaled_to_900_wide(tmp_path):
    out = tmp_path / "tabs.gif"
    # 1400 by 1000 scaled to 900 wide is 900 by 643 (1000 * 900 / 1400 = 642.86)
    n, size = frames_to_gif([png("red"), png("white"), png("blue")], out, width=900, ms=700)
    assert (n, size) == (3, (900, 643))
    gif = Image.open(out)
    assert gif.n_frames == 3 and gif.size == (900, 643)
    assert gif.info["duration"] == 700 and gif.info["loop"] == 0
    # middle frame is white, checked on one pixel after the palette step
    gif.seek(1)
    assert gif.convert("RGB").getpixel((10, 10)) == (255, 255, 255)


def test_a_taller_frame_is_fitted_to_the_first(tmp_path):
    # a full page shot would be taller, every frame takes the first frame's size
    n, size = frames_to_gif([png("white"), png("white", (1400, 3000))], tmp_path / "x.gif", width=700)
    assert (n, size) == (2, (700, 500))
    assert Image.open(tmp_path / "x.gif").size == (700, 500)


def test_no_frames_is_an_error(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        frames_to_gif([], tmp_path / "x.gif")
