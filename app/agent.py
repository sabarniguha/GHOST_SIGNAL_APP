import json,os
from app.intelligence import analyze_signals
from app.store import list_signals
def investigate_with_strands(entity,topic,question):
    if os.getenv("ENABLE_STRANDS","false").casefold()!="true":
        return {"mode":"deterministic_fallback","explanation":"Strands is disabled. Returning deterministic evidence findings.","findings":analyze_signals(list_signals(entity,topic))}
    try:
        from strands import Agent,tool
        @tool
        def inspect_signal_evidence(entity_name:str,topic_name:str)->str:
            """Return deterministic findings and evidence graph."""
            return json.dumps(analyze_signals(list_signals(entity_name,topic_name)))
        agent=Agent(tools=[inspect_signal_evidence],system_prompt="Be cautious. Use the evidence tool. Never invent facts. Explain uncertainty and contradictions; confidence is not a probability.")
        return {"mode":"strands","explanation":str(agent(f"Investigate {entity}/{topic}. Question: {question}"))}
    except Exception as exc:
        return {"mode":"deterministic_fallback","explanation":f"Strands unavailable ({type(exc).__name__}); using deterministic findings.","findings":analyze_signals(list_signals(entity,topic))}
