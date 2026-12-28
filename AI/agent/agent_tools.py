from db.db import mongo_db_manager
from agents import function_tool
from typing import List


@function_tool
async def sponsors_finder(tags: List[str]) -> str:
    """
    Searches registered sponsor profiles in the Sponsorly database (including linked user
    details, industries, ratings, reviews, and any campaigns they posted).
    Pass industry, name, or topic keywords requested by the user.
    Pass an empty list [] to list all registered sponsors.
    Params: tags: List[str]
    Returns: str
    """
    return await mongo_db_manager.sponsors_finder(tags)


@function_tool
async def creators_finder(tags: List[str]) -> str:
    """
    Searches registered creator profiles in the Sponsorly database (including linked user
    details, niches, followers, links, ratings, reviews, and any campaigns they posted).
    Pass niche, name, or topic keywords requested by the user.
    Pass an empty list [] to list all registered creators.
    Params: tags: List[str]
    Returns: str
    """
    return await mongo_db_manager.creators_finder(tags)


@function_tool
async def creators_compaigns_finder(tags: List[str]) -> str:
    """
    Searches posted creator campaigns in the Sponsorly database matching the given tags,
    titles, descriptions, or creator details (case-insensitive).
    Pass specific tags/topics requested by the user, or [] to list all creator campaigns.
    Params: tags: List[str]
    Returns: str
    """
    return await mongo_db_manager.creator_compaign_finder(tags)


@function_tool
async def sponsors_compaigns_finder(tags: List[str]) -> str:
    """
    Searches posted sponsor campaigns in the Sponsorly database matching the given tags,
    titles, descriptions, or sponsor details (case-insensitive).
    Pass specific tags/topics requested by the user, or [] to list all sponsor campaigns.
    Params: tags: List[str]
    Returns: str
    """
    return await mongo_db_manager.sponsors_compaigns_finder(tags)