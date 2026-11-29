"""Relay teardown must not hide an early or truncated native SPICE frame."""
import importlib.util
import struct
import threading
import unittest
from pathlib import Path

SPEC=importlib.util.spec_from_file_location("compressed_stream",
    Path(__file__).with_name("test-spice-compressed-stream.py"))
stream=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(stream)


class Peer:
    def __init__(self, chunks):
        self.chunks=iter(chunks)

    def recv(self, size):
        chunk=next(self.chunks, b"")
        if len(chunk)>size:
            raise AssertionError("fixture exceeds requested bytes")
        return chunk


class RelayHeaderTests(unittest.TestCase):
    def test_boundary_eof_only_after_destroy(self):
        finished=threading.Event()
        with self.assertRaisesRegex(ValueError,"before stream completion"):
            stream.read_mini_header(Peer([b""]),6,finished)
        finished.set()
        self.assertIsNone(stream.read_mini_header(Peer([b""]),6,finished))

    def test_partial_header_never_accepted(self):
        finished=threading.Event()
        finished.set()
        with self.assertRaisesRegex(ValueError,"inside mini-header"):
            stream.read_mini_header(Peer([b"abc",b""]),6,finished)

    def test_complete_header_still_parsed_after_destroy(self):
        finished=threading.Event()
        header=struct.pack("<HI",101,4)
        for state in (False,True):
            with self.subTest(finished=state):
                if state:
                    finished.set()
                self.assertEqual(stream.read_mini_header(
                    Peer([header[:2],header[2:]]),6,finished),header)

    def test_body_truncation_still_fails(self):
        with self.assertRaisesRegex(ValueError,"incomplete client link"):
            stream.wire.link.read_exact(Peer([b"a",b""]),4)


if __name__=="__main__":
    unittest.main()
