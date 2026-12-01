"""High-level instrument object for Tektronix 4/5/6 Series MSO."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Iterable, Optional

from . import buses
from .buses import Bus, Protocol
from .session import Identity, ScpiSession, ScpiError
from .transport import BaseTransport, open_transport
from .waveform import WfmPreamble, Waveform, build_waveform


class Scope:
    """A connected oscilloscope.

    ::

        with Scope.open("192.168.1.50") as scope:
            print(scope.idn.model, scope.options)
            scope.ch(1).scale = 0.5
            scope.trigger.source = "CH1"
            scope.trigger.level = 0.0
            scope.single()
            wf = scope.waveform("CH1")
    """

    def __init__(self, session: ScpiSession) -> None:
        self.session = session

    # -- construction -----------------------------------------------------
    @classmethod
    def open(
        cls,
        host: Optional[str] = None,
        *,
        transport: str = "socket",
        port: int = 4000,
        resource: Optional[str] = None,
        timeout: float = 10.0,
    ) -> "Scope":
        tp: BaseTransport = open_transport(
            host=host, port=port, transport=transport, resource=resource, timeout=timeout
        )
        return cls(ScpiSession(tp))

    @classmethod
    def from_transport(cls, transport: BaseTransport) -> "Scope":
        return cls(ScpiSession(transport))

    def close(self) -> None:
        self.session.close()

    def __enter__(self) -> "Scope":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- identity -----------------------------------------------------------
    @property
    def idn(self) -> Identity:
        return self.session.idn()

    @property
    def model(self) -> str:
        return self.idn.model

    @property
    def serial(self) -> str:
        return self.idn.serial

    @property
    def firmware(self) -> str:
        return self.idn.firmware

    @property
    def options(self) -> list[str]:
        return self.session.options()

    def has_option(self, option: str) -> bool:
        wanted = option.strip().upper()
        return any(o.upper() == wanted for o in self.options)

    def protocols(self) -> list[Protocol]:
        """Protocols unlocked on this instrument (based on ``*OPT?``)."""
        return buses.available(self.options)

    # -- instruments ---------------------------------------------------------
    def ch(self, n: int) -> "Channel":
        return Channel(self, n)

    @property
    def horizontal(self) -> "Horizontal":
        return Horizontal(self)

    @property
    def acquire(self) -> "Acquire":
        return Acquire(self)

    @property
    def trigger(self) -> "Trigger":
        return Trigger(self)

    @property
    def measure(self) -> "Measure":
        return Measure(self)

    def bus(self, index: int, protocol: Optional[str] = None) -> Bus:
        if protocol is None:
            current = self.session.query(f"BUS:B{index}:TYPe?").strip()
            return Bus(self, index, current)
        return Bus(self, index, protocol)

    # -- acquisition helpers ---------------------------------------------
    def run(self) -> None:
        self.session.write("ACQuire:STATE RUN")

    def stop(self) -> None:
        self.session.write("ACQuire:STATE STOP")

    def single(self, timeout: float = 30.0) -> None:
        self.session.write("ACQuire:STOPAfter SEQuence")
        self.session.write("ACQuire:STATE ON")
        self.wait(timeout=timeout)

    def wait(self, timeout: float = 30.0) -> None:
        """Wait until the current acquisition sequence finishes."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.session.query_int("ACQuire:STATE?") == 0:
                return
            time.sleep(0.05)
        raise TimeoutError(f"acquisition did not finish within {timeout:.1f}s")

    def acquisitions(self) -> int:
        return self.session.query_int("ACQuire:NUMACq?")

    # -- data out -----------------------------------------------------------
    def waveform(
        self,
        source: str = "CH1",
        *,
        start: Optional[int] = None,
        stop: Optional[int] = None,
        encoding: str = "RPBinary",
    ) -> Waveform:
        """Download a waveform record (scaled to volts / seconds)."""
        s = self.session
        s.write(f"DATa:SOUrce {source}")
        s.write(f"DATa:ENCdg {encoding}")
        if start is not None:
            s.write(f"DATa:STARt {int(start)}")
        if stop is not None:
            s.write(f"DATa:STOP {int(stop)}")
        pre = self._preamble(source)
        block = s.query_raw("CURVe?")
        count = None
        if start is not None or stop is not None:
            count = pre.nr_pt
        return build_waveform(source, block, pre, count=count)

    def _preamble(self, source: str) -> WfmPreamble:
        s = self.session

        def q(cmd: str, default: str = "") -> str:
            try:
                return s.query(cmd).strip()
            except Exception:
                return default

        pre = WfmPreamble()
        pre.byte_nr = int(float(q("WFMOutpre:BYT_Nr?", "2") or 2))
        pre.bit_nr = int(float(q("WFMOutpre:BIT_Nr?", "16") or 16))
        pre.encoding = q("WFMOutpre:ENCdg?", "BINARY")
        pre.bn_fmt = q("WFMOutpre:BN_Fmt?", "RI")
        pre.byte_order = q("WFMOutpre:BYT_Or?", "MSB")
        pre.nr_pt = int(float(q("WFMOutpre:NR_Pt?", "0") or 0))
        pre.x_zero = float(q("WFMOutpre:XZEro?", "0"))
        pre.x_incr = float(q("WFMOutpre:XINcr?", "1"))
        pre.x_unit = q("WFMOutpre:XUNit?", "s").strip('"')
        pre.y_mult = float(q("WFMOutpre:YMUlt?", "1"))
        pre.y_off = float(q("WFMOutpre:YOFf?", "0"))
        pre.y_zero = float(q("WFMOutpre:YZEro?", "0"))
        pre.pt_off = float(q("WFMOutpre:PT_Off?", "0"))
        pre.pt_fmt = q("WFMOutpre:PT_Fmt?", "Y")
        pre.wfid = q("WFMOutpre:WFId?", "")
        return pre

    def screenshot(self, remote_path: Optional[str] = None, local_path: Optional[str] = None) -> bytes:
        """Capture the screen and return the PNG bytes.

        The instrument is Linux based; ``C:/...`` is its internal storage.
        The temporary file is deleted afterwards.
        """
        path = remote_path or f"C:/tek_sdk_{int(time.time() * 1000)}.png"
        self.session.write(f'SAVe:IMAGe "{path}"')
        self.session.opc()
        data = self.session.query_raw(f'FILESystem:READFile "{path}"')
        try:
            self.session.write(f'FILESystem:DELEte "{path}"')
        except Exception:
            pass
        if local_path:
            with open(local_path, "wb") as fh:
                fh.write(data)
        return data

    def save_setup(self, path: str) -> None:
        self.session.write(f'SAVe:SETUp "{path}"')
        self.session.opc()

    def recall_setup(self, path: str) -> None:
        self.session.write(f'RECAll:SETUp "{path}"')
        self.session.opc()

    def save_waveform_csv(self, path: str, source: str = "CH1") -> None:
        self.session.write(f'SAVe:WAVEform {source}, "{path}"')
        self.session.opc()


# ---------------------------------------------------------------------------
# Sub-objects
# ---------------------------------------------------------------------------


class Channel:
    def __init__(self, scope: Scope, n: int) -> None:
        self.scope = scope
        self.n = n

    @property
    def _p(self) -> str:
        return f"CH{self.n}"

    def _get(self, suffix: str) -> str:
        return self.scope.session.query(f"{self._p}:{suffix}?")

    def _set(self, suffix: str, value: object) -> None:
        self.scope.session.write(f"{self._p}:{suffix} {value}")

    @property
    def scale(self) -> float:
        return float(self._get("SCAle"))

    @scale.setter
    def scale(self, value: float) -> None:
        self._set("SCAle", value)

    @property
    def offset(self) -> float:
        return float(self._get("OFFSet"))

    @offset.setter
    def offset(self, value: float) -> None:
        self._set("OFFSet", value)

    @property
    def coupling(self) -> str:
        return self._get("COUPling").strip()

    @coupling.setter
    def coupling(self, value: str) -> None:
        self._set("COUPling", value)

    @property
    def termination(self) -> str:
        return self._get("TERmination").strip()

    @termination.setter
    def termination(self, value: str) -> None:
        self._set("TERmination", value)

    @property
    def bandwidth(self) -> str:
        return self._get("BANdwidth").strip()

    @bandwidth.setter
    def bandwidth(self, value: str) -> None:
        self._set("BANdwidth", value)

    @property
    def display(self) -> bool:
        raw = self.scope.session.query(f"DISplay:WAVEView1:{self._p}:STATe?")
        return raw.strip().upper() in {"1", "ON"}

    @display.setter
    def display(self, value: bool) -> None:
        self.scope.session.write(
            f"DISplay:WAVEView1:{self._p}:STATe {'ON' if value else 'OFF'}"
        )


class Horizontal:
    def __init__(self, scope: Scope) -> None:
        self.scope = scope

    @property
    def scale(self) -> float:
        return self.scope.session.query_float("HORizontal:SCAle?")

    @scale.setter
    def scale(self, value: float) -> None:
        self.scope.session.write(f"HORizontal:SCAle {value}")

    @property
    def position(self) -> float:
        return self.scope.session.query_float("HORizontal:POSition?")

    @position.setter
    def position(self, value: float) -> None:
        self.scope.session.write(f"HORizontal:POSition {value}")

    @property
    def record_length(self) -> int:
        return self.scope.session.query_int("HORizontal:RECOrdlength?")

    @record_length.setter
    def record_length(self, value: int) -> None:
        self.scope.session.write(f"HORizontal:RECOrdlength {int(value)}")

    @property
    def sample_rate(self) -> float:
        return self.scope.session.query_float("HORizontal:SAMPLERate?")


class Acquire:
    def __init__(self, scope: Scope) -> None:
        self.scope = scope

    @property
    def mode(self) -> str:
        return self.scope.session.query("ACQuire:MODe?").strip()

    @mode.setter
    def mode(self, value: str) -> None:
        self.scope.session.write(f"ACQuire:MODe {value}")

    @property
    def stop_after(self) -> str:
        return self.scope.session.query("ACQuire:STOPAfter?").strip()

    @stop_after.setter
    def stop_after(self, value: str) -> None:
        self.scope.session.write(f"ACQuire:STOPAfter {value}")

    @property
    def state(self) -> bool:
        return self.scope.session.query_bool("ACQuire:STATE?")

    def run(self) -> None:
        self.scope.run()

    def stop(self) -> None:
        self.scope.stop()

    def single(self, timeout: float = 30.0) -> None:
        self.scope.single(timeout=timeout)

    def wait(self, timeout: float = 30.0) -> None:
        self.scope.wait(timeout=timeout)


class Trigger:
    def __init__(self, scope: Scope) -> None:
        self.scope = scope

    @property
    def type(self) -> str:
        return self.scope.session.query("TRIGger:A:TYPe?").strip()

    @type.setter
    def type(self, value: str) -> None:
        self.scope.session.write(f"TRIGger:A:TYPe {value}")

    @property
    def source(self) -> str:
        return self.scope.session.query("TRIGger:A:EDGE:SOUrce?").strip()

    @source.setter
    def source(self, value: str) -> None:
        self.scope.session.write(f"TRIGger:A:EDGE:SOUrce {value}")

    @property
    def slope(self) -> str:
        return self.scope.session.query("TRIGger:A:EDGE:SLOpe?").strip()

    @slope.setter
    def slope(self, value: str) -> None:
        self.scope.session.write(f"TRIGger:A:EDGE:SLOpe {value}")

    @property
    def coupling(self) -> str:
        return self.scope.session.query("TRIGger:A:EDGE:COUPling?").strip()

    @coupling.setter
    def coupling(self, value: str) -> None:
        self.scope.session.write(f"TRIGger:A:EDGE:COUPling {value}")

    @property
    def mode(self) -> str:
        return self.scope.session.query("TRIGger:A:MODe?").strip()

    @mode.setter
    def mode(self, value: str) -> None:
        self.scope.session.write(f"TRIGger:A:MODe {value}")

    @property
    def level(self) -> float:
        return self.scope.session.query_float(f"TRIGger:A:LEVel:{self.source}?")

    @level.setter
    def level(self, value: float) -> None:
        self.scope.session.write(f"TRIGger:A:LEVel:{self.source} {value}")


class Measure:
    """Measurement management.

    ``MEASUrement:ADDMEAS <TYPE>`` appends a measurement; the index is
    recovered from ``MEASUrement:LIST?``.
    """

    def __init__(self, scope: Scope) -> None:
        self.scope = scope

    def list(self) -> list[str]:
        raw = self.scope.session.query("MEASUrement:LIST?").strip()
        if not raw or raw.upper() == "NONE":
            return []
        return [m.strip() for m in raw.split(",") if m.strip()]

    def add(self, kind: str, source: str = "CH1") -> int:
        self.scope.session.write(f"MEASUrement:ADDMEAS {kind}")
        index = len(self.list())
        if index:
            self.scope.session.write(f"MEASUrement:MEAS{index}:SOUrce {source}")
        return index

    def remove(self, index: int) -> None:
        self.scope.session.write(f'MEASUrement:DELete "MEAS{index}"')

    def value(self, index: int, stat: str = "MEAN", which: str = "CURRentacq") -> float:
        return self.scope.session.query_float(
            f"MEASUrement:MEAS{index}:RESUlts:{which}:{stat}?"
        )

    def all_stats(self, index: int, which: str = "CURRentacq") -> dict[str, float]:
        out: dict[str, float] = {}
        for stat in ("MEAN", "MINimum", "MAXimum", "STDDev", "PK2PK", "POPUlation"):
            try:
                out[stat.lower()] = self.value(index, stat=stat, which=which)
            except Exception:
                continue
        return out
