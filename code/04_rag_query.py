"""Query the active report through the same checks used by the app."""
import sys
from agents import Orchestrator

def answer(query):
    result = Orchestrator().ask(query)["result"]
    return ("ANSWER: " + result["answer"] if result["status"] == "VERIFIED"
            else "REFUSED: " + result["reason"])

if __name__ == "__main__":
    print(answer(" ".join(sys.argv[1:])))
