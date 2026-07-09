# Govira Farm Transaction Agent: Logical Flow

This document details the logical flow of the Govira voice agent, showing how audio, text, state, and API requests interact from the moment a user speaks to the logging of data in the Google Sheet.

---

## 1. End-to-End Architecture Flow

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant VAD as VAD (Silero)
    participant STT as STT (Deepgram Nova-3)
    participant Agent as DefaultAgent / Session
    participant Task as IncomeExpenseListTask
    participant LLM as LLM (Gemini 2.5 Flash Lite)
    participant SheetAPI as Google Sheets API Webhook
    participant TTS as TTS (Cartesia Sonic-3)

    %% GREETING PHASE
    Note over Agent: Call Initiated
    Agent->>Agent: enters on_enter()
    Agent->>TTS: Generate Greeting Audio
    TTS-->>User: "Hello! How can I help you today?"

    %% TRANSACTION INGESTION
    User->>VAD: "I sold 100 liters of milk today for 7500 rupees in cash."
    VAD->>STT: Audio Chunk (Speech Detected)
    STT->>Agent: Text: "I sold 100 liters of milk today for 7500 rupees in cash."
    Agent->>Task: Forward User Text
    Task->>LLM: Send context + new user text + task instructions
    Note over LLM: LLM identifies transaction details:<br/>transaction=income, title=milk,<br/>quantity=100 liters, amount=7500, payment_mode=Cash
    LLM->>Task: Request Tool Call: edit_income_expense_list_list(...)
    Task->>Task: Append to self._partial_results
    Task-->>LLM: Return Tool Output: "Data point added (list has 1 item)."
    LLM->>TTS: Generate Acknowledgment Text
    TTS-->>User: "Got it. I have recorded a milk sale... Is there anything else?"

    %% COMMIT PHASE
    User->>VAD: "No, save this transaction."
    VAD->>STT: Audio Chunk (Speech Detected)
    STT->>Agent: Text: "Save this transaction."
    Agent->>Task: Forward User Text
    Task->>LLM: Send context + "Save this transaction."
    Note over LLM: LLM identifies user wants to save
    LLM->>Task: Request Tool Call: log_farm_transactions()
    Task->>SheetAPI: Call log_farm_transactions_to_sheet(serialized_items) (POST)
    Note over SheetAPI: Google Apps Script Web App runs doPost()<br/>Acquires script lock, appends row to sheet,<br/>Returns 302 redirect
    Task->>SheetAPI: Follow 302 Redirect manually using GET
    SheetAPI-->>Task: Return JSON: {"status": "success", "inserted": 1}
    Task->>Task: calls self.complete() (completes task group)
    Task-->>LLM: Return Tool Output: "Successfully saved 1 transaction(s)."
    deactivate Task

    %% EXIT/TEARDOWN
    Agent->>Agent: task_group finished -> runs _finish_data_collection()
    Agent->>TTS: Generate Goodbye Speech
    TTS-->>User: "Transactions saved. Goodbye!"
    Agent->>Agent: Hang up / close room connection
    deactivate Agent
```

---

## 2. Phase-by-Phase Explanation

### Phase A: Greeting & Setup
1. The **LiveKit Agent Server** receives a connection and runs `entrypoint()`.
2. `DefaultAgent` starts. Its lifecycle callback `on_enter()` triggers immediately.
3. The agent sends instruction text to the Text-to-Speech (TTS) engine (**Cartesia**) to speak a greeting statement (no open-ended questions).
4. `DefaultAgent` starts `IncomeExpenseListTask` inside a `TaskGroup` and waits for it to complete.

### Phase B: Speech Ingestion & Tool Execution (The Loop)
5. The **User** speaks a transaction record (e.g., *"I sold 100 liters of milk..."*).
6. **Voice Activity Detection (VAD)** monitors the audio stream. When it detects speech, it sends the audio chunk to the **Speech-to-Text (STT)** engine (**Deepgram**).
7. STT converts the audio into text and sends it to the agent session.
8. The task's `on_enter()` overrides the LLM's active prompt system instructions to prioritize data logging rules.
9. The **LLM (Gemini)** parses the user's text. Seeing that all fields are present, it selects and requests execution of the `edit_income_expense_list_list` tool.
10. The Python agent intercepts the tool call request and appends a structured `IncomeExpenseListResults` dataclass object to the Python memory list `self._partial_results`.
11. Python returns a success string to the LLM. The LLM translates this into a spoken response via TTS: *"Got it, I've noted down that sale. Anything else?"*

### Phase C: Review & Bulk Saving
12. The User says *"Save this transaction"* or *"Yes, save it."*
13. VAD and STT process the command and forward the text to the LLM.
14. The LLM recognizes that the user wants to finalize, so it requests a tool call to `log_farm_transactions`.
15. The Python task tool serializes all items accumulated inside `self._partial_results` into a JSON string and delegates to the `log_farm_transactions_to_sheet` function inside [helper.py](file:///d:/Projects/Govira/assistant-1c90/src/helper.py).
16. **Manual Redirect Resolution**:
    - The helper posts the JSON payload to the Google Apps Script Web App URL.
    - Google Sheets processes the request, appends the data to the target ledger sheet, and returns a `302 Found` redirect status.
    - Our helper manually sends a `GET` request to the redirect destination URL to read the success JSON response: `{"status": "success", "inserted": 1}`.
17. The Python task calls `self.complete(list(self._partial_results))` to mark itself as done.
18. The task return response is spoken to the LLM, indicating that the transactions were saved.

### Phase D: Goodbye & Session End
19. Because the task called `self.complete()`, the `TaskGroup` completes and returns control to `DefaultAgent._finish_data_collection()`.
20. `_finish_data_collection` dumps the serialized results into `proc.userdata` (for logging/storage purposes).
21. The agent tells the TTS engine to speak a goodbye message.
22. The agent executes the programmatic `EndCallTool` to disconnect and teardown the room.
