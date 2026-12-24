# 工具索引

所有脚本用 `python tools/<名>.py`。**必跑**指这一步没做就不许往下走；**条件**指按单子情况用。

## 必跑（对应 S1–S11）

| 脚本 | 步 | 用途 | 关键参数 / 判据 |
|---|---|---|---|
| `iflyrec_fetch.py` | S1 | 讯飞分享链取稿 | `<URL> --out raw.txt --json raw.json`；JSON 落盘不进上下文 |
| `sent_build.py` | S1 / S3 | **无人声分离时从词级毫秒自建逐句底稿** | `raw.json _sent_raw.tsv`；`openSpeaker=0` 时角色列写「未定」，时间取句内首个实词词级起点；原字不改，S2 必须逐句人工判角色 |
| `role_audit.py` | S2 | 判角色前后查样张与疑点 | `scan`（只列基数与最长两轮，供人读）；`init`/`check --gate`，`--expert` 与 `--why` 必填，未签 = 0 |
| `check_table.py` | S4 / S10 | **工作表与核对表同一份数据**，两个阶段 | `--stage judge --judge _工作记录.tsv`（工作表）；`--stage final --content content.py --judge _工作记录.tsv --trace _痕迹.tsv`（四块核对表，六列：正文一格一次｜句号｜时间｜去向｜改动｜原句一句一行）。**无字数列**，改动列由 `trace_diff.py` 生成且可回推正文；正文列的标黄词加黄底。**漏传 `--trace` 不报错、改动列整列空白**；改过正文要先重跑痕迹再出表。段落登记的句号数必须等于该段正文小句数，否则痕迹会整段错位 |
| `edit_content.py` | S4 / S5 | **改正文的安全入口**（SKILL 6t） | `content.py --old "旧" --new "新" [--at 章-段] [--type 写法归一/顺句/…] [--why "依据"] [--allow-count] [--dry]`；落盘前核小句数 == `_锚定.tsv`、无中英文间空格、无元话语，不过不写盘；默认「旧」全文件唯一，单段改动自动追写 `_改动.tsv`。`--check` 只校验 |
| `disp_sync.py` | S5 / S6 | **重扫后沿用待判处置**（SKILL 6u） | `--old <已填表> --new <新扫表> [--out X]`；键取公共列名（章段句规则／章段），文本列取「句子／段首句」；文本没变沿用处置与理由，变了的清空处置、理由留「原判针对旧文本…（本句已改，需重判）」；打印沿用／需重判／新增／消失 |
| `pn_scan.py` | S7 | 专名穷举与覆盖 | `scan` → `mark` → `check`；判据 A 缺失 + B 缺失 = 0 |
| `filler_scan.py` | S5 / S9 | **水词三档扫描** | `content.py [--gate] [--show N]`；必删档（对／对吧／是吧／对不对／叫什么／就是说／反正／这个东西）与小句首「然后／那么／所以说」必须为 0；必留档（其实／比较／大概／基本上／我觉得／好像／应该／挺多的／这块／这种／各种）只报数不判罚、不换成书面词。闸门号 6g |
| `pair_review.py` | S5 / S9 | **逐句对读，保真的唯一判据**（SKILL 6p） | `--build content.py _工作记录.tsv` 生成「句号｜时间｜原话｜去处｜正文段全文｜判定｜依据」；人逐句读后填判定（过／漏已补）与关键事实落点，`--gate` 要求未处置 0。`--show START COUNT` 分批读。清单和字数工具都只作定位灯，不代替阅读 |
| `info_cover.py` | S5 / S9 | **固定六类信息点，只作定位灯**（不判过） | `content.py _工作记录.tsv [--terms 专名清单] [--changes _改动.tsv] [--waive _信息点已核.tsv] [--gate]`；逐句查数字、专名、限定、判断、例子、否定有没有落进正文，缺失为 0。汉字数只打印不判罚；删口播壳掉字不用补，信息点漏了才回原话补事实。ASR 串字用 `--changes` 与内置别名归一，确属误报的逐条写 `--waive` |
| `frag_scan.py` | S4 / S5 | **碎片短应答清零**（硬闸门 6r）：纯确认／应声、单词复述、相邻确认连发、回忆过程语、句中自我打断（「哪一年应该我想想，大概是2024年」）、句首应声词（「明白，…」「好的，没问题。」）、只有判断没有对象的残片（「应该也是。」）、同段相邻重复残片（「…对接的是惠州工厂。主要是惠州工厂。」）、断尾残片（句末停在悬空的「什么／就」上，如「…你就一直什么。」「商标就。」）九类命中即报；`--gate` 命中 0 才过。判为信息的短应答须展开成完整陈述、同处重复确认只留一句并写清并入哪句；确需保留的逐条写 `--waive` 表，脚本不生成豁免 |
| `residue_scan.py` | S5 / S9 | **残留：口播壳、同处重复、同段指代壳**（SKILL 6o） | `--content content.py [--cleaned _清理词表.tsv] [--gate]`；查「我跟你讲／你懂吗／你明白吗」等口播壳、同一小句里重复的数字与短语、同一段内两次「这一块／这边」、`--cleaned` 里刚清掉的词又出现、正文元话语（回听确认／需要回听／分开看）、口语数字（2 万大几／小几百／2,000 来圈／10 来个）。补字与分层改完各跑一遍，六类命中全 0；其他闸门绿不代表这类问题没有 |
| `readability_scan.py` | S5 / S9 | **版式读数只作提醒，不判罚**（SKILL 6k） | `--content content.py` 或 `--docx notes.docx [--gate]`；块均 ≤120、单块 ≤200、长句比 ≤10%、重复与修补为 0 只打印读数，`--gate` 保留兼容但不再 exit 1 |
| `docx_lint.py` | S9 | 一条命令出全部结构读数 | `<docx> --content content.py`；`--terms` 出专名核对。「标题」一行查章标题是不是名词短语（2–8 字、无逗号、无问句、无抽象词、无口述词）；「层级」「颗粒度」只报数、不作判据 |
| `roundtrip_check.py` | S9 | 逐字回读 | `<docx> content.py`；`--tsv` 只吃三列，多列别传 |
| `audit_all.py` | S9 / S11 | **机械闸门一条命令**（SKILL 6u） | `audit_all.py <台账> [--docx X] [--names …] [--only a,b] [--skip a,b] [--line 0.60]`；按固定参数跑 19 项闸门＋3 项定位（骨架、roundtrip、baseline、核对表合计、filler、frag、residue、ref、subj、s6、polarity、diff_gate、专名、标黄对账、标黄链接、where、逐句对读、信息点、保留度；docx_lint、l1_units、readability 只报读数）；结论行 + `_checks/_审计报告.md`，完整输出 `_checks/_audit/<项>.txt`；未过退出码 1。s6 的 names 自动读 `_s6_names.txt` |
| `retention.py` | S9 | **保留度：正文汉字 ÷ 专家原话汉字** | `content.py _工作记录.tsv [--gate] [--line 0.70]`；线 0.70，低于线 exit 1。句级去向全对但汉字数只有原话三成，说明细节被熔成概括，回原话按段展开而不是加修饰语 |
| `l1_units.py` | S9 | 具体值回查 | `<raw.txt> <docx>`；在即 100%、不在即 0% |
| `ref_scan.py` | S6 | 指代与问句实体 | `--content content.py --script raw.txt --gate [--waive _ledger/<公司>/_专家未确认.tsv]`；应答式开头、章首段首代词、问句实体缺失全 0。`--waive` 每条「实体<TAB>理由」，给「专家未确认」「访谈方自述」留档放过；比对前空白已归一（「2023 年」＝「2023年」）|
| `subj_scan.py` | S6 | **段首无主语**（ref_scan 只认代词，抓不到「压根没写」） | `content.py [--out _subj_待判.tsv] [--gate]`；查每段（含 i) 子条）第一句整句没有人称/专名/机构、且首字不是名词的候选，另把**单句短段（≤32 汉字）**一并列为候选（承前指代、缺主语宾语、半句「……的话」都在这里现形）。段内省略是中文常态，段首一省读者就找不到「谁」；短答离开问句更要补出问句里的对象。逐条读后判「补」还是「放行」，写进 `_subj_待判_已判.tsv`（6 列：章 段 提示 段首句 处置 依据），未处置 0 才过闸 |
| `ref_lead.py` | S6 | 段首应答句的指代检查 | `content.py _整理稿.tsv _map.json`；列出以「我觉得是的／是的／也不是／那也没有」开头的段，并附上一句访谈方问话 |
| `mid_ref_scan.py` | S6 | **段中句**的指代悬空扫描（补 ref_scan／ref_lead 的盲区） | `content.py _map.json _整理稿.tsv`；四条规则 R1 正反问／R2 判断句无施事／R3 裸指示词／R4 动词起句。命中数只作定位灯：命中要逐条定夺，未命中靠 `--all` 全句读一遍。`--names` 传专名清单 |
| `s6_scan.py` | S6 | **S6 定位工具**：两道硬规则 + 两组信号，只定位不作判据 | `content.py --names 张总,李工,... [--timemap _时间表.tsv] [--out _s6_待判.tsv] [--strict]`。硬规则 H1 全文点名（代词 ≥8 而 `--names` 一个不中 → 失败）、H2 段首不悬空；H3 文风需自核（工具不做）：正文问号 0，问句承载的事实与背景已改陈述融入叙述，按章连读；A 组指代（段首代词/句中无先行/多候选歧义/他她混用/事物缺中心语）、B 组转录可疑（应声孤句/向对方求证/状语起句无施事/陈述夹问号/重复卡顿/副词起句无话题）。**`--names` 必须给定**，工具只自动认「X 总」这类带职位后缀的词。待判表九列，每行必填处置（补/标黄/放行），`--strict` 下空着就失败 |
| `hl_ledger_check.py` | S6b / S9 | **逐段通读表与标黄台账对账** | `--read-log _ledger/<公司>/_s6b_通读.tsv --ledger _ledger/<公司>/_标黄台账.tsv --content content.py [--docx <成品.docx>]`；判据：通读表行数 == 正文段数、章段逐行对齐、台账有覆盖行、每条证据写到句、标黄条数 == 成品括注数 |
| `hl_time.py` | S8 | **标黄取时间**（词级） | `raw.json "词一" "词二"`；`--from-content content.py` 复核全表，差 >2 秒报警；`--after 600` 限定起点防跨段误命中。不使用台账 MM:SS（ASR 段起点，段内多句共用）。报 `MISS` 就回录音，不拿段起点顶上 |
| `sent_time.py` | S8/S10 | **逐句字级起点**（标黄时间与核对表「时间」列的唯一来源） | `raw.json _sent_raw.tsv -o _sent_time.tsv`；逐句去标点后顺序 `find`，命中即记该字所在词的毫秒，MISS 必须为 0。复核标黄时**拿它反查**，不用 `hl_time --from-content` 自证 |
| `polarity_scan.py` | S6 | **极性冲突扫描**：专家短应答是在纠正问句的否定前提，还是附和 | `_sent_raw.tsv --out _极性待判.tsv [--waive _极性已核.tsv] [--strict]`。专家句 1–6 字、不含否定词，往前 3 句内最近的访谈方话带否定 → 报出（X不X 正反问与「对／是的」这类认同已排除）。不判对错，只挑候选；每条自核写处置，`--strict` 只要求没有未看过的 |        
| `where_check.py` | S4 / S9 | **工作表落点核对**（新流程不做整表重填两遍，随编辑逐句填写） | `content.py _工作记录.tsv [--gate]`。A 段内句号跳号/重号、D 残句虚报、E 理由批量套用——A/D/E 判死；B 登记段对不上正文、C 登记进正文却读不到——待判逐条登记。覆盖率按 2-gram（单字分不开），登记段 <0.25 报 C；半句漏写靠 G 类断点清单。明细写 `_where_check.tsv` |
| `trace_diff.py` | S10 | **生成 `_痕迹.tsv`（改动列）** | `content.py _工作记录.tsv -o _痕迹.tsv`；原句与正文小句数相等才逐小句 diff，否则整句登记一次（短应答展开／合句不硬拆）。删、补、改逐项写全「删：X／补：Y／改：A→B」，判据是原句加改动等于正文，无「整句改写」 |
| `diff_gate.py` | S8 / S9 | **改动闸门**：正文每处内容词改动都要有下落 | `--content content.py --judge _ledger/<公司>/_工作记录.tsv --sent _ledger/<公司>/_sent_raw.tsv --changes _ledger/<公司>/_改动.tsv [--docx <成品.docx>]`；**`--list-cn` 逐条列中文替换对**（标 `?` 的必须处理）；改动在 `_改动.tsv` 登记或已标黄，类型只能 用户给过／写法归一／顺句／书面化；登记按章段生效，原词必须真在该段原话里、依据必须引到该段原字，不再有全局正词白名单；**登记行原词须能在原话或台账目录 `_用户给词.tsv` 找到，标「用户给过」的正词须在该表内，依据须写出原话原字**；禁止从闸门失败清单批量生成登记 |
| `align_time.py` | S8/S9 | 全篇**句级**时间表（标黄、回听页、核对都用它） | `content.py raw.json --out _时间表.tsv`；ASR 段落级配对（字级扩窗在短块上会漂、且遇改写块会把游标甩到末尾），块内再按首 8 字定位句首。覆盖率 <0.6 打 LOW，提示该块改写过多或原文里没有 |
| `gen.py` | S5 | 生成 Notes docx | `<content.py> <out.docx>`（`<content.py> --check` 只校验结构不写盘）；克隆母本、重写 numbering、按 HILITE 标黄。`content.py` 写了 `SHARE`（讯飞分享页）就把每处标黄链到 `<SHARE>&t=秒#t=秒`（query 与 hash 双写，防 Word/WPS 截掉 `#` 之后的部分）；只写 `REPLAY` 则链到本地回听页 `file:///…#t=秒`；两者都不写就不挂链接 |
| `docx_baseline.py` | S9 | **改稿前取基线**：交付 docx 与 content.py 是否一致 | `<成品.docx> content.py [--gate]`。取 docx 的编号段（章标题＋正文），与 content.py 展开的段序列比对；差异即用户手改，先并回 content.py 再重生成。有差异 `--gate` 失败 |
| `deliver.py` | S11 | **交付收尾一条命令** | `--ledger <目录> --name "<公司-对象>" --minutes N --date M.D --group <委托人> --label "<公司-对象>" --index "<公司>|<角色-对象>" [--dry-run]`；复制成品与 `_工作文件/`、备份并追写完成记录＋重算总金额、归档 `_records` 并给 INDEX 加行、追加当日日志；已有行/已有成品不重写 |

## 条件使用

| 脚本 | 何时用 |
|---|---|
| `tampermonkey_讯飞听见按秒回听.user.js` | **标黄跳秒的落地端**（v1.6.0）。用户装一次 Tampermonkey，之后所有单通用（脚本不含任何单子信息）。读网址里的 `t=`／`ts=MM:SS`（query 与 hash 都认），直接改 `<audio id="shareAudio">` 的 `currentTime`，**随即 `pause()` 停在那一秒**（不自动播，因此也不受自动播放策略约束）。四条防呆：`@run-at document-start` 先抓 URL（防 `replaceState` 洗掉参数）、`@match *://*.iflyrec.com/*` 子域通配、不要求 `duration>0` 才动手、守卫单例（`globalThis.__iflyWatch`）。**守卫三纪律**：单例（连点几处不被旧目标拽回）／`pointerdown`·`keydown` 即退场（点播放不被压着点好几下）／跳完 `dispatchEvent('timeupdate'|'seeked')` 并在 400ms、1000ms 补发（逐字稿才会跟着滚）。元数据没就绪就轮询（250ms×480），`hashchange`／`popstate` 补跳，控制台固定打一行 `[按秒回听] 已加载 …`。改完跑 `node tools/test_userscript.js`（36 项；设 `US_JS=tools/edge扩展/inject.js` 测主世界那份，33 项） |
| `edge扩展/`（`manifest.json`＋`main.js`＋`inject.js`＋`background.js`） | **不用 Tampermonkey 的直装版**（v1.8.0，`permissions: ["tabs","scripting"]` ＋ `host_permissions`）。Edge/Chrome 的「允许用户脚本」总开关没开时 Tampermonkey 一条脚本都跑不了，这条路用 `content_scripts` 注入，不受那个开关影响：`edge://extensions` → 开发人员模式 → 加载解压缩的扩展 → 选目录。**两个 content script 分工固定**：`inject.js` 走 `world: "MAIN"` 做定位与 store 同步，`main.js` 走 `world: "ISOLATED"` 只做 `chrome.runtime` 通信与 `window.postMessage` 传秒数；隔离世界读 `__vue__` 恒为空，把定位写在 `main.js` 里就会「播放时能跳、暂停不动」。`background.js` 负责**复用已打开的播放页**：新页 `document_start` 就报 `{audioId,t,url}`，后台找同录音的旧页、用 `chrome.scripting.executeScript`（带 `world:'MAIN'`）注入「定位 + 暂停」，聚焦它、关掉新页。旧页没有播放器就每 400ms 重试共五轮，仍不行让分享页带 `t=` 重载一次；旧页不是分享页则不接管。改完跑 `node tools/test_background.js`（52 项）＋ `US_JS=tools/edge扩展/inject.js node tools/test_userscript.js`（33 项）＋ `node tools/test_ext_shape.js`（17 项）；**改了文件必须去 `edge://extensions` 点「重新加载」**。⚠ 浏览器里装的那份**不是**这个目录：改完 `tools/edge扩展/` 的四个文件，要同步到浏览器实际加载的扩展目录再重新加载，否则浏览器跑的还是旧版。**不要同时启用 Tampermonkey 版与直装扩展版**，两套同时跑会互相抢：旧油猴只写 `<audio>` 且自动 `play()`，会制造「暂停跳不动」「点了要两次」。 |

| `audio_replay.py` | **可选**，做本地离线回听页：`--share <链接或 audioId> --ledger <台账目录> --notes <定稿.docx>`，产出 `<名称>_回听页.html` ＋ `<名称>_录音.mp3`。点正文任一条左侧时间戳即从该秒播放；网址带 `#t=<秒>` / `#ts=MM:SS` 打开时会自动定位并尝试播放。`--no-download` 走在线直链（会失效，只作兜底），`--force` 重下音频。时间取 `raw.json` 毫秒，不取台账 MM:SS（后者是整段 ASR 块起点，会偏十几秒）。页面顶栏右端有「清理中间产物」键：点了下载路径写死的 `清理中间产物.bat`（GBK），双击删录音、本页 html、生成净版的 bat，只留 docx。标黄默认已直连讯飞页，这一份只在没装脚本或要离线时做。改完跑两条回归：`node tools/test_audio_replay.js <html> [hash] [query]`；`python tools/test_clean_bat.py` |
| `test_clean_bat.py` | `audio_replay.py` 的清理脚本回归：造含中文路径的同构目录，真调 `cmd /c` 跑 bat，断言 mp3／html／净版 bat 消失、三个 docx 一个不动。改 bat 模板或编码后必跑 |
| `make_clean.py` ＋ `核对完成_生成净版.bat` | S11 交付时随包放一份 `bat` 到交付目录。用户核对完双击 → 生成 `<名称>_访谈Notes_净版.docx`：清标黄、删时间括注、拆超链接外壳，文字一字不动，核对稿保留。bat 内容全 ASCII，靠 `%~dp0` 定位目录后调本脚本，不传中文参数。若 `content.py` 写了 `REPLAY`，`gen.py` 会自动把每处标黄链到回听页对应秒 |
| `gen_comment_docx.py` + `cmt_check.py` | 用户要批注稿时 |
| `reseg_speakers.py` | 完全无说话人分离（`role` 全 0）时按锚点补标 |
| `relayer.py` | S5 返工 | **分层重排＋台账同步**：5列 PLAN（章｜旧段｜起句｜止句｜kind）先自校验（`--apply` 才写盘）；自检 PLAN 全覆盖率、段内句数等式、段末句号、标黄词仍在。通过后重排 `content.py` 并同步工作表／标黄／改动／落点豁免／主语已判／极性已核／通读表。段号按渲染项计（a 与每个 i 各占一段），句号段内连续编号，与 gen／trace_diff／check_table／pair_review 同口径。重排后须重跑 residue／where／subj／pair_review |
| `common.py` | 公共切句与解析库，被其他脚本 import，不单独跑 |
| `hl_link_gate.py` | S9 / S11 | **标黄跳转链接硬判**：所有黄底 `w:r` 必须位于 `w:hyperlink` 内，每个链接对应 rels 中 `<SHARE>&t=秒#t=秒` 外链；抓 WPS 回存剥链与 `p.runs`／直接子 `w:r` 重建拆链。用法 `hl_link_gate.py <定稿.docx>`，未过退出码 1 | S5 / S9 / S11 |
| `content_guard.py` | — | 结构检查公共库（`edit_content.py`／`gen.py --check` 调用）：摊平段序列、小句数 vs 锚定、中英文空格、元话语、残留标黄占位符 «/» | 不单独跑 |

**切句口径只能有一套**：`common.py` 的 `clean_text`／`parse_transcript`／`_pack` 与整理稿必须同步。曾凭记忆改成「按逗号切」，同一稿切出 686 句（台账 388），交叉验证全成假信号。

## 配置文件（`config/`）

| 文件 | 作用 |
|---|---|
| `pn_triggers.txt` | 专名抽取触发词与后缀，四段 `[org] [cite] [alias] [geo]`；宁多勿少，改表即生效 |
| `generic_words.txt` | 通用高频词，命名位置抓到时降 C 档 |
| `ascii_noise.txt` | ASR 英文碎片黑名单 |
| `suffixes.txt` / `stopwords.txt` | 行业名词后缀、口语引导词；换行业主要改这两张 |
| `aliases.txt` | 已裁定的名映射（消除改写误报）；**只有用户裁定或联网核实过的才进** |
| `aliases_pending.txt` | 待确认候选，**不生效、只提示** |
| `bad_terms.txt` | `docx_lint` 的误写清单，一行一词，判据 BAD 全清零；仓库只放 `.example.txt` |
