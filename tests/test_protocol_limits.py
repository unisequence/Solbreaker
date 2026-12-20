"""Boundary tests for the in-process Mercury decoders. No sockets or credentials."""
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from solbreaker import mercury as m
from solbreaker.base import BaseEndpoint
from solbreaker.server import LoginEndpoint


def packet(index=0, span=None, body=b'\x06'):
    return m.parse_packet(m.encode_packet(body, sequence=index, fragment=span))


class ProtocolLimitTests(unittest.TestCase):
    def test_fragment_membership_and_wrap(self):
        for index, span in ((1, (0, 0)), (0, (0, 128)), (2, (0, 1)), (0, (m.SEQ_MASK + 1, 1))):
            with self.subTest(index=index, span=span), self.assertRaises(ValueError):
                packet(index, span)
        inbox = m.ReliableInbox()
        inbox.expected = m.SEQ_MASK
        span = (m.SEQ_MASK, 0)
        self.assertEqual(inbox.receive(packet(0, span)), [])
        complete, = inbox.receive(packet(m.SEQ_MASK, span))
        self.assertEqual(complete.body, b'\x06\x06')

    def test_fragment_cleanup_does_not_poison_next_message(self):
        for next_piece in (packet(1), packet(1, (1, 2)), packet(1, (0, 1), b'ab')):
            inbox = m.ReliableInbox()
            inbox.receive(packet(0, (0, 1)))
            with patch.object(m, 'MAX_BUNDLE', 2), self.assertRaises(ValueError):
                inbox.receive(next_piece)
            self.assertFalse(inbox.fragments)
            self.assertIsNone(inbox.fragment_range)
            self.assertEqual(inbox.receive(packet(2)), [packet(2)])

    def test_input_size_element_count_and_truncation(self):
        valid = packet()
        self.assertEqual(list(m.base_elements(valid)), [(6, None, b'')])
        for data in (b'\x01', b'\xff', b'\x06' * (m.MAX_ELEMENTS + 1),
                     b'x' * (m.MAX_BUNDLE + 1)):
            with self.assertRaises(ValueError):
                list(m.base_elements(replace(valid, body=data)))
        for value in (packet(0, (0, 1)), replace(valid, piggybacks=(valid,)),
                      replace(valid, body=b'\x01' * 65)):
            with self.assertRaises(ValueError):
                list(m.login_elements(value))
        for body, pos in ((b'', 0), (b'\x00', -1), (b'\xff', 0), (b'\x01', 0)):
            with self.assertRaises(ValueError):
                m.read_blob(body, pos)

    def test_rpc_rejects_malformed_fields_after_a_valid_setting(self):
        decode = BaseEndpoint._decode_single_camouflage
        valid = b'\x2a\x04\x08\x01\x10\x01'
        self.assertEqual(decode(valid), (1, True, None))
        for suffix in (b'\x00\x00', b'\x09', b'\x0d\x00', b'\x12\x06',
                       b'\x08'+b'\x80'*9+b'\x02'):
            with self.assertRaises(ValueError):
                decode(valid + suffix)
        self.assertEqual(decode(valid), (1, True, None))

    def test_endpoint_limits_and_recovery(self):
        server = SimpleNamespace(network=SimpleNamespace(allows=lambda _: True), event=Mock())
        login = LoginEndpoint(server)
        base = BaseEndpoint.__new__(BaseEndpoint)
        base.clients, base.server = {}, server
        addr = ('127.0.0.1', 42)
        for endpoint in (login, base):
            endpoint.datagram_received(bytes(m.MAX_DATAGRAM + 1), addr)
        server.event.assert_not_called()
        for endpoint in (login, base):
            endpoint.datagram_received(b'', addr)
        self.assertEqual([x.args[0] for x in server.event.call_args_list],
                         ['udp_unsupported', 'base_rejected'])
        login.datagram_received(m.encode_packet(b'\x01', channel=False), addr)
        self.assertEqual(server.event.call_args.args[0], 'login_element')
