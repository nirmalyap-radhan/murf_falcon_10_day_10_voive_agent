import logging
import json
import os
import asyncio
from typing import Annotated, Literal, Optional
from dataclasses import dataclass

print("\n" + "💻" * 50)
print("💡 agent.py LOADED SUCCESSFULLY!")
print("💻" * 50 + "\n")

from dotenv import load_dotenv
from pydantic import Field
from livekit.agents import (
    Agent,
    AgentSession,
    JobContext,
    JobProcess,
    RoomInputOptions,
    WorkerOptions,
    cli,
    function_tool,
    RunContext,
)

# Plugin imports
from livekit.plugins import murf, silero, google, deepgram, noise_cancellation
from livekit.plugins.turn_detector.multilingual import MultilingualModel

logger = logging.getLogger("agent")
load_dotenv(".env.local")

# ======================================================
# 🔎 CS Content Storage
# ======================================================

CONTENT_FILE = "cs_content.json"

DEFAULT_CONTENT = [
  {
    "id": "variables",
    "title": "Variables & Data Types",
    "summary": "Variables store data in memory. Each has a type such as int, float, string, or boolean.",
    "sample_question": "What is a variable and why do we need data types?"
  },
  {
    "id": "loops",
    "title": "Loops (Iteration)",
    "summary": "Loops repeat code. Common loops are for, while, and do-while.",
    "sample_question": "Difference between for loop and while loop?"
  },
  {
    "id": "functions",
    "title": "Functions & Methods",
    "summary": "Functions are reusable code units that take inputs and return outputs.",
    "sample_question": "What are parameters and arguments?"
  },
  {
    "id": "oop",
    "title": "Object-Oriented Programming",
    "summary": "OOP uses objects, classes, and pillars like inheritance and polymorphism.",
    "sample_question": "Explain inheritance with an example."
  }
]

def load_content():
    """Loads topic file or creates one if missing."""
    try:
        path = os.path.join(os.path.dirname(__file__), CONTENT_FILE)

        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as f:
                json.dump(DEFAULT_CONTENT, f, indent=4)

        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    except Exception as e:
        print(f"Content load error: {e}")
        return []

COURSE_CONTENT = load_content()

# ======================================================
# 🧠 Tutor State
# ======================================================

@dataclass
class TutorState:
    """Stores selected topic and mode."""
    current_topic_id: str | None = None
    current_topic_data: dict | None = None
    mode: Literal["learn", "quiz", "teach_back"] = "learn"
    
    def set_topic(self, topic_id: str):
        """Updates topic if found."""
        topic = next((item for item in COURSE_CONTENT if item["id"] == topic_id), None)
        if topic:
            self.current_topic_id = topic_id
            self.current_topic_data = topic
            return True
        return False

@dataclass
class Userdata:
    tutor_state: TutorState
    agent_session: Optional[AgentSession] = None 

# ======================================================
# 🛠️ Tools
# ======================================================

@function_tool
async def select_topic(ctx: RunContext[Userdata], topic_id: Annotated[str, Field(description="Topic ID")]) -> str:
    """Sets the topic."""
    state = ctx.userdata.tutor_state
    if state.set_topic(topic_id.lower()):
        return f"Topic set to {state.current_topic_data['title']}."
    else:
        available = ", ".join([t["id"] for t in COURSE_CONTENT])
        return f"Invalid topic. Options: {available}"

@function_tool
async def set_learning_mode(ctx: RunContext[Userdata], mode: Annotated[str, Field(description="Mode name")]) -> str:
    """Changes tutor mode and voice."""
    state = ctx.userdata.tutor_state
    state.mode = mode.lower()
    agent_session = ctx.userdata.agent_session 
    
    if agent_session:
        if state.mode == "learn":
            agent_session.tts.update_options(voice="en-US-matthew", style="Promo")
            instruction = f"Explain: {state.current_topic_data['summary']}"
        elif state.mode == "quiz":
            agent_session.tts.update_options(voice="en-US-alicia", style="Conversational")
            instruction = f"Ask: {state.current_topic_data['sample_question']}"
        elif state.mode == "teach_back":
            agent_session.tts.update_options(voice="en-US-ken", style="Promo")
            instruction = "Ask user to explain the topic."
        else:
            return "Invalid mode."
    else:
        instruction = "Voice update failed."

    return f"Mode changed to {state.mode}. {instruction}"

@function_tool
async def evaluate_teaching(ctx: RunContext[Userdata], user_explanation: Annotated[str, Field(description="User explanation")]) -> str:
    """Evaluates user explanation."""
    return "Review the explanation, score it 1–10, and give corrections."

# ======================================================
# 🤖 Tutor Agent
# ======================================================

class TutorAgent(Agent):
    def __init__(self):
        topic_list = ", ".join([f"{t['id']} ({t['title']})" for t in COURSE_CONTENT])
        
        super().__init__(
            instructions=f"""
            You are a CS tutor. Topics available: {topic_list}

            Modes:
            - learn: explain topic
            - quiz: ask a question
            - teach_back: user explains

            Always ask user which topic to start with.
            """,
            tools=[select_topic, set_learning_mode, evaluate_teaching],
        )

# ======================================================
# 🚀 Worker Setup
# ======================================================

def prewarm(proc: JobProcess):
    """Loads VAD model."""
    proc.userdata["vad"] = silero.VAD.load()

async def entrypoint(ctx: JobContext):
    """Starts the tutor session."""
    ctx.log_context_fields = {"room": ctx.room.name}
    
    userdata = Userdata(tutor_state=TutorState())

    session = AgentSession(
        stt=deepgram.STT(model="nova-3"),
        llm=google.LLM(model="gemini-2.5-flash"),
        tts=murf.TTS(voice="en-US-matthew", style="Promo", text_pacing=True),
        turn_detection=MultilingualModel(),
        vad=ctx.proc.userdata["vad"],
        userdata=userdata,
    )

    userdata.agent_session = session
    
    await session.start(
        agent=TutorAgent(),
        room=ctx.room,
        room_input_options=RoomInputOptions(
            noise_cancellation=noise_cancellation.BVC()
        ),
    )

    await ctx.connect()

if __name__ == "__main__":
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint, prewarm_fnc=prewarm))
