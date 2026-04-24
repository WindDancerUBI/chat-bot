import uuid

from app.agent.workflow import build_workflow, route_after_execute, route_step


def _make_state(**overrides):
    base_state = {
        "user_input": "生成一个 React 页面",
        "session_id": uuid.uuid4(),
        "message_id": uuid.uuid4(),
        "job_id": uuid.uuid4(),
        "user_id": uuid.uuid4(),
        "attachments": [],
        "plan_steps": [],
        "current_step_index": 0,
        "replan_count": 0,
        "messages": [],
        "step_results": [],
        "sandbox_id": None,
        "sandbox_client": None,
        "sandbox_root": "/home/user",
        "sandbox_manager": object(),
        "storage": object(),
        "upload_service": object(),
        "message_status": "queued",
        "preview_urls": [],
        "final_answer": None,
        "event_publisher": object(),
        "llm_config": {},
        "agent_config": {"max_retries": 3},
        "multimodal_enabled": False,
        "current_error": None,
    }
    base_state.update(overrides)
    return base_state


def test_build_workflow_compiles() -> None:
    workflow = build_workflow()
    assert type(workflow).__name__ == "CompiledStateGraph"


def test_route_step_goes_to_summarize_when_plan_empty() -> None:
    assert route_step(_make_state(plan_steps=[])) == "summarize"


def test_route_step_goes_to_execute_when_plan_has_remaining_steps() -> None:
    state = _make_state(
        plan_steps=[
            {
                "index": 1,
                "title": "初始化项目",
                "description": "创建 React 工程",
                "status": "pending",
                "result_summary": None,
            }
        ]
    )
    assert route_step(state) == "execute"


def test_route_after_execute_goes_to_replan_when_failed_but_retry_available() -> None:
    state = _make_state(
        plan_steps=[
            {
                "index": 1,
                "title": "安装依赖",
                "description": "执行 npm install",
                "status": "failed",
                "result_summary": "网络错误",
            }
        ],
        current_error="网络错误",
        replan_count=1,
        agent_config={"max_retries": 3},
    )
    assert route_after_execute(state) == "replan"


def test_route_after_execute_goes_to_summarize_when_failed_and_retry_exhausted() -> None:
    state = _make_state(
        plan_steps=[
            {
                "index": 1,
                "title": "启动预览",
                "description": "执行 npm run dev",
                "status": "failed",
                "result_summary": "端口未启动",
            }
        ],
        current_error="端口未启动",
        replan_count=3,
        agent_config={"max_retries": 3},
    )
    assert route_after_execute(state) == "summarize"


def test_route_after_execute_goes_to_execute_when_more_steps_remaining() -> None:
    state = _make_state(
        plan_steps=[
            {
                "index": 1,
                "title": "创建项目",
                "description": "创建 Vite 项目",
                "status": "completed",
                "result_summary": "完成",
            },
            {
                "index": 2,
                "title": "启动预览",
                "description": "执行 npm run dev",
                "status": "pending",
                "result_summary": None,
            },
        ],
        current_step_index=1,
    )
    assert route_after_execute(state) == "execute"


def test_route_after_execute_goes_to_summarize_when_all_steps_done() -> None:
    state = _make_state(
        plan_steps=[
            {
                "index": 1,
                "title": "创建项目",
                "description": "创建 Vite 项目",
                "status": "completed",
                "result_summary": "完成",
            }
        ],
        current_step_index=1,
    )
    assert route_after_execute(state) == "summarize"