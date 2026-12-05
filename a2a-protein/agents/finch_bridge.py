"""在 .venv-finch 里跑 Finch，把结果以 JSON 打到 stdout。由 finch_node.py 调用。"""
import asyncio, hashlib, json, os, pathlib, shutil, sys, time

from dotenv import load_dotenv

ROOT = pathlib.Path(__file__).parent.parent
load_dotenv(ROOT / ".env")
os.environ["OPENAI_API_KEY"] = os.environ["ZHIPU_API_KEY"]
os.environ["OPENAI_API_BASE"] = os.environ["ZHIPU_BASE"]

import fhda.config as cfg  # noqa: E402
from fhda import prompts  # noqa: E402
from fhda.data_analysis_env import DataAnalysisEnv  # noqa: E402
from fhda.notebook_env import NBEnvironment  # noqa: E402
from fhda.utils import NBLanguage  # noqa: E402
from ldp.agent import AgentConfig  # noqa: E402
from ldp.alg.rollout import RolloutManager  # noqa: E402

cfg.USE_DOCKER = False  # 本地 kernel，不需要 Docker


def make_env(query: str, dataset: pathlib.Path) -> DataAnalysisEnv:
    h = hashlib.sha256(query.encode()).hexdigest()[:12]
    path = ROOT / "agents" / "artifacts" / f"finch-{h}-{int(time.time())}"
    path.mkdir(parents=True, exist_ok=True)
    if dataset.is_dir():
        for f in dataset.iterdir():
            shutil.copytree(f, path / f.name, dirs_exist_ok=True) if f.is_dir() else shutil.copy2(f, path)
    else:
        shutil.copy2(dataset, path / dataset.name)
    task = (f"Here is the user query to address:\n\n<query>\n{query}\n</query>\n\n"
            f"{prompts.CHAIN_OF_THOUGHT_AGNOSTIC.format(language='PYTHON')}\n"
            f"{prompts.GENERAL_NOTEBOOK_GUIDELINES.format(language='PYTHON')}")
    return DataAnalysisEnv(
        problem_id=f"a2a-{h}", problem=task, eval_mode=None,
        nb_path=path / NBEnvironment.NOTEBOOK_NAME, work_dir=path,
        language=NBLanguage.PYTHON,
        system_prompt=prompts.CAPSULE_SYSTEM_PROMPT_QUERY,
        use_tmp_work_dir=False,
    )


async def run(query: str, dataset: pathlib.Path, steps: int = 3) -> dict:
    env = make_env(query, dataset)
    agent = AgentConfig(
        agent_type="ReActAgent",
        agent_kwargs={"llm_model": {"name": f"openai/{os.environ.get('GLM_MODEL', 'glm-4-flash')}",
                                    "temperature": 0, "num_retries": 3,
                                    "parallel_tool_calls": False},
                      "hide_old_env_states": True},
    ).construct_agent()
    await RolloutManager(agent=agent).sample_trajectories(environments=[env], max_steps=steps)
    # 弱模型常常跑不完循环、不给结构化答案；退回笔记本的最后一屏实际输出
    tail = ""
    md = pathlib.Path(str(env.nb_path)).with_suffix(".md")
    if md.exists():
        tail = md.read_text(encoding="utf-8", errors="replace")[-1200:]
    return {"answer": env.state.answer or tail, "notebook": str(env.nb_path)}


if __name__ == "__main__":
    steps = int(sys.argv[3]) if len(sys.argv) > 3 else 3
    print(json.dumps(asyncio.run(run(sys.argv[1], pathlib.Path(sys.argv[2]), steps)), ensure_ascii=False))
