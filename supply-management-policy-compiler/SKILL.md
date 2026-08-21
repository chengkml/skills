---
name: supply-management-policy-compiler
description: "Use when building wiki knowledge for a single WeKnora file."
---

# WeKnora 单文件 Wiki 知识构建（供管制度）

**页面标识：双标识体系**——存储 slug 用 ASCII（**md5 前缀 + 版本/类型/章节代码**，2026-08-19 起去 pypinyin 拼音依赖：家族/主题用 `md5(...)[:10]`，工具 `scripts/slugger.py`），展示 title 用中文（**不带类型前缀**：`主题（制度 版本 章节）`）。**实体页（基础/规则）不带 `📌 **业务标识**` 行**——实体是库级共用概念，无单文档标识（2026-08-16 用户指令，来源信息在基本信息表"来源制度"多行体现）。长句/关键词/摘要页按各自模板格式（详见 `templates/`）。

对供管知识库中**单个文件**构建/更新 wiki 知识：输入文件名 → 确保文件目录 → 拉取切片 → 血缘+家族解析 → 提取版本标识 → 确保家族根目录及版本级目录（版本目录+通知/附件/辅助文档目录，带序号前缀；版本目录下三子目录）（基础实体/长句原文/高频关键词；基础实体下含业务本体 9 类 + 规则本体 12 类类别子目录，2026-08-19 用户指令；通知/附件目录只建长句/关键词子目录）→ **摘要（目录建好后第一个生成，基于切片+血缘）** + 跨文档关系血缘互链 → 长句原文 → **基础实体（基于长句抽取，构建长句↔实体关系）** → 高频关键词 → 双向引用。

详细规则见 `references/`（版本判断/目录结构/抽取规则/schema/验证），页面格式见 `templates/`，可执行脚本见 `scripts/`。与 `weknora-wiki-organize`（批量重构）互补。

## 环境

- **WeKnora MCP 工具**: 本技能依赖 WeKnora MCP 工具（`mcp__weknora__*`）。安装技能时需同步安装 WeKnora MCP 工具，智能体即可直接调用，无需任何额外配置。
- **知识库**: 调用 `mcp__weknora__list_knowledge_bases` 获取可用知识库列表，选择目标知识库的 `kb_id`。
- **辅助脚本**: `scripts/` 下的脚本用于分词、提取等纯数据处理任务。
- **分词**: `uv run --with jieba python script.py`（依赖 uv 管理 python；python3 不在 PATH 的环境用 `python`）
  - **jieba 安装回退（2026-08-19 实测）**：无 uv 的机器（`uv: command not found`）或 pip 默认源/清华源拉不到 jieba（`No matching distribution found`）时，用阿里云镜像直接装：`pip3 install jieba -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com`。**不要反复重试默认源**（实测子任务在重试上耗掉 ~10 分钟迭代预算）；装好后 `python3 -c "import jieba"` 验证。装 jieba 这类小依赖应在主会话先完成再派发子任务（见「子任务派发模板」节）。
- **LLM 调用统一入口**: `weknora_rpc.llm_call(messages)`（2026-08-19 新增）。自动处理 403/429 退避重试（最多 5 次）、检测 finish_reason=length 截断。详情见 `scripts/weknora_rpc.py` 的 `llm_call()` 函数文档。
- **JSON 截断修复**: `weknora_rpc.ensure_full_json(text)` 尝试修复 LLM 输出中被截断的 JSON 数组（补全最后一个完整对象 + 闭合方括号）。

## 标准流程

### 0. 初始化
智能体直接使用  WeKnora MCP 工具（`mcp__weknora__*` 操作 wiki，其他 MCP 工具操作知识库文档），无需手动初始化连接。

### 1. 输入文件名 → 找文件
`list_documents`（返回 `data` 数组）按 `file_name` 精确/包含匹配，取 `doc.id` = knowledge_id（kid），记 `doc.title`/`doc.description`（description 是已有 AI 摘要可参考）。找不到则报错列相近名。**同名文件（多版本）会命中多个 doc**——逐个处理，版本归属由步骤 3 血缘家族解析决定（不只靠文件名）。

### 2. 获取切片数据
`list_chunks`（kid, 分页 page_size=100）拉全，按 chunk_index 排序拼全文存 JSON。清洗噪音：markdown 锚点 `[...](#_Toc...)`、纯页码行。
**正文/切片缺失（chunks=0）→ 直接报错跳过**（见坑 0），严禁自行恢复。

> ⚠️ 注意：MCP 工具 `mcp__weknora__list_chunks` 存在后端 URL bug（调用了 `/api/v1/chunks/{knowledge_id}` 而非正确的 `/api/v1/knowledge-bases/{kb_id}/documents/{doc_id}/chunks`），直接调用会返回 404。**必须使用 `weknora_rpc.list_chunks(kid)` 替代**。该封装已正确处理 URL 构造。

### 3. 血缘 + 版本家族解析
执行 `scripts/build_relations.py <target_kid>`（依赖 `references/relations.md`）：
1. **明确引用匹配**：全文《XXX》→ 库内文档匹配（主体一致性：集团版不配上海版；核心词双向包含）
2. **关系类型**：supersedes（废止条款/同名旧版）> based_on（依据/制定）> specializes（正文引用）
3. **血缘推导**：基于关系有向图 BFS，**最多 5 层**，visited 防循环；血缘节点**必须是文档摘要**（[[summary/xxx|文件名]]，无摘要的先补建）
4. **版本家族归并注意**：`list_documents` 返回的 `file_name` 可能带路径前缀（如 `"新建文件夹/A1 24 ...docx"`），`family_core()` 必须先用 `clean_path()` 去除该前缀再提取核心名。详见 `references/folder-structure.md`。
5. **版本家族归并（关键新增）**：把同制度的多个版本归入**一个家族**：
   - 家族核心名 = 去掉 编号前缀（A1 19/A2 24.9/附件1：）、年份/版次（18年/V2.0）、扩展名 后的制度名（如：采购决策管理细则、采购管理办法、集中采购执行管理细则）
   - supersedes 链上的文档（A 废止 B → 同家族）；核心名一致的文档（含 修订说明/通知 附件类）→ 同家族
   - 输出：**家族名（=家族根目录名，不带版本号）/ 本文件版本号（血缘推出版本名，如 2015版/2018版/2024.9版/2025版）/ 家族内其他版本文档清单**
6. 库内无对应文档的明确引用保留文本说明（"本办法明确引用，但知识库内暂无对应文档"）

### 4. 重建前清空残留（P1 起改为**分离式清空**）
**任何重建/更新前，先清理该文件关联的旧页面**，避免新旧规范 slug 并存、重复混乱。**P1 起不能再按目录全删**（实体是跨文档共享的，全删会误删其他文档的公共实体）：
- 用 `scripts/clear_file_pages.py`（或手动逻辑）：`list_wiki_pages` 全库拉取，筛 `source_refs 含 kid` 的页面，逐页判断：
  - **专属页**（folder_ids 只有本文件目录 且 source_refs 只有本 kid）→ `delete_wiki_page`（软删，重建时重建）
  - **共享页**（挂到其他文档目录 或 来源含其他 kid）→ `update_wiki_page` **只移除本文件关联**：folder_ids -= [本文件目录]、source_refs -= [本kid]（folder_ids 剩 1 个时主目录自动为剩余那个）；**不删除页面**
- 清空后验证：该文件专属页=0，共享实体页仍存在且 folder_ids 不含本文件目录
- 目录结构（家族根目录/版本级目录（版本/通知/附件/辅助文档）/子目录）**保留**，只删/摘页面
- **保护业务本体/规则本体子目录**：重建/清空过程中，**禁止删除** `基础实体/业务本体` 及其下 9 个类别子目录、`基础实体/规则本体` 及其下 12 个类别子目录；即使它们被误判为"专属页"，也只软删页面而不删除目录。这些目录是跨文档实体归一的根，删除会导致全库实体页丢失归属。
- **保护业务本体/规则本体子目录**：重建/清空过程中，**禁止删除** `基础实体/业务本体` 及其下 9 个类别子目录、`基础实体/规则本体` 及其下 12 个类别子目录；即使它们被误判为"专属页"，也只软删页面而不删除目录。这些目录是跨文档实体归一的根，删除会导致全库实体页丢失归属。

### 5. 确保家族根目录存在（家族核心名，不带版本号）
根目录 `list_wiki_folders`（parent_id=""）找 `name == 家族名`（步骤 3 输出）；不存在则 `create_wiki_folder`（同名 409，先查后建）。目录核对用 MCP 递归遍历（parent_id 逐层展开），不要只信单次返回。目录命名与创建顺序见 `references/folder-structure.md`。

### 6. 确保版本级目录（版本目录/通知/附件/辅助文档，带序号前缀）+ 子目录
**版本级目录名带序号前缀 `N-`（2026-08-19 用户指令）**：家族根目录直接子级按"版本先后 + 关联关系"编号，如 `1-2024版`、`2-2024版通知-45号`、`3-2025版`、`4-修订说明`。完整规则见 `references/folder-structure.md`（编号规则节）。版本目录名 = **文件名自带版本标识 + "版"（原样使用，不推断成年份）**：`B1 18` → `B1 18版`、`A2 24.9` → `A2 24.9版`、`（V2.0）` → `V2.0版`；无版本标识的文件才看废止关系/文号年份/血缘定位（如 `采购实施管理办法` → `2025版`）。完整规则见 `references/versioning.md`：
- **文件是制度正文** → 版本目录（如 `1-2024版`）：
  - **已存在（含存量无序号目录）** → 跳过创建（存量目录不重命名，2026-08-19 用户指令），直接进 7 从零重建
  - **不存在** → 建 `<序号>-<版本名>` 目录 + `基础实体`/`长句原文`/`高频关键词` 子目录；`基础实体` 下再建 `业务本体`/`规则本体` 两个子目录，**业务本体下再细分 9 个类别子目录、规则本体下再细分 12 个类别子目录（带固定序号前缀，2026-08-19 用户指令）**：
    - 业务本体 9 类：`1-制度对象`/`2-采购业务对象`/`3-采购方式`/`4-组织角色`/`5-参与角色`/`6-采购成果`/`7-业务事件`/`8-资源对象`/`9-制度概念`
    - 规则本体 12 类：`1-定义规则`/`2-条件规则`/`3-约束规则`/`4-职责规则`/`5-审批规则`/`6-流程规则`/`7-引用规则`/`8-例外规则`/`9-决策规则`/`10-时间规则`/`11-金钱规则`/`12-版本规则`
- **文件是通知/附件（2026-08-19 起）** → 通知/附件目录（如 `2-2024版通知-45号`），**紧跟所关联版本目录之后**：
  - 通知目录：`<序号>-<版本名>通知[-文号后缀]`（同版本多通知加文号，如 `2-V2.0版通知-45号`、`3-V2.0版通知-55号`）
  - 附件目录：`<序号>-<版本名>附件[-附件名]`（如 `4-V2.0版附件-采购方案决策应包含的内容`）
  - 子目录：**只建 `长句原文`/`高频关键词`**（不建 `基础实体`——通知/附件不参与实体体系）
- **文件是辅助文档（修订说明/清单，无版本号）** → 辅助文档目录（如 `6-修订说明`），归家族根目录下、排最后；**只放摘要页，无子目录**
保存 name→folder_id 映射 JSON（见 folder-structure.md）。
> 注：版本目录已存在 → 直接进 7 从零重建（摘要先生成，再血缘互链、长句、实体）。

### 7. 摘要生成（目录建好后第一个生成，2026-08-19 用户指令）——制度文档卡片
基于**原始切片全文 + 步骤 3 血缘结果**（血缘树 + 与其他制度的关系；不依赖实体提取）生成**制度文档卡片**式 markdown 摘要 → 建 summary 页：
- page_type=`summary`，slug=`summary/<md5(kid)完整32位>`（2026-08-19 规范，不用拼音业务 slug），title=`<制度名> <版本>`（2026-08-18 用户要求不带【摘要】前缀）
- folder_id=**版本目录 id**（不是子目录！）；**通知/附件/辅助文档的摘要放其各自的版本级目录**（`<序号>-<版本名>通知` / `<序号>-<版本名>附件` / `<序号>-<辅助文档名>`）
- source_refs=[kid]，建后核验（见坑 2）。**核验内容完整性**：用 `wiki_read_page` 读回页面，确认 `content` 字段非空且包含预期节标题（如"## 基本信息"），避免 update 操作误清空内容（见坑 1/31）。
- 卡片结构：一句话定位 → 基本信息表（制度类型/领域/适用范围/归口部门/状态/替代废止）→ 制度定位 → 重点内容概览 → 与其他制度的关系（**标明家族内版本关系 supersedes**）→ 制度血缘（**含家族内版本演进链**）→ 可回答问题（2026-08-19 用户指令：移除关联 Wiki、原文依据节）

模板见 `templates/summary-page.md`。

### 8. 制度血缘双向链接（家族内版本互链 + 关联文档互链）
基于步骤 3 血缘树，在**摘要生成后**补链（摘要须先建好）：
- **家族内版本互链**：目标摘要 ↔ 家族内其他版本摘要互链（supersedes 关系：本版本替代 X 版 / 被 Y 版替代），反向加 `**关联文档**`
- **关联文档互链**：目标摘要 ↔ 血缘树中其他关联文档摘要互链
- rebuild_links
（注：步骤 3 解析血缘、步骤 7 生成摘要、本步骤只做互链；互链也可在步骤 12 统一执行）

### 9. 拆分长句原文（先于实体提取，2026-08-19 用户指令）
**2026-08-19 起 v2（LLM 语义拆分）**：输入 = 文章切片 + 关联切片上下文 + 文档摘要 → LLM 按**逻辑自包含最小单元**拆分 → LLM 依据单元内容生成**摘要标题**（15 字内，保留核心业务概念）。不再按句末标点硬切，不再句首截断标题。**长句先拆分建页，实体抽取（步骤 10）基于长句列表进行，并据此构建长句↔实体关系**：
- 用法：`python extract_long_sentences_v2.py <chunks.json> -o candidates.json --summary-slug <summary页slug> [--window 1200 --overlap 200 --max-tokens 4000 --model flash]`
  - 摘要输入优先 `--summary-file <本地摘要.md>`；其次 `--summary-slug`（psql 直连本机 WeKnora-postgres 读 summary 页，失败回退 weknora_rpc；MCP 网关后端 REST 指向容器内 app:8080 时本机经网关读页面会 404，走 psql）
  - 输出 candidates.json：`[{text, title, md5_text, len, keep:true}]`，text=原文逐字（经原文包含校验，防 LLM 改写/编造），title=LLM 摘要标题
  - 内置机制：窗口切分带后文重叠上下文（跨窗口句子不截断）；LLM 输出被 max_tokens 截断（finish_reason=length）时自动对半切递归重试并丢弃残句；norm 去重；噪音兜底过滤（复用 v1 规则）
- 建页：每句一页，page_type=`original_sentence`，slug=`longsentence/<md5(kid)[:10]>-<md5(text)[:8]>`（2026-08-19 规范，无 pypinyin 依赖），title=**LLM 摘要标题**（2026-08-18 用户要求不带前缀），folder_id=长句原文目录 id。
- **建页后产出长句清单 JSON 供步骤 10 实体抽取使用**：`ls_all.json` = `[{text, title, md5_slug, source_refs:[kid]}]`（含真实 slug，实体页"原文关联"直接引用）
- v1（`extract_long_sentences.py`，标点硬切 + --auto-filter + LLM 判 keep）保留为备选/对照；`gen_long_sentences_llm.py` 为早期打样脚本，已被 v2 取代
- 规则+脚本：`references/extraction-rules.md`、`scripts/extract_long_sentences_v2.py`（v1: `scripts/extract_long_sentences.py`）

### 10. 提取基础实体（双本体：业务本体 + 规则本体）——基于长句抽取 + 构建长句↔实体关系（2026-08-19 用户指令）
**输入是步骤 9 已拆分建页的长句列表**（`ls_all.json`，不再是原始切片全文），每实体一页。**实体是库级公共概念，跨文档合并**。

**推荐使用 `scripts/extract_entities_single.py`**（2026-08-19 新增，单文件构建专用）：
- 用法：`python extract_entities_single.py --ls-file <ls_all.json> --cat-ids <cat_ids.json> --kid <kid> --kb <kb_id> --source-file <文件名> -o <entity_slug_map.json> --model flash`
- 自动分三次 LLM 调用（业务本体、规则本体、关联关系），自动建页
- 自动跳过已存在的实体页（按 slug 匹配）

**⚠️ 跨文档实体合并（关键步骤！）**：
每次构建完一个文档后，或在批量构建多个文档后，必须运行合并脚本清除同名实体：

```bash
cd scripts && python3 merge_duplicate_entities.py --kb <kb_id>
```

该脚本会：
1. 扫描全库实体页，按 title 分组
2. 对同名实体组：
   - 读取**所有页面的完整内容**（包括关联实体表、关键规则表、原文关联）
   - 合并 source_refs 和 folder_ids（去重）
   - 合并关联实体表（按实体 slug 去重）
   - 合并关键规则表（按规则名去重）
   - 合并原文关联（按 slug 去重）
   - 更新主页内容
   - 软删重复页

先用 `--dry-run` 预览再执行：

```bash
python3 merge_duplicate_entities.py --kb 349f7223-... --dry-run
```

**注意**：合并后的实体页中，**关联实体表**、**关键规则表**、**原文关联**是来自所有文档的合集，`source_refs` 和 `folder_ids` 也是合并的。实体页在多个家族目录下均可访问。**基本信息表"来源制度"字段按文档名去重**（同名多版本文件只列一次，如最新版+2024版同文件名的《集中采购执行管理细则.doc》只列一次；脚本已自动处理，无需手改）。

**抽取时记录每个实体命中的长句（按实体名在长句列表中匹配），实体页"原文关联"节链接命中的长句（`[[longsentence/xxx|标题]]`，取前 3 条；长句页不反向链实体——与关键词规则一致）**：
- **业务本体**（9 类，稳定、不含规则）：制度对象/采购业务对象/采购方式/组织角色/参与角色/采购成果/业务事件/资源对象/制度概念 → slug=`entity-b-<md5(本体类别|canonical)[:10]>`（**全局稳定，不含文档名**，见 scripts/slugger.py::entity_slug）
- **规则本体**（12 类，2026-08-17 用户定义：RO-001 定义/RO-002 条件/RO-003 约束/RO-004 职责/RO-005 审批/RO-006 流程/RO-007 引用/RO-008 例外/RO-009 决策/RO-010 时间/RO-011 金钱/RO-012 版本，替代原 20 类；制度对业务对象的约束）→ **单条规则卡（一条规则一页，不设规则专题卡聚合模式）**，slug=`entity-r-ro<编号>-<md5(canonical)[:10]>`
- **规范名 canonical**：`slugger.canonicalize(name)`（去空白/剥括号注释"需求部门（采购）"→"需求部门"/NFKC 全角半角/词尾中文数字归一"实体一"→"实体1"/去书名号标点；**不转词首词中数字**——"三重一大""一次性"保留）
- **复用优先（关键新增）**：建页前查实体注册表 `scripts/entity_registry.py`（全量拉新规范 slug 页面，canonical 确定性编码在 slug 的 md5 前缀，**不依赖 page_metadata**——MCP 网关不转发该字段）：
  - canonical 命中 → **合并模式**（update 现有页，不 create）：folder_ids += 本文件本体子目录（业务本体或规则本体）、source_refs += 本 kid、内容追加"来源制度补充"；**主目录 folder_id 保持先建者**
  - 未命中 → **P2 同义词兜底**（`scripts/synonyms.json`：别名→主名，如 财务部→财务部门、采购物流部→采购部门、应答供应商→供应商；判定原则：纯表述差异/同部门不同名/全称缩写才合并，对立概念/不同制度/规则明细不同**不合并**——见文件内 not_synonyms 存档）→ 主名 slug 再查 → 命中合并 / 未命中新建
  - 未命中 → 新建（folder_ids=[本文件目录]），登记注册表缓存
- **关联实体=26 类关系三元组（2026-08-17 用户规则）**：不再选单个 rel 固定 governs——每个业务实体可有多条关系，06_entities.json business 元组第 6 位为 rels 列表 `[(客体,谓词,说明,来源),...]`，渲染为"关联实体"表多行（`| 关联实体 | 关系类型(中文) | 关系说明 | 来源 |`，2026-08-18 移除关系ID列）。26 类谓词（is_a/has_child/has_component/hasRule/based_on/references/governs/excludes/redirects_to/before/after/depends_on/triggers/convert_to/similar_to/differs_from/opposite_of/supersedes/overrides/explains/manages/reviews/supervises/evidence_for/violates/specializes）中文映射与原文句式判定表见 references/extraction-rules.md。存量产物含关系ID列的条目由迁移脚本清理。
- **摘要卡实体链接**：链接用 `entity_slug(本体, canonicalize(实体名))` 生成（与实体页 slug 一致），用于实体卡末尾追加的反向链接
- folder_id=本体类别子目录 id，按实体类型映射到对应类别子目录（**带固定序号前缀，2026-08-19 用户指令**）：
  - 业务本体 9 类 → `业务本体/<序号>-<类别名>/`：`1-制度对象`/`2-采购业务对象`/`3-采购方式`/`4-组织角色`/`5-参与角色`/`6-采购成果`/`7-业务事件`/`8-资源对象`/`9-制度概念`（如 采购方式类实体 → `业务本体/3-采购方式/`）
  - 规则本体 12 类 → `规则本体/<序号>-<类别名>/`：`1-定义规则`/`2-条件规则`/`3-约束规则`/`4-职责规则`/`5-审批规则`/`6-流程规则`/`7-引用规则`/`8-例外规则`/`9-决策规则`/`10-时间规则`/`11-金钱规则`/`12-版本规则`（如 约束规则类 → `规则本体/3-约束规则/`）
  - 类别名取实体的本体类型（LLM 抽取输出的类别字段，经 CAT_NORM 归一）；业务本体每类 1~10 个，规则本体每类至少 1 条；去重
- **实体页模板**（2026-08-16 用户要求，2026-08-18 严格执行）：
  - **创建实体页时必须严格按下方内联模板生成完整内容**，**禁止**简化为仅标题+类型+定义
  - **entity-b 必须包含6个节**：标题 + 本体类型定位 + `## 基本信息`（表）+ `## 关键规则`（表）+ `## 关联实体`（4列表，2026-08-18 移除关系ID列）+ `## 原文关联`（长句链接）+ `## 可回答问题`（2026-08-18 移除涉及文档、本体位置节；2026-08-19 移除制度血缘，来源信息由基本信息表"来源制度"承载）
  - **entity-r 必须包含 6 个节**（单条规则卡，一条规则一页）：标题 + 规则类别定位 + `## 基本信息`（表，含约束对象链接）+ `## 规则结构`（结构化字段：主体/条件/触发/动作/值/阈值/时限/审批）+ `## 原文关联`（长句链接）+ `## 可回答问题`（**不设"关联实体"节、不设"原文依据"节**）
  - **规则卡不设"关联实体"节**（2026-08-17 用户确认，全库 108 卡已验证）
  - **实体页（基础/规则）不插入 `📌 **业务标识**` 行**——实体是库级共用概念，无单文档业务标识（2026-08-16 用户指令；来源信息在基本信息表"来源制度"多行体现）
  - **基本信息表不含"本体类型"行、不含"业务标识"行**
  - **原文关联匹配**：用实体名在**步骤 9 的长句清单 `ls_all.json`** 中匹配（text 含实体名即命中），直接引用建页时的真实长句 slug（`[[longsentence/xxx|标题]]`），取前3条（用 `[[slug|title]]` 格式链接，不要塞整个 JSON 对象）
  - **原文关联按来源文档分组（2026-08-20 用户要求）**：**所有实体页**（业务 entity-b + 规则 entity-r，跨文档共用和单文档都要）的"原文关联"节必须**按来源文档分组**，每组加 `**《文档原始文件名》**` 粗体标题，让用户分清每条长句属于哪个文档。每条长句的所属文档通过长句页 `source_refs` 判断（slug 前缀→kid 映射）。建页时若长句来自多文档（合并实体），分多组；单文档实体也加标题。存量改造用 `scripts/group_entity_source.py`（全库批量）。
  - **原文关联必须覆盖所有共享文档（2026-08-20 用户要求）**：跨文档合并实体（source_refs > 1）的原文关联**必须包含每个共享文档的长句**——早期 `extract_entities_single.py` 建页时按"每条取前3条"逻辑可能漏掉后置文档的长句（实测 98 跨文档实体中 65 个缺失部分文档）。建页时必须对**每个 source_refs 文档**各匹配长句并分组，不得只取一个文档。存量补齐用 `scripts/backfill_entity_ls.py`（对实体每个 source_refs 文档匹配长句，缺失则补全）。
  - **原文关联为空的情况（2026-08-20 核实）**：部分实体"原文关联"为空（或 `- （待补充）`）是**合理空置**——它们是 LLM 从多个长句间接提炼的抽象概念/角色/对象（如"采购需求单位总经理""采购资金""非标采购申请"），来源文档的长句原文**没有以它们为独立主题的章节**，无法也无需强行配链接。判定标准：用实体名（或核心词）在来源文档长句的 title/content 中匹配，**确无可匹配长句**才允许为空。可用于 title/content/core 匹配补齐的存量脚本：`scripts/backfill_empty_ls.py`（title 精确 / prefix 前缀 / core 包含，三档可靠性递减）。
  - **来源制度一律用原始文件名**（如《A1 24 中国移动通信集团上海有限公司采购管理办法.docx》），保持 file_name 原样（含编号前缀与扩展名），不得简写

  - 模板与内容规范见 `templates/entity-page.md`、`references/extraction-rules.md`。

- **实体 slug 字典**：Step 10 建完所有实体页后，**必须收集全部已建实体页的真实 slug 到一个字典**，供后续步骤（11 关键词"原文出现位置"、12 双向引用）引用：
  ```python
  # 伪代码：建完实体页后收集 slug 字典
  entity_slug_map = {}  # canonical名 → 真实slug
  for page in built_entity_pages:
      entity_slug_map[page['title']] = page['slug']  # 如 "供应链管理部" → "entity-b-9425a0b970"
  ```
  - **后续所有步骤引用实体 slug 时必须查此字典**，**禁止自行计算 hash 拼接 slug**（坑 33）
  - 字典应包含本文件新建的实体 + 跨文档合并已存在的实体（registry lookup 命中的也要收录）
  - 实体卡末尾追加反向链接、关键词页引用实体、长句页关联实体等，全部从 `entity_slug_map` 取 slug

### 11. 提取高频关键词（jieba）
分词 → 过滤 → 频次≥2 Top 15 → 每词一页：page_type=`concept`，slug=`keyword/<版本标识>-<关键词>`（如 `keyword/A1-24-采购需求`，2026-08-18 用户要求中文关键词+版本标识，不含章节号），title=`<词>`（2026-08-18 用户要求不带前缀），folder_id=高频关键词目录 id。规则+脚本：`references/extraction-rules.md`、`scripts/extract_keywords.py`。
- **排除业务本体和规则本体实体名（2026-08-18 用户要求）**：高频关键词不得与已提取的业务本体实体（entity-b）或规则本体实体（entity-r）同名——这些实体已有独立知识卡片页，重复建关键词页会造成内容冗余。具体操作：
  1. jieba 分词后先生成频次表
  2. 加载 Step 10 已提取的全部业务本体+规则本体实体的 `canonical` 名（从 `06_entities.json` 或库内现有 `entity-b/`、`entity-r/` 页面 title 读取）
  3. 从频次表中删除与实体名完全匹配的词（canonical 精确匹配，不做子串包含）
  4. 再取 Top 15 填充剩余名额（若排除后不足 15 个则取实际数量）
  - 示例：若"采购需求""采购实施""采购方案"已是 entity-b 实体，则不建 `keyword/采购需求` 页
- **关键词页引用实体 slug 必须查 Step 10 的 `entity_slug_map` 字典（2026-08-18 新增）**：关键词页"原文出现位置"中若需链到实体（如"采购订单"命中了某实体），slug 必须从 `entity_slug_map[实体名]` 取真实值，**禁止用关键词名自行计算 hash 拼接实体 slug**（坑 33：两端各自算 hash 会不一致）。

### 12. 双向引用 + rebuild
- **摘要 ↔ 全部基础实体**：实体卡末尾追加 `**所属文档**：[[summary/<md5(kid)>|文档摘要]]` 反向链接（实体→摘要单向；摘要**不**设关联 Wiki 节列出实体、不**与长句/关键词双向关联**）
- **摘要 ↔ 关联文档摘要**（步骤 3/8 血缘）：目标摘要 ↔ 家族内版本 + 各关联文档摘要互链，反向加 `**关联文档**`
- 长句页追加相关关键词链接（单向，长句↔关键词不需要双向），关键词页追加被引用长句列表
- **长句之间不建链接**（2026-08-17 用户明确）：长句是独立原文记录，彼此之间无需互链
- **链接自检（2026-08-18 新增，写前强制）**：在调用 `create_wiki_page` / `update_wiki_page` 写入页面前，对每个 page 的 content 做一次正则扫描，检查所有 `[[slug|text]]` 链接的 slug 部分是否合法：
  ```python
  import re
  links = re.findall(r'\[\[([^\]|\\]+)(?:\|([^\]]*))?\]\]', content)
  # 检查每个 link target slug：
  #   1. 不含反斜杠 \（坑 32：\\| 会导致 WeKnora 解析断裂）
  #   2. 在已建页面 slug 集合 / entity_slug_map 中存在
  #   3. 长句页/摘要页 slug 按实际建页结果匹配，不用 hash 猜算
  invalid = [(slug, text) for slug, text in links if '\\' in slug or slug not in known_slugs]
  if invalid:
      # 立即修复：用 entity_slug_map 修正错配 slug，去除反斜杠
      for bad_slug, text in invalid:
          correct = entity_slug_map.get(text) or lookup_by_title(text)
          content = content.replace(bad_slug, correct)
  ```
  - **禁止带 broken_link 写入库**——在写入前发现并修复，不等 wiki_lint 事后报错
  - 已知 slug 集合 = 本轮已建页面 slug + `entity_slug_map` + 库内已有页面 slug（可从 `list_wiki_pages` 预拉）
  - **批量更新优化**：发现多个页面有相同 broken_link 问题时，一次性读取全部有问题页面 → 本地批量替换 → 批量写回，减少 API 调用次数
- `wiki_rebuild_links` 重建链接索引。更新页面**必须显式带 folder_id + source_refs**（见坑 1）。
- **关键规则填充（2026-08-16 用户明确）**：实体页关键规则表重建时生成空表头，重建完成后依次运行：`rebuild_key_rules.py`（业务实体关键规则=规则实体本体链接）、`link_rule_detail_objects.py`（规则明细对象列链接到业务实体）、`rebuild_rule_backlinks.py`（按规则明细重建规则实体关联实体行，使用真实规则内容/来源）、`clean_rule_placeholders.py`（清理历史占位行）。
  - **新模板适配（2026-08-19 新增）**：`rebuild_key_rules.py` 解析旧版 `## 规则明细` 表，与 2026-08-19 新模板 `## 规则结构`（结构化字段）不匹配。新模板下直接用 **`scripts/fill_entity_placeholders.py`**：
    ```
    python fill_entity_placeholders.py <kid> --kb <kb_id> \
        --summary-slug summary/<md5(kid)> --summary-title <文档摘要标题>
    ```
    功能：① entity-b 页「关键规则」表由规则实体「约束对象」反向推导填充（规则类型列=规则卡链接）；② entity-b 页「关联实体」表移除规则实体行与占位符行（规则关系已由关键规则表承载，坑 27；业务实体间 26 类关系需 LLM 抽取，脚本不自动编造），标题丢失时自动补回；③ 全部实体页追加 `**所属文档**` 反向链接；④ 幂等，update 时带 status/page_type（坑 1 补充）。2026-08-19 供管新 KB 实测：45 业务实体页一次跑通。

### 13. 实体页格式强制检查（2026-08-18 新增）
创建实体页后必须验证**完整模板格式**（坑 28）：
- **entity-b 必须包含6个节**：`# 标题` + `**本体类型**　定位` + `## 基本信息`（表）+ `## 关键规则`（表）+ `## 关联实体`（4列表，2026-08-18 移除关系ID列）+ `## 原文关联`（长句链接）+ `## 可回答问题`（2026-08-19 移除制度血缘）（3条）
- **entity-r 必须包含 6 个节**（单条规则卡）：`# 标题` + `**规则类别**　定位` + `## 基本信息`（表，含约束对象链接）+ `## 规则结构`（结构化字段）+ `## 原文关联`（长句链接）+ `## 可回答问题`（3条）
- **禁止**用简化格式（`# 名称` + `**定义**: xxx` + `---`），必须先读 `templates/entity-page.md` 再创建
- **原文关联匹配规则**：用实体名在长句页 content/title 中搜索匹配，取前3条
- **验证方法**：逐页 `wiki_read_page` 检查 content 是否包含所有必需节名

### 13.5 隐性关联发现与摘要回填（2026-08-20 新增）

**位置**：**流程末尾**（Step 13 实体/关键词完成后、Step 14 验证前）。**必须等实体抽取+跨文档合并全部完成后**才能做——隐性关系依赖跨文档共用实体的 `source_refs`，实体未合并完时无法判定共享。

**原理**：跨文档合并实体（`source_refs` > 1）的共享情况，能反推文档间隐性关联（非原文明文引用）。

**步骤**：
```bash
# 1. 挖掘全库隐性关联（只依赖业务实体，排除泛化高频实体，阈值≥2）
python3 scripts/mine_hidden_relations.py --kb <kb_id> -o /tmp/hidden_relations.json [--threshold 2]

# 2. 逐实体 LLM 对比，生成关系类型+关系说明
python3 scripts/describe_hidden_relations.py --kb <kb_id> --rels /tmp/hidden_relations.json \
    -o /tmp/hidden_described.json --max-tokens 20000

# 3. 回填摘要（给每个有隐性关联的文档摘要追加"隐性关联制度"独立章节）
#    （回填逻辑：插入到"## 制度血缘"之前，已存在则先去除再重插）
```

**挖掘算法**（`mine_hidden_relations.py`）：
1. **只依赖业务实体**（`entity-b-`），排除规则实体（`entity-r-`）；读取跨文档业务实体 `source_refs`（>1 个来源）
2. 排除泛化高频实体（`BROAD_ENTITIES` 白名单）
3. 只保留共享 2~12 个文档的业务实体（区分度合适）
4. 对每对文档统计共享的"独特业务实体"数
5. **保留所有文档对（含同族版本与跨族）**——`same_family` 字段标注
6. 输出按 源文档→关联文档→共享业务实体列表 组织

**逐实体对比**（`describe_hidden_relations.py`）：
1. 对每个共享业务实体，从两文档各自的**长句原文**提取该实体相关片段（`extract_snippets`）
2. LLM 对比生成 2 个字段：
   - **rel_type（关系类型）**：互补/差异/衔接/细则细化/关联/包含/冲突 等定性
   - **description（关系说明）**：一句话，说明文档A规定…、文档B规定…、二者关系
3. 双向对称：A→B 与 B→A 复用，不重复 LLM

**摘要页变更**：新增「**## 经实体关联推断的隐性关联制度**」独立章节，位置在「与其他制度的关系」之后、「制度血缘」之前。**表格 5 列**：关联制度（双链）、关系性质（跨族/同族）、共享业务实体（逐实体一行，**用 `[[entity-b-xxx|实体名]]` 双向链接到实体卡片**）、关系类型、关系说明。标注"本关联由跨文档共享业务实体的合并情况推断，非原文明文引用；逐实体为两文档的差异对比"。

**摘要初版流程不变**：Step 7 先生成摘要（只含显性"与其他制度的关系"），Step 13.5 后再 `update_wiki_page` 回填隐性关联节——**不**在摘要初版阶段生成（此时实体未完成，无共享数据）。

**模板**：`templates/summary-page.md` 已含该节。

### 14. 验证
按 `references/verification.md` 逐项核对（目录/页面分布/wiki_path/链接），全部通过 MCP 工具完成（list_wiki_folders 递归遍历、list_wiki_pages 分页、wiki_read_page 读回字段）。
- **写后验证**：所有页面建完 + `wiki_rebuild_links` 之后，**必须执行 `wiki_lint` 扫描全库健康状况**：
  1. `wiki_lint` → 检查报告（errors / warnings / suggestions / health_score）
  2. **error 级问题必须当轮修复**——不留到下一轮：
     - `broken_link`：先 `wiki_auto_fix` 修格式问题（如 `\|` 反斜杠），剩 slug 错配的逐页 read → 替换正确 slug → update（用 `entity_slug_map` 修正）
     - `missing_cross_ref`（info 级建议）：文本提到了实体名但没写 wikilink——靠自动化工具补太依赖精准匹配，**可忽略**，不在当轮处理
  3. 修复后再 `wiki_rebuild_links` + `wiki_lint` 验证 **errors = 0**
  4. **orphan_page 是预期行为，无需单独处理**（坑 34）：长句原文页、无关联的关键词页、无关联规则卡本身就是孤立内容切片，in_links 为空属正常
  5. 记录最终 health_score，在总结中汇报

## 坑与教训

0. **`build_relations.py` 在鉴权失败时不要无限重试（2026-08-18 实测）**：当 `weknora_rpc.py` 读取配置后仍返回 `401 Unauthorized` 时，说明当前环境下脚本无法通过 MCP 鉴权，继续重试同一脚本无意义。此时应**立即切换为 MCP 工具直连路径**：用 `mcp_weknora_list_chunks` 拉取切片、用 `mcp_weknora_list_wiki_folders` 读取目录树、用 `mcp_weknora_list_wiki_pages` 读取现有页面，基于这些返回结果继续重建流程，不阻塞任务。

1. **update_wiki_page 不传 folder_id 会把页面清回根目录**（曾致 288 长句+461 关键词掉出目录）。**不传 source_refs 也会清空 source_refs**（2026-08-12 重建实测：150 条长句追加关键词链接后 source_refs 全丢）。更新必带 folder_id + source_refs（从当前页面读回原值再带上）。**不传 status/page_type 也会被清空（2026-08-19 实测）**：批量 update 实体页后 `status` 从 `published` 变 `''`、`wiki_path` 前缀（如 `entity/`）丢失。批量更新脚本应回读原值带上，或 update 后抽验 read_page 核对 status/page_type。
2. **create_wiki_page 传 source_refs 可能不生效**（2026-08-12 实测 12 条长句页 source_refs 全 null）。建后用 update_wiki_page 补写，并通过 MCP `wiki_read_page` 读回页面核验 `source_refs` 字段包含 kid。**长句页追加关键词链接（步骤 12）后必须再核验一次 source_refs**（update 会清空未显式传入的字段）。
3. **create_wiki_page 报 500 = 数据库唯一约束冲突（根因确认 2026-08-13）**：`wiki_pages` 表 `idx_wiki_pages_kb_slug` 唯一索引（kb_id+slug），INSERT 遇已存在 slug → SQLSTATE 23505 → 后端错误地返回 HTTP 500（应返 409）。**500 意味着 slug 已存在、页面实际已创建**（首次 create 成功但响应丢失/超时后重试触发 23505，或该 slug 本就在库）。f01~f11 累计 200+ 次 500 全部如此，从未真正失败（唯一约束即幂等保护）。**处理规则：**
   - create 返回 500 → 立即 `wiki_read_page(slug)` 验证，存在即成功，**不要重试**（重试只会浪费 2s×N 退避）
   - **更优（推荐）：create 前先 `wiki_read_page` 查 slug，存在即跳过**（幂等建页，从源头消除 23505，减少无效请求）
   - 后端修复方向：23505 应映射 409 Conflict + 清晰错误消息（WeKnora 第三方代码，改部署会被覆盖，不主动改）
4. **清空页面后目录在 MCP 列表中"消失"属正常（2026-08-13 实测）**：目录 page_count=0 时 `list_wiki_folders` 不返回该目录（含其子目录），但 DB 记录完整存在。重建时**用已知 folder_id 直接建页**（建第一页后目录即恢复可见），或从 DB 查目录树；**不要误判为孤儿目录、不要 create 同名目录（必 409）、不要急着 DB 硬删**。
5. **旧构建的"摘要"子目录需 DB 硬删**：旧规范把摘要页放在独立"摘要"子目录，新规范摘要放**版本目录同级**。重建前查 DB `wiki_folders`（parent_id=版本目录 id 且 name='摘要'）→ `DELETE`（MCP `delete_wiki_folder` 对残留目录报 500 删不掉）。同理清理该子目录下的软删摘要页（`wiki_pages` WHERE folder_id=...）。
6. **build_relations.py 明确引用可能匹配到目标文档自身**（同名引用，2026-08-13 f03/f04 实测）：find_doc_by_ref 需排除 `kid == target_kid`（脚本已修，见 scripts/build_relations.py）。
7. create_wiki_page 建的页面 wiki_path=slug、category_path=[]、depth=0 —— 目录树不对时可用 `move_wiki_page` 重移一次（MCP 会自动修正路径字段）。
8. MCP 响应是 Python repr（单引号），`ast.literal_eval` 解析，直接 json.loads 报错。
9. **list_wiki_folders 可能漏子目录** —— 判断存在性/删除前用 MCP 递归遍历（parent_id 逐层展开）交叉核对目录清单；删除目录 deepest-first。空目录（page_count=0）不返回属正常（见坑 4）。
10. 同名目录创建 409 → 同名文件只建一个目录；409 也提示"目录实际存在但 MCP 不显示"，先从 DB 查真实 id。
11. 批量循环加重试（3 次退避）；每步检查 isError+success；网络不稳时 HTTP 失败后重试，失败页面记 slug 补跑。**500 除外**——按坑 3 处理（read_page 验证，不重试）。
12. 版本目录已存在仍执行 7-14（从零重建）；同 slug 页面 update 而非 create。
13. AI 摘要管线自动建的"主题分类目录"非目标结构，页面归位后 deepest-first 删除。
14. **大文件（15KB+，长句 250+，实体 70+）单文件建页耗时长**（f03/f05 实测约 30 分钟，主要损耗在 500 重试退避）。用坑 3 的 read_page 验证策略可降至 10 分钟以内。

15. **`create_wiki_page(folder_id=X)` 返回 500 的根因可能是目录被软删（2026-08-18 供管新 KB 实测）**...：日志 `wiki_page.go:499 record not found SELECT * FROM wiki_folders WHERE id = '...' AND deleted_at IS NULL → rows:0`，后端返回 `unknown folder`。**常见原因**：旧操作通过 DB 直连 `UPDATE wiki_folders SET deleted_at = now()` 软删了目录（非 `DELETE`），API 查询时加了 `deleted_at IS NULL` 过滤导致找不到。**处理规则**：
   - `create` / `update` / `move` 带 `folder_id` 均返回 `unknown folder` 500
   - 确认方式：查 WeKnora 日志 `docker logs WeKnora-app --tail 50 2>&1 | grep "unknown folder"`
   - **修复方式**：SSH 进宿主机，通过 DB 恢复目录或重建：`docker exec WeKnora-postgres psql -U weknora -d weknora -c "UPDATE wiki_folders SET deleted_at = NULL WHERE id = '<folder_id>';"`（恢复软删）或 `DELETE FROM wiki_folders WHERE id = '<folder_id>' AND deleted_at IS NOT NULL;`（硬删后重建同名目录）
   - **避免方式**：删除目录统一用 MCP `delete_wiki_folder`（走正常 API）或 DB 硬删 `DELETE`，**不要用 `SET deleted_at = now()` 软删**
   - **不带 folder_id 创建页面不受影响**（成功创建但页面无目录归属，需后续修复）

16. **`list_wiki_pages(folder_id=X)` 过滤失效**：MCP 网关的分页查询可能忽略 `folder_id` 参数，返回全库页面。验证目录归属只能用 `wiki_read_page(slug)` 看 `folder_id` 字段，或用 DB 查询确认。


15a. **reparent 目录（家族归并）后必须同步更新 `wiki_folders.path` 列（2026-08-13 全量重建实测，A1 24 反复错位的根因）**：`wiki_folders` 表有 `path` 列缓存目录完整路径（如 `A1 24 中国移动通信集团上海有限公司采购管理办法.docx/A1 24版`）。用 `update_wiki_folder` 只改 `parent_id` 时 **path 列不自动更新**，MCP `create_wiki_page` 建页时读 path 列生成页面 `category_path`，导致**页面建到旧根路径**（出现"新规范 slug 页面挂在旧根目录下"的假性重复，A1 24 曾出现 362 页错位 + 273 页重复）。**处理规则：**
   - 家族归并（A 目录移到 B 根下）后，DB 直接 `UPDATE wiki_folders SET path='<B路径>/<版本名>' WHERE id=...`（版本目录及四子目录+本体子目录都要改：`path` = 父 path + '/' + name）
   - 已错位页面的 `wiki_pages.category_path` 也需 DB 批量 UPDATE（jsonb 数组替换 `->>0` 旧根名）；或删掉旧路径页面后用正确 path 重建（更干净）
   - 验证：reparent 后 `SELECT id,name,parent_id,path FROM wiki_folders` 确认 parent_id 与 path 一致

16a. **pdf/doc 双格式（同文号同版本）合并到一个家族目录（2026-08-13 实测）**：同一文件上传了 .pdf 和 .doc 两个 doc（如 45号/55号/89号通知、72号通知），内容相同。重建时**只建一个版本目录**，pdf/doc 的页面都建到同一目录：slug 相同的页面由 create_if_missing 幂等跳过（先建的胜出），slug 不同的（长句序号/关键词/实体名差异）共存；两格式页面 source_refs 可合并（都带上）。旧结构"每格式一个根目录"需归并：页面建到主目录后，另一格式旧根目录的页面删除（或 DB 改 category_path）。

17. **实体名含 `/` 的 slug 属正常（2026-08-13）**：如 `...-entity-b-c02-一级/二级集中采购非标产品`（实体名"一级/二级集中采购非标产品"含斜杠）。检测"旧规范 slug"时**不能只看是否含 `/`**，要看前缀是否以 `entity/`、`longsentence/`、`keyword/`、`summary/` 开头（旧规范 md5 式 slug 特征）。

18. **P1 实体归一化三坑（2026-08-15 实测）**：
   - **MCP 网关不转发 `page_metadata`**：update_wiki_page 传 page_metadata 被忽略（读回仍 null），且未传的 title/content 会被清空（同坑 1）。→ canonical 判定**编码进 slug 的 md5 前缀**（entity_slug），registry 从 slug 反推，绝不依赖 metadata
   - **`wiki_read_page` 不返回 `folder_ids`**（只返回 source_refs/folder_id 等）：验证多目录挂载必须用 `list_wiki_pages`（返回完整 folder_ids 数组），不能 read_page
   - **合并 update 必须传完整 folder_ids + source_refs**（坑 1 强化）：合并模式传 `folder_id=folder_ids[0]`（主目录保持先建者）+ 完整数组；漏传即清空
   - **空目录 list_wiki_folders 不显示**（坑 4 强化）：同名目录 create 409 后 DB 查 id 兜底（测试目录清理也走 DB）

19. **canonicalize 中文数字归一仅词尾（2026-08-15）**：只转换**词尾整段**中文数字（"实体一"→"实体1"、"十二"→"12"）；**不转词首/词中**（"三重一大""一次性"的"三""一"是语义）。大写数字（壹贰叁）先转小写再归一。"采购方式"vs"采购形式"不同 canonical → 交给 P2 LLM 同义判定。

20. **同义词判定原则（P2，2026-08-15，实测 292 候选对筛出 22 真同义）**：Jaccard ≥0.5 的候选对里混着大量**假同义**——对立概念（一级/二级集中采购需求、集中/非集中、无源/有源）、不同制度（采购实施管理办法 vs 采购管理办法）、规则卡带制度限定词（采购需求金额条件 vs 采购决策金额条件，规则明细不同）。**只合并**：纯表述差异（需求归口管理部门=采购需求归口管理部门）、同部门不同名（财务部=财务部门、采购物流部=采购部门）、全称缩写（三重一大决策=三重一大）。同义词表在 `scripts/synonyms.json`（别名→主名），lookup 先精确再同义；not_synonyms 存档防误判。干跑实测：P1 收敛 471→315（66.9%），P2 再收敛 315→296（62.8%），175 次跨文件合并。

21. **同义词别名页 create 404（全量重建实测，2026-08-15）**：别名实体（如采购物流部、应答供应商）在 P4 已并入主名页并软删，但旧抽取产物里仍有它们 → rebuild_pages 用别名 slug create 时 404（slug 已被软删占用）。**处理**：这是正确行为（别名无需重建），核对主名页 source_refs 已含该文件来源；缺失则手动 update 补合并。

22. **全量重建必须用完整 kid UUID**：source_refs 存完整 UUID，`kid in refs` 匹配必须完整 UUID（前 8 位匹配不到 → 页面数误报 0）。历史清单/参数表见 `references/history/batch-rebuild-params-20260815.md`（示例参数，非通用配置）。

23. **uv run 偶发 Windows trampoline 错误**（`Failed to update Windows PE resources`）→ 直接重试即可（不影响已建页面，rebuild_pages 幂等）。其他平台（macOS/Linux）无此问题。

24. **无产物文件抽取流程**（小额零星/集中采购细则/框架协议 2026-08-15 实测）：拉切片 → 按句末标点切分 → LLM 判定 keep → 双本体实体抽取 → 关键词。剔除目录行、章节标题混排、重复行和断句碎片；同家族同制度多版本可复用实体产物，长句按去空白标点后的文本匹配继承 keep。

25. **实体关联必须双向链接，且合并为一个"关联实体"表**：关联实体和反向关联不分开，全部进入 `## 关联实体` 的四列表（关联实体/关系类型/关系说明/来源，2026-08-18 移除关系ID列）。正向行保留真实关系类型（26 类中文谓词）、说明和来源；反向行复用来源实体正向行的真实关系说明和精确来源，禁止使用“实体关系”“-”等占位符。**表格解析不能直接 `split('|')`**，因为 `[[slug|名称]]` 含有内部竖线；更新页面必须带全字段。关系类型中文映射见 rebuild_pages.py::PREDICATE_CN。

26. **同名不同本体的实体必须合并**：同一概念可能被抽取为不同本体，造成 md5 slug 分裂。`entity_registry.py lookup v2` 以 canonical 优先，跨本体候选选 folder_ids 最多者；存量用 `merge_same_name.py` 合并并写 aliases；用 `find_same_name_dups.py` 复查。

27. **实体“关键规则”由规则实体驱动，规则类型列就是规则本体（单条规则卡模式）**：
    - 关键规则表固定为 `| 规则类型 | 内容 | 来源 |`，规则类型列使用 `[[entity-r-roXXX|规则名]]`，不另加“关联规则”列。
    - 扫描规则实体的“规则结构”字段，筛选约束对象 canonical == 本实体名；同一规则实体的多条规则合并为一行，内容用顿号连接，来源去重。
    - 规则实体的"约束对象”列必须链接到 `[[entity-b-xxx|对象名]]`。**规则卡不设"关联实体"节（2026-08-17 用户确认，全库 108 卡已验证）**——约束对象列已链接业务实体，业务实体→规则的正向链接由业务实体页"关键规则"节承载，双向语义不丢。存量规则卡已批量移除该节（remove 脚本模式见 weknora-kb references/batch-rebuild.md）。
    - 重建完成后依次运行 `rebuild_key_rules.py`、`link_rule_biz.py`、`link_rule_detail_objects.py`。

28. **实体页格式必须完整遵循模板（2026-08-18 供管新 KB 实测）**：Agent 创建实体页时容易简化为仅"标题+类型+定义"，遗漏模板要求的多数节。
    - **根因**：Step 10 未强制要求先读 `templates/entity-page.md`，Agent 凭记忆生成内容导致格式不完整。
    - **实测缺失率**：entity-b 缺失 基本信息表/制度血缘/原文关联/可回答问题 各 36/36（100%）；entity-r 缺失 基本信息/规则结构/原文关联/可回答问题 各 12/12（100%）。
    - **修复措施**（已写入 Step 10 和 Step 13）：
      - 创建实体页前**必须先读取** `templates/entity-page.md`
      - entity-b 必须包含 6 个节（标题/本体类型定位/基本信息表/关键规则表/关联实体表/原文关联/可回答问题）
      - entity-r 必须包含 6 个节（标题/规则类别定位/基本信息表/规则结构/原文关联/可回答问题）
      - 原文关联链接用 `[[slug|title]]` 格式，**禁止**将整个页面对象（JSON repr）塞入 wikilink 语法
      - 建页后逐页 `wiki_read_page` 检查 content 是否包含所有必需节名

29. **entity-b 关联实体自引用（2026-08-18 供管新 KB 实测）**：构建关联实体表时，反向关系（`obj == name`）错误地把实体自身加入关联列表。
    - **根因**：错误写法 `rels = [(obj,rel,desc,rid) for (sub,rel,obj,desc,rid) in all_relations if sub==name or (obj==name and sub!=name)]` — 当 `obj==name` 时 `(obj, ...)` 就是自身。
    - **正确写法**：
      ```python
      rels = []
      for (sub, rel, obj, desc, rid) in all_relations:
          if sub == name:
              rels.append((obj, rel, desc, rid))       # 正向：关联到 obj
          elif obj == name and sub != name:
              rels.append((sub, f'被{rel}', desc, rid)) # 反向：关联到 sub（不是 obj！）
      ```
    - **核心原则**：反向关系中**关联到对方**（sub），不是关联到自己（obj）。关系类型加"被"前缀表示方向。



30. **folder_id 必须用完整 UUID，不能截断（2026-08-18 供管新 KB 实测）**：MCP `list_wiki_folders` 返回的 `folder_id` 可能显示为截断形式（如 `ec28337a-48a`），但数据库存储的是完整 UUID（如 `ec28337a-48aa-4edf-8d92-f8600ddd3266`）。使用截断 ID 调用 `create_wiki_page` 会返回 `unknown folder` 500 错误。
    - **根因**：代码中 `ENTITY_DIR = 'ec28337a-48a'`（截断），导致 API 找不到文件夹。
    - **正确做法**：从 `list_wiki_folders` 返回结果中使用**完整的 `f['id']`**，不要截断。
    - **日志特征**：`wiki_page.go:499 record not found SELECT * FROM "wiki_folders" WHERE id = '截断ID'` → rows:0
    - **修复**：所有代码中的 folder_id 常量必须用完整 UUID，不能硬编码截断版。
## 相关
- `weknora-topic-knowledge`：跨制度主题聚合（主题/金额、主题/审批等），含生效/废止状态核验 + 版本差异/矛盾点凸显 + 知识推导过程——做"主题"类知识页用本技能
- `weknora-wiki-organize`：批量重构/全库抽取（同源 rpc 封装）；本技能只走 MCP，不依赖其数据库脚本
- `weknora-kb`：模型绑定、解析状态、REST API
- 中间数据默认存工作目录（当前执行目录）：*_chunks.json / *_folder_ids.json / link_map.json


31. **更新标题时必须保留完整 content（2026-08-18 供管新 KB 实测）**：在使用 `update_wiki_page` 更新页面标题时，必须传递**完整当前内容**（从 `wiki_read_page` 读取），不能用 `[:10] + "..."` 这样的截断写法——否则会覆盖页面原有内容。
    - **根因**：代码 `content: p.get('content','')[:10] + "..."` 只保留前10字符并加 `...`，导致所有页面内容被截断。
    - **修复方式**：先读 `wiki_read_page(slug)` 获取完整 content，再用完整内容 + 新标题调用 `update_wiki_page`。
    - **影响范围**：本次实测 318 个页面（253 长句 + 15 关键词 + 1 摘要 + 49 其他）全部内容被截断。
    - **避免方式**：`update_wiki_page` 时永远不要截断 content；只改 title 时也要传完整 content。

32. **反斜杠 `\\` 导致 wiki 链接断裂（2026-08-18 实测）**：正则 `re.findall(r'\\[\\[([^\\]|\\\\]+)...')` 匹配 wikilink 时，如果 slug 中含反斜杠（如 `entity-b-xxx\\|名称`），WeKnora 解析器会把 `\\|` 当作转义竖线而非wikilink分隔符，导致链接断裂、`wiki_lint` 报 `broken_link`。**处理规则**：
    - Step 12 链接自检在写入前扫描所有 `[[...]]` 链接，发现含 `\\` 的 slug 立即修复（去掉反斜杠或替换正确 slug）
    - `wiki_auto_fix` 可自动修部分格式问题，但 slug 实质错配需手动用 `entity_slug_map` 查正
    - **禁止**在 content 中用反斜杠转义竖线——`[[slug|名称]]` 的竖线不需转义

33. **各步骤独立计算 hash 导致 slug 不一致（2026-08-18 新增）**：Step 10 建实体页时用 A 算法算 slug，Step 11/12 引用实体时如果独立计算 hash（B 算法），两端 slug 可能差一个字符（如 md5 输入差一个空格、canonicalize 顺序不同），导致链接失效。**处理规则**（已写入 Step 10 slug 字典约束）：
    - **单一 slug 来源**：Step 10 建完实体页后收集 `entity_slug_map = {title: slug}`，后续所有步骤查字典取 slug
    - **禁止**在 Step 11/12 中独立计算实体 hash 拼接 slug
    - 字典应包含本文件新建实体 + 跨文档合并已存在的实体

34. **orphan_page（无入链页面）属预期行为，无需修复（2026-08-18 新增）**：`wiki_lint` 报 `orphan_page` 是 info/warning 级，非 error。长句原文页、无关联的高频关键词页、无关联规则的独立规则卡本身就是孤立内容切片，in_links 为空属正常。**处理规则**：Step 14 写后验证只修 error 级（如 broken_link），orphan_page 不处理、不在总结中列为问题。

35. **规则实体原文关联匹配失败（2026-08-19 修复）**：`extract_entities_single.py` 的 `find_ls_slugs()` 仅用精确子串匹配原文。规则实体标题是 LLM 生成的摘要，与原文片段不完全一致导致匹配失败，entity-r 页原文关联出现 `（待补充）`。**修复**：增加两级降级匹配——① 标题精确匹配（规则标题=长句标题，LLM 双端一致）；② 核心关键词匹配（去掉"规则""原则"等通用后缀后查标题/原文包含）。同步修复 `fill_entity_placeholders.py` 后处理脚本，使其也能补全存量 entity-r 页的原文关联。
36. **norm() 正则字符类 `[—-]` 是 range 陷阱（2026-08-19 v2 实测）**：Python re 中 `[—-]` 被解析为范围 U+2014..U+002D（起止符是 — 和 -），该范围覆盖全部汉字 U+4E00..U+9FFF，导致 norm() 把整句汉字全部删空（len(nt)=0），所有句子被 auto_noise_reason 误判为"单字符/纯标点"丢弃（保留率曾暴跌至 7%）。**正确写法**：`[*#\s《》|—\-，。…]`（`-` 必须转义或放字符类末尾），并自测 `len(norm('采购办法'))>0`。教训：中文字符类里出现 `-` 连写时，永远先想 range 解析。

36. **LLM 输出被 max_tokens 截断的病征是句子停在半截（2026-08-19 v2 实测）**：`finish_reason=length` 时 JSON 尾部字符串被切断，json.loads 在截断点报错或解析出残缺 text；若直接用解析结果建页会生成残句页。**处理**：读取 `finish_reason`，遇 length 时丢弃该窗口输出、对半切窗口递归重试（`split_windows_recursive`），直到输出完整。校验侧再用"原文包含校验"（norm 后全文查找，首尾 5 字放宽）兜底，LLM 改写/编造的 text 一律丢弃——发现即查 prompt 或 max_tokens。

37. **v2 长句候选建页用 page_type=`original_sentence`（与 SKILL.md 规范一致），旧 batch_longsentences.py 曾写 `entity`（2026-08-19 修正）**：长句页 page_type 应为 original_sentence，不是 entity；`batch_longsentences.py` 已同步为 original_sentence，并支持 `--candidates-dir` 模式从 v2 候选（含 LLM 标题）建页。
> ⚠️ `batch_longsentences.py` 是 2026-08-15 全量重建批次的历史脚本，其 DOCS 列表中的 kid/family/version 均为硬编码，**仅适用于当时那批 32 文件的补建/重建场景**。新文件构建请使用 `extract_long_sentences_v2.py` 拆分 + 手动建页（或参考 Step 9 的建页逻辑）。

38. **切片缺失（chunks=0）时不可自行恢复（2026-08-18 实测）**：部分老式 .doc 解析 completed 但文本提取失败（chunks 表 0 行）。此时**禁止** SSH 进服务器找原文件、从 DB 导出 chunks、下载容器内文件反推正文——原文件由用户提供，等用户补传后再重建。在总结中如实记录"正文缺失跳过，待用户提供原文件"。

39. **deepseek-v4-flash 的 enable_thinking=False 不生效，reasoning tokens 会吃光小 max_tokens 预算（2026-08-20 实测）**：`extract_entities_single.py` 规则实体抽取时用 max_tokens=4096/8192，LLM 的 completion_tokens 全部被 reasoning 消耗（usage.reasoning_tokens=4095/4095），返回 `finish_reason=length` 且 **content 为空**（len=0），JSON 解析失败、规则实体为 0。业务实体 prompt 较短时能侥幸返回（推理少），规则实体 prompt 复杂必触发。**处理规则**：
   - `extract_entities_single.py` 的 `--max-tokens` 默认值已改为 **20000**（实测 20000 时返回正常，content 16KB，usage reasoning+output 合计 ~6700 tokens）
   - 判断特征：`⚠️ LLM 输出被截断 (finish_reason=length, 0 chars)` 或 usage.completion_tokens == max_tokens 且 content 为空
   - 若仍有问题，把 `ls_text` 每条长句截到 80 字（`item['text'][:80]`）再试
   - 不要在 llm_call 里依赖 enable_thinking 参数关闭思考——该参数对 deepseek-v4-flash 无效

40. **规则实体抽取单次大 prompt 会失败，必须分批（2026-08-20 实测）**：`extract_entities_single.py` 的 Step 2 规则抽取用全部长句拼一个 prompt，deepseek-v4-flash 常返回空/截断导致规则实体=0（即使 max_tokens=20000/40000 也偶发）。**处理规则**：用 `scripts/extract_rules_batch.py` 分批抽取——每批 20 条长句送 LLM（`--batch 20`），逐批累积后统一建页。实测：162 长句分 9 批全部成功（167 条规则），单次 100% 失败。`build_full.py` 已内置该逻辑（规则=0 时自动补抽）。

41. **长篇长句拆分偶发 LLM 失败（`Expecting value ... char 0`）属正常（2026-08-20 实测）**：`extract_long_sentences_v2.py` 遇到超长窗口（1800+ 字）时 LLM 偶发返回空导致 JSON 解析失败，脚本已内置对半切重试（`split_windows_recursive`），自动恢复后继续。**无需干预**：日志出现 `LLM失败: Expecting value` 是正常重试流程，不是错误退出。

42. **目录序号前缀自动编号（2026-08-20 新增）**：`build_full.py` 建版本级目录时自动取家族根下已有目录的最大序号+1（`1-现行版`/`2-2024版`/`3-...通知`），不需手动编号。跨家族多版本挂载（如 A2 24.9/A2 18年 挂到已有采购决策家族）用手动建目录脚本 + `build_existing_dir.py`（复用已建目录全套 id，不重建目录）。

## 流式批量构建（2026-08-20 新增，10+ 篇连续处理）

**场景**：一次性连续处理多篇未构建文档（制度正文 → 通知 → 附件/清单），后台逐篇跑，全程无需人工确认。

### 脚本体系（3 个新脚本，都在 `scripts/`）

| 脚本 | 用途 | 适用 |
|------|------|------|
| `build_full.py` | 完整构建：建目录+摘要+长句+关键词+实体+合并+重建 | **制度正文**（需实体体系） |
| `build_existing_dir.py` | 复用已建目录构建（不建目录，`--no-entities` 跳过实体） | **通知/附件** 或 多版本挂载到已有家族 |
| `extract_rules_batch.py` | 规则实体分批抽取（每批 20 句 LLM） | 规则实体为 0 时的补抽 |

### 用法

```bash
# 制度正文（新建家族）
python3 build_full.py <kid> <家族名> <版本名> <源文件名>

# 通知（挂已有家族，--no-entities 只建长句+关键词）
python3 build_existing_dir.py <kid> <长句目录id> <关键词目录id> <catids路径> <源文件名> --no-entities

# 规则补抽
python3 extract_rules_batch.py --ls-file <ls_all.json> --cat-ids <cat_ids.json> \
  --kid <kid> --kb <kb_id> --source-file <文件名> --max-tokens 20000
```

### 流程要点

1. **制度正文**：`build_full.py` 自动完成 建家族根→版本目录（序号自动编号）→三子目录→本体子目录→摘要→长句拆分（LLM v2）→长句建页→关键词（jieba）→实体抽取（含规则分批补抽）→跨文档合并→链接重建
2. **通知/附件**：只建摘要+长句+关键词（**不建实体**），进 `<序号>-<版本名>通知[-文号]` 目录，`--no-entities` 跳过实体
3. **多版本挂载已有家族**：先手动建版本子目录（`<序号>-<版本名>`，序号接家族现有最大）+ 三子目录 + 本体子目录，保存 catids JSON，再 `build_existing_dir.py` 构建内容
4. **摘要页**：`build_full.py` 不建摘要——需手动 `create_wiki_page`（slug=`summary/<md5(kid)>`，folder_id=版本目录），随后 `update_wiki_page` 补 `source_refs`
5. **每篇跑完**：`merge_duplicate_entities.py --kb <kb_id>` + `wiki_rebuild_links` 全库统一执行（合并脚本自身不重建链接）
6. **LLM 大文档保护**：实体抽取 max_tokens 用 20000；规则抽取走分批；长句拆分窗口 1800+ 重叠 300 自动重试

### 实测数据（2026-08-20，11 篇）

- 制度正文 5 篇：集中采购实施细则(16 切片)/采购实施管理办法(56)/B1 18 需求办法(27)/A2 24.9 决策细则(15)/A2 18年 决策细则(36)
- 通知 6 篇：55号/45号/89号/72号/29号/47号
- 每篇耗时：制度正文 15-40 分钟（LLM 调用为主），通知 2-5 分钟
- 坑：B1 18 首次用错误 kid 查切片返回 0 chunks 误判"切片缺失"——**kid 必须用 list_documents 返回的完整 UUID**，前 8 位可能匹配到别的文档

## 全量重建批次流程（P4 后续，2026-08-15 实测 15 文件）

**场景**：对知识库全部主制度文件用新规范（跨文档归一化）重建。辅助类文档（通知/修订说明/清单 xlsx/pdf）**无需实体重建**——它们只建摘要/表格页，不参与实体体系。**2026-08-19 起目录新规**：通知/附件也归到版本级目录（`<序号>-<版本名>通知[-文号]` 等，带序号前缀，见 folder-structure.md 编号规则节），辅助文档（修订说明/清单）建 `<序号>-<文件核心名>` 目录排家族级最后；存量目录不重命名。

### 批次编排（每批 2-3 文件，逐批汇报）
1. **确认参数**：DB 查 `wiki_folders`（path 含家族名）拿 版本/实体/长句/关键词 四目录 id；kid 用**完整 UUID**（source_refs 匹配必须完整 UUID，前 8 位匹配不到！）
2. **分离式清空**：`clear_file_pages(wr, KB, kid, ENTITY_DIR, dry_run=False, all_folders=[版本,实体,长句,关键词])`——**all_folders 必传**（修复版，否则长句页误判共享）
3. **重建**：`python3 rebuild_pages.py <workdir> <kid> <file_name> <family_cn> <version_cn> <version_dir> <entity_dir> <ls_dir> <kw_dir>`（后台跑，500-900s；slug 走 md5，无 pypinyin 依赖）
4. **互链**：`wiki_rebuild_links`；**验证**：新规范实体页数/多目录共享数/挂载分布

### 产物复用策略（省 LLM 抽取）
- **同家族同制度多版本**（A1-19/A1-24、框架2021/2024、决策细则多版）：实体（双本体）跨版本稳定 → 直接复制 `05_entities.json`；长句用文本匹配继承 keep（`norm()` 去空白标点后比对，命中率 ~80%，新增候选单独判定）
- **无产物文件**：走完整抽取：拉切片（`fetch_all_chunks`）→ 长句切分（按句末标点）→ LLM 判定 keep → 实体抽取（双本体，格式与 f0x 产物一致）→ 关键词（`uv run --with jieba`）

### 批次参数速查（15 文件，2026-08-15 已完成）
- 参数表见 `references/history/batch-rebuild-params-20260815.md`（历史 15 文件 kid/版本目录/实体/长句/关键词 id 全量；示例参数，非通用配置）

### 实测数据
- 15 文件重建 2394 页；全库新规范实体 346，多目录共享 143（41%），采购部门挂 11 目录
- 每文件耗时 500-900s（注册表全量拉取 + create_if_missing 幂等查询）



**目标**：同名/同义实体跨文档合并为公共实体页，多目录挂载（folder_ids）+ 多来源（source_refs）+ 双向链接，避免实体数量暴增。

**核心机制**：
- `slugger.py`：`canonicalize()`（规范名）+ `entity_slug()`（全局 slug `entity-b-<md5(本体|规范)[:10]>`，canonical 编码在 md5，不依赖 page_metadata）
- `entity_registry.py`：全量拉新规范 slug 页 → md5 前缀索引；lookup 精确 + synonyms 兜底
- `rebuild_pages.py`：复用优先（命中合并/未命中新建）
- `clear_file_pages.py`：分离式清空（专属删/共享摘关联）
- `synonyms.json`：22 对同义词（别名→主名）

**存量迁移（P4）实测结果**：
- 634 旧实体页 → 146 组 → 收敛为 315 主页，487 软删（含历史），441 aliases 补写
- 多目录共享实体 134 个（采购部门 15 目录、供应链管理部 8、财务部门 4）
- 备份：历史迁移备份（`/home/jenkins/backups/weknora_p4_20260815_213409.dump`，原环境路径，仅供参考）
- 主页选择：content 最长 > created_at 最早；同义词组并入主名主页
- **aliases 需 DB 直写**（MCP 网关不转发 aliases，同 page_metadata）：软删页 slug → 主页 aliases，用宿主机 python + psycopg2 连 WeKnora PG（原环境 127.0.0.1:5433；此步骤需 DB 访问权限，仅宿主机可用，一般流程走 MCP 不直连 DB）
- **DB 无 folder_ids 列**：多目录挂载的真值在 `wiki_page_folders` 关联表（MCP 返回的 folder_ids 是后端聚合的虚拟字段）

