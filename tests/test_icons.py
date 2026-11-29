"""The launcher icons the overlay ships over the host's own: the same file names at the same pixel sizes, so that
the build's plain copy replaces them (docs/BUILD.md "아이콘과 이름"). The artwork itself is judged by eye:
tools/make_launcher_icons.py renders it and the emulator shows the result."""
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
RES=ROOT/'host-overlay'/'app'/'src'/'main'/'res'
LEGACY={'mdpi':48,'hdpi':72,'xhdpi':96,'xxhdpi':144,'xxxhdpi':192}  # the host's launcher icon in px; its foreground is 108dp = 2.25x
NAMES={'ic_launcher.webp','ic_launcher_round.webp','ic_launcher_foreground.webp'}


def webp_size(path):
    """(width, height) of a WebP file from its header: the VP8X canvas, or the VP8L (lossless) frame header."""
    data=path.read_bytes()
    kind=data[12:16]
    if kind==b'VP8X':
        return 1+int.from_bytes(data[24:27],'little'),1+int.from_bytes(data[27:30],'little')
    if kind==b'VP8L':
        bits=int.from_bytes(data[21:25],'little')
        return 1+(bits&0x3FFF),1+((bits>>14)&0x3FFF)
    raise AssertionError(f'{path.name}: not a WebP header the test reads ({kind!r})')


class Icons(unittest.TestCase):
    def test_every_host_icon_is_replaced_at_the_host_size(self):
        for density,size in LEGACY.items():
            folder=RES/f'mipmap-{density}'
            self.assertEqual({path.name for path in folder.iterdir() if path.name!='.DS_Store'},NAMES,density)  # nothing the host lacks
            self.assertEqual(webp_size(folder/'ic_launcher.webp'),(size,size),density)
            self.assertEqual(webp_size(folder/'ic_launcher_round.webp'),(size,size),density)
            self.assertEqual(webp_size(folder/'ic_launcher_foreground.webp'),(size*9//4,)*2,density)  # 108dp
    def test_the_background_colour_the_host_refers_to_is_defined(self):
        """The host's adaptive icon XML and splash theme name @color/ic_launcher_background; the overlay sets it."""
        text=(RES/'values'/'ic_launcher_background.xml').read_text(encoding='utf-8')
        self.assertIn('<color name="ic_launcher_background">#',text)
        self.assertRegex(text,r'#[0-9a-f]{6}</color>')
    def test_the_artwork_is_the_square_the_tool_takes(self):
        header=(ROOT/'host-overlay'/'icon'/'epic-seven-assistant.png').read_bytes()[:24]
        self.assertEqual(header[:8],b'\x89PNG\r\n\x1a\n')
        width=int.from_bytes(header[16:20],'big'); height=int.from_bytes(header[20:24],'big')
        self.assertEqual((width,height),(512,512))

if __name__=='__main__': unittest.main()
