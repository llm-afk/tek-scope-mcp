"""SCPI session layer: request/response, status, errors, identification."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Optional

from .transport import BaseTransport, TransportError


@dataclass(frozen=True)
class Identity:
    manufacturer: str
    model: str
    serial: str
    firmware: str

    @classmethod
    def parse(cls, raw: str) -> "Identity":
        parts = [p.strip() for p in raw.split(",")]
        while len(parts) < 4:
            parts.append("")
        return cls(parts[0], parts[1], parts[2], ",".join(parts[3:]))


class ScpiError(RuntimeError):
    """A SCPI error reported by the instrument's error queue."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(f"SCPI error {code}: {message}")
        self.code = code
        self.message = message


class ScpiSession:
    """Thin, explicit SCPI wrapper around a transport.

    The instrument uses ``LF`` as its only terminator; commands are sent
    as-is and responses are stripped of the terminator.
    """

    def __init__(self, transport: BaseTransport) -> None:
        self.transport = transport

    # -- basic I/O -------------------------------------------------------
    def write(self, cmd: str) -> None:
        self.transport.write(cmd)

    def query(self, cmd: str) -> str:
        return self.transport.query(cmd)

    def query_raw(self, cmd: str) -> bytes:
        return self.transport.query_raw(cmd)

    def query_float(self, cmd: str) -> float:
        return float(self.query(cmd))

    def query_int(self, cmd: str) -> int:
        return int(float(self.query(cmd)))

    def query_bool(self, cmd: str) -> bool:
        return self.query(cmd).strip().upper() in {"1", "ON", "TRUE"}

    # -- status ----------------------------------------------------------
    def opc(self, timeout: float = 30.0) -> None:
        """Block until all pending operations complete (``*OPC?``)."""
        deadline = time.time() + timeout
        while True:
            try:
                if self.query("*OPC?").strip() == "1":
                    return
            except TransportError:
                raise
            if time.time() > deadline:
                raise TimeoutError(f"*OPC? did not complete within {timeout:.1f}s")
            time.sleep(0.05)

    def error(self) -> tuple[int, str]:
        """Read one entry from the error queue."""
        raw = self.query("SYSTem:ERRor?")
        code_str, _, message = raw.partition(",")
        return int(code_str.strip()), message.strip().strip('"')

    def drain_errors(self) -> list[ScpiError]:
        """Read the whole error queue (always ends with 0, "No events...")."""
        errors: list[ScpiError] = []
        while True:
            code, message = self.error()
            if code == 0:
                return errors
            errors.append(ScpiError(code, message))
            if len(errors) > 100:  # defensive: firmware bug or stuck queue
                return errors

    def check_errors(self) -> None:
        errors = self.drain_errors()
        if errors:
            raise errors[0]

    # -- identification ---------------------------------------------------
    def idn(self) -> Identity:
        return Identity.parse(self.query("*IDN?"))

    def options(self) -> list[str]:
        """Installed option codes.

        Tektronix firmware returns either a plain comma list (``4-RL-1,4-SRUSB2``)
        or licence descriptions (``BW4-1000:License; 1 GHz ...; Node Locked``),
        so extract every ``<CODE>:License`` token and fall back to splitting.
        """
        raw = self.query("*OPT?")
        if not raw or raw.strip().upper() in {"NONE", '""'}:
            return []
        codes = re.findall(r"([A-Z0-9][A-Z0-9\-]*):License", raw)
        if codes:
            return codes
        return [opt.strip() for opt in raw.split(",") if opt.strip()]

    def reset(self) -> None:
        self.write("*RST")
        self.opc()

    def clear(self) -> None:
        self.write("*CLS")

    def close(self) -> None:
        self.transport.close()
