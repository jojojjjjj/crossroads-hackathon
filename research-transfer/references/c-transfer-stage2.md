# C 第二阶段

使用 [C1 的选择接口](../../project_spec/research-skills/C1_INTERFACE.md) 和 [C2 的交接接口](../../project_spec/research-skills/C2_INTERFACE.md)。先对当前候选快照调用 `selected_candidates(stage1, selection)`。只展开返回的候选，多选时逐条做方案和判断。候选重筛或取材视图变化后，检查选择是否仍可用，再继续原文阅读或编写方案。

## 回查来源和原任务

- 用相同 A 视图重新取材。显式带上选中的 Method、C1 的条件证据和要引用的 Finding。后续命中的论文可按稳定 ID 取回。保留原始证据定位、版本及已知冲突。
- 先读来源操作、必要前提及报告结果的原始设置。接收有原文缓存的资料时，复用 `route_evidence.resolve_evidence()` 检查锁定原文、索引和定位。离线归档可以通过 `OfflineArchive.prepare()` 在隔离临时目录生成读取材料。PDF 原文按主 skill 做预检。读到发布摘录时保留摘录级状态，原文不可用时留具体原因。
- 逐项把来源操作映射到目标对象和限制。说明保持的机制、改动的步骤、改动原因、接口、何时失败。把用户要求、目标资料中的已知情况、提出的步骤及预期效果放在各自字段。若方案需要改变目标、输入输出或成功标准，填 `scope_change` 供用户另选。
- 在 `condition_checks` 中逐个核对冻结的硬限制。数值只在字段、单位和作用域一致时比较。原方法的冲突保留在 `screening` 和原方法核对中。尝试处理原冲突时，说明具体改动并标出改造后仍待验证的部分。由构造可直接确定的属性可记为 `by_design`。实际运行代价、测量结果和收益需要自己的证据。
- 组合方案写清各来源组件传递的值、接口、时序和共同前提，核对共享资源及交互代价。各组件的单独实验只能支撑各自范围的事实。对组合的未知条件给出假设 ID 和可以否定它的现象。
- 新反证说明影响哪条硬限制、接口或关键假设，引用已读原文或已验证证据。适配暂停时写下可执行的下一选择，例如按原任务修订适配、改选或停止。记录用户选择由会话入口处理。

## 针对具体改造查先例

用 `search_adaptation_prior_work(stage1, selection, material, library, draft, question, protocol)`。先写清拟采用的操作、目标与条件，复用 C1 有价值的线索以补充 `terms` 或 `focus`。可以传 `date_from`、`date_to` 与 `citation_target`。函数用本地 R5 目录、已审记录与可用的引用检索。检索结果保存实查关键词、时间、库版本和截止、有效日期、覆盖、截断与候选命中。使用较新的撤回视图时，目录查询仍可运行，已审全文段落及回执从当前 A 材料判断。

读取最接近的候选原文并逐篇写出具体相同处和差异，核对目标、操作、使用条件以及与这次问题相关的限制。真实已有应用可作为复核或应用的依据。只读到摘录或元数据时记录对应层级。对其余条目保留未读、不可用和具体缺口。空结果表述为记录的本次检索未发现匹配。资料需要扩展时，沿会话持有的授权继续。A 已绑定版本的外部资料可按读源流程记录。资料版本尚无法绑定时保留线索和缺口。

检索按候选、冻结目标和当前变体绑定。改变映射、实施步骤、联合前提或可选改题内容后重新查询。首次相关工作查阅可先用于修订方案，最后将实际核对的内容绑定当前方案。

## 交给校验器

`draft` 有 `candidate_ref`，以及下表字段。不同状态共享相同的冻结任务与引用。

| 字段 | 输入 |
| --- | --- |
| `source_facts[]` | `{id, method_ref, kind, statement, scope, evidence_ids, original?, original_gap?}`。`kind` 为 `operation / premise / reported_result`。报告结果加同文 `finding_ref`。 |
| `original` | `{paper_id, version, sha256, locator, page?, anchor?}`。用 PDF 物理页或对应版本的 HTML/JATS 锚点，填写实际读过的范围。程序核对 A 的 Document 或离线目录 pin 与定位格式。 |
| `mappings[]` | `{id, source_fact_ids, target_object, constraint_ids?, target_evidence_ids?, action, implementation, reason, hypothesis_ids, failure_condition}`。`action` 为 `retain / adapt`。 |
| `steps[]`、`hypotheses[]` | `steps` 是有序实现步骤或伪代码。假设见 C2 接口，至少一条关键假设须关联到映射或联合前提。 |
| `condition_checks[]` | `{constraint_id, original, adapted}`，每个冻结硬限制一项。检查有 `{status, reason, evidence_ids?, observation?}`。观察用 C1 的字段、数值、单位和范围。改造检查加 `basis`，未知填 `untested`，构造可判断填 `by_design`，证据直接冲突可填 `counterevidence` 并附证据。绕过原冲突时加 `change`。 |
| `joint_checks[]` | `{id, method_refs, interface, joint_premise, interaction_cost, status, basis, reason, failure_condition, evidence_ids?, hypothesis_ids?}`。多个来源组件需要涵盖全部组件的联合检查。对未知联合前提关联假设。 |
| `prior_work` | `{retrieval, readings?, gaps?}`。`retrieval` 是实际 R5 检索结果。逐篇阅读为 `{work_id, status, reason, evidence_ids?}`。`status` 取 `original_read / published_excerpt / metadata_only / unavailable / not_read`。读过原文的条目加 `original` 与 `comparison: {relation, operation, target, conditions, difference}`，`relation` 取 `same_application / close_work / distinct`。 |
| `counterevidence[]` | `{id, reason, evidence_ids?, work_ids?}`。致命反证需要已核验见证或实际读过的原文。 |
| `next_options[]`、`scope_change` | 后续选择为 `{action, reason}`，`action` 取 `revise_adaptation / select_another / stop / consider_scope_change`。`scope_change` 为拟改变的目标或限制及原因。 |

调用 `build_adaptation(stage1, selection, material, draft)`，修改当前方案时传 `previous`。程序保存来源证据、原方法冲突、检索范围、未验证假设和审查状态。可以在发现致命问题或可选改题时先留存当时的检查和理由，同时结束这条路径的详细设计。保存与恢复由 A 的会话接口持有。

C3 调用 `validate_adaptation(stage1, selection, adaptation, current_view_id=...)`。状态为 `ready_for_design` 时交接原任务、适配步骤和关键假设 ID。状态为 `blocked` 时展示反证和可行选择。状态为 `alternate_scope` 时等待用户对拟改题范围作决定。计划保留完整适配修订引用。发现当前适配引用改变时重新评估相关实验设计。
