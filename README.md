# 桥南社区舞蹈排练服务

编排老师登记班场并校样队形。排练室助教凭实领的谱递交步移，负责人核定本班实际走位，晚班按签单号复领。服务使用 Python 3.11 标准库、SQLite 和环回 JSON HTTP。

```sh
python3 -B check_project.py
```

`check_project.py` 由控制台物化。也可直接运行同一项目的原测试与样例。

```sh
python3 -B -m unittest discover
python3 -B -m rehearsal.http demo
python3 -B -m rehearsal.http serve --db rehearsal.sqlite --port 8765
```

演示在独立临时库内启动环回服务，按公开接口实际完成发行、领谱、步移、签单、撤回和复领。服务只绑定 `127.0.0.1`。使用端口 `0` 让系统选择端口，启动后首行 `LISTENING` 给出实际地址。

## 请求和结果

POST 发送 UTF-8 JSON 对象，GET 将同名参数放在查询串。表中列出的参数均必填，各接口只接受所列参数。标定号、发行号、领谱号、动作号均为返回的正整数。`axis` 为从舞台 x 轴逆时针起算的四分之一圈数，取 0–3。场地、舞者、名册、场次、房间与请求号为非空字符串。修正和签单各有独立的全库请求号空间。

| 方法和路径 | 参数 | 结果 |
| --- | --- | --- |
| POST `/sample` | `{}` | 补齐样例并返回场地和两场的实际登记及当前标定号 |
| POST `/venues` | `venue_id`, `name` | 场地 |
| GET `/venues` | `venue_id` | 已登记场地 |
| POST `/performers` | `performer_id`, `name` | 舞者 |
| GET `/performers` | `performer_id` | 已登记舞者 |
| POST `/sessions` | `session_id`, `venue_id`, `formation_id`, `members` | 绑定固定有序成员的班场 |
| GET `/sessions` | `session_id` | 班场及成员 |
| POST `/marks` | `venue_id`, `marks` | 合并本次具名坐标后返回该场地的工作踩点 |
| GET `/marks` | `venue_id` | 当前工作踩点 |
| POST `/calibrations` | `venue_id`, `origin_mark`, `axis` | 冻结标定及允许舞台格 |
| GET `/calibrations` | `calibration_id` | 指定冻结标定 |
| GET `/calibrations/current` | `venue_id` | 该场地最近发布的标定 |
| POST `/proofs` | `session_id`, `calibration_id`, `positions` | 校样点位、标定和轴 |
| POST `/issues` | `session_id`, `calibration_id`, `positions` | 首次正式发行，建立班场重建基准 |
| POST `/issues/republish` | `session_id` | 校样并冻结当前正式编排，继续引用基准标定 |
| GET `/issues` | `issue_id` | 指定固定发行 |
| POST `/leads` | `session_id`, `room_id`, `issue_id`, `performer_id` | 实际领取号和固定点位、轴 |
| GET `/leads` | `lead_id` | 实际领谱 |
| POST `/corrections` | `session_id`, `lead_id`, `performer_id`, `delta`, `request_id` | 正式修正 `correction` 与原受理 `receipt` |
| GET `/corrections` | `request_id` | 同一正式修正与原首执 |
| POST `/actions` | `session_id`, `kind`, `value` | 已提交的 `turn` 或 `translate` 与生效修订 |
| POST `/withdrawals` | `session_id`, `action_id` | 指定转向的撤回及新生效修订 |
| GET `/positions` | `session_id` | 当前舞台坐标、编排生效修订、标定、当前轴及正式修正出处 |
| POST `/signoffs` | `session_id`, `request_id` | 固定 `sheet` 与原 `receipt` |
| GET `/signoffs` | `sheet_no` | 原签单及首执 |
| POST `/floor-checks` | `check_id`, `session_id`, `lead_id` | `check_id` 与本服务口径 `policy` |
| POST `/floor-checks/room` | `check_id`, `request_id`, `kind` 及该动作附加字段 | `request_id` 和 `record` |
| POST `/floor-checks/import` | `check_id`, `record` | 所收 `record` |
| POST `/floor-checks/sign` | `check_id`, `request_id` | `sheet` 和 `receipt` |
| GET `/floor-checks` | `check_id` | 本端所知 `check_id`, `policy`, `reading`, `cutoff_seq`, `last_seq`, `missing`, `sheet_no` |

`members` 是已登记舞者号的有序数组，同一成员不可重复。已有名册号可用于其他班场，成员和顺序必须一致。`positions` 是以舞者号为键的舞台点位对象，键集合须与固定名册相同且非空。`marks` 是以踩点名为键的现场测量点位对象。发布标定要求具名原点和至少另一处不同的踩点。以选中点为舞台原点，先从各踩点减去该点得到局部格，再旋转并加回原点。标定的 `grid.points` 为明确可用的舞台点集合。

坐标与位移均为两个 JSON 整数。`turn` 的 `value` 是 `1` 或 `-1`，逆时针为正。转向绕基准标定的原点，`translate` 的 `value` 是舞台向量。平移、转向按提交顺序应用，撤回仅排除指定转向。重发只制作正式编排快照，现场修正不进入重发基准。现场步移以各笔实领旧谱的轴为准，叠加到归属舞者的正式编排点。零位移照常受理。核定使用基准发行的标定，检查所有实际落点并固定本次采用的坐标和修正出处。编排生效修订随编排动作或撤回推进，签单同时保存完整截面和修正出处。

成功返回 HTTP 200。错误返回 `{"error": "...", "message": "..."}`。400 表示请求编码不合法，404 表示编号或路径不存在，409 表示登记、绑定、操作状态或重投冲突，422 表示字段、校样或核定不合格，500 表示存储写入或提交失败。修正和签单同号同参复领原结果，同号异参冲突。未成功提交的请求号可在满足受理条件后重试。SQLite 事务保证正式成果和原首执共同生效，签单读取保存的内容。进程重开后仍使用相同数据库路径。

## 固定样例

`POST /sample` 建立 `bridge-south` 场地、`day` 班及 `other` 对照班。两位舞者为 `lin` 林青和 `tang` 唐禾。建议以 `{"lin":[1,0],"tang":[0,1]}` 校样和发行，场地标定号从初始化响应读取。场地轴同向，(2,2) 是留空的步格，`edge` 初为 (4,4)。老师可单独更新踩点并发布标定，重复初始化保留原有名册、踩点修改和已发布标定。

校位段另有房间端与签单台两端各自的库，办理细则见 `FLOOR_CHECKS.md`；`python3 -B floor_check_fixture.py floor-check` 演示 A、开读、交读 `[1,1]`、B、收段后签单台按第 2 步 B 签出 `[2,1]`。

演示把林青从 (1,0) 转到 (0,1)，助教依转后领谱右移一步，签单得到 (0,2)。撤回转向后当前为 (1,1)，原单仍为 (0,2)。原回归另覆盖校样缺口、错场和错舞者拒收、同数字异轴、旧谱迟交、原号重投、独立平移、旧单重开复领和签存回滚。
