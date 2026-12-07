# Academic Peak · 巅峰赛排名

[打开巅峰赛排名](https://haobozhu01-cpu.github.io/academic-peak/) · [在线检索论文](https://haobozhu01-cpu.github.io/academic-peak/bibliography.html) · [读取最新数据清单](https://raw.githubusercontent.com/haobozhu01-cpu/academic-peak/main/data/manifest.json) · [查看每周更新记录](https://github.com/haobozhu01-cpu/academic-peak/actions/workflows/weekly.yml)

首页默认打开「巅峰赛排名」，可选择全球、国内、研究子领域或交叉方向。浏览器从 GitHub 读取本期论文、作者与机构数据，就地计算最多 100 名的试算榜。左栏「综合榜」下方可切换全球和国内。中英文姓名均可检索，展开学者行可查看机构及姓名来源。对缺少单位的学者，点击「Google Scholar 查单位」会直接用该学者的论文署名搜索作者。左栏入口可拖动换位，键盘也可聚焦拖动把手后按方向键。

在独立的论文书目页，选择年份即可在线检索题名、作者或刊会。每条书目保留原始来源链接，可展开查看结构化记录。其他网站可以嵌入静态网页，也可以直接读取公开 JSON。公开页面标注当前模型版本，每位作者的行内可展开查看相应论文。

[桌面浅色设计](design/desktop-light.svg) · [桌面深色设计](design/desktop-dark.svg) · [手机浅色设计](design/mobile-light.svg) · [手机深色设计](design/mobile-dark.svg)

## 当前研究方向

五个主赛道分别是模拟电路设计、数字集成电路设计、EDA、AI 算法与体系结构与芯片的协同优化设计、芯片与机器人。各方向有八个细分领域。DTCO 有单独的交叉榜及逐篇证据分析，也可选择两个细分领域对共同论文计算交叉榜。书目可跨方向，一份出版物在同一榜内只计入一次。候选匹配依赖题名、专门刊会和已核查记录，检索范围和漏收会影响结果。[五赛道及判据文件](data/focus.json) · [DTCO 逐篇证据和统计](data/dtco.json)

## 可替换的 Elo 模块

[rating-model.js](rating-model.js) 是独立评分入口，包含输入输出约定、参数与公式注释。默认 v0.1 用十年窗口内的年度发表证据拟合相互关联的等级分。初始均值 1900、标准差 200，次年保留偏离基准值的 90%，年度扰动标准差为 80。CCF B、CCF A、补充旗舰论文的试算对手分依次为 2000、2300、2500。这些数值是项目的建模假设。每位可消歧作者得到一次正证据，赛道内至少有两篇论文才进入榜单。缺少投稿失败或真实直接对阵记录，这一指标描述所收录的发表记录。

替换时保留 `globalThis.PeakRatingModel`，提供 `info`（含 id、version、title、description、notes）、`version` 及纯函数 `rank({papers, authors, region, lastYear, limit})`。输入的论文列表已经过赛道筛选，含作者顺序、全部署名数、来源与已核实展示及奖项。输出 `{eligible,totalWorks,rows}`，行结构在模块首部有完整标注。算法名称和说明随模块更新。网页和 [Worker](rank-worker.js) 负责读取与展示。[模型接口检查](tools/verify-model.cjs) 可用 `node tools/verify-model.cjs` 运行。

国内榜依据已收录的现任主机构，涵盖内地、香港、澳门、台湾。公开机构缺失可能造成漏收。平分时先比较未取整等级分，再比较论文数和稳定作者 ID。希望比较合著口径时，可为 v0.1 的 `rank` 额外传入 `credit: 'sqrt'` 或 `credit: 'fractional'`，分别给每位合作者分配 1/√n 或 1/n 的权重，其中 n 是原始署名总数。线上使用 `full`。运行 `node tools/compare-credit.cjs` 可查看使用同一批论文、只改变合著口径时，前百名单有多少人重合。

## 数据范围

数据涵盖近十个自然年，截至日期和各年份篇数见最新清单。来源包括 CCF 第七版中的 A、B 类刊会，以及 ISSCC、JSSC 和 Nature Electronics。IEEE VLSI Symposium 与 IEDM 单列 DTCO 专项，须由原论文题名或可定位的摘要提供明确的协同设计证据，同时能对应正式技术场次。TVLSI 期刊有独立来源标识。最新一期中少量目录来源没有符合条件的书目，混合会议卷存在稿型不详的情况，当年出版物也有索引时差。[目录](data/sources.json) · [实际覆盖和逐来源篇数](data/coverage.json)

Oral、Spotlight 来自 ICLR 2024 和 NeurIPS 2023 官方录用决定，逐届范围和轨道载于覆盖说明。奖项记录另包含所列 DAC、ISSCC、VLSI 届次的指定奖项。同篇论文可同时有报告及奖项记录。未标注的论文表示尚无本库已核实的标签。精选条目附逐篇中文说明及依据。[官方认定覆盖范围](data/recognition-coverage.json) · [逐篇认定](data/recognition.json) · [精选论文](data/curated.json)

## 从子网站读取

清单中的相对路径均从本仓库根目录解析。每个年度文件为 UTF-8 JSON Lines，经 gzip 压缩，总条数、字节数与 SHA-256 可用于验证。单条记录有 key、year、title、venue、authors、url 以及来源提供的 DOI。作者按原顺序列出，可提供 DBLP PID、ORCID 或 OpenAlex ID，无可核验标识时保留原署名。需要可重复结果时，可把以下地址中的 main 替换为所需提交的 SHA。

```js
const root = 'https://raw.githubusercontent.com/haobozhu01-cpu/academic-peak/main/';
const response = await fetch(new URL('data/manifest.json', root));
if (!response.ok) throw new Error('书目清单读取失败');
const manifest = await response.json();
const latest = manifest.files.at(-1);
const latestYearURL = new URL(latest.path, root);
```

```html
<iframe src="https://haobozhu01-cpu.github.io/academic-peak/"
        title="巅峰赛排名" loading="lazy"
        style="width:100%;height:85vh;border:0"></iframe>
```

另附与本期作者 ID 对应的公开机构资料，优先使用已核查的院校、雇主、实验室目录或近期官方会议资料，并保留 DBLP 标注的现任主机构作为常规来源。中文名来自经身份匹配的机构、作者或语言标注资料，按原字形显示，不推断国籍。经论文署名核实的多个作者标识在评分前合并，ISSCC 的场次导读从试算中排除。[核实的身份合并](tools/peak-data/author-aliases.json) · [本周中文姓名与来源](data/author-names.json)

机构资料可用于研究地域口径，存在缺失和更新时差。按刊会统计时，同一论文可能关联多个来源，全库按作品去重。论文全文和第三方摘要可通过原始出版链接查看。[DBLP 元数据说明](https://dblp.org/db/about/copyright.html) · [Crossref 元数据说明](https://www.crossref.org/documentation/retrieve-metadata/)

Google Scholar 的每周补查只处理当期全球综合榜前 100 名。先访问有身份依据的作者主页，再为仍缺单位者搜索作者名。未链接的候选人需要姓名与收录论文标题同时匹配。作者名片的单位保留原文和核查日期；与校方或雇主的现任资料有差异时，两项分别显示。登录或限流可能留下待核实记录。个人的自述单位可供展示，国内分区仍以能核实所在地区的主机构为准。[本期 Google Scholar 补查结果](data/scholar-profiles.json)

## 周更与复现

GitHub Actions 计划在每周日 03:00（UTC+8）启动，实际完成时间取决于上游与 GitHub 排队。刷新成功且校验通过后提交新的数据，失败时保留上期。每次提交保留可按版本读取的历史记录。当前的年份窗口随年滚动，已核实的会议荣誉按注明的届次重建。

读取全球综合榜可直接获取 [榜单 JSON](https://haobozhu01-cpu.github.io/academic-peak/data/scholar-profiles.json)。其中 `ranking` 按名次返回最多 100 行，每行含稳定 ID、姓名、Elo、论文数，以及已核查的单位和来源。`profiles` 按同一 ID 提供从 Scholar 读取的资料与日期。

只更新全球综合前 100 名的 Google Scholar 资料，可在 [GitHub Actions](https://github.com/haobozhu01-cpu/academic-peak/actions/workflows/weekly.yml) 点 **Run workflow**、勾选 **Update Google Scholar for the worldwide overall Top 100**，或从任何目录调用下列命令。该操作使用 GitHub 上的数据，完成后自动发布。

```sh
gh workflow run weekly.yml -R haobozhu01-cpu/academic-peak -f scholar_only=true
```

完整本地复现使用 Python 3.12 和 Node.js，在仓库根目录运行：

```sh
python -m pip install -r requirements.txt
python tools/peak-data/fetch.py
python tools/peak-data/affiliations.py data/peak-source
python tools/peak-data/chinese_names.py data/peak-source
python tools/peak-data/recognition.py --works data/peak-source/works.jsonl.gz
python tools/peak-data/export_corpus.py
python tools/peak-data/scholar_profiles.py data
python tools/peak-data/verify_export.py data
```
