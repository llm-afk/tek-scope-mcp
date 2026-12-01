"""Local stdio MCP for the bench Tektronix MSO44B."""
import base64
import io
import json
import os
import sys
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
if (ROOT / "visa_deps").is_dir():
    sys.path.insert(0, str(ROOT / "visa_deps"))
import numpy as np
from PIL import Image
from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, ImageContent, TextContent
from pydantic import Field, FiniteFloat
from tek_sdk import Scope
from tek_sdk.waveform import WfmPreamble, build_waveform

mcp = FastMCP("tek-scope")
config_path = ROOT / "scope.local.json"
local = json.loads(config_path.read_text(encoding="utf-8-sig")) if config_path.exists() else {}
HOST = os.environ.get("TEK_SCOPE_HOST") or local.get("host")
SERIAL = os.environ.get("TEK_SCOPE_SERIAL") or local.get("serial")
OUTPUT = Path(os.environ.get("TEK_SCOPE_OUTPUT", ROOT / "captures")).resolve()
lock = Lock()
Channel = Literal["CH1", "CH2", "CH3", "CH4"]


@contextmanager
def instrument():
    if not HOST or not SERIAL:
        raise ValueError("Set host and serial in scope.local.json or TEK_SCOPE_HOST and TEK_SCOPE_SERIAL")
    with lock, Scope.open(HOST, transport="visa", timeout=8) as scope:
        ident = scope.idn
        if (ident.manufacturer.upper(), ident.model.upper(), ident.serial) != ("TEKTRONIX", "MSO44B", SERIAL):
            raise ValueError(f"Unexpected instrument at {HOST}: {ident}")
        session = scope.session
        header = session.query("HEADer?").split()[-1].upper()
        if header not in ("0", "1", "OFF", "ON"):
            raise ValueError(f"Unexpected HEADER reply: {header}")
        restore = header in ("1", "ON")
        if restore:
            session.write("HEADer OFF")
        try:
            yield scope, ident
        finally:
            if restore:
                session.write("HEADer ON")


def capture_path(suffix):
    OUTPUT.mkdir(parents=True, exist_ok=True)
    return OUTPUT / f"{datetime.now():%Y%m%d_%H%M%S}_{uuid4().hex[:10]}{suffix}"


def acquisition_state(scope):
    return {"running": scope.acquire.state, "stop_after": scope.acquire.stop_after,
            "trigger_state": scope.session.query("TRIGger:STATE?"), "acquisitions": scope.acquisitions()}


@mcp.tool()
def scope_status() -> dict:
    """读取实机身份、选件、采集、触发、时基、CH1–4 档位与显示状态。"""
    with instrument() as (scope, ident):
        trig = scope.trigger
        trigger = {"type": trig.type, "mode": trig.mode}
        if trigger["type"].upper() == "EDGE":
            trigger.update(source=trig.source, slope=trig.slope)
            if trigger["source"].upper() in ("CH1", "CH2", "CH3", "CH4"):
                trigger["level"] = trig.level
        channels = {}
        for i in range(1, 5):
            ch = scope.ch(i)
            channels[f"CH{i}"] = {"display": ch.display, "scale_per_div": ch.scale, "coupling": ch.coupling}
        return {"host": HOST, **asdict(ident), "options": scope.options, **acquisition_state(scope),
                "trigger": trigger, "seconds_per_div": scope.horizontal.scale,
                "sample_rate_hz": scope.horizontal.sample_rate, "record_length": scope.horizontal.record_length,
                "channels": channels}


@mcp.tool()
def scope_edge(channel: Channel, level: FiniteFloat, slope: Literal["rise", "fall"],
               mode: Literal["normal", "auto"] = "normal") -> dict:
    """设置 A 边沿触发并回读。level 使用通道的探头单位。normal 适合等待真实边沿。"""
    with instrument() as (scope, _):
        trig = scope.trigger
        trig.type = "EDGE"
        trig.source = channel
        trig.slope = slope.upper()
        trig.mode = mode.upper()
        trig.level = level
        actual = {"type": trig.type, "source": trig.source, "slope": trig.slope, "mode": trig.mode,
                  "level": trig.level}
        if not (actual["type"] == "EDGE" and actual["source"] == channel and
                actual["slope"].startswith(slope.upper()) and actual["mode"].startswith(mode[:3].upper())):
            raise RuntimeError(f"Trigger readback mismatch: {actual}")
        return actual


@mcp.tool()
def scope_acquire(action: Literal["single", "run", "stop"]) -> dict:
    """single 立即武装一次并返回；run 恢复连续采集；stop 停止。用 scope_status 检查是否已触发。"""
    with instrument() as (scope, _):
        if action == "stop":
            scope.stop()
        else:
            scope.acquire.stop_after = "SEQuence" if action == "single" else "RUNSTop"
            scope.run()
        return {"requested": action, **acquisition_state(scope)}


@mcp.tool()
def scope_screenshot() -> CallToolResult:
    """读取屏幕 PNG，保存到电脑并将图片返回给客户端。"""
    with instrument() as (scope, _):
        remote = f"C:/mcp_{uuid4().hex}.png"
        png = scope.screenshot(remote_path=remote)
    with Image.open(io.BytesIO(png)) as img:
        if img.format != "PNG":
            raise ValueError("Instrument did not return a PNG")
        img.verify()
    path = capture_path(".png")
    with path.open("xb") as out:
        out.write(png)
    return CallToolResult(content=[TextContent(type="text", text=str(path)),
                                   ImageContent(type="image", mimeType="image/png",
                                                data=base64.b64encode(png).decode("ascii"))])


@mcp.tool()
def scope_waveform(channel: Channel, start: Annotated[int, Field(ge=1)] = 1,
                   points: Annotated[int, Field(ge=1, le=1000000)] | None = None) -> dict:
    """将一个模拟通道导出为带单位的 CSV，返回路径和统计。start 从 1 开始，默认读到末尾，单次最多 100 万点。多次读取要对齐到同一记录时先停止采集。"""
    with instrument() as (scope, _):
        if not scope.ch(int(channel[-1])).display:
            raise ValueError(f"{channel} is not displayed; enable the channel before reading")
        length = scope.horizontal.record_length
        n = length - start + 1 if points is None else points
        if not (1 <= n <= 1000000 and start+n-1 <= length):
            raise ValueError(f"Record length {length}; select 1..1000000 points inside the record")
        s = scope.session
        keys = ["SOUrce", "ENCdg", "WIDth", "STARt", "STOP"]
        source, enc, width, first, last = [s.query(f"DATa:{k}?") for k in keys]
        try:
            for k, v in zip(keys, [channel, "RIBinary", 2, 1, start+n-1]):
                s.write(f"DATa:{k} {v}")
            s.write(f"DATa:STARt {start}")
            def pre(key):
                return s.query(f"WFMOutpre:{key}?").strip('"')
            if pre("PT_Fmt").upper() != "Y":
                raise ValueError("Only scalar analog Y samples are supported")
            p = WfmPreamble(byte_nr=int(pre("BYT_Nr")), bn_fmt=pre("BN_Fmt"), byte_order=pre("BYT_Or"),
                            nr_pt=int(pre("NR_Pt")), x_zero=float(pre("XZEro")), x_incr=float(pre("XINcr")),
                            pt_off=float(pre("PT_Off")), x_unit=pre("XUNit"), y_mult=float(pre("YMUlt")),
                            y_off=float(pre("YOFf")), y_zero=float(pre("YZEro")))
            raw = s.query_raw("CURVe?")
            if p.byte_nr != 2 or p.bn_fmt.upper() != "RI" or len(raw) != n*p.byte_nr:
                raise ValueError(f"Unexpected transfer: {len(raw)} bytes for {n} requested samples")
            wave = build_waveform(channel, raw, p)
            unit = pre("YUNit")
        finally:
            s.write("DATa:STARt 1")
            for k, v in zip(["SOUrce","ENCdg","WIDth","STOP","STARt"], [source,enc,width,last,first]):
                s.write(f"DATa:{k} {v}")
    path = capture_path(f"_{channel}.csv")
    temp = path.with_suffix(".part")
    try:
        np.savetxt(temp, np.column_stack((wave.t, wave.y)), fmt="%.17g", delimiter=",",
                   header=f"time_{p.x_unit},{channel}_{unit}", comments="", encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return {"file": str(path), "channel": channel, "points": n, "start": start, "record_length": length,
            "time_unit": p.x_unit, "amplitude_unit": unit, "dt": p.x_incr,
            "first_time": float(wave.t[0]), "last_time": float(wave.t[-1]),
            "min": float(wave.y.min()), "max": float(wave.y.max()), "mean": float(wave.y.mean())}


if __name__ == "__main__":
    mcp.run(transport="stdio")
