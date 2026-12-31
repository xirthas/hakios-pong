import struct
import unittest

from recover_log import recover


class ConsoleTest(unittest.TestCase):
    def setUp(self):
        self.snapshot = (b'kernel va 1000..3000 entry 1000\nkernel loaded at pa 4000..6000\n'
                         b'== KERNEL LOG (the kernel is still running) ==\n' + b'A' * 1024)
        self.symbols = {'_loader_live': 0x1000, '_loader_log': 0x1100, '_loader_log_len': 0x1900,
                        '_loader_log_ring_at': 0x1904, '_loader_log_wrapped': 0x1908,
                        '_loader_log_linear': 0x1909, '_loader_return_entered': 0x190a}
        self.mem = bytearray(0x2000)
        struct.pack_into('<8s7Q', self.mem, 0, b'XNULIVE!', 4, 0x1100, 0x1900, 0x1904, 0x1908, 1024, 4)
        self.mem[0x100:0x504] = b'A' * 1024 + b'cdab'
        struct.pack_into('<IIBBB', self.mem, 0x900, 1028, 2, 1, 0, 0)

    def read(self):
        return recover(self.snapshot, self.symbols,
                       lambda at, n: bytes(self.mem[at - 0x4000:at - 0x4000 + n]))

    def test_ring(self):
        self.assertEqual(self.read(), (b'A' * 1024 + b'abcd', 4, False, 1024))

    def test_returned(self):
        self.mem[0x909:0x90b] = b'\x01\x01'
        self.mem[0x502] = 0
        self.assertEqual(self.read(), (b'A' * 1024 + b'cdb', 4, True, 1024))

    def test_other_run(self):
        self.mem[0x100] = 66
        with self.assertRaisesRegex(ValueError, 'match this run'):
            self.read()

    def test_wrong_kernel(self):
        self.symbols['_loader_log'] += 64
        with self.assertRaisesRegex(ValueError, 'XNULIVE'):
            self.read()

    def test_damaged_length(self):
        struct.pack_into('<I', self.mem, 0x900, 0xffffffff)
        with self.assertRaisesRegex(ValueError, 'dimensions'):
            self.read()
