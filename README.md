# 社区版画节双面校样服务

版师提交页序、纸型与版引用，核对预览后冻结纸单。印工凭冻结纸单手送正面，登记实体印件，翻纸并装盘。卡纸后用新装盘和当前辨记恢复续印。收件员凭双面实样与实际首执点收，版师按验收件号回查当时的实样和纸单。

## 运行

仅需 Python 3.11 标准库。从项目根目录运行。

```sh
python3 -B check_project.py
python3 -B station.py demo
python3 -B station.py serve ./workshop-data --proof-port 8071 --press-port 8072
```

`check_project.py` 由运行平台提供。源码导出后也可直接运行 `python3 -B -m unittest discover -s tests -t . -p 'test_*.py'`。演示读取 `sample.json`，独立开设两个环回服务并在临时目录完成签发、重装、待辨、补辨、续印和点收。`serve` 在指定目录存放 `proof.sqlite3`、`press.sqlite3` 和 `acceptance.sqlite3`。重开只补建结构，演示样例不会导入已有业务目录。

## 签发服务

| 方法与路径 | 请求 JSON | 结果 |
| --- | --- | --- |
| `POST /previews` | `manuscript`、`paper`、`turn`、`pages`、`backs` | 新 `revision_id` 和有序 `sheets` |
| `POST /freezes` | `revision_id` | `proof_id` 和已冻结纸单。同修订复领同一冻结件 |
| `GET /proofs/{proof_id}` | | 冻结纸单 |
| `GET /proofs/{proof_id}/front-plan` | | 供正面送印的冻结位置、原纸、正面和翻边 |
| `POST /proofs/{proof_id}/back-requirements` | `origins`，原纸名称数组 | `proof_id` 和该范围内的 `requirements` 映射 |

`sample.json` 中的 `draft` 可直接用于预览。`landscape` 和 `portrait` 均为两行两列。坐标以各印面阅读方向从零起算，横向 `short` 翻转将列 `c` 映射为 `1-c`，`long` 对行做同样的映射。纵向纸型只接受 `long`，翻转列。每张原纸填 `origin`、`slot` 和 `ref`，每个背版填 `slot` 与 `ref`。必需背版位置由翻边计算，必须恰好覆盖。输出 `sheets` 沿用 `pages` 次序，纸单位次为零起算的数组下标。版引用按精确字符串比较，两张原纸可以共用正面或背版。

## 印台与点收

| 方法与路径 | 请求 JSON | 结果 |
| --- | --- | --- |
| `POST /front-impressions` | `proof_id`、`batch`、`position`、`mark` | 带 `front_id` 的正面实压 |
| `GET /front-impressions/{front_id}` | | 正面实压、辨记和废张状态 |
| `POST /front-impressions/{front_id}/spoil` | `reason` | 装盘前标废，保留实压记录 |
| `POST /loads` | `proof_id`、`batch`、`mode`、`turn`、可选 `front_ids` | 当前 `load_id`、证据版本及由顶至底的相容顺序 |
| `GET /tray` | | 当前装盘和余盘解释 |
| `POST /observations` | `load_id`、`position`、`mark` | 记录辨记后更新的当前盘 |
| `POST /back-prints` | `proof_id`、`request` | `pending` 或 `printed` |
| `GET /receipts/{request}` | | 该原号的待辨或固定首执 |
| `GET /back-impressions` | | 按序列出的实际背面实压 |
| `POST /acceptances` | `proof_id`、`front_id`、`request`、`front`、`back`、`mark` | 带 `acceptance_id` 的固定验收件 |
| `GET /acceptances/{acceptance_id}` | | 签存时的实样、首执及冻结纸单 |

初装 `mode` 为 `whole-stack`，须列出同批、同校样且可装盘的正面实印件。每个冻结位置在一盘中至多有一个实印件。每次正面实印叠到顶层，所以先印 A 后印 B 时整叠翻纸后的出纸次序为 A、B，`front_ids` 的书写次序不影响初装结果。卡纸重装 `mode` 为 `reload`，只能重装当前余盘。省略 `front_ids` 时保留所有仍可能的余盘成员组合。提供名单时，它须与至少一种余盘解释的全体成员相符。整盘校验后才切换当前装盘。

装盘观察的 `position` 是从顶张起算的深度。`mark` 为带 `code` 或 `front` 的对象，也可同时提供两项。普通实印、点收的 `mark` 则是辨记字符串。盘内有多个相容顺序时，续印以所有解释的顶张为准。可印时按每个解释各移走一张，剩余解释一起提交。首执包含实际版引用 `back`、印台实压 `sequence`、按冻结纸单次序给出的 `possible_origins`、可能的实体实压 `possible_fronts` 和用到的盘况。当前不能裁决则保留原号与解释，补证后可同参续办。已实压原号同参复领首执，其结果和实压序保持固定。

验收提交的 `front`、`back` 和 `mark` 是实样看到的值。正面实压和实际背面首执必须属于该校样，所报印件须与首执的可能出处相符。一个实体正面实压或一个背面实压只能用于一次点收。所有写入结果使用 JSON，输入无效返回 `400`，业务状态冲突返回 `409`，未找到返回 `404`。待辨是一种有效办理状态，返回 `200` 且没有实压序。签发服务暂时不可达时，依赖签发的业务调用返回 `503`。`batch`、`request` 和原纸名称使用 1 至 64 位字母、数字、点、短横线或下划线，首字符须为字母或数字。
