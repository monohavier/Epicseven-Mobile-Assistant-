"""scripts/apk_waste.py: the unused space inside an APK. AGP packages a debug APK by updating the file in place, and
the room of an entry it replaces (assets/pi.zip changes with every change to the agent or the resources) stays in the
file unused. The build script removes the previous APK before packaging and runs this afterwards."""
import subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
try:
    import apk_waste
    WHY=None
except ImportError as exc:
    apk_waste=None; WHY=str(exc)

def zipped(path,entries=4):
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED) as archive:
        for index in range(entries): archive.writestr(f'assets/file{index}',bytes(range(256))*40)
    return path

def tail_gap(path,gap):
    """The same archive with `gap` unused bytes between its last entry and its central directory (where an APK's
    signing block lies, and what a replaced entry can leave). The directory's offsets are absolute, so it still opens."""
    data=path.read_bytes()
    with zipfile.ZipFile(path) as archive: start=archive.start_dir
    path.write_bytes(data[:start]+b'\0'*gap+data[start:])
    return path

def gap_between(path,gap):
    """The same archive with `gap` unused bytes between its first entry and its second: what AGP leaves when it
    replaces an entry in place. Every later entry, and the central directory, move up by the gap."""
    import struct
    data=bytearray(path.read_bytes())
    with zipfile.ZipFile(path) as archive:
        first,second=sorted(archive.infolist(),key=lambda info:info.header_offset)[:2]
        directory=archive.start_dir
    at=second.header_offset
    data[at:at]=b'\0'*gap
    position=directory+gap
    while data[position:position+4]==b'PK\x01\x02':   # central directory header: the entry's offset is its 42nd byte
        offset=struct.unpack_from('<I',data,position+42)[0]
        if offset>=at: struct.pack_into('<I',data,position+42,offset+gap)
        position+=46+struct.unpack_from('<HHH',data,position+28)[0]+sum(struct.unpack_from('<HHH',data,position+28)[1:])
    record=data.rfind(b'PK\x05\x06')
    struct.pack_into('<I',data,record+16,struct.unpack_from('<I',data,record+16)[0]+gap)
    path.write_bytes(data)
    return path

@unittest.skipUnless(apk_waste is not None,WHY or 'scripts/apk_waste.py required')
class ApkWaste(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.folder=Path(self.tmp.name)
    def test_a_fresh_archive_has_no_unused_space(self):
        self.assertEqual(apk_waste.unused_bytes(zipped(self.folder/'a.apk')),0)
    def test_the_room_of_a_replaced_entry_is_reported(self):
        archive=gap_between(zipped(self.folder/'a.apk'),38_573_670)  # what a replaced pi.zip left in a real build
        with zipfile.ZipFile(archive) as still_open: self.assertEqual(still_open.testzip(),None)  # every entry reads
        self.assertEqual(apk_waste.unused_bytes(archive),38_573_670)
    def test_the_room_before_the_central_directory_is_reported_too(self):
        self.assertEqual(apk_waste.unused_bytes(tail_gap(zipped(self.folder/'a.apk'),4_097)),4_097)
    def test_the_build_fails_on_a_large_gap_and_passes_a_small_one(self):
        small=tail_gap(zipped(self.folder/'small.apk'),1_000_000)   # an APK signing block is far smaller than this
        large=gap_between(zipped(self.folder/'large.apk'),38_573_670)
        tool=str(ROOT/'scripts'/'apk_waste.py')
        self.assertEqual(subprocess.run([sys.executable,tool,str(small)],capture_output=True).returncode,0)
        result=subprocess.run([sys.executable,tool,str(large)],capture_output=True,text=True)
        self.assertEqual(result.returncode,1); self.assertIn('38,573,670',result.stdout+result.stderr)

if __name__=='__main__': unittest.main()
