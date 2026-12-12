# 最小验证实验的编写规则

当用户已选路径且 C2 适配为 `ready_for_design` 时，围绕一个与映射或联合条件相连的关键假设编写实验计划。先读同一修订的目标、成功标准、硬限制与假设失败条件。

1. **资源。** 从用户演进中的任务约定和已有检查提取所需数据、基线、工具、设备、预算或窗口。为每项记录可用性和依据。输入应有真正可取得的来源或具体待确认项，已冻结资料保存版本或标识。提问限于影响执行的缺项，说明缺项影响哪个步骤。资源不足时交付带假设和待答项的草案。
2. **对照。** 复用用户基线和原输入输出语义，选择能辨别假设失败的样本或场景。两臂共用匹配的工作量和停止口径。记录运行时可获得的信息。对组合方案按当前假设设置需要的组件隔离，或把推断范围限于组合整体。样本、重复和估计方法以任务与资源为依据。
3. **测量。** 说明计算口径、单位、范围、起点和终点。实时或服务任务保留端到端边界、排队及超时情形。给所有臂登记尝试、失败、无效和未完成结果，再按同一规则处理分母与缺失。逐项给硬限制写执行保障。对于结构化限制，使用同一字段、单位和范围；若试验只能执行保障而无法验证目标范围，写明未验证的边界。
4. **判据。** 预先说明主要指标和采用判据的理由，以及何时继续、调整、停止或判为证据不足。硬限制违例按事先约定停止或判该臂无效。评测能力不足、口径失配或未完成导致的疑问保留到下一轮。
5. **交接。** 列出执行步骤、依赖及对应中间产物，把现有可用接口和待实现工作写清。说明缩减范围、保留下来的核心机制和仍需验证的原任务要求。结束时保存 `experiment_design` 和 `not_run` 状态。

## 计划输入

传入已取得依据的资源清单 `resources[]`，每项为 `{id, description, availability, basis}`。可用性为 `available / unknown / unavailable`。清单与方案正文独立提供；执行需要但未进入清单的资源视为未知。只保存本方案依赖的资源条目。

| `draft` 字段 | 记录内容 |
| --- | --- |
| `hypothesis_id` | C2 中与映射或联合条件关联的一条关键 `untested` 假设。 |
| `requirements[]` | `{resource_id, use, question?}`。缺少或不可用的每项必需资源均带具体 `question`。 |
| `inputs[]` | `{id, resource_id, selection, mechanism}`。描述选取方式、暴露的机制或失败情形。 |
| `components[]`、`arms[]` | 组件为 `{id, change}`，记录相对基线的改动。实验臂为 `{id, component_ids, procedure}`，基线使用空改动集合。 |
| `comparison` | `{baseline_arm_id, treatment_arm_id, controls, available_information, sampling, combination?}`。组合使用 `{interpretation, isolations[]}`，每项隔离为 `{from_arm_id, to_arm_id, effect}`，两臂只差一个组件。空隔离列表的解释以组合整体为限。 |
| `metrics[]` | `{id, field, unit, scope, calculation, start, end}`。`calculation` 包含聚合与分母定义。 |
| `failure_protocol` | `{log, accounting}`。记录尝试与终态，说明超时和失败如何计入。 |
| `constraint_checks[]` | `{constraint_id, guard, metric_id?, verification_limit?}`。覆盖全部冻结硬限制。结构化限制须有同口径指标或具体的验证边界。 |
| `steps[]` | 按执行顺序给 `{id, action, resource_ids, outputs[]}`。每步的预期产物使下一位执行者能核对准备、实现、测量和分析。 |
| `decision` | `{primary_metric_id, basis, continue, adjust, stop, insufficient_evidence}`。 |
| `scope` | `{reduced, retained, limits}`。 |
| `assumptions[]` | 可选文字。影响可行性的未决前提也应在资源和待答项中体现。 |

有资源缺项时，草案至少包含假设和必需资源，可先完成不依赖缺项的段落。已填写段落的引用必须能解。资源满足后，补齐各段落并校验，方可交给执行者。程序检查结构和可核对的绑定；宿主负责核对资源依据、可比性、原始任务的语义与判据是否成立。
