import io

from PIL import Image

from apps.media_library.instagram_image import STORY_SIZE, to_story_jpeg


def test_story_rendition_is_9_16_jpeg_for_any_input():
    for size, mode in (((4000, 3000), "RGB"), ((500, 900), "RGBA"), ((2000, 2000), "P")):
        buf = io.BytesIO()
        Image.new(mode, size).save(buf, "PNG")
        buf.seek(0)
        out = Image.open(io.BytesIO(to_story_jpeg(buf)))
        assert out.format == "JPEG"
        assert out.size == STORY_SIZE
