# MechPilot 技术说明（TECHNICAL.md）

机械零件设计副驾 · 2026 Qoder 高校创造力大赛 StudyHack 赛道
内核：Python 3.11 + build123d 0.13 + 自研 Hex8 有限元；前端：three.js 0.160 纯静态页。
单位约定：长度 mm、力 N、应力/弹性模量 MPa、质量 kg。
本文所有数值均可由 `python -m app.selftest` 复现；发布包中的完整输出存档为 `site_closedloop/dist/artifacts/selftest.txt`。

---

## 一、技术上的三个关键决定（完整版）

### 决定 1 · 自研 Hex8 求解器，以解析闭式解为唯一基准

不接黑盒商业求解器：单元刚度、组装、求解全部自写（`app/fem/hex8.py`，三线性 Hex8、
全 2×2×2 Gauss 积分、scipy 稀疏直接解），基准为 Euler-Bernoulli 闭式解
（`app/fem/analytic.py`，公式源 Gere & Timoshenko《Mechanics of Materials》）。
每一个偏差都是两个独立实现之差，可复现、可归因。

**收敛表**（悬臂梁 P=100 N、L=200 mm、b=20 mm、h=10 mm、Q235，E=206000 MPa）：

| 网格 | 节点 | 单元 | δ_fem (mm) | 对解析偏差 |
|---|---|---|---|---|
| 40×4×2 | 615 | 320 | 0.679061 | 12.571% |
| 80×8×4 | 3645 | 2560 | 0.746666 | 3.867% |
| 160×16×8 | 24633 | 20480 | 0.766137 | 1.360% |
| 解析解 PL³/3EI | — | — | 0.776699 | — |

偏差单调下降、自下方逼近解析解；独立量纲核对：I=bh³/12=1666.6667 mm⁴，
δ=100×200³/(3×206000×1666.6667)=0.776699 mm，σ=PL/W=60.00 MPa，与手算逐位一致。

**四环证据链**：

1. **解析环**：闭式解给出 δ=0.776699 mm、σ=60.00 MPa（P3 行），作为全链基准。
2. **收敛环**：自研 Hex8 三档网格 12.571% → 3.867% → 1.360% 单调收敛（P4 行）；
   刚度矩阵对称性 asym=3.01e-17、刚体模态残差 1.23e-16（P4 刚度行），排除组装错误。
3. **交叉环**：悬臂全段 20 点交叉 max_dev=1.360%（以尖端挠度归一）；独立试样交叉
   窄板 3.137%、宽板 b/t=8 (t=7.5) 5.740%、b/t=9.09 (t=6.6) 6.236%（P6 交叉行），
   主动暴露模型边界而非只报最好看的数；简支梁精度档 160×16×8 偏差 1.260% 确认收敛。
4. **几何环**：STEP 往返体积相对误差 1.585e-15（1.6e-13%）、STL 往返 1.567e-5（0.0016%）、
   DXF 实体结构 4×CIRCLE + 1×LWPOLYLINE(512 pts, closed)、重心偏差解析 5.547e-16 mm /
   STEP 往返 3.208e-13 mm、网格拓扑 χ=−6 genus=4 watertight=True、
   L3 8000 点采样 mismatch=0.000%（P2 各行）。几何输入本身先被证明可信，力学偏差才可归因于求解器。

### 决定 2 · 判据闸门 FAIL 即 FAIL，每轮附独立理论交叉

`app/criteria.py` 六判据（强度 n≥1.5、刚度 δ≤L/250、屈曲 n≥2、共振避开 ±15%、质量上限、
拓扑 L2）全部硬阈值：不过就 FAIL 并打印差多少，禁止"参考/近似/可忽略"类软化标记
（唯一例外：简支梁精度档 INFO 行，显式标注"参考行，不参与判定"）。
`known_limitation()` 闸门要求非空理由字符串，空理由直接抛异常（P6 闸门行）。
调参循环内每轮 verdict 由解析模型重算，循环外 FEM 交叉只跑一次终值设计
（`app/optimize.py` 头注），避免"用 FEM 自证 FEM"。

**FAIL 归因**（简支梁 80×8×4，偏差 5.705% > 5% 阈值，系统主动报 FAIL）：

- 根因：全积分 Hex8 在弯曲主导问题中的剪切锁死倾向 + 标准档厚度方向仅 4 层单元。
  证据：偏差自下方单调收敛（悬臂 12.571→3.867→1.360%），简支梁精度档 160×16×8
  降至 1.260%——是离散误差而非模型/载荷错误；未改 E、未改 P、未放宽阈值。
- 宽板交叉偏差（b/t=8 时 5.740%）另归因于反挠曲（anticlastic）约束：梁理论允许截面
  自由反挠曲，宽板实际被约束而偏刚，理论上界 1/(1−ν²)=1.099（ν=0.3，即 +9.9%），
  实测 5.740%–6.236% 落在该上界内，属模型已知局限而非求解 bug。
- 处置：FAIL 保留在自测表中对外可见；宽板局限走 `known_limitation` 声明通道。

### 决定 3 · 前端纯静态 + 预计算回放，力学留在 Python 内核

页面不做力学求解：AUTO TUNE 播放的是内核 `auto_tune` 逐轮 verdict 的预计算回放
（`site/src/tune.js` 硬编码 5 轮，m_all = min(各判据 limit/actual)），曲线为手绘 SVG、
动画为 requestAnimationFrame，无图表库/动画库/后端/fetch。`site_closedloop/dist/` 证据页
另行通过同目录 fetch 读取已脱敏 manifest 与日志，不连接私有运行目录。
几何由 three.js ExtrudeGeometry 实时生成（实测 50 次平均 plate 1.50 ms / bracket 0.51 ms），
体积一律用解析公式而非网格测量。参数指纹 sha256（规范化 JSON 前 8 hex）显示在 footer，
默认加载态 = `8f9b52ec`。整站 gzip 136.54 kB（html 1.74 + css 1.33 + js 133.47）。
ABOUT 技术面板全静态硬编码，数值与 selftest 输出一一对应。

---

## 二、目录结构与模块职责

```
├── app/                      Python 内核（单位 mm/N/MPa/kg）
│   ├── selftest.py           自测入口 python -m app.selftest；打印 PASS/FAIL 表（含 FAIL 反例与交叉行）
│   ├── criteria.py           六判据硬阈值 + 材料库（与 Web 面板同一套）+ known_limitation 闸门
│   ├── optimize.py           贪心调参循环；DESIGN_VARS={t,fillet_r,b,h} / FIXED_VARS 逐位不变断言；
│   │                         循环内全解析 verdict，FEM 交叉由调用方对终值跑一次
│   ├── families/             零件族：params(mm) -> build123d 实体
│   │   ├── base.py           Family 基类 + ParamError（越界携带字段名与允许区间）
│   │   ├── plate.py          矩形板 + Z 边圆角 + rows×cols 通孔阵
│   │   ├── beam.py           矩形截面梁（悬臂 / 简支），+X 轴向
│   │   └── bracket.py        L 形支架：竖板(XZ)+底板(XY) 真实融合 + 内角圆角
│   ├── fem/                  自研有限元
│   │   ├── analytic.py       Euler-Bernoulli 闭式解（挠度/应力/惯性矩/截面模量）
│   │   ├── mesh.py           盒体结构化解析 hex 网格（不经过 OCC  tessellation）
│   │   ├── hex8.py           三线性 Hex8、全 2×2×2 Gauss、稀疏组装与求解、悬臂边界条件
│   │   └── stress.py         节点应力恢复（von Mises）+ 边界面三角提取
│   └── geom/                 几何验证与导出
│       ├── validate.py       L1 标量 / L2 拓扑 / L3 8000 点采样三层验证
│       └── export.py         STEP / STL / DXF（DXF 为 XY 顶视轮廓）
├── site/                     前端（Vite 5 + three 0.160，纯静态）
│   ├── index.html            布局 + ABOUT 静态覆盖层（四节硬编码数值）
│   └── src/
│       ├── geometry.js       三族参数化几何 + 解析体积 + 圆角几何上限 filletCap
│       ├── panel.js          滑块/下拉构建、fillet_r 上限压缩与越界红警、播放锁定
│       ├── tune.js           AUTO TUNE 预计算 5 轮 + 可重入播放器（600 ms/轮）
│       ├── main.js           three 场景、selfcheck、m_all 手绘 SVG 曲线、ABOUT 开关
│       └── style.css         布局与窄屏适配（右栏数据列不覆盖 3D 视口）
├── orchestrator/              自然语言解析 + 本地闭环编排 + manifest 证据
├── webui/                     本地闭环 HTTP 工作台
├── mcp_server/                MCP 工具 + 可选本机软件适配器
├── site_closedloop/dist/      已脱敏静态证据页与可下载内核工件
├── runs/                     运行后生成的工件与日志（不纳入发布包）
├── requirements.txt          numpy / scipy / ezdxf / trimesh / build123d==0.13.0
└── TECHNICAL.md              本文
```

---

## 三、已知局限清单（如实声明）

1. **简支梁标准档 FAIL**：80×8×4 偏差 5.705% > 5% 阈值，系统主动报错保留 FAIL；
   精度档 160×16×8 偏差 1.260% 仅作 INFO 参考行（不参与判定）。归因见决定 2。
2. **宽板 b/t>5 偏保守 3–10%**：反挠曲约束使梁理论基准偏柔，FEM 相对解析偏刚；
   理论上界 1/(1−ν²)=1.099。实测 b/t=8 (t=7.5) 5.740%、b/t=9.09 (t=6.6) 6.236%、
   窄试样 3.137%。该区间为模型局限，走 known_limitation 声明。
3. **调参未做精搜，质量仍有空间**：贪心步长离散（0.9/1.8 mm 档），终值 t=6.6 处
   刚度裕度 0.2882/0.32 尚未吃满；按 δ∝t⁻³ 反解刚度极限 t≈6.37，对应质量约
   0.5212 kg（较 0.5394 kg 再减 ≈3.4%；卡片估称 ~5%，以立方律反解为准）。
   未实现连续精搜/二分，属交付范围取舍。
4. **收敛阶未进渐进区**：三档网格不足以拟合收敛阶，仅声明 O(s²) 上界可用，不报拟合阶数。
5. **前端回放非实时求解**：页面曲线/质量滚动为预计算回放，力学结论以 Python 内核为准
   （footer 与 ABOUT 均显式声明）。

---

## 四、复现方式

```bash
python -m app.selftest
```

- 依赖见 `requirements.txt`（Python 3.11；numpy、scipy、ezdxf、trimesh、build123d==0.13.0）。
- 输出为 Phase/Case/Result/Detail 四列 PASS/FAIL 表；FAIL 行打印差多少，INFO 行显式标注不参与判定。
- 几何工件由 selftest 生成于 `runs/p1/`（plate.step / plate.stl / plate.dxf）；往返与拓扑行直接读这些工件。该目录不入库。
- 前端（可选）：`cd site && npm run build`，产物 `site/dist/`；默认加载态 params sha256 = 8f9b52ec。