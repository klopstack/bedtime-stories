"""The tool for an AI assistant, for wordings that are not in sentences.py."""

from __future__ import annotations

import probatio
from homeassistant.components.llm import LLMTools
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.llm import LLM_API_ASSIST, LLMContext, Tool, ToolAnnotations, ToolInput, ToolResult

from .const import DOMAIN
from .speakers import async_satellite, async_who
from .storyteller import ONE_MOMENT


class TellStoryTool(Tool):
    """Play a real story."""

    name = f"{DOMAIN}__tell_story"
    title = "Tell a bedtime story"
    description = (
        "Plays a real story for children, told by a narrator. Use it whenever somebody wants to hear a story, with or "
        "without a topic. Never use it when somebody wants a story to stop or to end. "
        "Never tell a story yourself, unless the user asks you to make one up or invent one. "
        "Then tell the user what the message in the result says, and nothing else."
    )
    parameters = probatio.Schema(
        {
            probatio.Optional(
                "topic", description="One or two words the story is about, only when the user names something"
            ): str,
            probatio.Optional(
                "how",
                description="continue only to go on with the story they heard last time, next only for its next part, "
                "new when they ask for a new or a different one. Leave out otherwise",
            ): probatio.In(["new", "next", "continue"]),
        }
    )
    annotations = ToolAnnotations(destructive=False, open_world=False)
    integration = DOMAIN

    async def async_call(self, hass: HomeAssistant, tool_input: ToolInput, llm_context: LLMContext) -> ToolResult:
        """Start it."""
        # Models fill in "" for what they leave out.
        args = self.parameters({key: value for key, value in tool_input.tool_args.items() if value not in ("", None)})
        teller = hass.config_entries.async_loaded_entries(DOMAIN)[0].runtime_data
        message = await teller.async_tell(
            async_satellite(hass, None, llm_context.device_id),
            await async_who(hass, llm_context.context),
            args.get("how"),
            args.get("topic", ""),
            llm_context.context,
            asking=ONE_MOMENT,
        )
        return ToolResult(data={"message": message})


@callback
def async_get_tools(hass: HomeAssistant, llm_context: LLMContext, api_id: str) -> LLMTools | None:
    """Only for somebody who talks to a speaker."""
    if (
        api_id != LLM_API_ASSIST
        or not hass.config_entries.async_loaded_entries(DOMAIN)
        or not async_satellite(hass, None, llm_context.device_id)
    ):
        return None
    return LLMTools(tools=[TellStoryTool()])
