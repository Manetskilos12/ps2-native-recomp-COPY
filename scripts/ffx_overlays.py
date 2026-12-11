#!/usr/bin/env python3
"""Final Fantasy X (PAL, SCES_504.90): translate the battle-effect code before the game is played.

FFX loads its battle effects as 584 small code overlays, all at 0x01B00000, from one big file on the disc. The
first time one runs, the runner has no translation for it and the game waits while it is translated (several
seconds a time, more than once in one fight). This puts every one of them into games/<name>/overlays/ as a
code window image of its own, with its entry points in games/<name>/entries.txt, so the next Build translates
them all ahead of time (eerecomp --overlays: one module per image, picked at run time by its check words).

  python ffx_overlays.py [--game games/<name>] [--iso <the FFX disc image>]

Without --game it finds the game folder whose disc/ holds SCES_504.90; without --iso it uses that folder's
disc.iso. It reads only your own disc image and writes only into the game folder.

The disc layout (the file table at sector 280, the group table at sector 344, group 0x11 for the effects) and
the decompressor come from the Final Fantasy X decompilation, tools/audit_overlays.py
(https://github.com/khasinski/final-fantasy-x-decomp, MIT License).

The image names (01B00000_ffx<file>.bin) are not of the <8 hex>_<8 hex>.bin form that windows.py and the
runner bound and trim, so the limit of 32 captured images does not remove them.
"""
import argparse
import hashlib
import os
import struct
import sys

BASE = 0x01B00000
GROUP = 0x11
SECTOR = 2048
PAL_HASH = 'ea6422ddfd803836701a38ae3cc8cc6420a70363'  # the first file of the PAL disc (audit_overlays.py)
OLD_MARK = '# ffx_overlays.py: battle effect entry points'  # the first version wrote it; port.sh cannot read it


def decode(b):
    kind = b[0]
    expected = struct.unpack_from('<I', b, 1)[0]
    if kind == 0:
        return b[5:5 + expected]
    if kind not in (1, 2):
        raise ValueError('unknown packing %d' % kind)
    out = bytearray()
    p = 5
    while True:
        c = b[p]
        p += 1
        if c == 0:
            break
        if c < 126:
            out.extend(b[p:p + c])
            p += c
        elif c == 126:
            n = b[p] + 4
            out.extend(bytes([b[p + 1]]) * n)
            p += 2
        elif c == 127:
            n = struct.unpack_from('<H', b, p)[0]
            out.extend(bytes([b[p + 2]]) * n)
            p += 3
        else:
            n = (((c >> 3) & 15) if kind == 1 else ((c >> 4) & 7)) + 3
            dist = ((c & (7 if kind == 1 else 15)) << 8) + b[p] + 1
            p += 1
            for _ in range(n):
                out.append(out[-dist] if len(out) >= dist else 0)
    if len(out) != expected:
        raise ValueError('unpacked %d bytes, expected %d' % (len(out), expected))
    return bytes(out)


def plausible_entry(insn):
    # jr ra, addiu sp,sp,-x, j, jal, lui: how a function of these overlays starts
    return insn == 0x03E00008 or insn & 0xFFFF0000 == 0x27BD0000 or insn & 0xFC000000 in (0x08000000, 0x0C000000, 0x3C000000)


def entry_points(image):
    """Offsets of functions: the header's vectors (absolute addresses at the start of the container) and every
    stack frame set-up (addiu sp,sp,-n followed by a store of ra), as the decompilation's audit finds them."""
    words = struct.unpack('<%dI' % (len(image) // 4), image[:len(image) // 4 * 4])
    end = words[7] - BASE if len(words) > 7 else 0
    if not 0x100 < end <= len(image):  # no resource after the code
        end = len(image) // 4 * 4
    found = set()
    for x in words[:16]:
        pos = x - BASE
        if 0x40 <= pos < end - 4 and pos % 4 == 0 and plausible_entry(words[pos // 4]):
            found.add(pos)
    for pos in range(0x80, end - 32, 4):
        x = words[pos // 4]
        imm = x & 0xFFFF
        if x >> 16 == 0x27BD and imm >= 0xF000 and imm % 16 == 0 and any(z >> 16 == 0xFFBF for z in words[pos // 4 + 1:pos // 4 + 9]):
            found.add(pos)
    return sorted(found)


def overlays(iso):
    with open(iso, 'rb') as f:
        f.seek(279 * SECTOR)
        meta = struct.unpack('<12I', f.read(48))
        if meta[:8] != (1, 2, 279, 48, 280, 131072, 344, 130):
            sys.exit('This is not the PAL Final Fantasy X disc (SCES_504.90): its file table is not where it should be.')
        f.seek(280 * SECTOR)
        fat = struct.unpack('<32768I', f.read(0x20000))
        last = max(i for i, x in enumerate(fat) if x)
        a, z = fat[:2]
        f.seek((a & 0x3FFFFF) * SECTOR)
        if hashlib.sha1(f.read(((z & 0x3FFFFF) - (a & 0x3FFFFF)) * SECTOR - (a >> 24) * 8)).hexdigest() != PAL_HASH:
            sys.exit('This is not the PAL Final Fantasy X disc (SCES_504.90) the layout was checked on.')
        f.seek(344 * SECTOR)
        groups = struct.unpack('<65h', f.read(130))
        starts = sorted((x, g) for g, x in enumerate(groups) if 0 <= x < last)
        for i in range(last):
            a, z = fat[i:i + 2]
            lba = a & 0x3FFFFF
            size = ((z & 0x3FFFFF) - lba) * SECTOR - (a >> 24) * 8
            group = max((x, g) for x, g in starts if x <= i)[1]
            if group != GROUP or a & 0x800000 or size <= 0:
                continue
            f.seek(lba * SECTOR)
            raw = f.read(size)
            try:
                image = decode(raw) if a & 0x400000 else raw
            except (ValueError, IndexError) as ex:
                print('file %d: cannot unpack (%s), left out' % (i, ex))
                continue
            if len(image) < 0x400:
                continue
            head = struct.unpack_from('<16I', image)
            vectors = [x for x in head if BASE + 0x40 <= x < 0x02000000 and x % 4 == 0]
            if len(vectors) < 3:
                continue  # data, not an effect's code
            yield i, image


def find_game(root):
    games = os.path.join(root, 'games')
    hits = []
    for name in sorted(os.listdir(games)) if os.path.isdir(games) else []:
        if os.path.isfile(os.path.join(games, name, 'disc', 'SCES_504.90')):
            hits.append(os.path.join(games, name))
    if not hits:
        sys.exit('No game folder with the PAL FFX program (games/<name>/disc/SCES_504.90). Build FFX once in the app first.')
    if len(hits) > 1:
        print('Several FFX game folders, using %s (choose another with --game)' % hits[0])
    return hits[0]


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--game', help='the game folder (games/<name>)')
    ap.add_argument('--iso', help='the FFX disc image (default: <game>/disc.iso)')
    args = ap.parse_args()
    game = os.path.abspath(args.game) if args.game else find_game(os.path.dirname(here))
    iso = args.iso or os.path.join(game, 'disc.iso')
    if not os.path.isfile(iso):
        sys.exit('No disc image at %s: give it with --iso "<path of your FFX .iso>"' % iso)
    folder = os.path.join(game, 'overlays')
    os.makedirs(folder, exist_ok=True)
    lines, written, same, total = [], 0, 0, 0
    seen = set()
    for index, image in overlays(iso):
        image = image + b'\0' * (-len(image) % 4)
        digest = hashlib.sha1(image).digest()
        if digest in seen:
            same += 1
            continue  # the same effect twice on the disc: one translation serves both
        seen.add(digest)
        name = '%08X_ffx%05d' % (BASE, index)
        path = os.path.join(folder, name + '.bin')
        if not (os.path.isfile(path) and open(path, 'rb').read() == image):
            with open(path, 'wb') as out:
                out.write(image)
            written += 1
        offsets = entry_points(image)
        total += len(offsets)
        lines.append(' '.join('%s:%x' % (name, o) for o in offsets))
    if not seen:
        sys.exit('No battle effect code found on the disc.')
    # entries.txt: our tokens (01B00000_ffx...:offset) replace the ones an earlier run wrote, the rest of the file stays as it
    # is. No comment line: port.sh's exploring step reads every word of the file as an entry point.
    entries = os.path.join(game, 'entries.txt')
    old = open(entries).read().split('\n') if os.path.isfile(entries) else []
    ours = '%08X_ffx' % BASE
    keep = []
    for line in old:
        if line.strip() == OLD_MARK:
            continue  # written by the first version of this script
        words = line.split()
        if words and all(w.startswith(ours) for w in words):
            continue
        keep.append(' '.join(w for w in words if not w.startswith(ours)) if any(w.startswith(ours) for w in words) else line)
    while keep and not keep[-1].strip():
        keep.pop()
    with open(entries, 'w') as out:
        out.write('\n'.join(keep + lines) + '\n')
    print('%d battle effect overlays in %s (%d new or changed, %d duplicates left out), %d entry points in %s' %
          (len(seen), folder, written, same, total, entries))
    print('Now press Build in the app: it translates them all (this build takes longer than usual), then Play.')


if __name__ == '__main__':
    main()
