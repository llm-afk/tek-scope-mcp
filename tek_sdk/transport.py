"""Transport backends for Tektronix MSO instruments.

Two backends are provided:

* :class:`SocketTransport` -- raw TCP socket (Tektronix socket server, default
  port 4000).  Pure standard library, no driver installation required.
* :class:`VisaTransport` -- PyVISA (VXI-11 / USBTMC), loaded lazily so that
  PyVISA stays an optional dependency.

Both expose the same tiny interface::

    write(cmd)       send a SCPI command (a trailing LF is added if missing)
    read_text()      read one LF-terminated response line (stripped)
    read_raw()       read one IEEE-488.2 definite-length block
    query(cmd)       write + read_text
    query_raw(cmd)   write + read_raw
"""

from __future__ import annotations

import socket
from typing import Optional


class TransportError(RuntimeError):
    """Raised when the underlying connection fails or is closed."""


class BaseTransport:
    """Common transport interface."""

    def write(self, cmd: str) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    def read_text(self) -> str:  # pragma: no cover - interface
        raise NotImplementedError

    def read_raw(self) -> bytes:  # pragma: no cover - interface
        raise NotImplementedError

    def query(self, cmd: str) -> str:
        self.write(cmd)
        return self.read_text()

    def query_raw(self, cmd: str) -> bytes:
        self.write(cmd)
        return self.read_raw()

    def close(self) -> None:  # pragma: no cover - interface
        pass


class SocketTransport(BaseTransport):
    """Raw TCP socket transport (Tektronix socket server, default port 4000).

    The instrument terminates responses with LF only; binary waveform / file
    transfers use the IEEE-488.2 ``#<n><len><data>`` block format.
    """

    def __init__(
        self,
        host: str,
        port: int = 4000,
        timeout: float = 10.0,
        connect_timeout: float = 5.0,
    ) -> None:
        self.host = host
        self.port = port
        self._buf = b""
        self._sock = socket.create_connection((host, port), timeout=connect_timeout)
        self._sock.settimeout(timeout)

    # -- low level -----------------------------------------------------
    def _fill(self) -> None:
        try:
            chunk = self._sock.recv(65536)
        except socket.timeout as exc:
            raise TransportError(f"timeout waiting for data from {self.host}:{self.port}") from exc
        except OSError as exc:
            raise TransportError(f"socket error: {exc}") from exc
        if not chunk:
            raise TransportError("connection closed by instrument")
        self._buf += chunk

    def _read_line(self) -> bytes:
        while b"\n" not in self._buf:
            self._fill()
        line, self._buf = self._buf.split(b"\n", 1)
        return line.rstrip(b"\r")

    def _read_block(self) -> bytes:
        while not self._buf:
            self._fill()
        if self._buf[:1] != b"#":
            # Not a block: treat as a text response (some firmware replies ASCii).
            return self._read_line()
        while len(self._buf) < 2:
            self._fill()
        ndigits = int(chr(self._buf[1]))
        if ndigits == 0:  # indefinite-length block: read until LF
            while b"\n" not in self._buf:
                self._fill()
            data, self._buf = self._buf.split(b"\n", 1)
            return data[2:]
        header_len = 2 + ndigits
        while len(self._buf) < header_len:
            self._fill()
        length = int(self._buf[2:header_len].decode("ascii"))
        total = header_len + length
        while len(self._buf) < total:
            self._fill()
        data = self._buf[header_len:total]
        self._buf = self._buf[total:]
        if self._buf.startswith(b"\n"):
            self._buf = self._buf[1:]
        return data

    # -- transport API --------------------------------------------------
    def write(self, cmd: str) -> None:
        if not cmd.endswith("\n"):
            cmd += "\n"
        try:
            self._sock.sendall(cmd.encode("ascii", "strict"))
        except OSError as exc:
            raise TransportError(f"socket send failed: {exc}") from exc

    def read_text(self) -> str:
        return self._read_line().decode("utf-8", "replace").strip()

    def read_raw(self) -> bytes:
        return self._read_block()

    def close(self) -> None:
        try:
            self._sock.close()
        except OSError:
            pass


class VisaTransport(BaseTransport):
    """PyVISA transport (VXI-11 ``TCPIP0::<ip>::inst0::INSTR`` or USBTMC)."""

    def __init__(self, resource: str, timeout_ms: int = 10000, library: str = "@py") -> None:
        try:
            import pyvisa  # type: ignore
        except ImportError as exc:  # pragma: no cover - depends on environment
            raise TransportError(
                "PyVISA is not installed; use transport='socket' or pip install pyvisa pyvisa-py"
            ) from exc
        self._rm = pyvisa.ResourceManager(library)
        self._inst = self._rm.open_resource(resource)
        self._inst.timeout = timeout_ms
        self._inst.write_termination = "\n"
        self._inst.read_termination = "\n"

    def write(self, cmd: str) -> None:
        self._inst.write(cmd)

    def read_text(self) -> str:
        return self._inst.read().strip()

    def read_raw(self) -> bytes:
        data = self._inst.read_raw()
        if data.endswith(b"\n"):
            data = data[:-1]
        if data.startswith(b"#"):
            ndigits = int(chr(data[1]))
            header = 2 + ndigits
            length = int(data[2:header].decode("ascii"))
            return data[header:header + length]
        return data

    def close(self) -> None:
        try:
            self._inst.close()
            self._rm.close()
        except Exception:
            pass


def open_transport(
    host: Optional[str] = None,
    port: int = 4000,
    transport: str = "socket",
    resource: Optional[str] = None,
    timeout: float = 10.0,
) -> BaseTransport:
    """Factory used by :class:`tek_sdk.scope.Scope`."""
    kind = transport.lower()
    if kind == "socket":
        if not host:
            raise ValueError("host is required for the socket transport")
        return SocketTransport(host, port=port, timeout=timeout)
    if kind in {"visa", "vxi11", "vxi-11"}:
        if not resource:
            if not host:
                raise ValueError("host or resource is required for the VISA transport")
            resource = f"TCPIP0::{host}::inst0::INSTR"
        return VisaTransport(resource, timeout_ms=int(timeout * 1000))
    raise ValueError(f"unknown transport: {transport!r}")
