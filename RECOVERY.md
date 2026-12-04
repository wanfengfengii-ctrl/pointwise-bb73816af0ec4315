# 试印批接回

试印只使用当前印台的一盘纸。启用时，盘序须已唯一确定，盘中每张纸须有不同的辨记，而且该批尚没有背面实压。启用后、首张背压前保存一次 `press.sqlite3` 到数据目录的 `recovery-backups/`。试印按原盘序逐张进行，余纸用完前不能改盘。停机期间可以用这份备份替换印台库一次。`proof.sqlite3`、`acceptance.sqlite3` 和压机库都保留。压机是独立设备，试印的实际背压由该设备执行。

试印批的受理原号、设备落压摘要、盘序、备份路径与接回状态保存在独立的 `recovery-ledger.json`（带文件锁），不依赖可被备份替换的印台库，因此备份回滚后接回对账与查号仍有依据。待核点收存放在 `acceptance.sqlite3` 的 `provisional_acceptances` 表，使用独立高位 ID 号段，不占用正式点收的实体或实压序；转正映射记录在 `provisional_id_mappings`。

## 办理入口

| 请求 | 参数 | 可见结果 |
| --- | --- | --- |
| `POST /recovery-batches` | `proof_id`、`batch`、`load_id` | 成功返回 `201`，含 `status: enabled`、`proof_id`、`batch`、`load_id`。当前盘或资格不匹配返回 `409` |
| `POST /recovery-batches/{batch}/recover` | 空 JSON 对象 `{}` | 已接回返回 `200` 和 `status: recovered`；仍有受理中原号未核实返回 `202` 和 `status: pending`。均返回按实压序排列的本批 `confirmed_sequences`，以及从顶到尾的 `remaining_front_ids`。办成后可以重申请同一接回，不能再消费纸。接回不触发压机 |
| `POST /back-prints`、`GET /receipts/{request}` | 沿用 README 的参数 | 试印已实压时返回原 `printed` 首执（HTTP `200`）。试印受理或设备结果待核时返回 `202`。查无原号且没有可核实压依据时可返回 `404`；备份回滚了本地登记但台账仍有受理记录时查号给 `202` 而不是 `404`。试印首执的 `sequence` 沿用印台实压的编号口径，包含本批之前的普通印次。接回未完成时不办理新的首压，已经成立的首执可以复领。陌生新原号返回 `202` 且不登记为受理原号。已成原号改参返回 `409` |
| `POST /acceptances`、`GET /acceptances/{acceptance_id}` | 沿用 README 的参数 | 试印实样证据齐全时，印台库在短时不可读写期间也可首次签收，返回 `202` 且 `status: provisional`。证据不足返回 `202` 且不占用实体或实压序，实见或出处矛盾、已签样张返回 `409`。待核件在接回核实后凭原受理号转为正式验收件并保留同一访问路径。成功签件仍保留实见、正面实印、背面首执和冻结纸单 |

### 启用资格（不满足均返回 `409`）

- `recovery_load_not_current`：`load_id` 不是当前装盘。
- `recovery_batch_mismatch`：当前盘的校样或批次与请求不符。
- `recovery_tray_order_uncertain`：盘序未唯一确定（仍有多种相容顺序）或盘已空。
- `recovery_duplicate_mark`：盘中纸张辨记不互异。
- `recovery_already_pressed`：该装盘已留下任何背面实压。
- `recovery_batch_active` / `recovery_batch_exists`：已有未接回完成的试印批，或重复启用同一批。

试印启用后装盘即锁定：`POST /loads` 与写当前盘的 `POST /observations` 一律返回 `409 recovery_tray_locked`，直到该批接回完成。印台库不可读写且不属于离线点收范围的请求返回 `503 station_storage_unavailable`。

字段校验、未知校样与普通批按 README 办理。查号不触发设备动作。仅受理且没有实压的请求得不到成功首执，恢复后可用原号同参继续办理。已实压的请求失答后，同号同参取回同一次实压及原出处，接回前后不能重压。旧验收件按验收件号复领原件。

## 模拟压机

用 `python3 -B press_device.py serve <设备库路径> --port <端口>` 启动压机。启动后标准输出中的 `device` 是设备地址。试印服务通过 `station.py serve` 的 `--device-url` 选项接入该地址（例如 `--device-url http://127.0.0.1:8073`）。压机只听环回地址，用单独的 SQLite 文件。独立验证压机用 `python3 -B press_device.py check`。

- `POST /presses` 接收 `token`、`mark`、`back` 三个字符串，分别为不透明设备令牌、纸上辨记和实际压用背版。首次执行返回 `201`，结果含这三项及独立递增的 `device_sequence`。同令牌和同值重投返回 `200` 和原结果，同令牌改值返回 `409`。
- `GET /presses` 返回 `presses`，按设备流水升序列出所有已成立的实际落压。设备流水是设备自己的编号，设备不解释业务原号、校样、印台实压序或验收资格。
- `POST /fault` 是演练控制入口，提交 `{"phase":"before"}` 或 `{"phase":"after"}`。该设置用于下一次格式正确的压机请求。若它使用新令牌，`before` 在落压前关连接，`after` 在实际记录已成立后关连接，两种都无 HTTP 回包。查询不消耗该设置。原令牌复领不再次落压。

## 三张纸的演练数据

`sample.json` 的 `recovery` 提供 A、B、C 和它们的原背版。先让 R1 压 A 并签收，再使 R2 在压出 B 后断答。接回首压前备份期间，暂使印台库不可读写，凭 B 的实见应能首次签收。重复点收 B 应冲突，A 的原件仍可查。接回后 R1、R2 的首执分别指向 A、B，R3 实压 C，设备上只有三次实压。

同样的输入若在 R2 真正落压前断答，恢复期间点收 B 应待核，印台接回时只有 A 的实压成立，B 仍是盘顶。接回不动压机。R2 原参续印后，B 才出现一次实际背压。

保留原 `.pointwise-runtime.json` 的运行方式。运行清单中的 `verify` 应核对原业务与两个断答时点的联合结果，并在断言失败时返回非零。`demo` 用真实 HTTP 请求演示压机实压、点收与印台接回。
