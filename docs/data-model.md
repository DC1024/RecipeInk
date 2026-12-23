# RecipeInk M0 · 数据模型

> 这份文档保留 M0 阶段的设计与验证记录。各阶段实现与数据库修订见 [M1](m1.md)、[M2](m2.md)、[M3](m3.md)、[M4](m4.md) 和 [M5](m5.md)。

[架构](architecture.md)　·　[完整建表脚本](../app/db/migrations/001_initial.sql)　·　[初始化方法](../app/db/schema.py)

## 1. 持久化边界

配方是长期维护的正文，版本保存每次确认的完整内容。组合是可重复使用的有序选择。展示是某次制作已经确认的独立副本。三者只通过显式操作互相传递数据。

```mermaid
erDiagram
    recipes ||--|{ recipe_versions : owns
    recipes ||--o| recipe_preferences : private
    recipes ||--o{ collection_items : selected
    collections ||--|{ collection_items : ordered
    recipes o|--o{ capture_requests : deduplicates
    slot_defs ||--o{ tag_slots : recommends
    devices ||--o{ display_batches : receives
    display_batches ||--|{ display_items : freezes
    display_batches ||--o| display_state : active
    devices ||--o| display_state : selects
```

实体图描述业务关系。表结构中的外键、索引和触发器以 SQL 为准。展示明细保存原始 ID 和版号用于追溯，不对会被裁剪的历史行建立外键。词典、个人信息、系统设置分开存储。

| 表 | 标识与重要字段 | 生命周期 |
| --- | --- | --- |
| recipes | 自增 id、name、category、current_version、更新时间 | 名称与类别是列表索引。正文只从版本表读取。提交时联合外键保证当前版本存在 |
| recipe_versions | (recipe_id, version)、doc、restored_from、创建时间 | 版本行禁止修改。恢复来源为说明性版号，允许对应旧版被裁剪 |
| recipe_preferences | recipe_id、favorite、stars、private_notes | 评分 1～5 或留空。只供管理员，更新不产生正文版本 |
| capture_requests | request_id、payload_digest、recipe_id、到期时间 | 重试返回相同创建结果。相同标识不同内容报冲突，删除后在有效期内不得重复创建 |
| slot_defs、tags、tag_slots | 稳定键、双语定义、内置标志、多标签交集和推荐次序 | 基础词典版本受控。内置升级不得覆盖用户自定义项 |
| ingredient_aliases | (alias, spec)、规范标识、默认单位 | 只依赖明确别名或用户确认。未知名称保留原文 |
| collections、collection_items | 自增 id、revision、options 与 (collection_id, position)、recipe_id、seen_version、servings | 明细按位置递增，份数大于零。禁止删除仍被组合引用的配方 |
| devices | id、revision、profile、两类令牌摘要、配对摘要与过期、失败计数 | 修改能力要递增修订号。修改目标配置不改变旧批次内的副本 |
| display_batches | batch、target_id、target_revision、item_count、start_page、plan | 计划冻结目标、语言、槽位、分页、模板、字体和渲染器版本。取图目标另有文件清单 |
| display_items | (batch, position)、原配方 ID 和版号、份数、正文、组件快照 | 写入时比对原版本 JSON。之后只随批次整体清除 |
| display_state | target_id 主键、(target_id, batch) 联合外键 | 每目标最多一个活动批次。禁止引用其他设备批次，活跃批次不可删除 |
| settings | 唯一行、history_limit、cache_limit_bytes、管理员凭证摘要、模型配置和密钥密文 | 默认保留 3 版，缓存上限 20,000,000 字节。密钥保护材料在库外 |
| sessions、schema_migrations | 会话摘要和到期时间、迁移号和时间 | 会话可撤销。数据库迁移号独立于文档版本 |

## 2. 格式与兼容性

v2.0 是需求文档版本。首版正文、词典、分享包和展示计划使用整数 `schema_version = 1`，SQLite 初始修订号也是 1，但单独演进。设备各类报文通过版本化 Schema 标识，沿用需求中的无版本字段示例。生成源包括 [Recipe](../app/domain/recipe.py)、[DeviceProfile](../app/domain/display.py) 和 [Snapshot](../app/display/snapshot.py)。

- 正文只要求版本和非空名称。小数用十进制字符串，整数可直接存储。范围与「适量」保留原文。自定义参数使用 custom_slots，步骤附加参数使用 params。禁止未知结构静默丢失，导入无法识别的版本或字段时返回带路径的错误。
- 稳定标签键与界面文本分离。推荐采用标签交集、规则顺序和去重。文档、步骤可有各自的值。编辑页显示相关缺项，阅读和图片移除空值、空标签及空分组。名称单独存在时不附空单位。数字 0、布尔否、明确的「无」均保留。
- 词典定义一般槽位。名称、原料、原方份数及 start_s、water_add_g、water_total_g 等时间轴结构字段直接入模，避免重复存储。每个步骤的序号从 1 连续递增。原料用 param_key 引用同一笔文档参数时禁止再填独立用量和单位。
- notes 仅存公开制作说明，品尝记录写入 recipe_preferences。来源只在整份正文上记录，绝不为单个参数新增来源。检索确认时由服务端根据实际调用重建来源，未收录的临时候选不进入配方表。
- 形式校验分三层。JSON Schema 处理类型、长度和必需键，Python 模型检查跨字段和跨页约束，业务层结合当前词典、版本和授权复核。SQLite 保护关键关系，不能单独承担完整的 JSON 业务校验。

## 3. 事务约定

**建库**　每个连接启用外键。M0 的 initialize_empty 只接受空库，拒绝已存在的表或未知修订。建表、写入默认设置、初始化词典在同一事务完成。全新库的配方、历史、组合、设备和会话均为空。后续迁移先备份再在副本验证，旧原型库无直接升级路径。

**创建与修改**　在同一短写事务中插入配方和 V1。通过延迟外键解决当前版本与正文的相互引用。编辑先按 expected_version 检查当前版号，再比较规范化正文。内容相同直接返回原版号。有实质变化时带条件更新索引和版号、插入新版、裁剪超额历史。任一失败回滚。更新影响 0 行时区分不存在和过期冲突，避免以旧表单覆盖新内容。

**恢复与清理**　V3 恢复 V1 生成 V4，默认只保留 V2、V3、V4。若恢复内容与当前相同则不增版。单份或全库清理都先预览，确认标识绑定操作者、对象集合、版本集合、目标保留数及用途。降低自动上限用 change_limit，临时清理用 once。仅保留最新可执行一次，未来上限保持原设置。删除整份配方先检查组合引用和当前展示，处理引用并确认影响后方可执行。

**展示**　先在短读事务中取明确版本，事务外完成计算、绘图和文件校验。保存时重查所有引用与目标修订，复制已保存的原始 doc 字节，使用相同规范序列化以避免格式差异。登记批次前构造完整 Snapshot 校验页序、尺寸、起始页、可达性与清单。SQL 的 publishable 视图只用于切换前校验。日常读取直接通过 display_state 和 display_items 获取，避免裁剪历史后读不到原画面。切换时再次核对原活动批次，变更则回滚。

**文件**　长期数据分为 SQLite、必要展示产物和可丢弃缓存。缓存键至少包含副本、份数、页面、方向、语言、边距和渲染版本。按最近使用时间淘汰，单项超过上限即跳过。若按原版本无法重建完全相同的图片，保留已保存的产物并在重新渲染时签发新批次。清理缓存不能删除唯一的正式副本。

## 4. 计算口径

| 原则 | M0 样本中的处理 |
| --- | --- |
| 目标份数 ÷ 原方份数 | 用精确分数累计，最后转成十进制。未知原方份数时暂停倍乘，保留原文并列入待核对 |
| linear / prep_only | 两者可参与备料，prep_only 保留每次操作值。时间轴原文与步骤中的文字绝不自动改写 |
| fixed / manual | 固定量不进入累计。范围、缺量、未知单位和不可分割的小数件进入待核对列表 |
| 同类原料 | 按规范键、规格、预处理和单位分组。L 转 ml、kg 转 g。重量与体积分别列出，未匹配名称不合并 |
| 热水累计 | 只有前序完整且数值唯一才推导另一列，缺失或冲突时停止推导。冰量由单独的备料项计算 |
| 预制组件 | 默认按成品计。展开组件时的依赖图检查、循环引用保护、排除重复计算由 M2 完成 |

M0 标准样本用明确的无用量冰块原料表示未知冰量，不从自由文本推断数量。正式表单还需在录入时引导用户确认原料别名、参数类型和单位。时间冲突、格式化精度、粉水比口径、复杂组件与整页排版仍需后续业务规则。
