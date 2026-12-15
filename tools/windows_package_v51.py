"""Offline audit of the unsigned Windows recipe; never authorizes execution."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import stat
import struct
import zipfile

LIMIT = 512 * 1024 * 1024
PAYLOAD = {'BUILD_INFO.json', 'DIAVIFIN_SETUP.exe', 'DIAVIFIN_WINDOWS_x64.zip'}
REQUIRED = {'DIAVIFIN.exe', 'DIAVIFIN.dll', 'DIAVIFIN.deps.json',
            'DIAVIFIN.runtimeconfig.json', 'coreclr.dll', 'hostfxr.dll',
            'WebView2Loader.dll', 'Microsoft.Web.WebView2.Core.dll',
            'Microsoft.Web.WebView2.WinForms.dll'}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def inventory(z):
    entries = z.infolist()
    require(len(entries) <= 5000 and sum(i.file_size for i in entries) <= LIMIT,
            'ZIP inventory exceeds recipe limits')
    files, seen = set(), set()
    for i in entries:
        name = i.filename
        clean = name[:-1] if i.is_dir() else name
        parts = clean.split('/')
        require(name == i.orig_filename and (not i.is_dir() or not i.file_size)
                and not stat.S_ISLNK(i.external_attr >> 16) and not i.flag_bits & 1
                and all(re.fullmatch(r'[A-Za-z0-9_. -]+', p)
                        and not p.endswith((' ', '.'))
                        and not re.fullmatch(r'(?i:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])', p.split('.')[0])
                        for p in parts), 'Unsafe ZIP member')
        require(clean.casefold() not in seen, 'Duplicate ZIP member')
        seen.add(clean.casefold())
        if not i.is_dir():
            files.add(name)
    folded = {n.casefold() for n in files}
    for name in seen:
        parts = name.split('/')
        require(not any('/'.join(parts[:k]) in folded for k in range(1, len(parts))),
                'File shadows directory')
    return files


def unsigned_pe(data, x64=False):
    require(len(data) >= 64 and data[:2] == b'MZ', 'Invalid DOS header')
    off = struct.unpack_from('<I', data, 60)[0]
    require(64 <= off <= len(data)-24 and data[off:off+4] == b'PE\0\0', 'Invalid PE header')
    machine, _, _, _, _, size, _ = struct.unpack_from('<HHIIIHH', data, off+4)
    opt = off+24
    require(size >= 2 and opt+size <= len(data), 'Invalid optional header')
    magic = struct.unpack_from('<H', data, opt)[0]
    require(magic in (0x10b, 0x20b), 'Unsupported PE format')
    require(not x64 or (machine == 0x8664 and magic == 0x20b), 'Client is not x64')
    directory = 112 if magic == 0x20b else 96
    require(size >= directory+40 and struct.unpack_from('<I', data, opt+directory-4)[0] >= 5,
            'Missing PE certificate directory')
    require(struct.unpack_from('<II', data, opt+directory+32) == (0, 0),
            'Unexpected embedded certificate table')


def unique_object(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), 'Duplicate JSON key')
    return result


def verify(path, commit, expected_sha256=None):
    require(re.fullmatch(r'[0-9a-f]{40}', commit), 'Exact Git SHA required')
    require(path.is_file() and path.stat().st_size <= LIMIT, 'Invalid archive size')
    with path.open('rb') as f:
        digest = hashlib.file_digest(f, 'sha256').hexdigest()
        require(expected_sha256 is None or digest == expected_sha256, 'Outer SHA-256 mismatch')
        f.seek(0)
        with zipfile.ZipFile(f) as z:
            require(inventory(z) == PAYLOAD | {'SHA256SUMS.txt'} and len(z.infolist()) == 4,
                    'Unexpected package inventory')
            hashes = {}
            for line in z.read('SHA256SUMS.txt').decode('ascii').splitlines():
                m = re.fullmatch(r'([0-9a-f]{64})  ([A-Za-z0-9_.-]+)', line)
                require(m and m[2] in PAYLOAD and m[2] not in hashes, 'Invalid checksum manifest')
                hashes[m[2]] = m[1]
            require(set(hashes) == PAYLOAD, 'Incomplete checksum manifest')
            for name, value in hashes.items():
                with z.open(name) as stream:
                    require(hashlib.file_digest(stream, 'sha256').hexdigest() == value,
                            'Checksum mismatch: '+name)
            meta = json.loads(z.read('BUILD_INFO.json'), object_pairs_hook=unique_object)
            require(meta == {'commit': commit, 'version': '5.1.0', 'scope': 'unsigned_recipe_only',
                             'architecture': 'win-x64', 'production_authorized': False,
                             'live_server_tested': False}
                    and meta['production_authorized'] is False and meta['live_server_tested'] is False,
                    'Unexpected build metadata')
            unsigned_pe(z.read('DIAVIFIN_SETUP.exe'))
            with zipfile.ZipFile(io.BytesIO(z.read('DIAVIFIN_WINDOWS_x64.zip'))) as inner:
                names = inventory(inner)
                require(REQUIRED <= names, 'Missing client dependency')
                require(not any(n.split('/')[-1].casefold() == 'server-origin.txt' for n in names),
                        'Active server configuration found')
                unsigned_pe(inner.read('DIAVIFIN.exe'), x64=True)
                require(inner.testzip() is None, 'Corrupt client ZIP member')
    return {'commit': commit, 'outer_sha256': digest, 'payload_sha256': hashes,
            'client_files': len(names), 'embedded_certificate_tables_present': False,
            'windows_authenticode_verified': False, 'production_authorized': False}


def self_test():
    """Synthetic fixtures only; never executes PE files."""
    import tempfile
    import unittest

    sha = 'a'*40

    def pe(machine=0x8664, certificate=0):
        data = bytearray(400)
        data[:2] = b'MZ'
        struct.pack_into('<I', data, 60, 64)
        data[64:68] = b'PE\0\0'
        struct.pack_into('<HHIIIHH', data, 68, machine, 1, 0, 0, 0, 240, 0)
        struct.pack_into('<H', data, 88, 0x20b)
        struct.pack_into('<I', data, 88+108, 16)
        struct.pack_into('<II', data, 88+144, certificate, certificate)
        return bytes(data)

    def zipped(files):
        f = io.BytesIO()
        with zipfile.ZipFile(f, 'w') as z:
            for n, d in files:
                # ZipInfo normalizes backslashes on Windows. Preserve the raw
                # malicious member name so the reader sees identical bytes on
                # every OS (including its orig_filename before normalization).
                info = zipfile.ZipInfo(n)
                info.filename = n
                z.writestr(info, d)
        return f.getvalue()

    class Test(unittest.TestCase):
        def package(self, *, extra=(), omit=None, exe=None, setup=None, meta=None, bad_hash=False):
            files = [(n, (exe if exe is not None else pe()) if n == 'DIAVIFIN.exe' else b'fixture')
                     for n in sorted(REQUIRED) if n != omit]
            data = {'DIAVIFIN_SETUP.exe': setup if setup is not None else pe(),
                    'DIAVIFIN_WINDOWS_x64.zip': zipped(files+list(extra)),
                    'BUILD_INFO.json': json.dumps({'commit': sha, 'version': '5.1.0',
                        'scope': 'unsigned_recipe_only', 'architecture': 'win-x64',
                        'production_authorized': False, 'live_server_tested': False} | (meta or {})).encode()}
            manifest = ''.join(f'{hashlib.sha256(v).hexdigest()}  {k}\n' for k, v in data.items())
            data['SHA256SUMS.txt'] = manifest.encode()
            if bad_hash:
                data['DIAVIFIN_SETUP.exe'] = b'tampered'
            temp = tempfile.TemporaryDirectory()
            self.addCleanup(temp.cleanup)
            path = Path(temp.name)/'test.zip'
            path.write_bytes(zipped(data.items()))
            return path

        def test_valid(self):
            report = verify(self.package(), sha)
            self.assertFalse(report['production_authorized'])
            self.assertFalse(report['windows_authenticode_verified'])

        def test_outer_digest(self):
            with self.assertRaises(ValueError):
                verify(self.package(), sha, '0'*64)

        def test_inner_digest(self):
            with self.assertRaises(ValueError):
                verify(self.package(bad_hash=True), sha)

        def test_sha_scope(self):
            for meta in ({'commit': 'b'*40}, {'production_authorized': True}, {'production_authorized': 0}):
                with self.subTest(meta=meta), self.assertRaises(ValueError):
                    verify(self.package(meta=meta), sha)

        def test_dependency(self):
            with self.assertRaises(ValueError):
                verify(self.package(omit='coreclr.dll'), sha)

        def test_unsafe_paths(self):
            for name in ('../bad', '/bad', 'foo\\bad', 'a:bad', 'NUL.txt', 'DIAVIFIN.EXE',
                         'a./bad', 'foo//bad', 'server-origin.txt', 'Sub/Server-Origin.TXT', 'DIAVIFIN.exe/x'):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    verify(self.package(extra=[(name, b'bad')]), sha)

        def test_raw_backslash_under_windows_normalization(self):
            from unittest.mock import patch
            raw_name = 'foo\\bad'
            with patch.object(zipfile.os, 'sep', '\\'), patch.object(zipfile.os, 'altsep', '/'):
                payload = zipped([(raw_name, b'fixture')])
                with zipfile.ZipFile(io.BytesIO(payload)) as inner:
                    member = inner.infolist()[0]
                    self.assertEqual(member.orig_filename, raw_name)
                    self.assertEqual(member.filename, 'foo/bad')
                    with self.assertRaises(ValueError):
                        inventory(inner)

        def test_pe(self):
            for args in ({'exe': pe(machine=0x14c)}, {'exe': pe(certificate=1)},
                         {'setup': pe(certificate=1)}, {'setup': b'bad'}):
                with self.subTest(args=args.keys()), self.assertRaises(ValueError):
                    verify(self.package(**args), sha)

        def test_duplicate_json(self):
            with self.assertRaises(ValueError):
                json.loads('{"a":1,"a":2}', object_pairs_hook=unique_object)

    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Test))
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('archive', type=Path, nargs='?')
    p.add_argument('--commit')
    p.add_argument('--sha256')
    p.add_argument('--self-test', action='store_true')
    a = p.parse_args()
    if a.self_test:
        if a.archive or a.commit or a.sha256:
            p.error('Self-test cannot be combined with an archive')
        raise SystemExit(self_test())
    if not a.archive or not a.commit or not a.sha256:
        p.error('Archive, exact commit and expected SHA-256 required')
    print(json.dumps(verify(a.archive, a.commit, a.sha256), indent=2))
