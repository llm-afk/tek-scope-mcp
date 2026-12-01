# tek-scope-mcp

通过以太网控制 Tektronix MSO44B 的本地 MCP 服务。客户端使用 stdio，仪器使用 VXI‑11。服务按 IP 连接，再核对制造商、型号和序列号。已在 Python 3.11、MSO44B 固件 2.20.9 上验证。

| 工具 | 用途 |
|---|---|
| `scope_status` | 读取仪器身份、已安装选件、四通道状态、时基、采样率和触发设置。 |
| `scope_edge` | 设置通道、边沿、电平与 Normal/Auto 模式，返回实机读回值。 |
| `scope_acquire` | 武装单次采集、连续运行或停止。单次武装立即返回，可用状态查询确认采集结束。 |
| `scope_screenshot` | 读取屏幕 PNG，保存到本机并返回图像。 |
| `scope_waveform` | 将模拟通道波形导出为带单位的 CSV，包含触发相对时间。支持从 1 开始的分段读取，单次最多 100 万点。 |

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

## 抓取一次触发

在 Codex 中说：“把 CH1 设为 1.5 V 上升沿 Normal 触发，武装单次采集。”运行待测动作后，再说：“确认采集完成，给我当前屏幕截图，并导出 CH1 波形。”多个通道要对应同一事件时，在同一份已停止的采集记录上依次读取。

服务入口为 `server.py`，其使用的仪器通信和波形定标源码放在 `tek_sdk/`。
