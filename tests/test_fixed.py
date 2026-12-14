"""Expected behaviour after fix.patch. Run with the patched source on PYTHONPATH:

PYTHONPATH=path/to/patched/mobile-use pytest tests/test_fixed.py
"""

import asyncio
import json
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage
from test_cortex_context import (
    DEVICE_DATE,
    FOCUSED_APP,
    RecordingLLM,
    device_message,
    make_ctx,
    make_state,
    run_cortex,
)

from minitap.mobile_use.agents.contextor import contextor as contextor_mod
from minitap.mobile_use.agents.contextor.types import ContextorOutput
from minitap.mobile_use.clients.ui_automator_client import _parse_hierarchy_xml_to_elements
from minitap.mobile_use.utils.ui_hierarchy import format_ui_hierarchy

SCREEN = Path(__file__).parent / "fixtures" / "real_screen.xml"


def test_cortex_sees_date_and_focused_app(monkeypatch):
    text = device_message(run_cortex(monkeypatch, make_state())).content
    assert "Device width: 1080" in text
    assert DEVICE_DATE in text
    assert FOCUSED_APP in text


def test_device_info_kept_without_a_date(monkeypatch):
    text = device_message(run_cortex(monkeypatch, make_state(device_date=None))).content
    assert "Device width: 1080" in text and FOCUSED_APP in text


def test_contextor_reads_the_newest_thoughts(monkeypatch):
    log = []
    fake = RecordingLLM(ContextorOutput(should_relaunch_app=False, reasoning="ok"), log)
    monkeypatch.setattr(contextor_mod, "get_llm", lambda **_: fake)
    asyncio.run(
        contextor_mod.ContextorNode(make_ctx())._invoke_contextor_llm(
            initial_goal="goal",
            subgoal_plan=[],
            agents_thoughts=[f"[cortex] step {i}" for i in range(40)],
            locked_app_package="com.example.app",
            current_app_package="com.android.chrome",
        )
    )
    system = next(m for m in log[0] if isinstance(m, SystemMessage)).content
    assert "step 39" in system and "step 15" in system
    assert "step 14" not in system


def test_compact_hierarchy_keeps_every_meaningful_value():
    elements = _parse_hierarchy_xml_to_elements(SCREEN.read_text())
    compact = json.loads(format_ui_hierarchy(elements))
    assert len(compact) == len(elements)
    for full, small in zip(elements, compact, strict=True):
        for key, value in full.items():
            if value not in ("", "false") and not (
                key == "accessibilityText" and value == full.get("content-desc")
            ):
                assert small[key] == value


def test_cortex_sends_the_compact_hierarchy(monkeypatch):
    elements = _parse_hierarchy_xml_to_elements(SCREEN.read_text())
    messages = run_cortex(monkeypatch, make_state(latest_ui_hierarchy=elements))
    sent = next(
        m.content for m in messages if isinstance(m, HumanMessage) and "UI hierarchy" in m.content
    )
    assert "omitted attributes are false or empty" in sent
    assert len(sent) < len(json.dumps(elements, indent=2, ensure_ascii=False)) / 2
