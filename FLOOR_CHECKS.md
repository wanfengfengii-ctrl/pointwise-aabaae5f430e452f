# 排练校位办理

场记员用房间端记实做、开读、交读和收段。签单台接收场记员交来的原件，办理核定和签单。两端各有自己的数据库，使用同一份事先准备好的原领谱及其固定发行。在两端用同一组参数登记校位段后，房间实做和留件无需签单台在线。签单台以本端已收到的原件办理，房间暂时离线也可签单。领谱及发行的跨端配发沿用现场准备流程。原件由工作人员照原样递送。

## 办理入口

| 方法和路径 | 字段 | 回报 |
| --- | --- | --- |
| POST `/floor-checks` | `check_id`, `session_id`, `lead_id` | `check_id` 与本服务口径 `policy` |
| POST `/floor-checks/room` | `check_id`, `request_id`, `kind` 及下表附加字段 | `request_id` 和 `record`。开读、取消成功时 `record` 为 `null` |
| POST `/floor-checks/import` | `check_id`, `record` | 成功时回报所收 `record` |
| POST `/floor-checks/sign` | `check_id`, `request_id` | 沿原签单形状返回 `sheet` 和 `receipt` |
| GET `/floor-checks` | `check_id` | 本端所知 `check_id`, `policy`, `reading`, `cutoff_seq`, `last_seq`, `missing`, `sheet_no` |

`check_id` 和请求号是非空字符串。`lead_id` 是原 `/leads` 给出的领谱号，固定房间、舞者、发行及标定。每个班场只登记一段，原参重投返回原登记结果，串场领谱或变更该段绑定返回 409。`policy` 全服务统一取 `wait` 或 `invalidate`；本实现取 `wait`。坐标及位移用原接口的两个整数表示。

| `kind` | 附加字段 | 现场办理 |
| --- | --- | --- |
| `step` | `delta` | 对该段固定领谱实做一次步移，出具 `step` 原件。零步也算一次实做 |
| `open_read` | 无 | 暂时只开一次读格，开读的 `request_id` 就是本次 `read_id` |
| `submit_read` | `read_id`, `point` | 上报该次观察的舞台格，资格有效才出具 `reading` 原件 |
| `cancel_read` | `read_id` | 放弃尚未交成的一次开读 |
| `close` | 无 | 交读成功后可收段，出具 `close` 原件并固定最后一步。收段后仅复领已成功的动作 |

成功的 `POST /floor-checks/room` 回报 `{'request_id': ..., 'record': ...}`；开读与取消成功时 `record` 为 `null`。登记回报 `{'check_id': ..., 'policy': ...}`。`GET /floor-checks` 只看本端已知：房间端报本端已实做、已交成的读格和已收段，签单台报已收到的原件。

`read_id` 只关联开读请求。读格时据此交读，实做序由房间证明。一段只交成一次读格。开读到交读之间若有实做，原读格即失格，连移回同格或零步也算实做。采用 `wait` 时，开读期间的步移返回 202，未实做也无步移原件。成功交读或取消后，原请求可以续办。采用 `invalidate` 时，步移可照常实做，跨过实做的交读返回 409，可以重新开读。成功动作按同号同参复领原回报，包括重开以后。已经成功的号改参、交错读号、终局冲突均返回 409。

## 原件和签单

可递送的 `record` 一律带 `check_id`、`session_id`、`lead_id`、`issue_id`、`room_id`、`performer_id`、`request_id`、`kind` 和 `seq`。`step` 另带原领谱坐标系的 `delta`，`seq` 是从 1 开始的房间实做次序。`reading` 另带舞台格 `point`，`seq` 为此次读格已吸收的末步号。`close` 的 `seq` 是该段最终实做末序。读格或收段时尚无实做则对应序号为 0。

签单台按同段绑定接收原件。乱序可收，原件重送回报同一件。串段、异件占用同一实做序、同一原件号异件，以及和已经核实的读格或收段事实冲突的原件返回 409，已有事实保留。接到末序前后的读格和步移次序均以房间原件为准。已签后仍可收同段合法的迟到前缀，原单保持原样。

查段中的 `reading` 是已核读格原件，`cutoff_seq` 是它的截点序号，`last_seq` 是已核收段末序，`sheet_no` 是已签单号。尚未知的项为 `null`。读格或末序还未知时 `missing` 为 `null`。两界齐备后，`missing` 为截点之后至末序仍欠的实做序升序列表。欠读数、末序或后缀步移时，签单返回 202，可查欠项并凭原号续办。

实站格和最终核定沿用固定发行的格点资格。签单时，校位舞者从实站格接续截点后的完整后缀，使用原领谱轴。其他舞者沿用签单台普通核定及修正依据。`sheet.review.positions` 沿原形状返回全队落点。`sheet.review.floor_check` 保存 `check_id`、`reading_id`（读格原件请求号）、`point`、`cutoff_seq`、`last_seq` 和 `step_ids`（按实做序计入的步移请求号）。每段只签出一份校位单，成功时可按原签单号从 GET `/signoffs` 领取，也可同号同参从校位签单入口复领。签单请求号沿用原来的全库作用域。

登记校位后，普通 POST `/corrections` 对选中舞者的该场首办及普通 POST `/signoffs` 对该场首办均返回 409。普通成功旧号仍能从原入口复领。沿用原来的错误回报，未知引用返回 404，字段或舞台格核定失格返回 422。校位签单失格不产生新单。普通班场和既有签单保持兼容。

## 本地双端样例

`floor_check_fixture.py` 复用原回归的 `LocalService`。`prepared_pair()` 创建两套独立的临时库和服务，分别准备 `day`、`east`、`lin` 的同一张固定样例领谱。`room_requests(check_id)` 给出 A、开读、交读、B 和收段的请求体。需要模拟断联时，对相应端调用 `stop()`，随后在同一库调用 `start()`。签单台的递送顺序由调用者决定。

样例中 A 和 B 都是右移一步，交读报 `[1,1]`。若签单台先收到收段和读格，须等第 2 步 B。B 到后按 `[2,1]` 签出，实做号只有 B。之后补递 A 也不改原件。在普通业务里，`python3 -B floor_check_fixture.py baseline` 演示旧签单台按 B、A 原次序接件及查回旧单。

`.pointwise-runtime.json` 提供服务启动与就绪探测，正常核验仍执行 `check_project.py`，正常演示执行原 `rehearsal.http demo`。运行清单启动会准备原样例，以便从原场地读取接口探测就绪。
