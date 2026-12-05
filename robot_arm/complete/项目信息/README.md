# 阶段2：Agent 大脑（第6-10周）| 硬件成本 ¥0

> 目标：接入智谱 GLM-4V-Flash，让 AI"看懂"画面并输出结构化动作。
> **本阶段只需要摄像头 + API Key，不需要任何硬件。**

## 前置条件

- ✅ 完成阶段1（`detect_objects()` 能用）
- ✅ 注册智谱开放平台：https://open.bigmodel.cn （免费）
- ✅ 在根目录 `config.py` 填入 `ZHIPU_API_KEY`

## 运行

```bash
# 在项目根目录运行（robot_arm/）
python stage2_agent/demo.py --synthetic "把蓝色试管捡起来放到右边"   # 无摄像头测试
python stage2_agent/demo.py "把桌上的笔移到右边"                    # 用摄像头
```

观察输出：Agent 会"看画面 → 决定动作 → 调用工具 → 打印日志(mock) → 再决定 → ... 直到 done()"

## 文件说明

| 文件 | 作用 |
|------|------|
| `agent.py` | **核心模块**。封装智谱API + Function Calling + Agent循环 |
| `tools.py` | 工具定义（发给模型的JSON Schema）+ 执行器（mock） |
| `demo.py` | 演示脚本。你运行的入口 |

## 你学的技术

### 1. 智谱 GLM-4V-Flash API
```python
from zhipuai import ZhipuAI
client = ZhipuAI(api_key="你的key")
resp = client.chat.completions.create(
    model="glm-4v-flash",      # V=视觉，Flash=免费快
    messages=[...],            # system + user（可含图片）
    tools=[...],               # 工具定义
    tool_choice="auto",        # 让模型自己决定要不要调工具
)
```
- **图片输入**：图片转 base64 字符串，作为 `image_url` 传入
- **免费额度**：glm-4v-flash 有免费调用次数，学习和开发够用
- **图片质量技巧**：JPEG质量80够用。质量越高base64越长，传输越慢

### 2. Function Calling（工具调用）本质
**不是什么魔法——就是让模型输出结构化JSON而不是自由文本。**

```
你定义工具(tools) → 模型需要时返回 tool_calls → 你的代码执行 → 结果反馈给模型
```

**关键理解：模型不执行任何代码！**
- 模型只"建议"调用 `move_to(x=150, y=200, z=80)`
- 真正执行的是你的 Python 代码（`ToolExecutor.execute()`）
- 执行结果返回给模型 → 模型基于结果决定下一步

### 3. Agent 循环（核心模式，跟你RAG一模一样！）
```
# 你 RAG 项目：
#   用户问题 → 检索 → 增强prompt → LLM生成 → 返回答案

# 这里 Agent：
while 任务未完成:
    拍照+检测(用户问题) → 增强prompt → LLM决策(含工具调用)
    → 执行工具(检索) → 反馈(增强) → 回到循环
```

代码里对应 `agent.py` 的 `run()` 方法：
- 每次循环把**完整对话历史**发给模型（模型需要上下文才连贯）
- `AGENT_MAX_TURNS=10` 防止死循环
- `done()` 是终止信号——没有它模型可能一直调用工具

### 4. System Prompt 设计（agent.py 的 `SYSTEM_PROMPT`）
好 prompt 要告诉模型：
1. **你是谁**：机械臂控制助手
2. **你能做什么**：move_to / grasp / release / look / done 五个工具
3. **你的工作区域**：300×200mm，z 0-150mm
4. **决策规则**：先移动再抓取再移动再释放；找不到目标就 done

## 接口契约（阶段4 pipeline 靠它衔接）

`agent.py` 对外暴露：

| 函数 | 输入 | 输出 |
|------|------|------|
| `decide_action(frame, objects, instruction)` | 画面+检测结果+指令 | 单个动作 dict |
| `run(frame, objects, instruction)` | 同上 | 任务结果字符串 |
| `create_agent(tool_executor)` | 执行器 | 配置好的 Agent |

`run()` 返回的结果字符串 = 任务总结，`pipeline.py` 用它做日志。

## 验收标准

1. `--synthetic` 模式跑通：Agent 能对假画面做合理决策
2. 换5个不同指令，Agent 输出的动作序列合理（移动→抓取→移动→释放）
3. 模型能正确调用 `done()` 结束任务，不无限循环
4. 摄像头模式：画面里有东西，指令"把XX移到右边"，Agent 决策正确率 >70%

## 进阶练习

- [ ] 修改 `SYSTEM_PROMPT`，测试不同表述对决策的影响
- [ ] 把 `ToolExecutor` 接上 `vision` 模块，测试 `look()` 工具（重新拍照确认）
- [ ] 测试异常场景："把一个画面里不存在的物体移到右边" → Agent 应该 done("没找到")
