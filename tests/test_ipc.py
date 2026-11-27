"""Protocolo IPC: tramas, JSON estricto y sobre (pruebas 3, 4 y 7 a nivel unitario)."""
import json
import os
import threading
import unittest

from common.ipc import Channel, ChannelClosed, ProtocolError, strict_loads


def pair(max_in=1024, allowed=None):
    r1, w1 = os.pipe()
    r2, w2 = os.pipe()
    a = Channel(r2, w1, max_in=max_in, max_out=1 << 20)
    b = Channel(r1, w2, max_in=max_in, max_out=1 << 20, allowed_in=allowed)
    return a, b


def frame(obj_or_bytes) -> bytes:
    data = obj_or_bytes if isinstance(obj_or_bytes, bytes) else json.dumps(obj_or_bytes).encode()
    return len(data).to_bytes(4, "big") + data


class StrictJsonTests(unittest.TestCase):
    def assertCode(self, data: bytes, code: str):
        with self.assertRaises(ProtocolError) as cm:
            strict_loads(data)
        self.assertEqual(cm.exception.code, code)

    def test_valid(self):
        self.assertEqual(strict_loads(b'{"a":[1,"x",true,null]}'), {"a": [1, "x", True, None]})

    def test_duplicate_keys(self):
        self.assertCode(b'{"a":1,"a":2}', "duplicate_key")

    def test_nan_infinity(self):
        self.assertCode(b'{"a":NaN}', "non_finite_number")
        self.assertCode(b'{"a":-Infinity}', "non_finite_number")

    def test_float_rejected(self):
        self.assertCode(b'{"a":1.5}', "float_not_allowed")

    def test_huge_int(self):
        self.assertCode(b'{"a":' + b"9" * 50 + b"}", "int_too_large")

    def test_depth(self):
        self.assertCode(b"[" * 20 + b"]" * 20, "too_deep")
        self.assertCode(b"[" * 100000 + b"]" * 100000, "too_deep")

    def test_invalid_utf8(self):
        self.assertCode(b'{"a":"\xff\xfe"}', "invalid_utf8")

    def test_lone_surrogate_escape(self):
        # Fase 5 (3): JSON válido que no se puede volver a codificar en UTF-8.
        self.assertCode(rb'{"a":"\ud800"}', "invalid_unicode")
        self.assertCode(rb'{"\udfff":1}', "invalid_unicode")
        self.assertEqual(strict_loads(rb'{"a":"\ud83d\ude00"}'), {"a": "\U0001f600"})

    def test_garbage(self):
        self.assertCode(b"rm -rf /", "invalid_json")
        self.assertCode(b"import os; os.system('x')", "invalid_json")


class ChannelTests(unittest.TestCase):
    def recv_code(self, raw: bytes, max_in=1024, allowed=None) -> str:
        a, b = pair(max_in, allowed)
        threading.Thread(target=lambda: (a.send_raw(raw), os.close(a._w)), daemon=True).start()
        try:
            b.recv()
        except ProtocolError as e:
            return e.code
        finally:
            os.close(b._r)
        self.fail("se aceptó un mensaje inválido")

    def test_roundtrip(self):
        a, b = pair()
        a.send("hello", {"x": 1})
        a.send("task", {"y": "ñ"})
        self.assertEqual(b.recv(), ("hello", {"x": 1}))
        self.assertEqual(b.recv(), ("task", {"y": "ñ"}))

    def test_oversize_rejected_before_reading_body(self):
        # Solo se envía la cabecera que anuncia 1 GiB: si el receptor intentara
        # leer el contenido se quedaría bloqueado; debe rechazar de inmediato.
        a, b = pair(max_in=1024)
        a.send_raw((1 << 30).to_bytes(4, "big"))
        with self.assertRaises(ProtocolError) as cm:
            b.recv()
        self.assertEqual(cm.exception.code, "frame_too_large")

    def test_empty_frame(self):
        self.assertEqual(self.recv_code((0).to_bytes(4, "big")), "empty_frame")

    def test_truncated(self):
        self.assertEqual(self.recv_code((100).to_bytes(4, "big") + b'{"v":1'), "truncated_frame")

    def test_extra_envelope_field(self):
        msg = {"v": 1, "seq": 1, "type": "hello", "body": {}, "admin": True}
        self.assertEqual(self.recv_code(frame(msg)), "bad_envelope")

    def test_missing_envelope_field(self):
        self.assertEqual(self.recv_code(frame({"v": 1, "seq": 1, "type": "x"})), "bad_envelope")

    def test_bad_version(self):
        self.assertEqual(self.recv_code(frame({"v": 2, "seq": 1, "type": "x", "body": {}})),
                         "bad_version")
        self.assertEqual(self.recv_code(frame({"v": True, "seq": 1, "type": "x", "body": {}})),
                         "bad_version")

    def test_replayed_or_skipped_sequence(self):
        self.assertEqual(self.recv_code(frame({"v": 1, "seq": 2, "type": "x", "body": {}})),
                         "bad_sequence")
        a, b = pair()
        a.send_raw(frame({"v": 1, "seq": 1, "type": "x", "body": {}}))
        a.send_raw(frame({"v": 1, "seq": 1, "type": "x", "body": {}}))
        b.recv()
        with self.assertRaises(ProtocolError) as cm:
            b.recv()
        self.assertEqual(cm.exception.code, "bad_sequence")

    def test_unexpected_type(self):
        self.assertEqual(self.recv_code(frame({"v": 1, "seq": 1, "type": "execute", "body": {}}),
                                        allowed=frozenset({"hello"})), "unexpected_type")

    def test_body_must_be_object(self):
        self.assertEqual(self.recv_code(frame({"v": 1, "seq": 1, "type": "x", "body": "cmd"})),
                         "bad_envelope")

    def test_clean_close(self):
        a, b = pair()
        os.close(a._w)
        with self.assertRaises(ChannelClosed):
            b.recv()

    def test_outgoing_limit(self):
        r, w = os.pipe()
        ch = Channel(r, w, max_in=10, max_out=50)
        with self.assertRaises(ProtocolError):
            ch.send("x", {"data": "a" * 100})


if __name__ == "__main__":
    unittest.main()
