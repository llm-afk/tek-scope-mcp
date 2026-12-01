"""Waveform download and scaling.

Tektronix scopes transfer samples as IEEE-488.2 blocks.  The scaling
factors come from the ``WFMOutpre`` preamble::

    y[i] = (raw[i] - YOFf) * YMUlt + YZEro
    t[i] = XZEro + (i - PT_Off) * XINcr

For floating point (``BN_Fmt FP``) transfers the samples are already in
volts and only the time axis is computed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np


@dataclass
class Waveform:
    """A downloaded waveform plus its preamble metadata."""

    source: str
    y: np.ndarray
    t: np.ndarray
    x_unit: str = "s"
    y_unit: str = "V"
    y_mult: float = 1.0
    y_off: float = 0.0
    y_zero: float = 0.0
    x_incr: float = 1.0
    x_zero: float = 0.0
    pt_off: float = 0.0
    record_length: int = 0
    encoding: str = ""
    raw: np.ndarray = field(default_factory=lambda: np.empty(0))

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "t": self.t.tolist(),
            "y": self.y.tolist(),
            "x_unit": self.x_unit,
            "y_unit": self.y_unit,
            "record_length": self.record_length,
        }


@dataclass
class WfmPreamble:
    byte_nr: int = 2
    bit_nr: int = 16
    encoding: str = "BINARY"
    bn_fmt: str = "RI"
    byte_order: str = "MSB"
    nr_pt: int = 0
    x_zero: float = 0.0
    x_incr: float = 1.0
    x_unit: str = "s"
    y_mult: float = 1.0
    y_off: float = 0.0
    y_zero: float = 0.0
    pt_off: float = 0.0
    pt_fmt: str = "Y"
    wfid: str = ""


def _decode_samples(block: bytes, pre: WfmPreamble) -> np.ndarray:
    fmt = pre.bn_fmt.upper()
    order = "<" if pre.byte_order.upper() == "LSB" else ">"
    if fmt == "FP":
        dtype = np.dtype(f"{order}f4")
        return np.frombuffer(block[: (len(block) // 4) * 4], dtype=dtype).astype(np.float64)
    width = pre.byte_nr or 2
    if width == 1:
        dtype = np.dtype("i1" if fmt == "RI" else "u1")
    elif width == 2:
        dtype = np.dtype(f"{order}i2" if fmt == "RI" else f"{order}u2")
    elif width == 4:
        dtype = np.dtype(f"{order}i4" if fmt == "RI" else f"{order}u4")
    else:
        raise ValueError(f"unsupported waveform byte width: {width}")
    usable = (len(block) // dtype.itemsize) * dtype.itemsize
    return np.frombuffer(block[:usable], dtype=dtype).astype(np.float64)


def build_waveform(source: str, block: bytes, pre: WfmPreamble, count: int | None = None) -> Waveform:
    raw = _decode_samples(block, pre)
    if count is not None:
        raw = raw[:count]
    if pre.bn_fmt.upper() == "FP":
        y = raw
    else:
        y = (raw - pre.y_off) * pre.y_mult + pre.y_zero
    n = len(y)
    t = pre.x_zero + (np.arange(n + 1)[:n] - pre.pt_off) * pre.x_incr
    return Waveform(
        source=source,
        y=y,
        t=t,
        x_unit=pre.x_unit,
        y_unit="V",
        y_mult=pre.y_mult,
        y_off=pre.y_off,
        y_zero=pre.y_zero,
        x_incr=pre.x_incr,
        x_zero=pre.x_zero,
        pt_off=pre.pt_off,
        record_length=pre.nr_pt or n,
        encoding=f"{pre.encoding}/{pre.bn_fmt}/{pre.byte_order}",
        raw=raw,
    )
