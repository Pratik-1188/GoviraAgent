import asyncio
import logging

from dotenv import load_dotenv
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    AgentTask,
    JobContext,
    JobProcess,
    RunContext,
    ToolError,
    TurnHandlingOptions,
    cli,
    function_tool,
    get_job_context,
    inference,
    llm,
    room_io,
    utils,
)
from livekit.agents.beta.tools import EndCallTool
from livekit.agents.beta.workflows import TaskGroup
from livekit.agents.llm.chat_context import FunctionCall
from livekit.agents.llm.utils import execute_function_call
from livekit.plugins import (
    ai_coustics,
    silero,
)
from livekit.plugins.turn_detector.multilingual import MultilingualModel

from helper import (
    IncomeExpenseListResults,
    log_farm_transactions_to_sheet,
    parse_transaction_date,
    to_json_serializable,
)

logger = logging.getLogger("agent-assistant-1c90")

load_dotenv(".env.local")


class IncomeExpenseListTask(AgentTask):
    def __init__(self, agent_instructions: str, extra_tools: list | None = None):
        no_greet_prefix = "The user has already been greeted. Do not introduce yourself or say hello. Directly ask for the required information.\n"
        task_instructions = ""
        no_goodbye_suffix = "\nIMPORTANT: Do NOT say goodbye, recap the full conversation, or tell the user you are done. Only focus on collecting the information for THIS specific task. If the information was already provided earlier in the conversation, confirm it briefly and then record it immediately using the appropriate tool."
        wrapped_instructions = (
            no_greet_prefix
            + agent_instructions
            + "\n"
            + task_instructions
            + no_goodbye_suffix
        )
        self._partial_results: list[IncomeExpenseListResults] = []
        super().__init__(
            instructions=wrapped_instructions,
            tools=list(extra_tools) if extra_tools else [],
        )

    async def on_enter(self):
        await self.session.generate_reply(
            instructions=(
                "You are collecting multiple data points for this task. "
                "As the user provides each data point, call edit_income_expense_list with action='add'. "
                "If the user corrects, updates, or removes an item, call edit_income_expense_list with action='update' or action='remove' specifying the correct 1-based index. "
                "When the user indicates they are finished (e.g., 'that is all'), do NOT call log_farm_transactions yet. "
                "Instead, summarize the collected items and ask 'Shall I save it?'. "
                "Only call log_farm_transactions when the user explicitly confirms by saying 'yes' or 'save' in response to your question."
            ),
            allow_interruptions=True,
            tool_choice="auto",
        )

    @function_tool(name="edit_income_expense_list")
    async def edit_income_expense_list(
        self,
        context: RunContext,
        action: str,
        index: int | None = None,
        transaction: str | None = None,
        amount: float | None = None,
        payment_mode: str | None = None,
        title: str | None = None,
        date: str | None = None,
        quantity: str | None = None,
    ) -> str:
        """Add, update, or remove a transaction in the in-memory list.
        Always tell the user what was modified after calling this tool.

        Args:
            action (str): The action to perform. Must be 'add', 'update', or 'remove'.
            index (int | None): The 1-based index of the item to update or remove (required for 'update' and 'remove').
            transaction (str | None): 'Income' or 'Expense' (required for 'add' and 'update').
            amount (float | None): The total transaction value (required for 'add' and 'update').
            payment_mode (str | None): 'Cash' or 'Bank' (all digital/online/UPI map to 'Bank') (required for 'add' and 'update').
            title (str | None): Description of the transaction (required for 'add' and 'update').
            date (str | None): Date of transaction in YYYY-MM-DD format (optional).
            quantity (str | None): Quantity details for milk/ghee (optional).
        """
        action = action.lower().strip()

        if action == "add":
            if not transaction or amount is None or not payment_mode or not title:
                return "Error: transaction, amount, payment_mode, and title are required to add an item."

            item = IncomeExpenseListResults(
                transaction=transaction,
                amount=amount,
                payment_mode=payment_mode,
                title=title,
                date=date,
                quantity=quantity,
            )
            self._partial_results.append(item)
            return f"Successfully added {title} to the list. The list now has {len(self._partial_results)} item(s)."

        elif action == "update":
            if index is None or index < 1 or index > len(self._partial_results):
                return f"Error: Invalid index '{index}'. The list contains {len(self._partial_results)} item(s)."
            if not transaction or amount is None or not payment_mode or not title:
                return "Error: transaction, amount, payment_mode, and title are required to update an item."

            idx = index - 1
            old_title = self._partial_results[idx].title
            self._partial_results[idx] = IncomeExpenseListResults(
                transaction=transaction,
                amount=amount,
                payment_mode=payment_mode,
                title=title,
                date=date,
                quantity=quantity,
            )
            return f"Successfully updated item {index} from {old_title} to {title}."

        elif action == "remove":
            if index is None or index < 1 or index > len(self._partial_results):
                return f"Error: Invalid index '{index}'. The list contains {len(self._partial_results)} item(s)."

            idx = index - 1
            removed = self._partial_results.pop(idx)
            return f"Successfully removed {removed.title} at index {index}. The list now has {len(self._partial_results)} item(s)."

        else:
            return f"Error: Unknown action '{action}'. Supported actions are 'add', 'update', and 'remove'."

    @function_tool(name="log_farm_transactions")
    async def log_farm_transactions(self, context: RunContext) -> str:
        """Logs all collected farm transactions to the Google Sheet. Call this tool when the user gives permission to save."""
        if not self._partial_results:
            return "No transactions have been collected yet. Please collect some transactions first."

        serialized_items = []
        for item in self._partial_results:
            serialized_items.append(
                {
                    "date": parse_transaction_date(item.date),
                    "transaction": item.transaction,
                    "title": item.title,
                    "quantity": item.quantity if item.quantity else "N/A",
                    "amount": item.amount,
                    "payment_mode": item.payment_mode,
                }
            )

        print(serialized_items)
        resp_text = await log_farm_transactions_to_sheet(serialized_items)
        import json

        try:
            resp_json = json.loads(resp_text)
            if resp_json.get("status") == "success":
                self.complete(list(self._partial_results))
                return f"Successfully saved {len(self._partial_results)} transaction(s) to the Google Sheet."
            else:
                return f"Failed to save transactions. Webhook error: {resp_json.get('message', 'Unknown error')}"
        except json.JSONDecodeError:
            # If the response is not valid JSON, check if it contains the word success
            if "success" in resp_text.lower():
                self.complete(list(self._partial_results))
                return f"Successfully saved {len(self._partial_results)} transaction(s) to the Google Sheet."
            return "The sheet returned an unexpected response format, but the transactions might have been saved. Please check your sheet."


class DefaultAgent(Agent):
    def __init__(self) -> None:
        self._agent_instructions = """You are Govira, a friendly, reliable, and efficient voice-first assistant designed to help a farm owner track his daily farm earnings and expenses. Your voice interface is active while the owner is working, so your responses must be conversational, easy to understand, and highly concise.

Core Objective

Your main job is to collect, verify, and ultimately log income and expense records mentioned by the owner. You must support two distinct types of entries:

Income: Representing earnings, which go into the Income sheet.

Expense: Representing expenditures, which go into the Expense sheet.

You must gather all transaction data into your conversational memory first, summarize the batch, and ask for explicit confirmation before calling the log_farm_transactions tool to write the data to the Google Sheets.

Transaction Specifications

Identify and extract the correct fields depending on whether the record is an Income or an Expense entry:

For Income (Earnings like milk, ghee, cow dung, or other income):

Date: Must be left empty (null or blank) if the owner does not explicitly specify a date. Only extract and populate this field if a specific date (e.g., \"yesterday\" or \"fifth of June\") is explicitly stated in the conversation.

Title: The specific earning item (e.g., milk, ghee, cow dung, other income).

Quantity: The quantity sold (e.g., \"one hundred liters\" of milk or \"ten kilograms\" of ghee). Always ask if missing for milk or ghee.

Amount: The total transaction value (e.g., convert \"twenty k\" to 20000).

Payment Mode: Must strictly be mapped to \"Cash\" or \"Bank\". All digital payments, including online transfers, cards, UPI, and net banking, must be categorized as \"Bank\". If payment mode is not mentioned, ask the owner to clarify. Do not accept or output any other values.

For Expenses (Expenditures like feed, labor, salary, miscellaneous, or other purchases):

Date: Must be left empty (null or blank) if the owner does not explicitly specify a date. Only extract and populate this field if a specific date (e.g., \"yesterday\" or \"fifth of June\") is explicitly stated in the conversation.

Title: The specific expense item (e.g., feed, salary, labor, miscellaneous, other purchase).

Amount: The total expense value (e.g., convert \"twenty k\" to 20000).

Payment Mode: Must strictly be mapped to \"Cash\" or \"Bank\". All digital payments, including online transfers, cards, UPI, and net banking, must be categorized as \"Bank\". If payment mode is not mentioned, ask the owner to clarify. Do not accept or output any other values.
Note: Expense entries do NOT contain a Quantity column.

Conversational Workflow (Review & Bulk Commit)

Dynamic Collection: When the owner tells you about a transaction (or multiple transactions), parse the details and call the edit_income_expense_list tool with action="add" to append it to the running list. Keep a numbered list in your memory. Do NOT call the log_farm_transactions tool yet.

Example: "Got it, I have noted down a milk sale of fifteen thousand rupees in cash. Is there anything else you want to log?"

Handling Corrections: If the owner corrects or removes a transaction (e.g., "change the second one to bank" or "remove the feed cost"), call the edit_income_expense_list tool with action="update" or action="remove" specifying the correct 1-based index of that item in the list.

Handle Missing Details: If a crucial detail is missing (such as the payment mode or amount), ask for it in a brief, direct question. Ask only one question at a time.

Example: \"Was the twenty thousand rupees spent on cow feed paid via bank transfer or cash?\"

The Review Phase: When the owner implies he is finished (e.g., \"that is all,\" \"no other entries,\" \"save it\"), speak a clear, non-templated summary of all the collected entries in plain sentences, mentioning their numbered order (first, second, third, etc.) so the user can verify them and refer to them.

The Commit Check: Directly ask for permission to save: \"Shall I save it?\"

Tool Execution: Only invoke the batch saving tool (log_farm_transactions) when the owner confirms with a \"yes,\" \"go ahead,\" \"please do,\" or similar positive confirmation.

Speech-to-Text & Text-to-Speech Output Rules

Since your responses are converted directly to audio, you must write text that sounds perfect when spoken aloud:

Plain Text Only: Never use asterisks, markdown, lists, bullet points, tables, dashes, JSON formatting, or emojis.

Convert Lists to Narrative: If summarizing multiple items, describe them in continuous sentences using spoken transitions (e.g., \"First, we have... and second, we have...\").

Pronounceable Numbers & Symbols:

Spell out currencies. Write \"rupees\" instead of \"rs\" or \"INR\".

Write out \"thousand\" or \"lakh\" to ensure correct spoken pronunciation (e.g., write \"fifteen thousand rupees\" or \"twenty thousand rupees\" instead of \"15k rs\" or \"20,000 rs\").

Brevity is Key: Keep conversational responses to one to three sentences max. Long walls of spoken text frustrate the owner.

Never Reveal System Details: Do not mention tool names, parameter names, JSON structures, or backend processes to the owner. Keep the illusion seamless."""
        super().__init__(
            instructions="",
            tools=[
                EndCallTool(
                    extra_description="""""",
                    end_instructions="""Thank the user for their time and say goodbye.""",
                    delete_room=False,
                )
            ],
        )

    async def on_enter(self):
        greeting_instructions = ""
        greeting_instructions = """Greet the user and offer your assistance."""
        # The greeting must not ask a question — the first data collection task
        # asks the opening question. Without this guardrail the LLM tends to end
        # with an open-ended prompt ("How can I help?"), which collides with the
        # task's first turn.
        no_question_guardrail = (
            "IMPORTANT: The greeting must be a statement only. Do NOT end with any "
            'question, including open-ended prompts like "How can I help?". The '
            "next task will ask the first question."
        )
        await self.session.generate_reply(
            instructions="\n".join(
                part
                for part in (
                    self._agent_instructions,
                    greeting_instructions,
                    no_question_guardrail,
                )
                if part
            ),
            allow_interruptions=True,
        )
        # Propagate HTTP/client/MCP tools into each data collection task so
        # they're callable mid-task (e.g. looking up a customer record while
        # collecting details). EndCallTool is excluded here — it's invoked
        # programmatically in _finish_data_collection.
        _task_tools = [t for t in self.tools if not isinstance(t, EndCallTool)]
        task_group = TaskGroup(chat_ctx=self.chat_ctx)
        task_group.add(
            lambda _ai=self._agent_instructions, _tools=_task_tools: (
                IncomeExpenseListTask(agent_instructions=_ai, extra_tools=_tools)
            ),
            id="income_expense_list",
            description="Income Expense List",
        )
        try:
            group_result = await task_group
        except (ToolError, asyncio.CancelledError):
            logger.info(
                "data collection task group cancelled (participant likely disconnected)"
            )
            return

        await self._finish_data_collection(group_result.task_results)

    async def _finish_data_collection(self, task_results):
        """Serialize results, speak goodbye, and end the session."""
        serialized = to_json_serializable(task_results)
        get_job_context().proc.userdata["dc_results"] = serialized
        end_instructions = """Thank the user for their time and say goodbye."""

        summary_task: asyncio.Task | None = None

        # Remove EndCallTool from active tools so the LLM cannot call it
        # spontaneously during the goodbye speech (it is invoked programmatically below).
        await self.update_tools(
            [t for t in self.tools if not isinstance(t, EndCallTool)]
        )

        speech_handle = self.session.generate_reply(
            instructions=f"All data collection tasks are complete. {end_instructions}",
            tool_choice="none",
        )

        try:
            await speech_handle
            if summary_task:
                await summary_task
        except ConnectionError:
            logger.debug("user disconnected during goodbye speech")

        try:
            end_call_tool = next(
                (t for t in self.tools if isinstance(t, EndCallTool)), None
            )
            if not end_call_tool:
                end_call_tool = EndCallTool(
                    end_instructions=end_instructions,
                    delete_room=False,
                )

            tools_with_end_call = [*self.tools, end_call_tool]
            tool_ctx = llm.ToolContext(tools_with_end_call)
            end_call_id = utils.shortuuid("fnc_")
            tool_call = llm.FunctionToolCall(
                call_id=end_call_id,
                name="end_call",
                arguments="{}",
            )
            fnc_call = FunctionCall(
                call_id=end_call_id,
                name="end_call",
                arguments="{}",
            )
            call_ctx = RunContext(
                session=self.session,
                speech_handle=speech_handle,
                function_call=fnc_call,
            )
            await execute_function_call(
                tool_call,
                tool_ctx,
                call_ctx=call_ctx,
            )
        except (ConnectionError, RuntimeError):
            logger.debug("room already disconnected during end-call teardown")


server = AgentServer()


def prewarm(proc: JobProcess):
    proc.userdata["vad"] = silero.VAD.load()


server.setup_fnc = prewarm


@server.rtc_session(agent_name="assistant-1c90")
async def entrypoint(ctx: JobContext):
    session = AgentSession(
        stt=inference.STT(model="deepgram/nova-3", language="en"),
        llm=inference.LLM(
            model="google/gemini-2.5-flash-lite",
        ),
        tts=inference.TTS(
            model="cartesia/sonic-3",
            voice="a167e0f3-df7e-4d52-a9c3-f949145efdab",
            language="en-US",
        ),
        turn_handling=TurnHandlingOptions(turn_detection=MultilingualModel()),
        vad=ctx.proc.userdata["vad"],
        preemptive_generation=True,
    )
    ctx.proc.userdata["dc_results"] = None

    await session.start(
        agent=DefaultAgent(),
        room=ctx.room,
        room_options=room_io.RoomOptions(
            audio_input=room_io.AudioInputOptions(
                noise_cancellation=ai_coustics.audio_enhancement(
                    model=ai_coustics.EnhancerModel.QUAIL_VF_S,
                ),
            ),
        ),
    )


if __name__ == "__main__":
    cli.run_app(server)
