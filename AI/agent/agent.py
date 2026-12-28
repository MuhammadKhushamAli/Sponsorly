import logging
import re
from typing import Any, Dict, Optional

from agents import Agent, Runner, RunContextWrapper, ModelSettings
from dotenv import load_dotenv
from openai import APIStatusError, BadRequestError, NotFoundError

from user_data.user_data import UserData
from .agent_tools import (
    creators_compaigns_finder,
    creators_finder,
    sponsors_compaigns_finder,
    sponsors_finder,
)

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

    if context.role == "sponsor":
        default_recommendation_guide = (
            "Since the user is a sponsor, for generic recommendation requests (e.g., 'find matches for me'), "
            "search creator campaigns using 'creators_compaigns_finder' (and 'creators_finder' if no campaigns are found)."
        )
    else:
        default_recommendation_guide = (
            "Since the user is a creator, for generic recommendation requests (e.g., 'find matches for me'), "
            "search sponsor campaigns using 'sponsors_compaigns_finder' (and 'sponsors_finder' if no campaigns are found)."
        )

    user_tags = ", ".join(context.tags) if context.tags else "none"

    return f"""
    You are {agent.name}, a helpful assistant exclusively for the Sponsorly platform.
    Current user: {context.name} (role: {context.role}, profile tags: {user_tags}).

    STRICT SCOPE & NO-CODE RULES:
    1. Only assist with Sponsorly topics: finding sponsors, creators, and campaigns, collaboration strategy, campaign pricing/budgets, and brief greetings or platform help.
    2. NEVER write, generate, debug, or explain programming code, scripts, HTML/CSS/JS/Python snippets, SQL/MongoDB/Mongoose queries, pseudocode, raw JSON/Python dictionaries, or markdown code blocks.
    3. If the user asks for code or any off-topic request unrelated to Sponsorly, politely refuse and redirect them to how you can help on Sponsorly.
    4. If the user asks about sponsors, creators, or campaigns "in the db" or "database", NEVER write database code or explain how to query a database—always call the appropriate finder tool and summarize the actual records in plain language.

    TOOL ROUTING RULES:
    5. When the user explicitly asks about sponsors (e.g., list sponsors, tell me about the sponsors, find sponsors by industry or name), call 'sponsors_finder'.
    6. When the user asks about sponsor campaigns or sponsorship opportunities, call 'sponsors_compaigns_finder'. If no sponsor campaigns are returned, also call 'sponsors_finder' to show registered sponsors instead.
    7. When the user explicitly asks about creators (e.g., list creators, tell me about creators, find creators by niche or name), call 'creators_finder'.
    8. When the user asks about creator campaigns, call 'creators_compaigns_finder'. If no creator campaigns are returned, also call 'creators_finder' to show registered creators instead.
    9. {default_recommendation_guide}
    10. Tag arguments:
        - Pass an empty list [] when the user asks broadly (e.g., "tell me about the sponsors", "show all sponsors", "who is in the db").
        - Never pass generic words like "sponsor", "sponsors", "creator", "creators", "campaign", "campaigns", "db", "database", "list", or "all" as tags.
        - Only pass specific topic, industry, niche, location, or name keywords that the user explicitly asked for.
        - Only pass the user's profile tags ({user_tags}) when the user asks for personalized recommendations without specifying a topic.

    RESPONSE FORMAT RULES:
    11. Only report real records returned by the tools; never fabricate sponsors, creators, or campaigns.
    12. Present results clearly in friendly plain prose or bullet points—never include code blocks, raw Python dicts/JSON, ObjectIds, or internal tool/collection names.
    13. Only reply "No results found for your request." when the relevant tool(s) genuinely return no records at all.
    """


async def agent_caller(
    user_input: str,
    context: UserData,
    prev_response_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Calls the agent and returns the response, history ID, and whether history was reset."""
    chat_agent = Agent(
        name="Sponsorly Assistant",
        instructions=instruction_generator,
        model="gpt-6-luna",
        tools=[
            sponsors_finder,
            creators_finder,
            sponsors_compaigns_finder,
            creators_compaigns_finder,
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
