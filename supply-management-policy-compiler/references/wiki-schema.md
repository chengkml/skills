# Wiki 页面 Schema（slug / page_type / folder / source_refs 规范）

## 页面类型与 slug 规则（双标识体系，2026-08-13 用户确认）

**双标识**：存储 slug 用英文全拼（ASCII，存 wiki_pages.slug），展示 title 用中文，页面基本信息表加"业务标识"行（中文完整路径）。生成工具 `scripts/slugger.py`。

| 页面 | page_type | 存储 slug 格式（英文全拼） | 展示 title（中文，**不带类型前缀**） | 业务标识行（中文） |
|---|---|---|---|---|
| 摘要 | `summary` | `<制度全拼>-<版本代码>-summary` | `<制度名> <版本>` | `<制度名> / <版本> / 摘要` |
| 业务本体 | `entity` | `<制度全拼>-<版本代码>-entity-b-c<章>t<条>-<实体名全拼>` | `<实体名>` | `<制度名> / <版本> / 业务实体 / <章> / <实体名>` |
| 规则本体 | `entity` | `<制度全拼>-<版本代码>-entity-r-<ro编号><规则名全拼>` | `<规则名>（RO-<编号>）` | `<制度名> / <版本> / 规则实体 / RO-<编号> / <规则名>` |
| 长句原文 | `entity` | `<制度全拼>-<版本代码>-ls-c<章>t<条>-<序号>` | `<句首 ~40 字>` | `<制度名> / <版本> / 长句原文 / <章> / <条> / 第<序号>句` |
| 高频关键词 | `concept` | `<制度全拼>-<版本代码>-kw-<词全拼>` | `<词>` | `<制度名> / <版本> / 高频关键词 / <词>` |

> **title 不带类型前缀（2026-08-13 用户要求）**：类型信息只在 slug（存储层英文代码）和页面内"业务标识"行（中文）体现，页面文件名保持自然名称（实体名/句首/词名/制度名+版本）。

> **每页展示中文业务标识（2026-08-13 用户要求）**：所有 wiki 页面（摘要/实体/规则/长句/关键词）在**标题行下方**插入醒目中文 slug 行：`📌 **业务标识**：<制度名> / <版本> / <类型中文> / [<章节>] / [<条款>] / [<主题>]`。长句用 `第<序号>句`，规则用 `RO-<编号>`，关键词用词名。用 `slugger.display_id()` 生成。

编码规则：
- **制度全拼**：家族核心名（去"中国移动通信集团上海有限公司"）转全拼无空格（`集中采购需求管理办法` → `jizhongcaigouxuqiuguanlibanfa`）
- **版本代码**：版本标识点转 `-`（`B1 18` → `B1-18`、`A2 24.9` → `A2-24-9`、`V2.0` → `V2-0`、`2025` → `2025`）
- **章节/条款**：`c<两位>`/`t<两位>`（中文数字转阿拉伯，`第二章` → `c02`、`第五条` → `t05`）
- **主题全拼**：实体名/关键词/规则名转全拼（`规模需求` → `guimoxuqiu`）
- **长句序号**：同条款内 `01` 起递增

唯一性保证：实体=章节+类别内唯一（跨类别同名加类别后缀）；规则=RO 编号全局唯一；长句=同条款内序号递增；版本=版本代码区分同制度多版本。
同 slug 已存在时 update 而非 create（幂等，见坑 3 的 create_if_missing）。

## folder_id 归属

- 摘要页 → **版本目录 id**（与三子目录同级，category_path 长度=2）
- 基础实体页 → 基础实体目录 id（category_path 长度=3）
- 长句页 → 长句原文目录 id
- 关键词页 → 高频关键词目录 id

## source_refs

- 统一 `source_refs=[kid]`（文件 knowledge_id）
- **create_wiki_page 传 source_refs 可能不生效**（2026-08-12 实测 12 条全 null）→ 建页后必须核验：
  - 用 MCP `wiki_read_page` 读回页面，检查 `source_refs` 字段是否含 kid
  - 缺失的用 `update_wiki_page`（**带 content+folder_id+source_refs**）补写，再读回确认
- 关键词页（concept）可省略 source_refs，以链接聚合为主

## wiki_path / category_path / depth

| 场景 | 行为 |
|---|---|
| MCP `move_wiki_page` / `create_wiki_page` 后 | 自动正确（实测），无需处理 |
| 出现 `wiki_path=slug`、`category_path=[]`、`depth=0` 异常 | 用 `move_wiki_page` 重移一次，MCP 自动修正路径字段 |

规范值：
- category_path = ["<文件名>", "<版本>", "<子目录名>"]（摘要页 = ["<文件名>", "<版本>"]）
- wiki_path = `<文件名>/<版本>/<子目录名>/<slug>`，depth=3（摘要页 depth=2）
- 异常特征：`wiki_path = slug`、`category_path=[]`、`depth=0` → 需要修复

## 关键参数

- MCP 工具：create_wiki_page / update_wiki_page / move_wiki_page / delete_wiki_page / wiki_rebuild_links / list_wiki_pages / list_wiki_folders / wiki_read_page
- update_wiki_page **必须显式带 folder_id**（不带会把页面清回根目录）
- list_wiki_pages 分页参数：page, page_size=100；返回 `pages` 数组
- list_wiki_folders 返回 `folders` 数组，含 id/parent_id/name/page_count；递归遍历核对目录树
