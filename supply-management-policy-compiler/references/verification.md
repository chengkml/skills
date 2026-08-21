# 验证清单（目标流程第 14 步）

构建完成后逐项核对，全部通过才算完成。**所有验证只走 MCP 工具**，不连数据库。

## 目录与页面分布

- [ ] 文件目录 / 版本目录 / 基础实体 / 长句原文 / 高频关键词 均在位
  - `list_wiki_folders` 递归遍历，核对每个目录的 name 与 id
- [ ] 摘要页 category_path = [文件名, 版本]（长度 2，与三子目录同级）
- [ ] 页面总数 = 摘要(1) + 业务本体 + 规则本体 + 长句 + 关键词，无丢失
- [ ] 基础实体目录页面 = 业务本体（slug 前缀 `entity-b-`）+ 规则本体（slug 前缀 `entity-r-`）
- [ ] 三子目录 page_count 与本地记录一致（list_wiki_folders 返回的 page_count 字段）

## 路径字段（wiki_read_page 读回）

- [ ] 无 `wiki_path = slug` 的页面（摘要/实体/长句/关键词页）
- [ ] category_path / depth 正确（叶子页 depth=3，摘要页 depth=2）
- [ ] 目录树不对的页面用 `move_wiki_page` 重移一次（MCP 自动修正路径）

## source_refs（wiki_read_page 读回 source_refs 字段）

- [ ] 全部长句/实体页 source_refs 含 kid
- [ ] 为空或丢失的已用 update_wiki_page（带 folder_id+source_refs）补写

## 链接（双向引用）

- [ ] 关键词页 `in_links` 非空（被引用生效）
- [ ] 长句页 `out_links` 含 `keyword/%`
- [ ] **实体 → 摘要单向**：每张实体卡 `in_links` 含摘要 slug（或 content 含 `**所属文档**：[[summary/...`）；摘要页不设关联 Wiki 节（不罗列实体）；长句/关键词页**不含**"所属文档"链接
- [ ] **摘要 ↔ 关联文档摘要双向**（血缘）：摘要页 out_links 含全部血缘关联文档 summary slug；每张关联文档摘要 in_links 含目标摘要 slug（或 content 含 `**关联文档**`）
- [ ] **血缘树规范**：节点均为 `[[summary/xxx|文件名]]`（无纯文本节点）；无重复文档名（同名去重）；无循环；层数 ≤ 5
- [ ] wiki_rebuild_links 已执行

## 去重

- [ ] 无重复 content 页面：用 `list_wiki_pages` 分页拉全目标目录树页面，本地按 content 分组统计重复
- [ ] 同名文件多份上传场景已处理（保留最早一条）

## 清理

- [ ] AI 摘要管线遗留的"主题分类目录"已删除（deepest-first，delete_wiki_folder）
- [ ] 无来源占位页已处理（wiki_read_page 读 source_refs 为空的根目录页）
- [ ] **旧构建的"摘要"子目录已 DB 硬删**（新规范摘要放版本目录同级；MCP delete_wiki_folder 对残留报 500，用 SQL `DELETE FROM wiki_folders WHERE name='摘要' AND parent_id=<版本目录id>` 及清理其下软删页面）

## 建页后的 500 误报处理（2026-08-13 批量重建 5 文件实测）

- [ ] **create_wiki_page 返回 500 时页面实际已创建**（f01~f05 累计 100+ 次 500 全部误报）
- [ ] 处理规则：create 500 → 立即 `wiki_read_page(slug)` 验证 → **存在即成功**，不重试（重试浪费 2s×N 退避）
- [ ] 只有 read_page 也确认不存在时才重试 create
- [ ] 大文件（长句 250+/实体 70+）单文件建页约 8~10 分钟（用上述规则后），勿因耗时误判卡死

## 实体页模板格式（2026-08-18 新增）

- [ ] **entity-b（业务实体）每页包含全部 6 个节**：逐页 `wiki_read_page`，检查 content 含 `## 基本信息`、`## 关键规则`、`## 关联实体`、`## 原文关联`、`## 可回答问题`
- [ ] **entity-r（规则实体）每页包含全部 6 个节**：逐页 `wiki_read_page`，检查 content 含 `## 基本信息`、`## 规则结构`、`## 原文关联`、`## 可回答问题`
- [ ] **entity-r 无 `## 关联实体` 节**（2026-08-17 规则卡不设关联实体）
- [ ] **entity-b 无自引用**：关联实体表中不应出现自身名称（如"阳光采购"引用"阳光采购"）
- [ ] **实体页无 `📌 **业务标识**` 行**（实体是库级共用概念）
- [ ] **摘要页 title 不含【摘要】前缀**（2026-08-18 用户要求）
- [ ] **长句页 title 不含【长句原文】前缀**（2026-08-18 用户要求）
- [ ] **关键词页 title 不含【高频关键词】前缀**（2026-08-18 用户要求）
- [ ] **高频关键词不与 entity-b/entity-r 同名**（2026-08-18 用户要求）：检查 keyword/ 页面 slug 中的词，确保不与 entity-b/ 和 entity-r/ 页面 title 完全相同
- [ ] **原文关联链接格式正确**：`[[longsentence/xxx|标题]]`，不是 JSON repr 或页面对象
- [ ] **关键规则表规则类型列为规则实体链接**：`[[entity-r-roXXX|规则名]]`
- [ ] **关联实体表为 5 列**：关联实体/关系类型/关系说明/来源/关系ID
- [ ] **基本信息表不含"本体类型"行、不含"业务标识"行**

## 验证用 MCP 工具清单

| 验证项 | 工具 |
|---|---|
| 目录树/子目录存在性/page_count | `list_wiki_folders`（递归遍历） |
| 页面分布/总数/重复 content | `list_wiki_pages`（分页 page_size=100，本地聚合） |
| 单页字段（wiki_path/category_path/depth/source_refs/in_links/out_links） | `wiki_read_page` |
| 路径修复 | `move_wiki_page`（重移自动修正） |
| 链接重建 | `wiki_rebuild_links` |
