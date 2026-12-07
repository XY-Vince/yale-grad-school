# Greater Yale：检索入口与建联交集

按目标的已知机构和议题选分支；本表不是每人必跑的全校扫描清单。姓名变体、旧职位、学期和作品继续向外扩展。

| 方向 | 高产入口 | 需要提取与核对 |
|---|---|---|
| 身份与组织 | 院系 People、Lab 成员页、公开任免公告；[Yale Directory](https://directory.yale.edu/) 仅在无需登录时使用 | Title、Department、任职时间及职业联系渠道；不由学生 College affiliation 推断住所，不默认收集 Mailstop/组织代码 |
| 教学触点 | [Yale Course Search](https://courses.yale.edu/)、官方课程目录、院系历年课程页、公开 syllabus；[YCS 官方说明](https://catalog.yale.edu/departmental_academic_support/courses_in_ycs/) | 课程编号、学期、明确记载的 instructor/TA、主题和公开 office hours；过往开课不等于本学期授课，syllabus 不一定公开 |
| 跨学科研究 | [ISPS](https://isps.yale.edu/)、[Cowles Foundation](https://cowles.yale.edu/)、[MacMillan Center](https://macmillan.yale.edu/) 的 People、项目、论文和 workshop；按线索扩展 Jackson、Wu Tsai、CBEY、YSM 及人文艺术相关中心 | 成员/访问身份与时间、具体项目角色、同场或合作记录；中心关联不自动等于雇佣 |
| 创投与实践 | [Tsai CITY](https://city.yale.edu/)、[Yale Ventures](https://ventures.yale.edu/) 的项目、团队、mentor、公开活动 | 目标的明确角色、项目主题、交流机会与参加条件；项目名录与当前状态分别核对 |
| 校园表达与社群 | Yale Daily News 的署名与报道、Yale News、Dwight Hall、学生/校友组织和 Yale US-China Forum 等目标相关论坛；讲座海报与主办方视频频道 | 目标说过/写过什么、主持/嘉宾/组织者身份、日期和原始主办方；转载与原文共用一条证据链 |
| 学位与导师网络 | [EliScholar](https://elischolar.library.yale.edu/)、院系论文库、公开委员会/导师记录和专业致谢 | 文献标题、学位/候选状态、明确导师或委员关系；致谢只支持致谢，不推断雇佣、亲密关系或未公开师承；不提取家属信息 |

定向查询示例：`site:yale.edu "Name" "课程号"`、`site:isps.yale.edu "Name"`、
`site:elischolar.library.yale.edu "Name"`、`"Name" "Cowles"`、`"Name" "Yale US-China Forum"`。
名称是检索假设；命中后仍需实际读取，并核对同名、时间及来源层级。

## 用户—目标交集与二跳路径

只使用当前对话、已读取的项目底册及任务明确获准的用户资料。底册中的课程兴趣可产生待查交集，
不能自动证明当前在修、认识授课者、参加过活动或拥有正式 Yale 学籍。需要更多用户资料时只询问影响建联选择的缺口，其他检索继续。

| 交付项 | 所需证据 | 推荐表达 |
|---|---|---|
| 议题交集 | 用户已知兴趣/课程语境 + 目标实际作品或项目 | “你的关注议题与其某项研究相交；可先读……” |
| 直接联系渠道 | 公开职业邮箱、公开 office hours 或活动页面；另核参加资格 | “可通过该公开渠道提出交流请求”；不称为已经建立的一度关系 |
| 二跳引荐候选 | 用户→中间人的已提供/获准证据 + 中间人→目标的明确职业关系 | 两条边分别附来源与日期；任一边未闭合则标“潜在桥接，待确认” |

目标的合作者只证明目标一侧的关系，不自动成为用户的共同熟人。不预设引荐意愿。
公开讲座的预告不证明必然到场；旁听、office hours 和中心活动的准入条件逐次核对，不代注册或联系。

## 访问与检索降级

- 某搜索后端限流、CAPTCHA 或登录墙时记录受阻，转向当前可用的独立搜索工具、院系站内索引、机构库或开放专业 API；不反复撞同一拦截，不使用代理/凭据绕过。
- SERP 仅在含独特线索、原站不可读或需要解释受阻时保留。相同字节存一份并复用 source_id；不同日期/查询的摘要有实质变化时分开登记。每个执行过的查询仍留日志，不必逐次另存整页。
- 摘要是唯一存续材料时标 S4，保存精确可见片段和指向 URL，正文与摘要的归属分别判断。999/authwall 页面只能证明访问受阻，不能支撑墙后履历。
- 2026-10-17 本次工具访问：[Directory](https://directory.yale.edu/) 转到 CAS 登录；[YCS](https://courses.yale.edu/) 返回 JavaScript/机器人验证页，均未登录或绕过。EliScholar、Tsai CITY、Yale Ventures、ISPS、Cowles、MacMillan 首页可读；具体人物记录与活动资格仍须逐次核实。上述访问状态会变化。


`yalie-scout --local-recall` 直接查询 OpenAlex Authors、Crossref Works 和 ORCID Public Search；
常规网页搜索失败时，在剩余预算内尝试这些接口。逐服务记录状态和结果数。限流、拒绝访问、
网络错误与空响应分开处理。索引结果只作发现线索。凭公开作者 ID、机构页面和原文核查归属。
