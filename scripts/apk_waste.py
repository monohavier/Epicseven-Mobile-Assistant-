"""Report the unused space inside an APK, and fail when there is a lot of it.

Usage: python3 scripts/apk_waste.py <apk> [limit_bytes]     # exit 1 when the unused space is over the limit

AGP packages a debug APK by updating the file in place. The room of an entry it replaces (assets/pi.zip changes
with every change to the agent or the resources) stays in the file, between the entries. scripts/build_android.sh
removes the previous APK before packaging and runs this afterwards, so that the APK is as large as its contents.
"""
import struct
import sys
import zipfile

LIMIT = 4 << 20  # an APK signing block with its alignment padding is far smaller
LOCAL_HEADER = struct.Struct('<IHHHHHIIIHH')  # signature, version, flags, method, time, date, crc, sizes, name, extra


def _entry_name(info) -> bytes:
    return info.filename.encode('utf-8' if info.flag_bits & 0x800 else('cp437'))


def _spans(archive, data) -> list:
    """(start, end) of every entry as it lies in the file.

    An archive may carry bytes before its first entry (a stub), and the central directory's offsets do not count
    them; zipfile adds that amount to every entry's offset. Bytes inserted anywhere else, as between two entries or
    before the directory, are not told of, so an entry is located by what lies there: its local header's signature
    and file name.
    """
    recorded = struct.unpack_from('<I', data, data.rfind(b'PK\x05\x06') + 16)[0]
    shift = archive.start_dir - recorded
    spans = []
    for info in sorted(archive.infolist(), key=lambda info: info.header_offset):
        for start in (info.header_offset, info.header_offset - shift):
            if start < 0:
                continue
            header = LOCAL_HEADER.unpack_from(data, start)
            if header[0] == 0x04034b50 and data[start + LOCAL_HEADER.size:start + LOCAL_HEADER.size + header[9]] == _entry_name(info):
                break
        else:
            raise ValueError(f'{info.filename}: local header not found')
        end = start + LOCAL_HEADER.size + header[9] + header[10] + info.compress_size
        if header[2] & 0x08:  # a data descriptor follows the data: with its signature, or without
            end += 16 if data[end:end + 4] == b'PK\x07\x08' else 12
        spans.append((start, end))
    return spans


def unused_bytes(path) -> int:
    """The bytes no entry occupies: between one entry and the next, and between the last entry and the central
    directory (that is where the APK's signing block lies)."""
    data = open(path, 'rb').read()
    with zipfile.ZipFile(path) as archive:
        spans, directory = _spans(archive, data), archive.start_dir
    return max(0, sum(start - end for start, end in zip([start for start, _ in spans[1:]] + [directory], [end for _, end in spans])))


def main():
    args = sys.argv[1:]
    if len(args) not in (1, 2):
        raise SystemExit(__doc__)
    unused = unused_bytes(args[0])
    limit = int(args[1]) if len(args) == 2 else LIMIT
    print(f'APK unused space: {unused:,} bytes (limit {limit:,})')
    if unused > limit:
        raise SystemExit(f'ERROR: the APK carries {unused:,} unused bytes; package it from an empty file '
                         '(scripts/build_android.sh removes the previous APK first)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
