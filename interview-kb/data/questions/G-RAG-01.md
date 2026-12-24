---
id: G-RAG-01
tier1: general
project_id: null
module: 08-rag
subtopic: RAG 离线/在线全链路与异构文档分块策略
qtype: 底层原理题
difficulty: 进阶
source_type: 真实面经归纳题
source_refs:
  - note_id: XHS-004
    company: 网易互娱
    role: Agent开发
    round: 未知
    original_phrasing: 介绍一下你的两个项目。
  - note_id: XHS-006
    company: 字节跳动
    role: Agent开发
    round: 一面
    original_phrasing: RAG 的离线入库和在线问答如何拆开？两条链路分别包含哪些步骤？
  - note_id: XHS-009
    company: 美团
    role: Agent开发
    round: 一面
    original_phrasing: 为什么需要 RAG？你是怎么实现检索的？
  - note_id: XHS-015
    company: 快手
    role: Agent研发
    round: 一面
    original_phrasing: RAG 讲一下
  - note_id: XHS-017
    company: 百度
    role: Agent Harness
    round: 一面/二面/三面
    original_phrasing: RAG 召回，介绍一下？
  - note_id: XHS-020
    company: 蚂蚁集团
    role: AI Agent实习生
    round: 二面
    original_phrasing: Coding Agent 怎么找到和本次任务相关的代码？代码检索按什么粒度做？
  - note_id: XHS-023
    company: 小红书
    role: AI Coding方向
    round: 一面
    original_phrasing: 目前有哪些主流的文档分块策略？Overlap 重叠分块主要是为了解决什么问题？
  - note_id: XHS-026
    company: 拼多多
    role: AI Agent研发
    round: 一面
    original_phrasing: 向量库有多大，对哪些特征向量化了，用的什么模型
  - note_id: XHS-029
    company: 小米
    role: 全栈开发（Agent方向）
    round: 未知
    original_phrasing: 项目里 RAG 是怎么实现的？文档切分策略是什么？chunk size 怎么选的？
  - note_id: XHS-032
    company: 携程
    role: Agent开发
    round: 一面
    original_phrasing: RAG 的核心流程，结合你的项目简单介绍；召回率怎么定义、如何计算；在提升召回率的过程中，哪一个优化点效果最突出
  - note_id: XHS-042
    company: 淘天（阿里）
    role: AI应用开发
    round: 一面
    original_phrasing: 做过的 AI Agent 面向什么场景、怎么设计、整体工作原理是什么？描述的内容偏 RAG，Agent 相关的部分具体做了什么？
chains:
  - chain-rag-enterprise
knowledge_cards: []
keeper_status: null
keeper_refs: []
tags:
  - RAG
  - 文档解析
  - Chunk切分
  - Overlap
  - Parent-Child索引
title: RAG 的离线入库与在线问答全链路如何拆解？面对 PDF 表格、无标题 Markdown、层级合同等不同文档，Chunk 切分与 Overlap 怎么选？
oral_script: |
  工程上的 RAG 必须拆成**离线入库（Indexing）**和**在线问答（Querying）**两条完全解耦的链路，离线吃重算力把文档治理干净，在线追求低延迟高精准召回。

  离线入库分五步：文档接入与增量去重（按内容哈希识别变更）→ 版面解析与清洗（PDF 去页眉页脚、识别双栏阅读顺序、表格转 Markdown/HTML、图片做 VLM 描述）→ 结构感知切分与元数据提取（把文件名、章节路径、生效版本、权限标签绑定到每个 Chunk）→ 向量化与倒排索引双写（Embedding 写向量库，分词写 BM25 倒排库，同时在关系/文档库里存父块原文）→ 离线质量抽检。在线问答也是五步：用户问题改写与意图路由 → 权限前置过滤下的多路召回（向量 + BM25）→ RRF 融合与 Cross-Encoder 重排 → 上下文组装（把命中的子块还原成完整父块并附出处编号）→ 带引用约束的生成与幻觉校验。

  至于 Chunk 切分，核心矛盾是“检索精度要小块、生成语境要大块”，切忌所有文档一刀切固定 512 字符：
  - **PDF 含跨页表格**：先做版面分析保住表格完整性，不能把表头和表体切开；大表按行组切分时每块必须重复拼接表头，并配一段表格摘要用于检索；
  - **无标题长 Markdown / 技术杂记**：优先递归字符切分（按段落、换行、句号逐级回退）或语义边界切分（相邻句向量相似度骤降处切开），再配合 10%～20% 的 Overlap 缓解跨边界断句和代词指代丢失；
  - **层级合同 / 法规制度**：严格按条款编号树切分，并采用 **Parent-Child（小块检索、大块召回）** 加上标题面包屑前缀（如“第 3 章 违约责任 > 3.2 赔偿上限”），既能精准命中单个条款，又能把整条前提条件和例外声明一起喂给模型，避免断章取义。
---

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
