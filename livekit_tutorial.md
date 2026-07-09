# LiveKit Agent Deployment Tutorial: Govira

This guide documents the steps taken to deploy the **Govira** voice agent from your local machine, as well as instructions on how to deploy this same agent to a client's LiveKit Cloud project from your laptop.

---

## Part 1: Steps Undertaken to Deploy Govira (Development Flow)

Here is the exact journey we took to build, debug, and deploy the Govira agent:

### 1. Prototype in the Browser (Agent Builder)
- Created the initial Govira agent using the no-code LiveKit Agent Builder UI at [cloud.livekit.io](https://cloud.livekit.io).
- Defined prompt instructions, voice activity detection (VAD), and turn detection.

### 2. Export the Codebase
- Clicked the **Download Code** button in the Agent Builder UI.
- This downloaded a zip file containing the generated Python project, including `src/agent.py`, `Dockerfile`, `pyproject.toml`, and `AGENTS.md`.
- Unzipped the files into your local development workspace.

### 3. Clean up the Cloud Project (Free Tier Quota)
- The LiveKit Cloud free tier restricts you to exactly **one active agent slot**.
- In the LiveKit Cloud UI console under **Agents**, you deleted the Builder agent (ID: `CA_eSrBvPvzgVRP`) to free up the 1-agent quota slot.

### 4. Clean up Local Environment Configuration
- Deleted the automatically generated `livekit.toml` file (which pointed to the old Builder agent ID), allowing the CLI to register a new code-based agent slot.

### 5. Local Environment Setup
- Authenticated your CLI with your LiveKit Cloud account:
  ```bash
  lk cloud auth
  ```
- Pulled the cloud project's API key credentials into a local file:
  ```bash
  lk app env -w -d .env.local
  ```
- Synchronized dependencies locally using the `uv` package manager:
  ```bash
  uv sync
  ```

### 6. Download Models for Local Testing
- Pre-downloaded the local machine learning models (Silero VAD & LiveKit Turn Detector) to prevent startup delays:
  ```bash
  uv run python src/agent.py download-files
  ```

### 7. Local Testing
- Ran the agent locally using the text-based console to verify logic and tool calls:
  ```bash
  uv run python src/agent.py console
  ```

### 8. Deploy to LiveKit Cloud
- Deployed the code-based agent to LiveKit Cloud:
  ```bash
  lk agent create
  ```
- This command registered a new agent, generated a new `livekit.toml` file with the new code-based agent ID, built the Docker container on LiveKit's build service, and started the agent in production.

---

## Part 2: Deploying to a Client's LiveKit Cloud Project

If you want to deploy this same agent to a client's LiveKit Cloud project from your laptop, follow this step-by-step process:

### 1. Obtain Client Access
- Ask your client to add your email address as a member (**Admin** or **Developer**) to their LiveKit Cloud project.
- Alternatively, obtain their Project API Keys (`LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`).

### 2. Switch CLI Authentication to Client's Project
- Run:
  ```bash
  lk cloud auth
  ```
- This opens a web browser. Log in using your account (that was invited to the client's project) or the client's credentials.
- Link the CLI to the client's project. If you have access to multiple projects, set the client's project as your default for deployment:
  ```bash
  lk project set-default "<client-project-name>"
  ```

### 3. Clear Local Configuration
- Do **not** use your own `livekit.toml`! Delete or rename it to prevent trying to deploy to your own agent slot:
  ```bash
  # Windows
  Remove-Item livekit.toml
  
  # macOS/Linux
  rm livekit.toml
  ```
- Update your local credentials file to use the client's project keys:
  ```bash
  lk app env -w -d .env.local
  ```

### 4. Deploy the Agent (Choose One Method)

#### Method A: Register as a Brand New Agent in Client's Project
If the client does not have an existing agent set up, run:
```bash
lk agent create
```
- This will register a new agent slot in the client's project, generate a new `livekit.toml` file, build the container, and deploy it.

#### Method B: Deploy on Top of an Existing Agent in Client's Project
If the client already has an agent slot set up (or they gave you a specific Agent ID to use like `agt_12345`):
- Get the Agent ID from the client's Cloud Dashboard.
- Generate a client-specific config file locally:
  ```bash
  lk agent config --id <CLIENT_AGENT_ID>
  ```
- Push the new code directly to that agent:
  ```bash
  lk agent deploy
  ```

### 5. Configure Environment Secrets (If Applicable)
If your agent relies on secrets (like third-party API keys or custom databases) that shouldn't be hardcoded:
- Set them on the client's project so they are injected as environment variables in the cloud:
  ```bash
  lk agent secrets set MY_SECRET_API_KEY=value
  ```

### 6. Verify Client Deployment
- Check the status of the client's running agent:
  ```bash
  lk agent status
  ```
- Tail the logs to ensure there are no startup errors:
  ```bash
  lk agent logs
  ```
