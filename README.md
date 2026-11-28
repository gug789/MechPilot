# MechPilot · Python 内核 / 自研 Hex8 / three.js

机械零件设计副驾：参数化建模、六判据硬门控、贪心自动调参、自研 Hex8 有限元与 STEP / STL / DXF 导出。前端提供实时几何、selfcheck、AUTO TUNE 与 ABOUT 验证面板。

- 公网 demo：https://mechpilot-o0gh6wrfs4u.qoder.zone
- 默认加载态参数指纹：`8f9b52ec`（plate / Q235）
- 核心运行环境：Python 3.11、Node.js 20+
- 单位：mm、N、MPa、kg

## 仓库结构

```text
app/                       Python 内核：零件族、几何验证、Hex8、判据、调参、selftest
site/                      交互工作台源码（Vite 5 + three.js 0.160）
site/dist/                 已构建的交互工作台，可直接静态部署
orchestrator/              自然语言规则解析与本地闭环编排器
webui/                     本地闭环 HTTP 工作台
mcp_server/                MCP 服务与可选本地软件适配器
site_closedloop/dist/      已脱敏的静态证据页及可下载内核工件
requirements.txt            Python 内核依赖
TECHNICAL.md               数值证据、模块职责与局限归因
```

`runs/`、工具链、缓存、私有站点配置和本机软件证据均不纳入发布包。

## 安装与自测

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
python -m app.selftest
```

自测会打印完整 PASS / FAIL / INFO 表。当前预期结果为 **41 PASS、1 FAIL、1 INFO**；FAIL 是简支梁标准网格 `80×8×4` 的 FEM 偏差 `5.705% > 5%`，按硬门控主动报错，因此命令退出码为 `1`。精度网格 `1.260%` 明确标为“参考行，不参与判定”。这不是测试脚本崩溃。

打包的完整输出见 `site_closedloop/dist/artifacts/selftest.txt`。独立量纲核对示例：

```text
80×60×10 − 4π×4²×10 − (4−π)×3²×10
= 45912.12404052561 mm³
```

## 运行方式

### 命令行闭环（不需要外部软件）

```bash
python -m orchestrator "做一个 L 形支架，高 80，宽 60，厚 3，底板长 100" --no-legs
```

输出写入 `runs/loop_<tag>/`，包含参数、阶段日志、manifest、STEP / STL / DXF。使用 `--no-legs` 时只运行 Python 内核与自研 FEM。

### 本地闭环网页

```bash
python webui/server.py 8765
```

访问 `http://127.0.0.1:8765`。桌面软件适配器仅在本机可用；缺失时返回 `SKIPPED_DECLARED`，不会伪造 PASS。

### 交互工作台

```bash
cd site
npm install
npm run dev
```

该页面保留 plate / beam / bracket 三行 selfcheck、AUTO TUNE 五轮回放和 ABOUT 验证链。构建或预览：

```bash
npm run build
npm run preview -- --port 4173
```

### 静态证据页

```bash
python -m http.server 8080 --directory site_closedloop/dist
```

访问 `http://127.0.0.1:8080`。该页通过 `fetch` 读取同目录 `artifacts/`，不包含私有运行目录。

## 可选本地适配器

`mcp_server/` 中的适配器不是核心内核依赖。未安装对应软件时会如实返回 `component_missing`。配置只使用本机环境变量，不写入仓库：

```text
MECHPILOT_ACAD_EXE          accoreconsole.exe 的完整路径
MECHPILOT_SW_EXE            SLDWORKS.exe 的完整路径
MECHPILOT_SW_TEMPLATE_DIR  SolidWorks 模板目录
MECHPILOT_SW_TEMPLATES      额外绘图模板路径，按系统路径分隔符分隔
MECHPILOT_CCX_EXE           CalculiX ccx 可执行文件路径；也可将 ccx 加入 PATH
```

Ansys 适配器扫描常见安装目录。MCP、SolidWorks COM 与 Gmsh 属于可选依赖，未混入核心 `requirements.txt`。仓库不包含许可证、账号、密钥或商业软件二进制。

## 已知局限

1. 简支梁标准档 `80×8×4` 偏差 `5.705% > 5%`，selftest 保留 FAIL 主动报错；精度档 `1.260%` 仅作 INFO 参考行。
2. 宽板 `b/t>5` 相对梁理论偏保守约 `3–10%`，由反挠曲约束产生，已显式声明。
3. 自动调参使用贪心离散步骤，未做连续精搜。
4. 交互页的 AUTO TUNE 是内核逐轮结果的预计算回放，不是浏览器端实时求解。
5. 板件没有内核载荷模型，只输出几何与导出，不伪造强度或刚度结论。

完整收敛表、独立手算与归因见 `TECHNICAL.md`。
