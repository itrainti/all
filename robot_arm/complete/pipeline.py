"""
pipeline.py —— 全链路：想 → 动 → 验证
====================================================
串联：Agent(LLM决策) → IK → 机械臂

闭环流程：
  1. 想    : 把用户指令交给 Agent，Agent 决定调哪个工具
  2. 动    : move_to(毫米) -> ik() 逆解 -> robotcontrol.move_joints() 驱动
             （"动"发生在 Agent 的工具调用里，没有单独的节点）
  3. 验证  : 看 Agent 是否表示完成；没有就再走一轮

编排用 LangGraph 的 StateGraph：

    think ──> verify ──┐
       ↑               │  未完成
       └──── bump <────┘
                       └──> END（完成 / 到轮数上限）

为什么用图，而不是以前的 for 循环：
  - 每一轮的状态（Agent 说了什么、第几轮）显式放在 State 里，
    不再靠局部变量和 print 传递；出错时能把整个 state dump 出来看。
  - 循环出口是一条**条件边**，不是循环体里的 break。以后要加"卡住了走另一条分支"
    之类的逻辑，加一条边就行，不用把循环拆开重写。
  - 每个节点都是纯函数 state -> 增量，可以单独跑、单独测。

⚠️ 节点签名固定是 (state) -> dict，没法直接传参，所以 agent/connected 这些依赖
   由 build_graph 用闭包注入。

用法：
    from pipeline import run_pipeline
    run_pipeline("把末端移到 (150, 0, 120)")

依赖：langgraph / complete 的 robotagent / robotcontrol_serial
"""

import sys
import os

COMPLETE = os.path.dirname(os.path.abspath(__file__))
if COMPLETE not in sys.path:
    sys.path.insert(0, COMPLETE)

from typing import TypedDict

from langgraph.graph import StateGraph, END

import robotcontrol_serial as robotcontrol


class ArmState(TypedDict, total=False):
    """全链路的状态。每个节点往里写自己那部分，跑完整个 dump 出来就能复盘。

    用 total=False：节点只返回自己改的那几个键，LangGraph 负责合并，
    不需要每个节点都把整份 state 抄一遍。"""
    instruction: str      # 用户自然语言指令（全程不变）
    cycle: int            # 第几轮，从 1 开始
    final: str            # Agent 这一轮的结论
    done: bool            # 是否判定完成


def build_graph(agent=None, max_cycles=8, connected=False):
    """把 想/验证 两个节点连成一张带条件边的图，编译好返回。

    agent  : 有 run(instruction) 的对象
    connected : 串口是否连上了。只影响验证节点要不要去问臂当前角度——
                没连上还每轮去问的话，会印一串"串口未打开"。
    """

    def think(state: ArmState) -> dict:
        """想 + 动：Agent 自己决定调哪个工具，而工具内部就会去驱动机械臂。
        所以"动"这一步没有单独的节点——它发生在 Agent 的工具调用里。"""
        print(f"\n--- 第 {state.get('cycle', 1)} 轮 ---")
        if agent is None:
            print("[pipeline] 无 agent，结束（请注入 agent）")
            return {"final": "", "done": True}
        final = agent.run(state["instruction"])
        print(f"  🤖 Agent: {final}")
        return {"final": final}

    def verify(state: ArmState) -> dict:
        """验证：Agent 有没有表示完成。顺便报一下臂当前停在哪，方便复盘。"""
        # ⚠️ 上游已经判定结束了（比如没有 agent，think 直接收工），就直接返回，
        #    别拿 final 的字面内容再覆盖一遍——那样 done 会被重新算成 False，
        #    明明该结束的一趟却要空转到 max_cycles 才停。
        if state.get("done"):
            return {}
        final = state.get("final") or ""
        # ⚠️ 这只验"Agent 自认为完成了"，**不是**验"臂真的到位了"。
        done = ("完成" in final) or ("✅" in final)
        if done:
            print("\n🎉 任务完成：", final)
        elif connected:
            try:
                st = robotcontrol.status()
                if st and st.get("angles"):
                    print(f"  📐 臂当前角度: {st['angles']}")
            except Exception as e:
                print(f"  📐 读不到臂状态: {e}")
        return {"done": done}

    def route(state: ArmState) -> str:
        """条件边：完成就收工；没完成且还有轮数就回去再走一轮。"""
        if state.get("done"):
            return "end"
        if state.get("cycle", 0) >= max_cycles:
            print(f"\n⚠️ 达到最大轮数({max_cycles})，任务未完成")
            return "end"
        return "loop"

    def bump(state: ArmState) -> dict:
        """轮数 +1。单独拆成一个节点，这样"第几轮"在图上是看得见的一步。"""
        return {"cycle": state.get("cycle", 0) + 1}

    g = StateGraph(ArmState)
    g.add_node("think", think)
    g.add_node("verify", verify)
    g.add_node("bump", bump)

    g.set_entry_point("think")
    g.add_edge("think", "verify")
    # ⚠️ 循环出口是条件边，不是 verify 里的 break：
    #    节点的返回值只决定 state 怎么变，决定"下一步去哪"是边的事。
    g.add_conditional_edges("verify", route, {"loop": "bump", "end": END})
    g.add_edge("bump", "think")
    return g.compile()


def run_pipeline(instruction, agent=None, max_cycles=8):
    """
    跑完整闭环。图由 build_graph 组装，这里只负责准备依赖 + 灌初始状态。

      agent : 有 run(instruction) 的对象（complete.robotagent.RobotAgent）
    无硬件时：agent 传 None 则直接收工，不真动。

    返回 Agent 最后一轮的结论。
    """
    # 连接机械臂（无硬件自动降级）
    # ⚠️ 串口这条线用 open_serial()，它返回串口对象或 False。
    #    以前这里调的 check_connect() 是 WiFi 那套的接口，robotcontrol_serial 里没有这个函数。
    connected = bool(robotcontrol.open_serial())
    if not connected:
        print("[pipeline] ⚠️ 串口没连上，这一趟只能空跑（不会真动）")

    print("=" * 60)
    print(f"[pipeline] 指令：{instruction}")
    print("=" * 60)

    graph = build_graph(agent=agent, max_cycles=max_cycles, connected=connected)

    state = graph.invoke({
        "instruction": instruction,
        "cycle": 1,
        "final": "",
        "done": False,
    })
    return state.get("final", "")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    run_pipeline("把末端移到 (150, 0, 120)")
