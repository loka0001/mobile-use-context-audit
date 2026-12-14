"""Run the real mobile-use Cortex and Contextor nodes with a recording fake LLM.

Nothing here talks to a device or a model provider. The fake model returns an
empty decision and keeps every message it was given, so the tests can assert
on exactly what mobile-use would have sent.
"""

import asyncio
import os

os.environ.setdefault("MOBILE_USE_TELEMETRY_ENABLED", "false")

import pytest  # noqa: E402
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage  # noqa: E402

from minitap.mobile_use.agents.contextor import contextor as contextor_mod  # noqa: E402
from minitap.mobile_use.agents.contextor.types import ContextorOutput  # noqa: E402
from minitap.mobile_use.agents.cortex import cortex as cortex_mod  # noqa: E402
from minitap.mobile_use.agents.cortex.types import CortexOutput  # noqa: E402
from minitap.mobile_use.context import (  # noqa: E402
    DeviceContext,
    DevicePlatform,
    MobileUseContext,
)
from minitap.mobile_use.graph.state import State  # noqa: E402

FOCUSED_APP = "com.google.android.gm"
DEVICE_DATE = "Mon Dec 14 10:21:07 CET 2026"


class RecordingLLM:
    def __init__(self, output, log):
        self.output, self.log = output, log

    def with_structured_output(self, _schema):
        return self

    async def ainvoke(self, messages):
        self.log.append(messages)
        return self.output


def make_ctx():
    device = DeviceContext(
        host_platform="LINUX",
        mobile_platform=DevicePlatform.ANDROID,
        device_id="emulator-5554",
        device_width=1080,
        device_height=2400,
    )
    return MobileUseContext.model_construct(
        trace_id="test",
        device=device,
        llm_config=None,
        execution_setup=None,
        on_agent_thought=None,
        on_plan_changes=None,
        video_recording_enabled=False,
    )


def make_state(**overrides):
    values = dict(
        messages=[],
        initial_goal="Open Gmail and read the newest email",
        subgoal_plan=[],
        latest_ui_hierarchy=[{"resource-id": "inbox", "text": "Inbox"}],
        latest_screenshot=None,
        focused_app_info=FOCUSED_APP,
        device_date=DEVICE_DATE,
        structured_decisions=None,
        complete_subgoals_by_ids=[],
        executor_messages=[],
        cortex_last_thought=None,
        agents_thoughts=[],
    )
    values.update(overrides)
    return State(**values)


def run_cortex(monkeypatch, state):
    log = []
    fake = RecordingLLM(CortexOutput(decisions_reason="ok"), log)
    monkeypatch.setattr(cortex_mod, "get_llm", lambda **_: fake)
    asyncio.run(cortex_mod.CortexNode(make_ctx())(state))
    return log[0]


def device_message(messages):
    return next(
        m for m in messages if isinstance(m, HumanMessage) and "UI hierarchy" not in str(m.content)
    )


# Bug 1: operator precedence in CortexNode drops part of the device message.


def test_cortex_never_sees_the_focused_app(monkeypatch):
    """With a device date present (the contextor always sets one), the focused
    app line is dropped from the message the model receives."""
    messages = run_cortex(monkeypatch, make_state())
    text = device_message(messages).content
    assert DEVICE_DATE in text
    assert FOCUSED_APP not in text  # documents the bug: this should be present


def test_without_device_date_the_device_info_is_dropped(monkeypatch):
    """The other branch of the same expression: no date, so the whole
    'Here are my device info' block disappears."""
    messages = run_cortex(monkeypatch, make_state(device_date=None))
    text = device_message(messages).content
    assert "Here are my device info" not in text
    assert "Device width" not in text


def test_without_date_or_app_the_message_is_empty(monkeypatch):
    """Neither value set: an empty HumanMessage is sent. Some providers reject
    empty content blocks."""
    messages = run_cortex(monkeypatch, make_state(device_date=None, focused_app_info=None))
    assert device_message(messages).content == ""


# Bug 2: the contextor reads the oldest thoughts, not the newest.


def test_contextor_app_lock_decision_reads_the_oldest_thoughts(monkeypatch):
    log = []
    fake = RecordingLLM(ContextorOutput(should_relaunch_app=False, reasoning="ok"), log)
    monkeypatch.setattr(contextor_mod, "get_llm", lambda **_: fake)
    thoughts = [f"[cortex] step {i}" for i in range(40)]
    node = contextor_mod.ContextorNode(make_ctx())
    asyncio.run(
        node._invoke_contextor_llm(
            initial_goal="goal",
            subgoal_plan=[],
            agents_thoughts=thoughts,
            locked_app_package="com.example.app",
            current_app_package="com.android.chrome",
        )
    )
    system = next(m for m in log[0] if isinstance(m, SystemMessage)).content
    assert "step 0" in system and "step 24" in system
    assert "step 39" not in system  # the most recent 15 steps are invisible


# Context growth: every past thought is resent on every Cortex call.


@pytest.mark.parametrize("steps", [5, 20])
def test_cortex_resends_every_past_thought(monkeypatch, steps):
    thoughts = [f"[cortex] Decisions reason: thought {i}" for i in range(steps)]
    messages = run_cortex(monkeypatch, make_state(agents_thoughts=thoughts))
    assert sum(isinstance(m, AIMessage) for m in messages) == steps
