# Every hook event

Subscribe with `@plugin.on(<event>)`. The handler takes `(ctx: HookContext, event)`. Import the event's group from `hermes_sdk` and the event and answer types from `hermes_sdk.hooks`:

```python
from hermes_sdk import HookContext, Plugin, tool
from hermes_sdk.hooks import ToolBlock, ToolProposed

plugin = Plugin()


@plugin.on(tool.before_call)
def guard(ctx: HookContext, event: ToolProposed) -> ToolBlock | None:
    return ToolBlock("Not allowed here.") if event.tool_name == "terminal" else None
```

- **Answer** lists what you may return. `None` always means "no opinion". Events without an answer only watch, so what you return is ignored.
- **Fields** can be `None`. `event.present` names the ones Hermes supplied this time.
- Return at once from calls that are not yours. Slow work belongs in the background.
- Events carry prompts, file contents and commands. Do not log them or send them anywhere without telling the user.
- The old name is what `plugin.yaml` lists under `provides_hooks`.

## Tools

| Event | When | Answer | Fields | Old name |
|---|---|---|---|---|
| `tool.before_call` with `ToolProposed` | Decide whether a tool call may go ahead. Runs after edits and argument checks | `ToolBlock`, `RequestApproval` | `tool_name`, `args`, `task_id`, `session_id`, `tool_call_id`, `turn_id`, `api_request_id`, `conversation_id`, `middleware_trace` | `pre_tool_call` |
| `tool.edit_args` with `ToolProposed` | Change some arguments. Give only the ones that change | `ModifyArgs` | `tool_name`, `args`, `task_id`, `session_id`, `tool_call_id`, `turn_id`, `api_request_id`, `conversation_id`, `middleware_trace` | `pre_tool_call` |
| `tool.observe_call` with `ToolProposed` | Watch proposed calls. Cannot stop or change them | none | `tool_name`, `args`, `task_id`, `session_id`, `tool_call_id`, `turn_id`, `api_request_id`, `conversation_id`, `middleware_trace` | `pre_tool_call` |
| `tool.started` with `ToolStarted` | The call was approved and is about to run | none | `tool_name`, `args`, `task_id`, `session_id`, `tool_call_id`, `turn_id`, `api_request_id`, `conversation_id`, `middleware_trace` | `on_tool_start` |
| `tool.finished` with `ToolFinished` | The call ended: worked, failed or was blocked | none | `tool_name`, `args`, `task_id`, `session_id`, `tool_call_id`, `turn_id`, `api_request_id`, `conversation_id`, `middleware_trace`, `result`, `duration_ms`, `status`, `error_type`, `error_message` | `post_tool_call` |
| `tool.transform_result` with `ToolResultReady` | Replace the result before the model reads it | `ReplaceResult` | `tool_name`, `args`, `task_id`, `session_id`, `tool_call_id`, `turn_id`, `api_request_id`, `conversation_id`, `result`, `duration_ms`, `status`, `error_type`, `error_message` | `transform_tool_result` |
| `terminal.transform_output` with `TerminalOutput` | Replace a foreground command's output before it is shortened | `ReplaceOutput` | `command`, `output`, `returncode`, `env_type`, `task_id`, `tool_call_id` | `transform_terminal_output` |

## Turns and replies

| Event | When | Answer | Fields | Old name |
|---|---|---|---|---|
| `turn.before_start` with `TurnInput` | Before the model sees the user's message | `BlockTurn`, `AddContext` | `session_id`, `task_id`, `turn_id`, `model`, `platform`, `user_message`, `conversation_history`, `is_first_turn`, `parent_session_id`, `sender_id` | `pre_llm_call` |
| `model.output` with `ModelOutput` | Rewrite the final reply. Return a string | `str` | `response_text`, `session_id`, `model`, `platform`, `turn_id` | `transform_llm_output` |
| `turn.before_verify` with `VerifyStop` | The agent wants to stop after editing code. ContinueTurn keeps it working | `ContinueTurn` | `session_id`, `platform`, `model`, `coding`, `attempt`, `final_response`, `changed_paths` | `pre_verify` |
| `turn.reply_ready` with `TurnReply` | A turn finished with a reply | none | `session_id`, `task_id`, `turn_id`, `model`, `platform`, `user_message`, `assistant_response`, `conversation_history`, `review_signals` | `post_llm_call` |
| `turn.end` with `TurnEnded` | Every turn ends here, finished or not. This is not the end of the conversation | none | `session_id`, `task_id`, `turn_id`, `model`, `platform`, `completed`, `failed`, `interrupted`, `turn_exit_reason`, `reason`, `failure_class`, `failure_retryable`, `failure_resets_at`, `failure_attempts` | `on_session_end` |
| `turn.interim_message` with `InterimMessage` | Text shown before the final answer | none | `session_id`, `turn_id`, `iteration`, `model`, `provider`, `surface`, `text`, `already_streamed` | `on_interim_message` |
| `turn.interrupted` with `LoopStopped` | A running agent was stopped | none | `session_key`, `platform`, `reason`, `invalidation_reason` | `agent_loop_stopped` |
| `turn.steer_drained` with `SteerDrained` | A message sent mid-turn was picked up | none | `session_id`, `turn_id`, `platform`, `text`, `stage` | `on_steer_drained` |
| `stream.started` with `StreamStarted` | A streamed reply begins | none | `session_id`, `turn_id`, `iteration`, `model`, `provider`, `surface` | `on_stream_start` |
| `stream.delta` with `StreamDelta` | One piece of a streamed reply | none | `session_id`, `turn_id`, `iteration`, `model`, `provider`, `surface`, `kind`, `delta` | `on_stream_delta` |
| `stream.ended` with `StreamEnded` | A streamed reply finished or failed | none | `session_id`, `turn_id`, `iteration`, `model`, `provider`, `surface`, `final_text`, `finished`, `error` | `on_stream_end` |

## Model requests

| Event | When | Answer | Fields | Old name |
|---|---|---|---|---|
| `model.request.started` with `ApiSending` | Before each attempt at the main model | none | `session_id`, `task_id`, `turn_id`, `model`, `platform`, `base_url`, `api_request_id`, `provider`, `api_mode`, `api_call_count`, `started_at`, `user_message`, `conversation_history`, `retry_count`, `request_messages`, `system_prompt`, `message_count`, `tool_count`, `approx_input_tokens`, `request_char_count`, `max_tokens`, `middleware_trace`, `request_preview` | `pre_api_request` |
| `model.request.finished` with `ApiReceived` | An attempt worked. Has token usage and cost | none | `session_id`, `task_id`, `turn_id`, `model`, `platform`, `base_url`, `api_request_id`, `provider`, `api_mode`, `api_call_count`, `started_at`, `ended_at`, `first_chunk_at`, `api_duration`, `finish_reason`, `message_count`, `response_model`, `response_preview`, `usage`, `cost`, `context_length`, `assistant_message`, `assistant_content_chars`, `assistant_tool_call_count`, `moa_references` | `post_api_request` |
| `model.request.failed` with `ApiFailed` | An attempt failed | none | `session_id`, `task_id`, `turn_id`, `model`, `platform`, `base_url`, `api_request_id`, `provider`, `api_mode`, `api_call_count`, `started_at`, `ended_at`, `api_duration`, `status_code`, `retry_count`, `max_retries`, `retryable`, `reason`, `error`, `request_preview` | `api_request_error` |
| `model.auxiliary.started` with `AuxSending` | Before a background request, such as a chat title | none | `session_id`, `task_id`, `turn_id`, `model`, `platform`, `base_url`, `api_request_id`, `provider`, `api_mode`, `api_call_count`, `started_at`, `aux_task`, `retry_count`, `streaming`, `message_count`, `plugin_id`, `request_messages`, `system_prompt`, `tool_count`, `approx_input_tokens`, `request_char_count`, `max_tokens`, `request_preview` | `pre_auxiliary_call` |
| `model.auxiliary.finished` with `AuxFinished` | That background request ended | none | `session_id`, `task_id`, `turn_id`, `model`, `platform`, `base_url`, `api_request_id`, `provider`, `api_mode`, `api_call_count`, `started_at`, `aux_task`, `retry_count`, `streaming`, `message_count`, `plugin_id`, `ended_at`, `api_duration`, `error`, `error_type`, `finish_reason`, `response_model`, `usage`, `cost`, `response_preview`, `assistant_content_chars`, `assistant_tool_call_count` | `post_auxiliary_call` |
| `model.classify_error` with `ClassifyFailure` | Tell Hermes what kind of failure this was | `Classification` | `provider`, `model`, `status_code`, `error_type`, `error_code`, `message`, `body_preview`, `approx_tokens`, `context_length`, `num_messages` | `transform_api_error_classification` |

## Conversations

| Event | When | Answer | Fields | Old name |
|---|---|---|---|---|
| `session.opened` with `SessionOpened` | A local client opened or created a session. Not sent for messaging chats | none | `session_id`, `platform`, `reason` | `on_session_open` |
| `session.started` with `SessionStarted` | The first turn of a new session | none | `session_id`, `model`, `platform` | `on_session_start` |
| `session.close` with `SessionClosing` | A session is being closed. Notice adds a line for the user | `Notice` | `session_id`, `platform`, `reason` | `on_session_finalize` |
| `session.reset` with `SessionReset` | The user started over | none | `session_id`, `platform`, `reason`, `old_session_id`, `new_session_id` | `on_session_reset` |
| `session.compacted` with `Compacted` | Older messages were summarised | none | `session_id`, `old_session_id`, `kind`, `reason`, `before_tokens`, `after_tokens`, `messages_removed` | `post_compaction` |
| `session.deleted` with `SessionsDeleted` | A session was deleted or archived | none | `session_id`, `reason`, `profile`, `deleted_ids` | `on_session_delete` |
| `session.prompt.opened` with `PromptOpened` | A question to the user opened | none | `session_id`, `kind`, `prompt_id`, `execution_generation`, `redacted_params` | `on_session_prompt` |
| `session.prompt.settled` with `PromptSettled` | That question closed | none | `session_id`, `kind`, `prompt_id`, `execution_generation`, `reason` | `on_session_prompt_settled` |

## Messaging

| Event | When | Answer | Fields | Old name |
|---|---|---|---|---|
| `gateway.before_dispatch` with `Inbound` | An incoming chat message, before sign-in checks | `Skip`, `RewriteText`, `Allow` | `ingress_variant`, `source_view`, `message_id`, `text`, `kind`, `media_descriptors`, `reply_ref` | `pre_gateway_dispatch` |
| `gateway.admitted` with `Admitted` | An accepted message. Handled answers it without the agent | `Handled` | `session_key`, `platform`, `source_view`, `message_id`, `text` | `post_gateway_admission` |
| `gateway.platform_event` with `PlatformEvent` | Reactions, edits and similar events | none | `platform`, `event_type`, `payload_view` | `gateway_platform_event` |
| `gateway.room.member_activity` with `RoomActivity` | Activity in a group chat turn | none | `room_id`, `thread_id`, `member_id`, `turn_id`, `task_id`, `execution_generation`, `kind`, `seq`, `payload_view` | `on_room_member_activity` |
| `command.before_dispatch` with `CommandSeen` | A slash command is about to run | none | `surface`, `command`, `alias_used`, `args_raw`, `session_key`, `platform` | `pre_command` |
| `transcription.before_start` with `Transcribing` | Before speech is turned into text | `TranscriptionOverrides` | `provider`, `model`, `language`, `prompt`, `source` | `pre_transcription` |

## Approvals and questions

| Event | When | Answer | Fields | Old name |
|---|---|---|---|---|
| `approval.requested` with `ApprovalRequested` | Hermes asks the user to approve something | none | `session_key`, `surface`, `command`, `description`, `pattern_key`, `pattern_keys`, `session_id`, `turn_id`, `tool_call_id`, `tool_name`, `coalesced`, `request_id` | `pre_approval_request` |
| `approval.resolved` with `ApprovalReported` | That request was answered or timed out | none | `session_key`, `surface`, `command`, `description`, `pattern_key`, `pattern_keys`, `session_id`, `turn_id`, `tool_call_id`, `tool_name`, `coalesced`, `request_id`, `choice`, `decided_by`, `cancelled` | `post_approval_response` |
| `input.requested` with `HumanWaitStarted` | The agent waits for a person | none | `request_id`, `kind`, `session_id`, `session_key`, `platform`, `prompt`, `questions` | `on_human_input_request` |
| `input.resolved` with `HumanWaitEnded` | That wait is over | none | `request_id`, `kind`, `session_id`, `session_key`, `platform`, `prompt`, `questions`, `outcome` | `on_human_input_resolved` |

## Child agents, skills and Kanban

| Event | When | Answer | Fields | Old name |
|---|---|---|---|---|
| `subagent.started` with `ChildRequested` | A child agent is about to run | none | `parent_session_id`, `parent_turn_id`, `child_session_id`, `child_role`, `parent_subagent_id`, `child_subagent_id`, `child_goal` | `subagent_start` |
| `subagent.stopped` with `ChildFinished` | A child agent ended | none | `parent_session_id`, `parent_turn_id`, `child_session_id`, `child_role`, `child_summary`, `child_status`, `tool_call_history`, `duration_ms` | `subagent_stop` |
| `skill.lifecycle` with `SkillChanged` | A skill was used or changed | none | `action`, `skill_name`, `provenance`, `task_id`, `session_id`, `use_count`, `reused`, `reuse_after_patch` | `on_skill_lifecycle` |
| `review.before_start` with `BackgroundReview` | Before the automatic memory and skill review | `SkipSkills` | `model`, `provider`, `routed`, `parent_model`, `parent_provider`, `review_memory`, `session_id`, `platform` | `pre_background_review` |
| `curator.finished` with `CuratorFinished` | A curator pass ended | none | `dry_run` | `post_curator_run` |
| `kanban.task.claimed` with `TaskClaimed` | A task was claimed | none | `profile_name`, `board`, `task_id`, `assignee`, `run_id` | `kanban_task_claimed` |
| `kanban.task.updated` with `TaskUpdated` | A task's fields changed | none | `profile_name`, `board`, `task_id`, `assignee`, `run_id`, `changed_fields` | `on_kanban_task_updated` |
| `kanban.task.completed` with `TaskCompleted` | A task was completed | none | `profile_name`, `board`, `task_id`, `assignee`, `run_id`, `summary` | `kanban_task_completed` |
| `kanban.task.blocked` with `TaskBlocked` | A task was blocked | none | `profile_name`, `board`, `task_id`, `assignee`, `run_id`, `reason` | `kanban_task_blocked` |
| `kanban.dispatch.tick` with `DispatchTick` | One round of the dispatcher | none | `profile_name`, `board`, `dry_run`, `outcome`, `result` | `on_kanban_dispatch_tick` |
| `kanban.worker.spawned` with `WorkerSpawned` | A worker started | none | `profile_name`, `board`, `task_id`, `assignee`, `run_id`, `worker_pid` | `on_kanban_worker_spawned` |
| `kanban.worker.exited` with `WorkerExited` | A worker died and its task was taken back | none | `profile_name`, `board`, `task_id`, `assignee`, `run_id`, `worker_pid`, `exit_kind`, `exit_code`, `outcome`, `retry_status` | `on_kanban_worker_exited` |
| `kanban.worker.claim_reclaimed` with `StaleClaim` | A claim ran out and was taken back | none | `profile_name`, `board`, `task_id`, `assignee`, `run_id`, `worker_pid`, `heartbeat_stale`, `retry_status` | `on_kanban_worker_stale_claim` |

## Answers

| Answer | Meaning |
|---|---|
| `ToolBlock(message)` | Refuse the call. The model reads the message |
| `RequestApproval(message=None, rule_key=None)` | Ask the user first. A block from any plugin wins over this |
| `ModifyArgs({...})` | Change these arguments and keep the rest |
| `ReplaceResult(text)` | Use this text as the tool's result |
| `ReplaceOutput(text)` | Use this text as the command's output |
| `AddContext(text)` | Add this to what the model reads this turn |
| `BlockTurn(message)` | End the turn with this message, without asking the model |
| `ContinueTurn(message)` | Send the agent back to work with this message |
| `Notice(text)` | Show one more line to the user |
| `Skip(reason=None)` | Drop the incoming message |
| `RewriteText(text)` | Continue with this text instead |
| `Allow()` | Accept the message as it is |
| `Handled(reply=None)` | The plugin dealt with it. Send the reply, if there is one |
| `SkipSkills()` | Leave skills out of this review |
| `TranscriptionOverrides(model=None, language=None, prompt=None)` | Change how speech is recognised |
| `Classification(reason, ...)` | Name the failure. Optional: `retryable`, `should_fallback`, `should_compress`, `should_rotate_credential` |
