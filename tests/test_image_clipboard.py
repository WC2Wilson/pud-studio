import struct
import unittest
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch, Mock
from PIL import Image
from pudstudio.image_clipboard import image_payloads, copy_image
from pudstudio.pud_studio import PUDStudio

class ImageClipboardTests(unittest.TestCase):
    def test_png_and_dib_preserve_pixels(self):
        im=Image.new("RGB",(7,5),"#1267bc")
        im.putpixel((0,0),(255,20,5))
        png,dib=image_payloads(im)
        self.assertEqual(Image.open(BytesIO(png)).tobytes(),im.tobytes())
        self.assertEqual(struct.unpack_from("<IiiHH",dib), (40,7,5,1,24))
        bmp=struct.pack("<2sIHHI",b"BM",14+len(dib),0,0,54)+dib
        self.assertEqual(Image.open(BytesIO(bmp)).tobytes(),im.tobytes())

    def test_native_transfer_and_memory_ownership(self):
        import ctypes
        buffers={}
        published={}
        def alloc(flags,size):
            self.assertEqual(flags,2)
            h=len(buffers)+1
            buffers[h]=ctypes.create_string_buffer(size)
            return h
        def set_data(fmt,h):
            published[fmt]=bytes(buffers[h])
            return h
        user=SimpleNamespace(RegisterClipboardFormatW=Mock(return_value=49152),
            OpenClipboard=Mock(return_value=True),EmptyClipboard=Mock(return_value=True),
            SetClipboardData=Mock(side_effect=set_data),CloseClipboard=Mock(return_value=True))
        kernel=SimpleNamespace(GlobalAlloc=Mock(side_effect=alloc),
            GlobalLock=Mock(side_effect=lambda h:ctypes.addressof(buffers[h])),
            GlobalUnlock=Mock(return_value=False),GlobalFree=Mock())
        im=Image.new("RGB",(4,3),"red")
        with patch("pudstudio.image_clipboard.sys.platform","win32"), patch("pudstudio.image_clipboard.ctypes.WinDLL",side_effect=lambda name,**kw:user if name=="user32" else kernel,create=True):
            self.assertEqual(copy_image(im,123),("PNG","DIB"))
        self.assertEqual((published[49152],published[8]),image_payloads(im))
        user.OpenClipboard.assert_called_once_with(123)
        user.CloseClipboard.assert_called_once()
        kernel.GlobalFree.assert_not_called()

    def test_editor_uses_full_map_renderer(self):
        im=Image.new("RGB",(2048,1024),"blue")
        editor=Mock()
        editor._can_export_map_image.return_value=True
        editor._render_full_map_image.return_value=im
        editor.winfo_id.return_value=123
        with patch("pudstudio.pud_studio.copy_image",return_value=("PNG","DIB")) as copy:
            PUDStudio.export_map_png_to_clipboard(editor)
        copy.assert_called_once_with(im,123)
        self.assertIn("2048 x 1024",editor.status_var.set.call_args.args[0])

    def test_clean_export_hides_overlays_without_hiding_resource_sprite(self):
        from pudstudio.pud_core import UnitRecord
        editor=Mock()
        editor.pud.units=[UnitRecord(0,0,0x5e,0,0),UnitRecord(1,0,0x5c,15,4)]
        editor._object_footprint.return_value=(1,1)
        editor.unit_asset_manager.image_for.return_value=Image.new("RGBA",(20,20),"red")
        for var in (editor.export_outlines_var,editor.export_resources_var,editor.export_starts_var):
            var.get.return_value=False
        with patch("pudstudio.pud_studio.render_layer",return_value=Image.new("RGB",(64,32),"green")):
            result=PUDStudio._render_full_map_image(editor)
        self.assertEqual(result.getpixel((16,16)),(0,128,0))
        self.assertEqual(result.getpixel((48,16)),(255,0,0))
        self.assertEqual(result.getpixel((33,1)),(0,128,0))
        self.assertEqual(editor.unit_asset_manager.image_for.call_count,1)
