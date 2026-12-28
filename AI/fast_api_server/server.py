from fastapi import FastAPI, Query, Body
from contextlib import asynccontextmanager
from pathlib import Path
from .pydantic_model.chat_bot_message_model import ChatBotMessage
from .pydantic_model.user_context_model import UserContext
from agent.agent import agent_caller
from typing import Any, Dict
from user_data.user_data import UserData
from db.db import mongo_db_manager
import os
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")


@asynccontextmanager
async def lifespan(app: FastAPI):
    mongo_uri = os.getenv("MONGO_DB_URI") or os.getenv("DB_URI") or os.getenv("MONGODB_URI")
    db_name = (os.getenv("DB_NAME") or "").strip() or "Sponsorly"

    await mongo_db_manager.connect_db(
        mongo_db_uri=mongo_uri,
        db_name=db_name,
    )
    yield

    await mongo_db_manager.close_connection()


app: FastAPI = FastAPI(lifespan=lifespan)


@app.get("/")
def root():

    return {
        "status": 200,
        "response": "server is running"
    }

@app.put("/chat_bot_interaction")
async def interacting_with_agent(
    prev_history_id: str | None = Query(None, description="The Previous history id user must have to start the conversation with agent form previous context"),
    message: ChatBotMessage = Body(..., description="The user query for the chat bot to start the conversation"),
    context: UserContext = Body(..., description="It is required to setup the context of user for chat bot")
):
    chat_bot_reply: Dict[str, Any] = await agent_caller(
        user_input=message.message,
        context=UserData(
            name=context.user_name,
            email=context.user_email,
            tags=context.user_tags,
            role=context.user_role
        ),
        prev_response_id=prev_history_id
    )

    return {
        "status": 200,
        **chat_bot_reply
    }