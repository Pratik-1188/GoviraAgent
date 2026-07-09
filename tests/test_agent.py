from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from livekit.agents import AgentSession, inference

from agent import DefaultAgent


@pytest.mark.asyncio
async def test_agent_flow() -> None:
    # Mock get_job_context since it's unavailable in test environments
    mock_job_context = MagicMock()
    mock_job_context.proc.userdata = {}

    with (
        patch("agent.get_job_context", return_value=mock_job_context),
        patch(
            "agent.log_farm_transactions_to_sheet", new_callable=AsyncMock
        ) as mock_log,
    ):
        mock_log.return_value = '{"status": "success", "inserted": 1}'

        async with (
            inference.LLM(model="google/gemini-2.5-flash-lite") as llm,
            AgentSession(llm=llm) as session,
        ):
            # Start the agent
            await session.start(DefaultAgent())

            # Turn 1: Greet the agent
            result = await session.run(user_input="Hello")
            await (
                result.expect.next_event()
                .is_message(role="assistant")
                .judge(llm, intent="Greets the user and offers assistance.")
            )

            # Turn 2: Provide transaction details
            result = await session.run(
                user_input="I sold 100 liters of milk today for 7500 rupees paid via Cash."
            )
            # The agent should call edit_income_expense_list_list to add the entry
            result.expect.contains_function_call(name="edit_income_expense_list_list")

            # Turn 3: Explicitly request to save the transaction
            result = await session.run(user_input="Save this transaction.")
            # The agent should call log_farm_transactions tool to write to sheets
            result.expect.contains_function_call(name="log_farm_transactions")
