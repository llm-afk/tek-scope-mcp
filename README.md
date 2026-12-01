# tek-scope-mcp

通过以太网控制 Tektronix MSO44B 的本地 MCP 服务。客户端使用 stdio，仪器使用 VXI‑11。服务按 IP 连接，再核对制造商、型号和序列号。已在 Python 3.11、MSO44B 固件 2.20.9 上验证。

| 工具 | 用途 |
|---|---|
| `scope_status` | 读取仪器身份、已安装选件、四通道状态、时基、采样率和触发设置。 |
| `scope_edge` | 设置通道、边沿、电平与 Normal/Auto 模式，返回实机读回值。 |
| `scope_acquire` | `single` 武装后立即返回。运行被测动作后，用 `wait` 等待已有的单次采集，最长 15 秒，超时可继续等。`run` 连续采集，`stop` 停止。 |
| `scope_screenshot` | 读取屏幕 PNG，保存到本机并返回图像。 |
| `scope_waveform` | 将模拟通道波形导出为带单位的 CSV，包含触发相对时间。支持从 1 开始的分段读取，单次最多 100 万点。 |
| `scope_channel` | 查看或调整 CH1–CH4 的开关、每格幅值和垂直偏置。按探头显示单位填写，返回实机读回值。 |
| `scope_timebase` | 设置每格秒数、触发前占屏比例，读回实际采样率和记录长度。水平延迟模式开启时，只能调整每格秒数。 |
| `scope_capture` | 同时导出同一条记录中的 2–4 个模拟通道，返回每路最小值、最大值、峰峰值和含直流分量的 RMS。 |

## 安装与注册

电脑有线网口应能访问示波器的 LAN 地址。在 PowerShell 中运行：

```powershell
git clone https://github.com/llm-afk/tek-scope-mcp.git
cd tek-scope-mcp
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$scopeIP = Read-Host '示波器 LAN 地址'
$scopeSerial = Read-Host '示波器序列号'
@{host=$scopeIP; serial=$scopeSerial} | ConvertTo-Json | Set-Content -Encoding utf8 scope.local.json
codex mcp add tek-scope -- (Resolve-Path .\.venv\Scripts\python.exe).Path -B -X utf8 (Resolve-Path .\server.py).Path
codex mcp get tek-scope
```

也可以在 MCP 客户端配置中设置环境变量 `TEK_SCOPE_HOST` 和 `TEK_SCOPE_SERIAL`，优先于本地配置文件。默认导出目录是仓库下的 `captures/`，可通过 `TEK_SCOPE_OUTPUT` 指定其他目录。

## 台架上抓一次启动波形

假设 CH1 接启动信号、CH2 接电流探头，且示波器已将 CH2 标定为 A。可以在 Codex 中分两次说：

1. “打开 CH1、CH2。CH1 用 1 V/格，CH2 用 2 A/格，时基 100 µs/格，触发前留 30%。CH1 在 1.5 V 上升沿 Normal 单次触发。武装好告诉我，我来启动电机。”
2. “等这一次触发，先等 3 秒。如果还在等就告诉我。抓到了就截图，把 CH1 和 CH2 导出到同一个 CSV，告诉我电流峰峰值和 RMS。”

`scope_acquire(action="wait")` 返回 `still_armed` 时，可以直接再次等待。返回 `record_available` 表示单次采集已停止且有记录。查看触发前故障征兆时，可将 `pretrigger_percent` 设为 80，让触发前的波形占屏宽 80%。

日常查看连续波形时，可直接要求“保存当前 CH1、CH2 同一帧”。`scope_capture` 暂停连续采集，传输完成后恢复运行，这段时间会有采集空档。单次正等待触发时，工具会保留武装状态并提示继续等待。已停止的记录导出后仍保持停止，适合继续截图或分段导出。

CSV 为每个通道保留独立的时间列和探头单位。统计只覆盖导出的点。记录超过每通道 100 万点时，先完成单次采集或停止，然后用 `start` 和 `points` 分段读取。

只想在接线后检查采集链路时，可以明确要求“对已武装的单次采集强制触发一次”。`scope_acquire(action="force")` 会产生仪器触发事件，适合验证截图和导出。等电机故障边沿时使用 `wait`，它只读取状态。

服务入口为 `server.py`，其使用的仪器通信和波形定标源码放在 `tek_sdk/`。
