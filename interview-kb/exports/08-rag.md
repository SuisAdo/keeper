# 08. RAG 与知识检索

## G-RAG-01. RAG 的离线入库与在线问答全链路如何拆解？面对 PDF 表格、无标题 Markdown、层级合同等不同文档，Chunk 切分与 Overlap 怎么选？

- **来源类型**：`真实面经归纳题` | **题型**：`底层原理题` | **难度**：`进阶` | **独立面经频次**：`30` 篇（MiniMax, 字节跳动, 字节跳动（剪映 CapCut）, 小米, 小红书, 快手, 拼多多, 携程, 淘天（阿里）, 百度, 科大讯飞, 网易互娱, 美团, 腾讯（IEG）, 腾讯（WXG）, 蚂蚁集团, 阿里云, 阿里巴巴（淘天））

### 1～2 分钟面试口播

> 工程上的 RAG 必须拆成**离线入库（Indexing）**和**在线问答（Querying）**两条完全解耦的链路，离线吃重算力把文档治理干净，在线追求低延迟高精准召回。

离线入库分五步：文档接入与增量去重（按内容哈希识别变更）→ 版面解析与清洗（PDF 去页眉页脚、识别双栏阅读顺序、表格转 Markdown/HTML、图片做 VLM 描述）→ 结构感知切分与元数据提取（把文件名、章节路径、生效版本、权限标签绑定到每个 Chunk）→ 向量化与倒排索引双写（Embedding 写向量库，分词写 BM25 倒排库，同时在关系/文档库里存父块原文）→ 离线质量抽检。在线问答也是五步：用户问题改写与意图路由 → 权限前置过滤下的多路召回（向量 + BM25）→ RRF 融合与 Cross-Encoder 重排 → 上下文组装（把命中的子块还原成完整父块并附出处编号）→ 带引用约束的生成与幻觉校验。

至于 Chunk 切分，核心矛盾是“检索精度要小块、生成语境要大块”，切忌所有文档一刀切固定 512 字符：
- **PDF 含跨页表格**：先做版面分析保住表格完整性，不能把表头和表体切开；大表按行组切分时每块必须重复拼接表头，并配一段表格摘要用于检索；
- **无标题长 Markdown / 技术杂记**：优先递归字符切分（按段落、换行、句号逐级回退）或语义边界切分（相邻句向量相似度骤降处切开），再配合 10%～20% 的 Overlap 缓解跨边界断句和代词指代丢失；
- **层级合同 / 法规制度**：严格按条款编号树切分，并采用 **Parent-Child（小块检索、大块召回）** 加上标题面包屑前缀（如“第 3 章 违约责任 > 3.2 赔偿上限”），既能精准命中单个条款，又能把整条前提条件和例外声明一起喂给模型，避免断章取义。

### 一、考察点

1. **端到端工程抽象**：能否清晰划分离线数据管道与在线低延迟检索管道，而不是把 RAG 讲成“调一次 Embedding 再查一次向量库”。
2. **数据质量决定上限的认知**：是否真正踩过 PDF 乱序、表格切碎、无标题长文丢上下文、合同断章取义等真实工程坑。
3. **Chunk Size 与 Overlap 的量化权衡**：理解检索粒度与生成完整度的张力，知道如何用父子索引、Contextual Retrieval 等现代手段破局。

---

### 二、核心概念与动机

为什么大模型上下文窗口已经涨到 128K～1M，企业依然广泛使用 RAG？
- **知识时效与私有性**：模型权重是静态的，企业文档每天都在改版，重新微调成本高且难以精准遗忘旧知识；
- **成本与注意力稀释**：全量灌入百万 Token 每次推理既昂贵又容易触发“Lost in the Middle”（中间信息注意力衰减）；
- **可追溯与合规审计**：RAG 可以强制要求每个结论绑定 Chunk ID、文档版本与页码出处，并按文档级 ACL 隔离访问权限。

**为什么 Chunk 切分是 RAG 成败的第一分水岭？**
- Chunk **过小**（如 100 字）：语义残缺、代词失去先行词（“该方案不支持上述场景”），生成阶段信息不足；
- Chunk **过大**（如 3000 字）：一个向量同时塞进多个主题，向量表征被平均稀释（Semantic Dilution），检索相似度下降，且浪费上下文预算。

---

### 三、底层实现原理

```mermaid
flowchart TB
    subgraph Offline["离线入库链路 (Offline Indexing Pipeline)"]
        D1["原始文档<br/>PDF / DOCX / MD / Code"] --> D2["解析与版面还原<br/>OCR / 表格提取 / 去页眉页脚"]
        D2 --> D3["文档类型路由与切分<br/>结构切分 / 语义切分 / AST切分"]
        D3 --> D4["元数据与上下文增强<br/>标题路径 + ACL标签 + 摘要前缀"]
        D4 --> D5["双路索引构建<br/>Child Chunk Embedding + BM25"]
        D4 --> D6["父块原文存储<br/>Parent Doc Store (PG/Redis/ES)"]
    end

    subgraph Online["在线问答链路 (Online Query Pipeline)"]
        Q1["用户 Query + 对话历史"] --> Q2["Query Rewrite & 路由<br/>指代消解 / 子查询拆解"]
        Q2 --> Q3["多路召回 (带 ACL 前置过滤)<br/>Dense Vector + Sparse BM25"]
        Q3 --> Q4["RRF 融合 + Cross-Encoder Rerank"]
        Q4 --> Q5["Small-to-Big 上下文组装<br/>命中 Child -> 回查 Parent + 去重排序"]
        Q5 --> Q6["Prompt 组装与带引用生成<br/>输出答案 + [出处编号]"]
    end

    D5 -. "索引服务" .-> Q3
    D6 -. "父块回查" .-> Q5
```

#### Overlap（重叠切分）的底层作用与局限
- **解决什么问题**：滑动窗口切分时，关键实体（如“Redis 集群脑裂”）可能恰好落在 Chunk A 末尾，而解决方案落在 Chunk B 开头。设置 10%～20% 的 Overlap（例如 Chunk=500 tokens，Overlap=60～100 tokens），可以让边界附近的完整语义至少在一个块内保持连续，减少跨界断句与指代断裂。
- **局限性**：Overlap 过高（>30%）会导致索引体积膨胀、Top-K 召回结果大量重复占据名额；更重要的是，Overlap 只能修补**相邻边界**，无法解决“段落离一级标题隔了两页导致失去主语”的问题——这必须靠**标题面包屑注入（Contextual Chunking）**或 **Parent-Child 索引**解决。

---

### 四、实例推演

针对三类典型棘手文档的实战切分设计：

1. **带跨页表格的 PDF 财报 / 技术规格书**
   - **反例**：用普通 `PyPDF2` 抽纯文本后按 500 字硬切，双栏错行、表格列完全错位，数字脱离表头毫无意义。
   - **正例**：先用版面识别模型（如 MinerU / Docling / PaddleOCR-Layout）区分文本块、图表、公式；表格转为保留行列结构的 Markdown/HTML。若单个表格超过 800 tokens，**按行分组切分且每组强制前置表头行**；同时生成一句自然语言表格摘要一起参与向量化，提升“某型号 Q3 毛利率是多少”类问题的命中率。
2. **无标题的长 Markdown / 历史会议纪要**
   - **反例**：指望按 `# / ##` 标题切分直接失效，整篇几万字变成一个巨块被强行截断。
   - **正例**：采用两级兜底——先用 **RecursiveCharacterTextSplitter** 按 `\n\n` → `\n` → `。` 递归回退到 400～600 tokens（Overlap 80 tokens）；若段落本身混杂多话题，升级为 **Semantic Chunking**（按句计算 Embedding 余弦相似度，在相似度跌破局部百分位阈值如 P10 时切开），并给每个块补上文档标题与时间元数据。
3. **严格层级结构的商业合同 / 法律合规条款**
   - **反例**：固定字数把“第 5.2 条 违约金比例”和“第 5.2 条但书（不可抗力免责）”切进两个块，检索漏掉免责条款导致严重法务误判。
   - **正例**：用正则/文档树解析章节号（`第X章 -> 第X.Y条 -> (1)(2)`），以**完整条款（Parent）**为单位存原文，以**子句/要点（Child）**建索引；每个 Child 前面强行拼接层级路径 `[采购主协议 > 第5条 违约责任 > 5.2 违约金]`，命中 Child 后整条 Parent 返回模型，Overlap 在结构化条款边界处设为 0 或仅在超长条款内部启用。

> **代码场景补充**：针对 Coding Agent，代码库通常不做简单按字符分块；若确需索引，应基于 **Tree-sitter AST** 按类/函数边界切分并保留导入依赖；而在实时高频修改的代码仓库中，往往优先使用 **Agentic Search（`rg` / `glob` / LSP 符号跳转）** 替代静态向量 RAG，避免索引滞后。

---

### 五、方案对比

| 切分策略 | 实现复杂度 | 语义完整度 | 适用文档类型 | 主要缺点与避坑点 |
| :--- | :--- | :--- | :--- | :--- |
| **固定长度 + Overlap** | 低 | 低 | 结构极差、无标点 OCR 文本兜底 | 容易切断句子和表格，不适合作为企业主方案 |
| **递归字符切分（Recursive）** | 低 | 中 | 通用散文、无标题 Markdown、博客 | 仅看分隔符不看语义，话题突变处仍可能混在同一块 |
| **文档结构感知切分** | 中 | 高 | 带标题 Markdown、Word、层级合同、AST 代码 | 遇到超大单节仍需结合递归切分做二次拆分 |
| **语义切分（Semantic Chunking）** | 中高 | 较高 | 无标题长访谈、会议纪要、多话题杂文 | 离线 Embedding 计算开销大，相似度阈值需按语料调参 |
| **Parent-Child（父子索引）** | 中 | **极高** | 合同法规、技术文档、企业 SOP | 需维护父子 ID 映射与去重逻辑，在线多一次父块回查 |
| **Contextual Retrieval（上下文前缀增强）** | 高 | **极高** | 跨段落指代密集的财报、架构文档 | 离线需用小模型为每个 Chunk 生成 50 字定位摘要，入库成本上升（可用 Prompt Cache 降本） |

---

### 六、工程实现

#### Python：层级结构 + Parent-Child + 面包屑增强切分核心代码

```python
import hashlib
import re
from dataclasses import dataclass, field


@dataclass
class ParentChunk:
    parent_id: str
    doc_id: str
    breadcrumb: str
    content: str
    acl_roles: list[str] = field(default_factory=list)


@dataclass
class ChildChunk:
    child_id: str
    parent_id: str
    embed_text: str  # 拼接了面包屑，专用于高精度向量+BM25检索
    raw_text: str


def split_markdown_parent_child(
    doc_id: str,
    doc_title: str,
    text: str,
    acl_roles: list[str],
    child_max_chars: int = 320,
    overlap_chars: int = 60,
) -> tuple[list[ParentChunk], list[ChildChunk]]:
    """按 Markdown 标题树生成父块，再递归滑窗生成带面包屑前缀的子块。"""
    heading_stack: list[tuple[int, str]] = [(0, doc_title)]
    sections: list[tuple[str, str]] = []
    buf: list[str] = []

    def flush():
        body = "\n".join(buf).strip()
        if body:
            crumb = " > ".join(title for _, title in heading_stack)
            sections.append((crumb, body))
        buf.clear()

    for line in text.splitlines():
        m = re.match(r"^(#{1,4})\s+(.+)$", line.strip())
        if m:
            flush()
            level, title = len(m.group(1)), m.group(2).strip()
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
        else:
            buf.append(line)
    flush()

    parents: list[ParentChunk] = []
    children: list[ChildChunk] = []

    for idx, (crumb, body) in enumerate(sections):
        pid = hashlib.sha1(f"{doc_id}:{idx}:{crumb}".encode()).hexdigest()[:16]
        parents.append(ParentChunk(pid, doc_id, crumb, body, acl_roles))

        # 若父块本身较短，直接作为单个子块；否则按句边界滑窗切分
        start = 0
        sub_idx = 0
        while start < len(body):
            end = min(len(body), start + child_max_chars)
            if end < len(body):
                # 尽量回退到句号/换行，避免硬劈半句话
                cut = max(body.rfind("。", start, end), body.rfind("\n", start, end))
                if cut > start + child_max_chars // 2:
                    end = cut + 1
            seg = body[start:end].strip()
            if seg:
                cid = f"{pid}_{sub_idx}"
                embed_text = f"[路径: {crumb}]\n{seg}"
                children.append(ChildChunk(cid, pid, embed_text, seg))
                sub_idx += 1
            if end >= len(body):
                break
            start = max(end - overlap_chars, start + 1)

    return parents, children
```

---

### 七、易混淆点

1. **误区：Chunk Size 存在一个全局最优经验值（比如永远设 512 tokens）。**
   - **纠正**：Chunk Size 强依赖文档形态、查询类型（精准查数值 vs 宏观总结）和 Embedding 模型有效窗口（许多中文短文本模型超过 512 tokens 后尾部截断或表征退化）。正确做法是按文档类型分级路由，并用离线评测集（Recall@K / MRR / Context Precision）实测选定。
2. **误区：把 PDF 解析当成小事，直接上 `pypdf` 抽文字就调模型。**
   - **纠正**：线上 RAG Badcase 里往往超过一半源自**脏数据解析**（双栏串行、页眉页脚污染、合并单元格表格错位、扫描件漏 OCR）。把解析做好往往比换一个更贵的 Rerank 模型收益大得多。

---

### 八、高频连续追问

1. **追问**：*“Parent-Child 索引里，如果 3 个命中的 Child 都属于同一个 Parent，直接回查会不会把同一段大文本塞给 LLM 三次？”*
   - **思路**：绝对不能重复塞入。回查阶段要按 `parent_id` 聚合去重，以该 Parent 旗下所有命中 Child 的最高分（或加权分）作为 Parent 排序分，并设置总 Token 预算上限，超出时按分截断或压缩。
2. **追问**：*“代码检索为什么很多 Coding Agent（如 Claude Code、Keeper）优先用 grep/AST 工具而不是传统向量 RAG？”*
   - **思路**：代码对精确符号名、调用链和行号极度敏感，且在研发过程中随时在改——向量索引一旦滞后就会召回旧代码误导模型，而精确关键词搜索（`rg`）+ 目录结构探索 + 符号定义跳转零延迟、零索引维护成本、100% 反映当前工作区真相；只有面对千万行跨仓库只读历史代码或自然语言找业务入口时，向量/混合索引才作为补充手段。

---

## G-RAG-02. 为什么需要 BM25 + 向量混合检索与 RRF 融合？Query Rewrite 改写偏移怎么办？Rerank 什么时候必须加、什么时候可以不加？

- **来源类型**：`真实面经归纳题` | **题型**：`底层原理题` | **难度**：`深入` | **独立面经频次**：`18` 篇（MiniMax, 京东, 字节跳动, 字节跳动（剪映 CapCut）, 字节跳动（抖音开发）, 字节跳动（抖音）, 快手, 拼多多, 理想汽车, 百度, 网易互娱, 美团, 蚂蚁集团, 通义千问（阿里））

### 1～2 分钟面试口播

> 单用向量检索或单用关键词检索都有明显盲区，所以工业界 RAG 几乎标配“BM25 + 向量混合检索”。向量检索基于稠密语义表示，擅长同义改写、跨词语义匹配（比如“电脑蓝屏”匹配“系统崩溃报错”），但对专有名词、错误码、接口名、型号、精确数字非常钝感；而 BM25 基于词频 TF、逆文档频率 IDF 和文档长度归一化，刚好对字面精确匹配极度敏感，尤其是标题、代码符号、错误码和业务术语字段。两者天然互补。

但是 BM25 打分范围是无界正数（比如 0 到 35），向量余弦相似度在 [-1, 1] 之间，量纲和分布完全不同，直接线性加权极难调参且换模型就崩。所以我们用 **RRF（Reciprocal Rank Fusion，倒数排名融合）**：完全不依赖原始绝对分数，只看文档在每一路召回中的名次，套公式 $\sum \frac{1}{k + \text{rank}_i}$（平滑常数 $k$ 常用 60）。它在数学上把高排名优势放大、把噪声长尾压平，而且多路同时命中的文档会获得叠加高分，零训练、免归一化。

关于 **Query Rewrite 改写偏移**（比如多轮指代消解把原意改歪，或强行扩写丢掉了关键实体），核心防线有三条：第一，**永远保留原始 Query 作为并列召回一路**，改写词只做增量补充而不是替换原文；第二，把改写约束为结构化输出（明确拆出“原词实体锁保留列表 + 消解后独立问句”），禁止编造实体；第三，设置实体留存率与语义相似度下限校验，发现改写丢了关键型号/错误码或偏移过大直接降级回原始 Query。

最后说 **Rerank（Cross-Encoder 重排）**的取舍：双塔 Embedding 在检索时 Query 和文档彼此独立编码，损失了细粒度词间交互；Cross-Encoder 把 Query 和候选文档拼在一起做全注意力交叉打分，精度显著更高但延迟也高。因此**必须加**的场景是多路粗召回候选多（Top 30~100）、文档相似度高且容易混淆、需要严格压缩喂给 LLM 的 Top 3~5 以降低幻觉和成本；而**可以不加**的场景是对延迟极度敏感（如 <100ms 实时补全）、知识库极小/结构高度区分、或首路精确命中已具备极高置信度（如精确错误码直达 FAQ）时，可走置信度门控跳过 Rerank。

### 一、考察点

1. **检索底层原理**：是否真正理解 BM25 公式与双塔稠密向量的能力边界，以及 RRF 为什么比直接加权分数更稳健。
2. **防御式工程思维**：面对 Query Rewrite 带来的“幻觉扩写/实体丢失”副作用，能否给出可落地的纠偏与兜底机制。
3. **成本与延迟权衡（Trade-off）**：不盲目堆砌组件，能结合 Cross-Encoder 计算复杂度讲清楚 Rerank 的启用与跳过条件。

---

### 二、核心概念与动机

#### 1. BM25 与向量检索为什么必须互补？
- **BM25 核心原理**：对 Query 中每个词项 $q_i$ 计算打分并求和：
  $$\text{Score}(D, Q) = \sum_{i} \text{IDF}(q_i) \cdot \frac{f(q_i, D) \cdot (k_1 + 1)}{f(q_i, D) + k_1 \cdot \left(1 - b + b \cdot \frac{|D|}{\text{avgdl}}\right)}$$
  - 词频饱和项（$k_1 \approx 1.2 \sim 2.0$）防止堆砌关键词刷分；
  - 文档长度归一化（$b \approx 0.75$）避免长文档天然占便宜；
  - $\text{IDF}$ 给罕见词（如 `ERR_CONN_RESET`、`JDK21`、`订单号 9527`）极高权重。
  - **短板**：词汇鸿沟（Vocabulary Mismatch），字面不重合就得 0 分。
- **稠密向量检索（Dense Embedding）**：通过 Bi-Encoder（双塔模型）把 Query 和 Chunk 映射到同一语义空间计算余弦/内积相似度。
  - **强项**：跨表述语义泛化（“怎么请年假”命中“带薪休假审批流程”）。
  - **短板**：对未登录词、内部缩写、精确数字编号、长尾实体区分度弱，且双塔缺乏 Query-Doc Token 级细粒度交互。

---

### 三、底层实现原理

```mermaid
flowchart LR
    Q0["用户输入 + 对话历史"] --> RW["Query Rewrite<br/>指代消解 / 子查询拆解"]
    RW --> G{"实体留存 & 偏移校验"}
    G -- "通过" --> Qset["原始Query + 改写Query(s)"]
    G -- "偏移超阈值: 降级" --> Qraw["仅使用原始Query"]

    Qset --> R1["Dense 向量召回 Top 50<br/>(HNSW / IVF)"]
    Qset --> R2["BM25 倒排召回 Top 50<br/>(标题加权 + 正文 + 术语表)"]
    Qraw --> R1
    Qraw --> R2

    R1 --> RRF["RRF 倒数排名融合<br/>score = sum(w / (k + rank))"]
    R2 --> RRF
    RRF --> Gate{"Rerank 门控<br/>延迟预算 & 置信度检查"}
    Gate -- "需精排" --> RR["Cross-Encoder Rerank<br/>Top 30 -> Top 5"]
    Gate -- "高置信/低延迟直通" --> Out["Top 5 上下文组装"]
    RR --> Out
```

#### 1. RRF（Reciprocal Rank Fusion）数学细节
给定多路召回结果列表 $L_1, L_2, \dots, L_m$，某文档 $d$ 的融合得分为：
$$\text{RRF}(d) = \sum_{j=1}^{m} \frac{w_j}{k + \text{rank}_j(d)}$$
- 默认 $k = 60$（学术与工业界经典平滑值）：防止单路第 1 名（$1/61$）以压倒性分差直接碾压两路同时排第 3 名（$2/63$）的共识结果；
- **业务加权扩展**：当场景偏重代码/错误码时可调高 BM25 权重 $w_{\text{bm25}}$；偏重自然语言客服问答时调高向量权重 $w_{\text{dense}}$。

#### 2. Query Rewrite 偏移防线设计
多轮对话中用户问“那它的并发上限呢？”，必须结合上文改写为“Redis Cluster 单分片的并发上限是多少？”，但 LLM 改写常出现三类偏移：
1. **实体丢失**：把原文里的版本号 `v2.4`、报错码 `ORA-01555` 改丢了；
2. **过度发散/幻觉补全**：把用户没提的假设强行写进改写词（HyDE 常见坑）；
3. **意图漂移**：把“如何排查”改成“原理解析”。

**工程治理四件套**：
- **双轨并发召回（保底原句）**：改写后的 Query 与原始 Query 同时召回参与 RRF，改写只增召回不毁底线；
- **规则前置 + 实体锁（Entity Lock）**：用正则/NER 抽取出原文中的数字、错误码、驼峰标识符、专有名词，校验改写结果是否完整保留；
- **多轮消解轻量化**：仅当检测到代词/省略句/低字数追问时才触发 LLM Rewrite，首轮完整问题直接跳过省掉 200~400ms 延迟；
- **语义偏移熔断**：计算原句与改写句 Embedding 相似度（针对单轮扩写场景），若跌破安全阈值则回退原句。

---

### 四、实例推演

假设用户在技术支持群里提问：*“线上支付网关报 `GW-4092` 导致回调超时，怎么快速恢复？”*

1. **单用向量检索**：Embedding 模型不认识公司私有码 `GW-4092`，把注意力全放在“支付网关”“回调超时”，召回了一堆普通网络超时排查手册，排名前 5 全不含 `GW-4092` 的专属应急预案。
2. **BM25 字段加权召回**：我们在 ES/OpenSearch 中对 `title^3`、`error_codes^5`、`body^1` 建立倒排并配置领域自定义词典（避免把 `GW-4092` 拆碎），`GW-4092` 应急预案文档稳居 BM25 第 1 名。
3. **RRF 融合**：
   - 预案文档 A：BM25 第 1 名 + 向量第 8 名 → $\frac{1}{61} + \frac{1}{68} = 0.0311$；
   - 通用超时文档 B：向量第 1 名 + BM25 未命中 → $\frac{1}{61} = 0.0164$；
   - 预案 A 以近 2 倍分差稳居第 1。
4. **Rerank 精排与阈值截断**：把 RRF Top 30 送入 Cross-Encoder（如 BGE-Reranker-v2-m3），将真正讲“快速恢复步骤”的段落排到 Top 1~3，把讲“历史架构背景”的段落压到后面并按分数下限（如 `< 0.35`）直接过滤，避免噪声塞进 LLM 引发幻觉。

---

### 五、方案对比

#### Rerank 什么时候必须加 vs 什么时候可以不加？

| 决策维度 | **必须加 Rerank** | **可以不加（或门控跳过）Rerank** |
| :--- | :--- | :--- |
| **候选集规模与混杂度** | 多路召回合并 Top 30～100，存在大量主题相近的干扰块 | 知识库很小（< 几千条 FAQ）且区分度极高 |
| **查询复杂度** | 多条件约束、否定句（“**不含**某项的套餐”）、细粒度比较 | 精确 ID/错误码直达、单一关键词查表 |
| **端到端延迟预算** | 允许 50～200ms 精排耗时（大多数对话/知识问答场景） | 极低延迟 SLA（如 < 100ms 实时联想、高 QPS 轻量检索） |
| **下游模型成本敏感度** | 下游是昂贵的大模型，精排把 Top 20 压到 Top 5 可省大量输入 Token 且降幻觉 | 上游已通过强规则或元数据过滤只剩 3～5 条候选 |
| **推荐折中策略** | **动态门控**：若 Top 1 精确命中且分差显著（高 Margin）直接跳过；否则走轻量 Reranker | 若无 GPU 资源，可用特征加权（时效衰减 + 标题命中 + 权威度）替代部分重排 |

---

### 六、工程实现

#### Python：带权重 RRF 融合 + 实体锁防偏移 Rewrite 校验

```python
import re
from collections import defaultdict


def weighted_rrf_fuse(
    ranked_lists: list[tuple[list[str], float]],
    k: int = 60,
    top_n: int = 30,
) -> list[tuple[str, float]]:
    """
    多路倒数排名融合。
    ranked_lists: [(doc_ids_ordered, weight), ...]
    """
    scores: dict[str, float] = defaultdict(float)
    for doc_ids, weight in ranked_lists:
        seen: set[str] = set()
        for rank, doc_id in enumerate(doc_ids, start=1):
            if doc_id in seen:
                continue  # 防止同一路内部重复 Chunk 刷分
            seen.add(doc_id)
            scores[doc_id] += weight / (k + rank)
    return sorted(scores.items(), key=lambda x: x[1], reverse=True)[:top_n]


ENTITY_PATTERN = re.compile(r"\b(?:[A-Z]{2,}-\d+|v\d+(?:\.\d+)+|[A-Za-z]+_[A-Za-z0-9_]+)\b")


def validate_rewrite(original_query: str, rewritten_query: str) -> str:
    """实体锁校验：若 LLM 改写丢失了错误码/版本号/符号名，立即回退原始 Query。"""
    if not rewritten_query or len(rewritten_query.strip()) < 2:
        return original_query
    required_entities = set(ENTITY_PATTERN.findall(original_query))
    missing = [e for e in required_entities if e not in rewritten_query]
    if missing:
        # 降级策略：保留改写语义的同时强行拼回丢失实体，或直接回退原句
        return f"{original_query} ({rewritten_query})"
    return rewritten_query
```

---

### 七、易混淆点

1. **误区：RRF 的 $k=60$ 是越小越好，越小越突出第 1 名。**
   - **纠正**：$k$ 过小（如 $k=1$）会导致某一路偶然排第 1 的噪声得分高达 $0.5$，直接盖过其他两路稳居第 2、第 3 名的真实答案，丧失多路共识抗噪意义；$k$ 过大则不同名次差距趋近于 0。工业实践一般从 $k=60$ 起步，仅在极短候选列表（Top 10）下小幅微调到 20～40。
2. **误区：有了向量 Rerank 就不用建好 BM25 分词器了。**
   - **纠正**：Rerank 只能重排**粗召回送进来的候选集**（Recall 天花板由粗召回决定）。如果中文自定义专有名词、错误码在 BM25 分词阶段就被切碎，导致目标文档连粗召回 Top 50 都没进去，后面再强的 Cross-Encoder 也无能为力。

---

### 八、高频连续追问

1. **追问**：*“BM25 召回在你们项目里具体针对哪些字段做匹配？中文分词遇到行业黑话怎么办？”*
   - **思路**：按字段权重分域建索引，通常 `title / section_breadcrumb` 给高权重（如 3x），`code_symbols / error_codes / tags` 走 `keyword` 或自定义正则分词给最高权重（5x），`body` 走标准分词（1x）。行业黑话和内部系统代号维护一份可热更新的用户词典（IK / Jieba 自定义词库），并在入库时同步做大小写归一化与同义词表扩展。
2. **追问**：*“Rerank 分数怎么定截断阈值？不同 Query 的 Cross-Encoder 分数分布不一致怎么办？”*
   - **思路**：不要只靠一个写死的绝对阈值（因为难问题所有文档分都偏低，容易全截空；简单问题可能前 10 个分都很高）。生产上采用**三层组合截断**：① 绝对下限底线（过滤明显不相关噪声）；② 相对分差截断（`score >= top1_score - delta` 或寻找相邻分差最大断崖点）；③ 保底最小条数与总 Token 预算上限，无高置信文档时允许触发拒答或二次检索（Agentic RAG）。

---

## G-RAG-03. 企业级 RAG 如何做权限过滤（前置 ACL vs 后置过滤）、多知识库路由，以及召回效果差时如何分阶段区分召回问题与生成问题？

- **来源类型**：`真实面经归纳题` | **题型**：`故障排查题` | **难度**：`深入` | **独立面经频次**：`5` 篇（字节跳动, 小米, 美团, 蚂蚁集团）

### 1～2 分钟面试口播

> 企业级 RAG 从 Demo 走向生产，最容易出事故的就是**权限越权泄露**、**多库噪声串扰**和**效果差时盲目改 Prompt**这三个问题。

先说**权限过滤（ACL）**：一定要优先做**前置过滤（Pre-filtering）**，绝不能只在召回 Top-K 后做后置过滤。后置过滤有两个致命硬伤：一是如果最相关的 Top 10 文档恰好都是高密级文件，后置全被过滤掉，最终返回给普通员工的是空结果或毫不相干的低分文档（Recall 坍塌）；二是即使模型没直接输出原文，也可能因为缓存/统计侧信道产生越权隐患。工程落地是把文档的 `tenant_id`、`dept_ids`、`role_ids` 作为元数据标量索引写进向量库和 ES，查询时按用户身份令牌把过滤条件直接下推到 HNSW/IVF 索引扫描阶段；对于权限变更极快的大文档库，可以结合“粗粒度租户前置隔离 + 文档级实时 ACL 服务二次校验”的双保险。

再说**多知识库路由**：不要把所有业务库一股脑全量检索，既慢又串味。通常用三层路由：先做确定性元数据过滤（按当前频道/产品线/用户显式 `@` 指定）；再由轻量分类器或路由 Agent 根据各知识库的摘要元数据（Name + Description + 典型问题样例）选出 Top 1～2 目标库并发检索；不同知识库的召回结果因底层语料分布和打分基准不同，跨库合并时不要直接比裸向量分，而是先按单库归一化或走跨库统一 Cross-Encoder Rerank 再做配额融合。

最后是**效果差的分阶段排查方法论**，核心是把“检索问题”和“生成问题”彻底切开，绝不瞎改 Prompt：
1. 先查**离线数据层**：目标答案到底入库没有？是不是 PDF/表格解析乱码、版本过期被旧文档覆盖，或者被切碎成了断章？
2. 再查**召回与重排层**：看粗召回 Top 50 里有没有标准答案（Hit@50）？如果 Top 50 就没有，是 Query Rewrite 偏了、分词/Embedding 盲区或 ACL 过滤错杀；如果 Top 50 有但最终 Top 5 没有，则是 RRF 权重或 Rerank 排序/截断阈值有问题；
3. 最后查**生成层**：如果正确文档已经稳稳进了送给 LLM 的 Context，但答案依然编造、漏答或引用错位，这才属于生成问题（如上下文过长导致注意力稀释、新旧冲突文档没标生效时间、System Prompt 缺少“无依据则拒答”约束或模型推理能力不足）。

### 一、考察点

1. **企业级安全意识**：能否从底层索引检索机制（HNSW 图遍历退化与 Recall 坍塌）讲透 Pre-filtering vs Post-filtering 的取舍。
2. **多库协同治理能力**：面对多个异构知识库，如何避免路由失准与跨库分数不可比。
3. **科学归因与排错框架**：遇到 Badcase 时是否能像排查微服务故障一样，分阶段打点观测、定位根因（Data → Retrieval → Rerank → Generation），并用多维指标验证。

---

### 二、核心概念与动机

在企业真实环境中，知识库往往横跨研发文档、HR 制度、财务审批、客户合同等多个敏感域：
- **安全红线**：实习生问“今年全员调薪比例是多少”，绝不允许检索到高管密级的薪酬池测算表。
- **版本冲突**：2024 年报销旧制度与 2026 年报销新制度同时在库里，若无生效时间（`effective_at`）、状态（`active / deprecated`）与审核流，模型必然张冠李戴。
- **归因陷阱**：线上用户反馈“RAG 答错了”，80% 的初学者第一反应是调 Prompt 温度或重写提示词，结果根本问题是目标文档压根没召回进来。

---

### 三、底层实现原理

#### 1. 企业级权限过滤 + 多库路由全链路

```mermaid
flowchart TB
    U["用户 Query + Auth Token"] --> Auth["身份解析层<br/>tenant_id / dept_ids / role_ids"]
    U --> Router{"多知识库路由<br/>规则硬绑定 -> 轻量意图路由"}

    Router --> KB1["研发文档库<br/>(ES + Milvus/PGVector)"]
    Router --> KB2["HR/财务制度库<br/>(ES + Milvus/PGVector)"]

    Auth -- "Pre-filter 标量条件<br/>status='active' AND acl∩user_roles!=∅" --> KB1
    Auth -- "Pre-filter 标量条件" --> KB2

    KB1 --> Merge["跨库合并 + 实时 ACL 二次校验<br/>(防权限同步延迟泄露)"]
    KB2 --> Merge
    Merge --> RR["统一 Cross-Encoder Rerank<br/>+ 新旧版本时间衰减加权"]
    RR --> Gen["带出处引用生成 + Faithfulness 核查"]
```

#### 2. 前置 ACL（Pre-filtering）vs 后置过滤（Post-filtering）底层机理

- **Post-filtering（后置过滤）**：先无视权限做 ANN 向量检索取 Top $K$，再在应用层丢弃用户无权的文档。
  - **致命缺陷**：若某部门只对全库 1% 的文档有权限，Top 50 过滤后极大概率只剩 0 条（召回坍塌）。即便把 $K$ 盲目放大到 5000，查询延迟和内存也会爆炸。
- **Pre-filtering（前置过滤）**：先用倒排/位图（Bitmap / Roaring Bitmap）标出用户有权访问的文档集合 $S$，再仅在 $S$ 内检索。
  - **底层挑战与解法**：早期 HNSW 索引在极端低选择率（如 $S$ 仅占全库 0.5%）下做严格前置过滤时，图上大量邻接点被屏蔽会导致“图断连”，反而找不全近邻。现代向量库（Milvus / Qdrant / Elasticsearch dense_vector / pgvector iterative scan）通过 **Single-stage Filtered ANN / Iterative Scan / 选择率自适应退化为暴力精确扫描（Brute-force）** 解决了该问题：当权限过滤后剩余文档数少于阈值（如 < 2000 条）时直接跳过图索引做精确 SIMD 扫描，既快又 100% 精准。
- **权限实时同步难题**：文档 ACL 在上游 OA/飞书变更后，向量库标量更新可能存在秒级～分钟级延迟。最佳实践是**粗粒度前置隔离（租户/部门/密级，保证高召回与性能）+ 最终 Top-N 实时权限中心二次复核（零越权泄露）**。

---

### 四、实例推演

#### 实战：某 RAG Badcase 的四段漏斗排查法

用户提问：*“海外差旅住宿报销标准在 2026 年调整后是多少美元？”*，系统回答：*“标准为每天 120 美元（实际已涨到 180 美元）。”*

按四阶段逐层排查：
1. **Stage 1：数据源与索引检查（Ingestion Audit）**
   - 直接按 `doc_id` 查存储库：2026 新制度是否已入库？检查发现已入库，但 2024 旧制度的 `status` 仍为 `active` 未下线！
   - 若新制度根本没入库或表格里 `180` 解析成了乱码，直接锁定为**离线数据层问题**。
2. **Stage 2：粗召回检查（Retrieval Audit — `Recall@50`）**
   - 离线重放原始 Query 与改写后 Query，检查粗召回 Top 50：2026 新制度 Chunk 排第 14 名，2024 旧制度排第 2 名（因为旧制度标题直接包含“海外差旅住宿报销标准”，新制度标题叫《2026 Q1 差旅费管理办法修订通知》）。
   - 结论：**粗召回没丢，但旧文档字面更匹配，且缺乏时效/版本覆盖治理**。
3. **Stage 3：精排与组装检查（Rerank & Context Audit — `Hit@5 / MRR`）**
   - 查看送入 LLM 的 Top 5：第 1 名是 2024 旧文档，第 4 名是 2026 新文档，但元数据里**没把生效日期拼接到给 LLM 看的文本里**。
   - 结论：**排序特征缺时效加权 + 上下文元数据缺失**。
4. **Stage 4：生成层检查（Generation Audit — `Faithfulness`）**
   - 若把 2026 新文档（且带明确日期）单独放第 1 名送给 LLM 后，模型仍然答错或混编，才定位为**生成问题**（Prompt 未指示“多版本冲突时以最新生效日期为准”或模型指令遵循差）。

---

### 五、方案对比

#### 1. 权限过滤方案对比

| 方案 | 安全性 | 召回率稳定性 | 查询性能 | 权限实时变更成本 | 适用场景 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **纯后置过滤（Post-filter）** | 中（有侧信道风险） | **极差**（易召回坍塌） | 高（但结果不可用） | 极低 | 仅限极少数内部原型，**严禁用于多租户生产** |
| **纯前置过滤（Pre-filter）** | 高 | 高（需支持 Filtered ANN） | 较高（需做好元数据索引） | 中（需同步更新向量库标量） | 租户/部门/角色级相对稳定的权限体系 |
| **租户分片/分区（Partition）+ 前置 ACL + Top-N 实时复核** | **极高** | **极高** | **高** | **低**（实时复核兜底延迟） | **企业级多租户生产推荐架构** |

#### 2. 检索 vs 生成环节多维评测指标（不止 `Hit@5`）

| 评估阶段 | 核心指标 | 物理含义 | 暴露的问题类型 |
| :--- | :--- | :--- | :--- |
| **粗召回** | `Recall@K`、`Hit@K` | Top-K 是否包含全部/至少一个关键证据块 | 切分过碎、分词盲区、Embedding 弱、Query 改写偏移 |
| **排序质量** | `MRR`、`NDCG@K` | 正确证据块是否排在最前面 | 混合检索权重失衡、Rerank 模型选型或阈值不当 |
| **上下文信噪比** | `Context Precision` | 送进 Prompt 的 K 块里有多少真正有用 | 噪声过多、Top-K 过大导致 Lost in the Middle |
| **生成忠实度** | `Faithfulness`（无幻觉） | 回答中的每条断言是否都能从召回上下文推出 | 模型脑补、无依据强答、忽略上下文 |
| **答案完备度** | `Answer Relevance / Correctness` | 回答是否准确、完整、直接回应用户问题 | Prompt 约束过死或过松、多跳推理能力不足 |

---

### 六、工程实现

#### Java：多知识库并发路由 + 粗粒度前置过滤 + 实时 ACL 二次复核骨架

```java
public class EnterpriseRagRetriever {
    private final KbRouter router;
    private final Map<String, VectorSearchClient> kbClients;
    private final RealtimeAclService aclService;
    private final CrossEncoderReranker reranker;

    public List<RetrievedChunk> retrieve(String query, UserContext user, int finalTopK) {
        // 1. 路由选择目标知识库（规则硬绑定优先，其次轻量分类器选 Top 2）
        List<String> targetKbs = router.selectKnowledgeBases(query, user);

        // 2. 构造前置过滤条件：租户硬隔离 + 仅生效文档 + 角色粗粒度交集
        SearchFilter preFilter = SearchFilter.builder()
                .tenantId(user.getTenantId())
                .status("ACTIVE")
                .anyOfAclTags(user.getRoleAndDeptTags())
                .build();

        // 3. 虚拟线程/异步并发多库粗召回
        List<CompletableFuture<List<RetrievedChunk>>> futures = targetKbs.stream()
                .map(kbId -> CompletableFuture.supplyAsync(
                        () -> kbClients.get(kbId).hybridSearch(query, preFilter, 30)
                ))
                .toList();

        List<RetrievedChunk> merged = futures.stream()
                .map(CompletableFuture::join)
                .flatMap(List::stream)
                .toList();

        // 4. 实时 ACL 二次校验（兜底上游权限撤销到索引同步之间的窗口期）
        Set<String> allowedDocIds = aclService.batchCheckReadable(
                user.getUserId(),
                merged.stream().map(RetrievedChunk::getDocId).collect(Collectors.toSet())
        );
        List<RetrievedChunk> safeCandidates = merged.stream()
                .filter(c -> allowedDocIds.contains(c.getDocId()))
                .toList();

        // 5. 跨库统一 Cross-Encoder 重排，避免不同库原始分不可比
        return reranker.rerank(query, safeCandidates, finalTopK);
    }
}
```

---

### 七、易混淆点

1. **误区：把多个知识库的 Top-5 按各自的向量相似度直接排序合并。**
   - **纠正**：不同知识库甚至可能用了不同切分粒度、不同语料分布乃至不同 Embedding 模型，A 库 0.78 分的余弦相似度未必比 B 库 0.72 分更相关。跨库合并必须经过**统一的 Cross-Encoder Rerank**（或统一基准的 RRF），不能直接拼裸分。
2. **误区：知识库里只要新增了新版文档，RAG 就能自动忽略旧版。**
   - **纠正**：旧版文档往往和历史高频提问字面高度吻合，很容易在召回分上打败新版。必须建立**文档生命周期管理**：同文档逻辑 ID 覆盖更新时将旧版置为 `DEPRECATED` 或物理软删，同时在生成 Prompt 中注入 `updated_at` 并显式声明“冲突时以最新版本为准”。

---

### 八、高频连续追问

1. **追问**：*“如果某家大企业有几百万篇文档、每个文档单独配了细粒度个人白名单（几百人），没法全塞进向量库标量字段里怎么办？”*
   - **思路**：采用 **ReBAC / 权限分组折叠（Permission Group Folding）**：将细粒度个人列表抽象为稳定的权限组/空间 ID（如飞书知识空间 ID、项目群组 ID）写入向量库做前置过滤，大幅压缩倒排标签基数；对极少数文档级特例拒绝（Deny List）在召回 Top 50 后通过高性能实时权限服务（如 SpiceDB / Zanzibar 架构或 Redis 缓存）做毫秒级二次过滤。
2. **追问**：*“知识库内容本身可能有错误或者过期，除了技术手段，审核与更新闭环怎么做？”*
   - **思路**：入库前做自动化质检（重复度检测、结构完整性、敏感词扫描）+ 高敏感业务库走人工审批发布流（Draft → Review → Published）；上线后结合用户点踩、引用频次与“零命中 Query 日志”自动触发知识运营巡检，定位缺失文档与冲突条目并回流修正。

---

## G-RAG-04. GraphRAG 与知识图谱 / Ontology 建模如何与普通向量 RAG 协同？如何权衡成本与版本冲突？

- **来源类型**：`真实面经归纳题` | **题型**：`技术对比题` | **难度**：`深入` | **独立面经频次**：`3` 篇（字节跳动（剪映 CapCut）, 通义千问（阿里）, 阿里云）

### 1～2 分钟面试口播

> 普通向量 RAG 擅长“语义相似的局部片段召回”，但一旦遇到跨文档多跳关系、全局总结（比如“总结近半年影响支付链路的全部配置变更”）或者工作流节点依赖，单纯 Top-K 切片就会漏掉关键路径。 GraphRAG 通过在离线阶段用 Ontology（本体）定义实体类型、关系和属性约束，让大模型辅助抽取草稿并经人工/规则校验消歧后写入图库（如 Neo4j），在线查询时按意图做路由器分流：事实点查走 BM25+向量混合检索，多跳依赖/全局归纳走图遍历或社区摘要，最后通过 RRF 融合并按文档版本号和生效时间硬过滤掉旧版冲突规范。 但 GraphRAG 建图 Token 成本高、实体消歧难、维护复杂，所以绝不该每个 Query 都盲目走图——工程上一定要按问题类型动态路由，并用离线召回率和延迟成本做 ROI 评估。

### 一、考察点

1. **边界判断能力**：能否说清 GraphRAG 真正比向量 RAG 强的场景（多跳关联、依赖推理、全局摘要），而不是盲目堆新技术。
2. **Ontology（本体）与抽取治理**：如何控制 LLM 抽图谱产生的实体冗余、同义词分裂与关系幻觉。
3. **成本与时效取舍**：建图成本高、文档日更且新旧版本冲突时，如何增量维护并过滤过期节点。

---

### 二、核心架构与混合路由流程

```mermaid
flowchart LR
    Q["用户 Query"] --> R["意图路由器\n(规则/轻量模型)"]
    R -->|"单跳事实 / 精确条款"| V["混合向量链路\nBM25 + Dense"]
    R -->|"多跳关系 / 依赖 / 全局归纳"| G["GraphRAG 链路\nNeo4j 子图遍历 / 社区摘要"]
    V --> F["RRF 融合 + 版本/TTL 硬过滤\n(剔除 deprecated 旧规范)"]
    G --> F
    F --> RR["Rerank + 带出处注入 LLM"]
```

---

### 三、普通 RAG vs GraphRAG vs 混合路由对比

| 维度 | 普通向量 RAG | GraphRAG（图谱 + 社区摘要） | 混合路由（推荐） |
| :--- | :--- | :--- | :--- |
| **擅长问题** | 局部事实检索、FAQ | 多跳关系、影响面分析、全局归纳 | 兼顾两类 |
| **建库成本** | 低（切块 + Embedding） | 高（LLM 抽实体/关系 + 消歧 + 社区聚类） | 中（仅核心域建图） |
| **增量更新** | 简单（按文档 ID 增删） | 较难（需处理孤儿节点、关系失效与版本链） | 核心实体强维护 |
| **在线延迟** | 低（20–100ms） | 中高（图查询 + 子图裁剪/摘要） | 按路由按需付出 |
| **典型误召风险** | 缺少跨段关系 | 配套节点（如 B 伴随 A）误塞进工作流 | 用关系白名单约束 |

---

### 四、Ontology 建模与实体消歧落地要点

- **先定 Ontology Schema，再让 LLM 抽草稿**：明确规定允许的实体标签（`Service`、`ConfigKey`、`WorkflowNode`、`Policy`）和关系边（`DEPENDS_ON`、`SUPERSEDES`、`REQUIRES`），严禁模型自由发明关系名。
- **语义消歧三步走**：规范化归一化（大小写/别名词典） → 向量相似度候选召回（`cos > 0.88`） → 轻量模型/人工复核合并，避免“支付宝”与“Alipay”分裂成两个孤点。
- **新旧版本冲突治理**：图边与文档块均附带 `version`、`effective_from`、`status (active|deprecated)`，检索阶段做**前置属性过滤**，并用 `SUPERSEDES` 边显式追踪替代关系。
- **诚实工程边界**：Keeper 面向代码仓库检索，代码结构实时变化且需精确符号定位，因此采用 **Agentic Search**（目录浏览 + 正则/关键词现查），**未**构建 Neo4j/GraphRAG。

---

### 五、高频追问与延伸

1. **追问**：*“只需要 A 节点，图谱却经常顺带拉出强相关的 B 节点，误塞进生成的工作流怎么办？”*
   - **应对**：图谱检索只提供“候选拓扑与证据”，不直接决定最终执行节点；给关系边区分 `REQUIRES`（硬依赖）与 `CO_OCCURS`（弱共现），并在最终组装后加一层静态 Schema/入参出参/成环校验。
2. **追问**：*“工作流/文档资产从几百涨到上万，图遍历爆炸怎么防？”*
   - **应对**：限制最大跳数（如 `max_hop <= 2`）、按边权与度数剪枝屏蔽超级节点（Super Node），并对高频子图模式做预计算缓存。

---
