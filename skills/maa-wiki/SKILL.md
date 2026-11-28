---
name: maa-wiki
description: Verify MaaFramework behavior against version-pinned official docs, schemas, APIs, bindings, and releases via MaaLLMWiki. Use for listening to task, node, resource, or device events in code (Event Sink), or showing custom logs, toasts, or notifications from Pipeline nodes (focus). 也适用于“任务跑完让 Python 记一笔”“资源加载失败时执行回调”“某节点失败就弹提示”等未使用术语的请求。
---

# Maa Wiki

将 MaaFramework 相关问题和其它 Maa skill 路由到 MaaLLMWiki 的正式 `maallmwiki` skill，再由该 skill 定位权威官方材料。本 skill 是本地集成路由器，不是答案仓库；最终结论必须回到原始文档、schema 或源码。

## 用途与边界

- 覆盖 MaaFramework 官方文档、Pipeline/schema 规范、native API、binding API、release 历史、语义变化和兼容性证据。
- 项目专用 Pipeline 配置、用户项目事实、游戏 UI 状态和未经核实的诊断结论不在本 skill 范围内。
- 本 skill 不复制、缓存或内置 MaaLLMWiki catalog 或上游 `maallmwiki` skill；只按需读取上游 URL。

## 加载上游 skill

先完整读取 MaaLLMWiki 仓库中的权威路由 skill：

```text
https://raw.githubusercontent.com/Windsland52/MaaLLMWiki/main/skills/maallmwiki/SKILL.md
```

上游 skill 是版本选择、目录导航和 pinned-source 引用的路由权威。用户明确指定版本、要求 latest release 或跨版本对比时，先以该显式查询目标为准；项目版本只作为对比或兼容性上下文。一般项目问题先检查实际运行时、锁定 tag/commit 和依赖声明：运行时已知时用它解释当前行为，并与锁/依赖不一致时披露差异；安装、迁移或兼容性意图再按锁定版本单独核对。运行时未知时优先使用锁定版本；锁定与依赖声明冲突时优先使用锁定版本并披露冲突。随后按上游流程在 `generated/maa-framework/<version>/` 下定位文档、binding、schema 或 native API 索引，再回到 pinned commit 指向的原始来源。精确版本目录缺失时按上游 skill 的邻近版本规则处理并披露版本差距；一般项目问题不要为了让来源更新而改用其它版本。不要用本节替代上游 skill 的完整规则。

Raw GitHub 不可用时，先尝试同一相对路径的 jsDelivr 镜像；若需要根 README 降级，使用其 raw 或 jsDelivr 镜像入口：

```text
https://cdn.jsdelivr.net/gh/Windsland52/MaaLLMWiki@main/skills/maallmwiki/SKILL.md
https://raw.githubusercontent.com/Windsland52/MaaLLMWiki/main/README.md
https://cdn.jsdelivr.net/gh/Windsland52/MaaLLMWiki@main/README.md
```

回退时说明实际使用的入口；`@main` 镜像可能有最长 12 小时缓存延迟，涉及结论时仍必须回源到 pinned commit。

## 从需求定位事件监听与节点通知

根据用户希望发生的事确定术语，并用用户原来的场景解释它。以下符号用于搜索，实际支持范围以目标版本和语言绑定为准。

| 用户想要的行为 | 术语与查证路径 |
| --- | --- |
| 任务开始、结束或失败时让 Agent 的 Python 代码记账、采集指标，或监听某节点识别或动作、资源加载、设备连接 | **Event Sink（事件监听器）**。从目标版本的 binding 索引回源，按下方步骤查找事件和注册方式。 |
| 某节点识别成功、开始动作或失败时，运行窗口显示自定义文字、轻提示或通知 | **`focus`（节点通知）**。查对应版本「3.1 任务流水线协议」的「节点通知」、「3.3 Project Interface V2 协议」的「节点通知处理」和「2.3 回调协议」。核对事件键、模板写法（字符串或对象）、`content`、`display`、`trace`、占位符和回调数据。通过目标 UI 的文档或实现确认它支持哪些展示方式和遥测行为。 |

当需求可能用到 Event Sink，即使这里没有对应示例，也要查目标版本的公开 API 和事件定义：

1. 根据回调要运行在 AgentServer 还是宿主进程，查相应的注册 API。Python AgentServer 从 `agent_server.py` 的公开方法搜 `sink`，例如 `tasker_sink`、`context_sink`、`resource_sink`、`controller_sink` 和 `add_*_sink`。其它绑定从该语言的公开 API 查起，原生层可搜 `MaaAgentServerAdd*Sink`。
2. 用用户描述的行为搜索「2.3 回调协议」、`MaaMsg.h` 及绑定的事件派发实现。找到候选事件后，沿对应的 `*EventSink` 类确认它由哪个监听器接收、何时触发、参数有哪些。文档没写清楚或发布侧与接收侧的对应关系不明确时，继续查同一 commit 中发出及转发该事件的实现。
3. 用原始出处说明该版本在所选进程和绑定中是否能订阅，并给出最小接线示例。证据不足时说明尚未核实的环节。

如果同时需要代码记录和用户提示，分别核实监听与展示的接法。用户要求失败后重试或跳到另一个节点时，把流程分支交给 `$maa-pipeline-guide`。回答“哪些能用”时，列出目标版本和客户端已核实支持的选项，并给出符合需求的最小示例和 pinned 原始出处。

## 本地集成规则

- 只有上游 skill 无法读取时才使用根 README 作为披露过的降级入口；此时理解 `sources/`、`generated/` 和 `schemas/` 的用途后再定位文件。
- 所有上游读取都是临时参考；不要把 catalog 内容或上游 skill 写进用户项目。

## 引用纪律

- catalog 索引只说明“去哪里找”，不能作为最终权威。
- 引用官方行为、schema、API 或语义变化时，必须附上原始来源 URL 或 revision。
- 只能贴必要片段，不要大规模复制上游内容。
- URL 不可达、路径不存在或 revision 不明确时，把相关事实标记为“未验证”，并说明缺少的来源，不得凭模型记忆补全。

## 与其它 Maa skill 协作

- `maa-workflow-build`：任务契约、设计或验收依赖官方事实时，通过 `$maa-wiki` 核对原始来源。
- `maa-pipeline-guide`、`maa-pipeline-testing`、`maa-project-create`：涉及官方协议、schema、API、版本或兼容性判断时，可先调用本 skill。
- 普通项目文件扫描、已有项目内 Pipeline 编辑等低风险工作不强制先读 wiki；按需引用，避免为每个任务增加网络依赖。

## 失败处理

- 网络不可用时，允许复用当前会话已读过的原始来源，但不得把未读取的 catalog 内容当成已知事实。
- 导航失败后先报告失败的 URL 和已确认的路径；再决定是否继续其它技能工作流。
- 无法验证官方事实时，明确列出未验证项和需要的原始来源，不代替用户完成核对。
