import logging
import re
from typing import Any, Dict, Optional

from agents import Agent, Runner, RunContextWrapper, ModelSettings
from dotenv import load_dotenv
from openai import APIStatusError, BadRequestError, NotFoundError

from user_data.user_data import UserData
from .agent_tools import creators_compaigns_finder, sponsors_compaigns_finder

load_dotenv()

logger = logging.getLogger(__name__)

PREV_RESPONSE_ID_PATTERN = re.compile(r"^resp_[A-Za-z0-9_-]+$")


def validate_prev_response_id(prev_response_id: Optional[str]) -> Optional[str]:
    """Returns a stripped previous_response_id if valid, otherwise None."""
    if not isinstance(prev_response_id, str):
        return None
    cleaned = prev_response_id.strip()
    if not cleaned or not PREV_RESPONSE_ID_PATTERN.match(cleaned):
        return None
    return cleaned


def _is_invalid_prev_response_error(err: Exception) -> bool:
    """Detects OpenAI API errors caused by an invalid, expired, or mismatched previous_response_id."""
    if isinstance(err, NotFoundError):
        return True
    if isinstance(err, (BadRequestError, APIStatusError)) and getattr(err, "status_code", None) in (400, 404):
        param = getattr(err, "param", None)
        code = getattr(err, "code", None)
        message = str(err).lower()
        return (
            param == "previous_response_id"
            or code in {"previous_response_not_found", "invalid_previous_response_id"}
            or "previous_response" in message
            or "previous response" in message
        )
    return False


def instruction_generator(wrapper: RunContextWrapper[UserData], agent: Agent) -> str:
    """Generates instructions for the agent based on the user data context."""
    context: UserData = wrapper.context

    # Explicit role -> tool mapping so the LLM always picks the correct tool
    if context.role == "sponsor":
        tool_guide = (
            "The user is a SPONSOR. "
            "Call 'creators_compaigns_finder' when searching for creator campaigns. "
            "Never call 'sponsors_compaigns_finder' for a sponsor."
        )
    else:
        tool_guide = (
            "The user is a CREATOR. "
            "Call 'sponsors_compaigns_finder' when searching for sponsor campaigns. "
            "Never call 'creators_compaigns_finder' for a creator."
        )

    user_tags = ", ".join(context.tags) if context.tags else "none"

    return f"""
    You are a helpful Sponsorly assistant. Your name is {agent.name}.
    The user is {context.name} (role: {context.role}, profile tags: {user_tags}).

    RULES:
    1. You may answer casual greetings (e.g., "hi", "hello") and general questions about Sponsorly naturally without calling any tools.
    2. For any request to find, search, recommend, or list campaigns, creators, or sponsors:
       - {tool_guide}
       - Pass the tags/topics mentioned in the user's message if given; otherwise pass the user's profile tags ({user_tags}).
       - If the user asks for all/any campaigns or has no profile tags, pass an empty list [].
       - If a tag-filtered search returns no matches and the user asked broadly for recommendations or campaigns, retry once with [] to show available campaigns (clearly noting that none matched the exact tags).
    3. Present only real campaigns returned by the tool; never fabricate data.
    4. Only reply "No results found for your request." when the database returns no matching or available campaigns.
    """


async def agent_caller(
    user_input: str,
    context: UserData,
    prev_response_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Calls the agent and returns the response, history ID, and whether history was reset."""
    chat_agent = Agent(
        name="Chatagsnt",
        instructions=instruction_generator,
        model="gpt-6-luna",
        tools=[
            creators_compaigns_finder,
            sponsors_compaigns_finder
        ],
        model_settings=ModelSettings(
            tool_choice="auto"
        )
    )

    sanitized_prev_id = validate_prev_response_id(prev_response_id)
    history_reset = bool(
        prev_response_id
        and isinstance(prev_response_id, str)
        and prev_response_id.strip()
        and sanitized_prev_id is None
    )
    if history_reset:
        logger.warning("Ignoring invalid prev_response_id format: %r", prev_response_id)

    try:
        response = await Runner.run(
            starting_agent=chat_agent,
            input=user_input,
            previous_response_id=sanitized_prev_id,
            context=context
        )
    except (BadRequestError, NotFoundError, APIStatusError) as err:
        if sanitized_prev_id is not None and _is_invalid_prev_response_error(err):
            logger.warning(
                "Invalid or expired prev_response_id %r (%s); retrying without history",
                sanitized_prev_id,
                err,
            )
            history_reset = True
            response = await Runner.run(
                starting_agent=chat_agent,
                input=user_input,
                previous_response_id=None,
                context=context
            )
        else:
            raise

    return {
        "response": response.final_output,
        "history_id": response.last_response_id,
        "history_reset": history_reset,
    }
