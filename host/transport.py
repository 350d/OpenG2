"""USB access to the DUML pipe of the DJI Goggles 2 (and Integra).

The pipe is the vendor bulk interface number 4 (class ff/43/01, bulk OUT
0x04, bulk IN 0x85) of the composite device 2ca3:0020. Two transports
implement the same small interface, ``write`` / ``read`` / ``close``:

Windows
    The vendor interfaces are bound to DJI's build of the libusb-win32
    driver. Its 64-bit user-mode library sits in System32 as
    ``libusb0_device.dll``. That library has the stock libusb-win32 1.2.6.0
    API, but its ``usb_device`` record carries one extra field, a 512-byte
    location string between the file name and the bus pointer. Python's
    stock libusb0 backend does not know that field, so it reads the device
    descriptor from the wrong offset and every value after it is garbage.
    This module calls the library directly with ctypes and declares the
    record as the driver lays it out. Windows also exposes one handle per
    interface, so the code opens the one whose descriptors are interface 4.

Linux and macOS
    pyusb with libusb-1.0, the same route OpenDJI's transport takes. This
    path is written to match and has not been run here; there is no Linux or
    macOS machine in this workshop.

Nothing is sent to the goggles by this module. It only opens the pipe.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import sys
from ctypes import (POINTER, Structure, byref, c_char, c_char_p, c_int, c_size_t, c_uint8,
                    c_uint16, c_uint32, c_void_p)

VID_DJI = 0x2CA3
PID_GOGGLES = 0x0020

IFACE_DUML = 4
EP_OUT = 0x04
EP_IN = 0x85
IFACE_CLASS = (0xFF, 0x43, 0x01)   # class, subclass, protocol of the DUML pipe

READ_SIZE = 4096          # one DUML frame is at most 1023 bytes
READ_ERR_TIMEOUT = -116   # libusb-win32 reports a read timeout as -ETIMEDOUT

# DJI's library, as installed by DJI Assistant 2 (driver 5.0.0.7). The hash
# pins the layout below to the build it was checked against. The same hash is
# published in goggles-bridge's transport module.
WIN_DLL_NAME = "libusb0_device.dll"
WIN_DLL_SHA256 = "D2C16BD7C7FB2344408259FD083C8FDBEDA3B096B8C9D07E48848E99FC2C3743"


class TransportError(RuntimeError):
    """The pipe cannot be opened, or a transfer failed."""


class Transport:
    """Common interface: bulk write, bounded bulk read, close."""

    def write(self, data: bytes, timeout_ms: int = 1000) -> int:
        raise NotImplementedError

    def read(self, timeout_ms: int = 100) -> bytes:
        """One read. A timeout returns b"" and is not an error."""
        raise NotImplementedError

    def close(self) -> None:
        pass

    def __enter__(self) -> "Transport":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


# --------------------------------------------------------------------------
# Windows: DJI's libusb-win32 library through ctypes
# --------------------------------------------------------------------------

class _UsbDeviceDescriptor(Structure):
    _pack_ = 1
    _fields_ = [
        ("bLength", c_uint8), ("bDescriptorType", c_uint8),
        ("bcdUSB", c_uint16),
        ("bDeviceClass", c_uint8), ("bDeviceSubClass", c_uint8), ("bDeviceProtocol", c_uint8),
        ("bMaxPacketSize0", c_uint8),
        ("idVendor", c_uint16), ("idProduct", c_uint16), ("bcdDevice", c_uint16),
        ("iManufacturer", c_uint8), ("iProduct", c_uint8), ("iSerialNumber", c_uint8),
        ("bNumConfigurations", c_uint8),
    ]


class _DjiUsbDevice(Structure):
    """The driver's device record.

    libusb-win32 lays this out as next, prev, filename, bus, descriptor, ...
    DJI's build adds ``location`` after ``filename``. The two asserts pin the
    offsets that follow from that.
    """
    pass


_DjiUsbDevice._pack_ = 1
_DjiUsbDevice._fields_ = [
    ("next", POINTER(_DjiUsbDevice)),
    ("prev", POINTER(_DjiUsbDevice)),
    ("filename", c_char * 512),
    ("location", c_char * 512),
    ("bus", c_void_p),
    ("descriptor", _UsbDeviceDescriptor),
    ("config", c_void_p),
    ("dev", c_void_p),
    ("devnum", c_uint8),
    ("num_children", c_uint8),
    ("children", c_void_p),
]
assert _DjiUsbDevice.descriptor.offset == 1048
assert ctypes.sizeof(_DjiUsbDevice) == 1092

# In usb_bus: next, prev, dirname[512], devices. Only ``devices`` is needed.
_BUS_DEVICES_OFFSET = 16 + 512


def _default_dll_path() -> str:
    root = os.environ.get("SystemRoot", r"C:\Windows")
    return os.path.join(root, "System32", WIN_DLL_NAME)


class _WinDll:
    """Loaded library with checked prototypes."""

    def __init__(self, path: str | None = None) -> None:
        path = path or _default_dll_path()
        with open(path, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest().upper()
        if digest != WIN_DLL_SHA256:
            raise TransportError(
                f"{path} is not the DJI driver library this code was checked against "
                f"(sha256 {digest[:12]}..., expected {WIN_DLL_SHA256[:12]}...). "
                "Install DJI Assistant 2 (Consumer Drones Series), which provides it.")
        self.path = path
        lib = ctypes.CDLL(path)
        self.lib = lib
        lib.usb_init.argtypes = []
        lib.usb_init.restype = None
        lib.usb_find_busses.argtypes = []
        lib.usb_find_busses.restype = c_int
        lib.usb_find_devices.argtypes = []
        lib.usb_find_devices.restype = c_int
        lib.usb_get_busses.argtypes = []
        lib.usb_get_busses.restype = c_void_p
        lib.usb_open.argtypes = [POINTER(_DjiUsbDevice)]
        lib.usb_open.restype = c_void_p
        lib.usb_close.argtypes = [c_void_p]
        lib.usb_close.restype = c_int
        lib.usb_claim_interface.argtypes = [c_void_p, c_int]
        lib.usb_claim_interface.restype = c_int
        lib.usb_get_descriptor.argtypes = [c_void_p, c_uint8, c_uint8, c_char_p, c_int]
        lib.usb_get_descriptor.restype = c_int
        lib.usb_bulk_write.argtypes = [c_void_p, c_int, c_char_p, c_int, c_int]
        lib.usb_bulk_write.restype = c_int
        lib.usb_bulk_read.argtypes = [c_void_p, c_int, c_char_p, c_int, c_int]
        lib.usb_bulk_read.restype = c_int
        lib.usb_strerror.argtypes = []
        lib.usb_strerror.restype = c_char_p
        self._k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._k32.GetCurrentProcess.restype = c_void_p
        self._k32.ReadProcessMemory.argtypes = [c_void_p, c_void_p, c_void_p, c_size_t,
                                                POINTER(c_size_t)]
        self._k32.ReadProcessMemory.restype = c_int
        self._proc = self._k32.GetCurrentProcess()
        lib.usb_init()

    def error(self) -> str:
        msg = self.lib.usb_strerror()
        return msg.decode("ascii", "replace") if msg else ""

    def peek(self, address: int | None, size: int) -> bytes | None:
        """Read memory of this process without risking a fault.

        The device list is a set of C pointers owned by the library. Reading
        them through ReadProcessMemory turns a bad pointer into a clean None
        instead of an access violation.
        """
        if not address:
            return None
        buf = ctypes.create_string_buffer(size)
        got = c_size_t(0)
        ok = self._k32.ReadProcessMemory(c_void_p(self._proc), c_void_p(address), buf, size,
                                         byref(got))
        if not ok or got.value != size:
            return None
        return buf.raw

    def devices(self) -> list[ctypes._Pointer]:
        """Every device record the library knows about, as struct pointers."""
        self.lib.usb_find_busses()
        self.lib.usb_find_devices()
        found: list[ctypes._Pointer] = []
        bus = self.lib.usb_get_busses()
        while bus:
            raw = self.peek(bus + _BUS_DEVICES_OFFSET, ctypes.sizeof(c_void_p))
            dev_addr = int.from_bytes(raw, "little") if raw else 0
            seen = 0
            while dev_addr and seen < 256:
                seen += 1
                found.append(ctypes.cast(dev_addr, POINTER(_DjiUsbDevice)))
                raw = self.peek(dev_addr, ctypes.sizeof(c_void_p))   # ``next`` is at offset 0
                dev_addr = int.from_bytes(raw, "little") if raw else 0
            raw = self.peek(bus, ctypes.sizeof(c_void_p))            # ``next`` is at offset 0
            bus = int.from_bytes(raw, "little") if raw else 0
        return found

    def raw_config(self, handle: c_void_p) -> bytes:
        """The configuration descriptor this handle's driver exposes."""
        head = ctypes.create_string_buffer(9)
        n = self.lib.usb_get_descriptor(handle, 0x02, 0, head, 9)
        if n < 9 or head.raw[1] != 0x02:
            return b""
        total = head.raw[2] | (head.raw[3] << 8)
        if not 9 <= total <= 4096:
            return b""
        full = ctypes.create_string_buffer(total)
        n = self.lib.usb_get_descriptor(handle, 0x02, 0, full, total)
        return full.raw[:n] if n > 0 else b""


def parse_interfaces(config: bytes) -> list[dict]:
    """Walk a USB configuration descriptor into interface / endpoint facts.

    Plain descriptor parsing: each descriptor starts with its length and its
    type, so this needs no knowledge of the driver's C structures.
    """
    interfaces: list[dict] = []
    pos = 0
    while pos + 2 <= len(config):
        length, kind = config[pos], config[pos + 1]
        if length < 2 or pos + length > len(config):
            break
        body = config[pos:pos + length]
        if kind == 0x04 and length >= 9:            # INTERFACE
            interfaces.append({
                "number": body[2], "alt": body[3], "class": (body[5], body[6], body[7]),
                "endpoints": [],
            })
        elif kind == 0x05 and length >= 7 and interfaces:   # ENDPOINT
            interfaces[-1]["endpoints"].append((body[2], body[4] | (body[5] << 8), body[3]))
        pos += length
    return interfaces


def is_duml_pipe(interface: dict) -> bool:
    """True for interface 4 with class ff/43/01 and bulk OUT 0x04 / IN 0x85."""
    eps = {address: (size, attr) for address, size, attr in interface["endpoints"]}
    return (interface["number"] == IFACE_DUML and interface["alt"] == 0
            and interface["class"] == IFACE_CLASS
            and eps.get(EP_OUT, (0, 0))[1] == 2 and eps.get(EP_IN, (0, 0))[1] == 2
            and eps[EP_OUT][0] == eps[EP_IN][0])


class WinDjiTransport(Transport):
    """The DUML pipe through DJI's libusb-win32 library."""

    def __init__(self, dll: _WinDll, handle: int, label: str) -> None:
        self._dll = dll
        self._handle = handle
        self.label = label
        self._buf = ctypes.create_string_buffer(READ_SIZE)

    @classmethod
    def _handles(cls, dll: _WinDll, vid: int = VID_DJI, pid: int = PID_GOGGLES):
        """(pointer, record) for every record with the wanted IDs."""
        out = []
        for dev in dll.devices():
            rec = dev.contents
            if rec.descriptor.idVendor == vid and rec.descriptor.idProduct == pid:
                out.append((dev, rec))
        return out

    @classmethod
    def find(cls, dll_path: str | None = None, vid: int = VID_DJI,
             pid: int = PID_GOGGLES) -> "WinDjiTransport":
        dll = _WinDll(dll_path)
        handles = cls._handles(dll, vid, pid)
        if not handles:
            raise TransportError(
                f"no goggles {vid:04x}:{pid:04x} on USB. Connect them with a USB-A to USB-C "
                "cable (USB-C to USB-C makes the goggles the host) and power them on.")
        tried = []
        for dev, rec in handles:
            handle = dll.lib.usb_open(dev)
            if not handle:
                tried.append("one handle would not open (is DJI Assistant running?)")
                continue
            config = dll.raw_config(handle)
            match = any(is_duml_pipe(i) for i in parse_interfaces(config))
            if match:
                rc = dll.lib.usb_claim_interface(handle, IFACE_DUML)
                if rc < 0:
                    dll.lib.usb_close(handle)
                    raise TransportError(
                        f"cannot claim interface {IFACE_DUML}: {dll.error()} "
                        "(close DJI Assistant, including DJIService.exe)")
                location = bytes(rec.location).split(b"\x00", 1)[0].decode("ascii", "replace")
                label = (f"{vid:04x}:{pid:04x} interface {IFACE_DUML} "
                         f"address {rec.devnum} [{location}]")
                return cls(dll, handle, label)
            dll.lib.usb_close(handle)
            numbers = [i["number"] for i in parse_interfaces(config)]
            tried.append(f"address {rec.devnum} exposes interfaces {numbers}")
        raise TransportError(
            f"interface {IFACE_DUML} (ff/43/01, OUT 0x{EP_OUT:02x} / IN 0x{EP_IN:02x}) not found; "
            + "; ".join(tried))

    @classmethod
    def present(cls, dll_path: str | None = None, vid: int = VID_DJI,
                pid: int = PID_GOGGLES) -> bool:
        """True while a goggles composite with the wanted IDs is enumerated.

        Host-side check only: it asks the driver for its device list and
        sends nothing to the goggles.
        """
        try:
            dll = _WinDll(dll_path)
        except TransportError:
            return False
        return bool(cls._handles(dll, vid, pid))

    def write(self, data: bytes, timeout_ms: int = 1000) -> int:
        n = self._dll.lib.usb_bulk_write(self._handle, EP_OUT, c_char_p(bytes(data)),
                                         len(data), int(timeout_ms))
        if n < 0:
            raise TransportError(f"bulk OUT 0x{EP_OUT:02x} failed ({n}): {self._dll.error()}")
        return n

    def read(self, timeout_ms: int = 100) -> bytes:
        n = self._dll.lib.usb_bulk_read(self._handle, EP_IN, self._buf, READ_SIZE,
                                        int(timeout_ms))
        if n == READ_ERR_TIMEOUT:
            return b""
        if n < 0:
            raise TransportError(f"bulk IN 0x{EP_IN:02x} failed ({n}): {self._dll.error()}")
        return self._buf.raw[:n]

    def close(self) -> None:
        if self._handle:
            self._dll.lib.usb_close(self._handle)
            self._handle = 0


# --------------------------------------------------------------------------
# Linux and macOS: pyusb with libusb-1.0
# --------------------------------------------------------------------------

class PosixTransport(Transport):
    """The DUML pipe through pyusb. Written to match OpenDJI; untested here."""

    def __init__(self, dev, label: str) -> None:
        self._dev = dev
        self.label = label

    @classmethod
    def find(cls, vid: int = VID_DJI, pid: int = PID_GOGGLES) -> "PosixTransport":
        import usb.core
        import usb.util

        for dev in usb.core.find(find_all=True, idVendor=vid, idProduct=pid) or []:
            for cfg in dev:
                for intf in cfg:
                    info = {"number": intf.bInterfaceNumber, "alt": intf.bAlternateSetting,
                            "class": (intf.bInterfaceClass, intf.bInterfaceSubClass,
                                      intf.bInterfaceProtocol),
                            "endpoints": [(ep.bEndpointAddress, ep.wMaxPacketSize,
                                           ep.bmAttributes) for ep in intf]}
                    if not is_duml_pipe(info):
                        continue
                    try:
                        if dev.is_kernel_driver_active(intf.bInterfaceNumber):
                            dev.detach_kernel_driver(intf.bInterfaceNumber)
                    except (NotImplementedError, usb.core.USBError):
                        pass
                    usb.util.claim_interface(dev, intf.bInterfaceNumber)
                    return cls(dev, f"{vid:04x}:{pid:04x} interface {intf.bInterfaceNumber}")
        raise TransportError(f"no goggles {vid:04x}:{pid:04x} with the DUML pipe on USB")

    @classmethod
    def present(cls, vid: int = VID_DJI, pid: int = PID_GOGGLES) -> bool:
        import usb.core

        return usb.core.find(idVendor=vid, idProduct=pid) is not None

    def write(self, data: bytes, timeout_ms: int = 1000) -> int:
        return self._dev.write(EP_OUT, data, timeout_ms)

    def read(self, timeout_ms: int = 100) -> bytes:
        import usb.core

        try:
            return bytes(self._dev.read(EP_IN, READ_SIZE, timeout_ms))
        except usb.core.USBTimeoutError:
            return b""
        except usb.core.USBError as exc:
            if getattr(exc, "errno", None) in (110, 116):   # ETIMEDOUT
                return b""
            raise TransportError(f"bulk IN 0x{EP_IN:02x}: {exc}") from exc

    def close(self) -> None:
        import usb.util

        usb.util.dispose_resources(self._dev)


def find() -> Transport:
    """Open the DUML pipe on this platform, or raise TransportError."""
    if sys.platform == "win32":
        return WinDjiTransport.find()
    return PosixTransport.find()


def present() -> bool:
    """True while the goggles are on USB. Sends nothing."""
    if sys.platform == "win32":
        return WinDjiTransport.present()
    return PosixTransport.present()


if __name__ == "__main__":
    # `python host/transport.py` lists what the driver reports, without
    # opening anything. Add --open to read each handle's descriptors too.
    import argparse

    ap = argparse.ArgumentParser(description="list the goggles' USB handles")
    ap.add_argument("--open", action="store_true",
                    help="open each handle and read its configuration descriptor")
    args = ap.parse_args()
    if sys.platform != "win32":
        sys.exit("listing is implemented for the Windows driver library only")
    dll = _WinDll()
    handles = WinDjiTransport._handles(dll)
    print(f"{dll.path}\n{len(handles)} handle(s) with {VID_DJI:04x}:{PID_GOGGLES:04x}")
    for _, rec in handles:
        location = bytes(rec.location).split(b"\x00", 1)[0].decode("ascii", "replace")
        name = bytes(rec.filename).split(b"\x00", 1)[0].decode("ascii", "replace")
        d = rec.descriptor
        print(f"  address {rec.devnum:3d}  bcdUSB {d.bcdUSB:04x}  bcdDevice {d.bcdDevice:04x}  "
              f"class {d.bDeviceClass:02x}  location {location!r}  name {name!r}")
    if args.open:
        for dev, rec in handles:
            handle = dll.lib.usb_open(dev)
            if not handle:
                print(f"  address {rec.devnum}: would not open ({dll.error()})")
                continue
            for intf in parse_interfaces(dll.raw_config(handle)):
                print(f"  address {rec.devnum}: interface {intf['number']} alt {intf['alt']} "
                      f"class {'/'.join(f'{c:02x}' for c in intf['class'])} "
                      f"endpoints {[(f'0x{a:02x}', s) for a, s, _ in intf['endpoints']]}")
            dll.lib.usb_close(handle)
