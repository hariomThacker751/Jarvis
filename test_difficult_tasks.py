import os
import sys
import tempfile
from pathlib import Path

# Adjust path so we can import modules
sys.path.append(os.path.abspath('.'))

from agent_core import Agent, _ScriptedLLM
from core import models

def test_resume_and_extraction():
    print("=== TESTING RESUME AND EXTRACTION ON DIFFICULT TASK ===")
    
    # 1. We mock the sequence of a difficult task:
    # - Step 1: Open browser / search for something
    # - Step 2: Use extract_data to scrape structured info
    # - Step 3: Run python code on extracted info
    # - Step 4: Finish
    
    script = [
        {"thought": "Searching for competitors", "tool": "web_search", "args": {"query": "top crm tools"}},
        {"thought": "Extracting features from top CRM", "tool": "extract_data", "args": {"url": "https://example.com/crm", "prompt": "Extract features as JSON"}},
        {"thought": "Running analysis on features", "tool": "run_python", "args": {"code": "print('Analysis Complete')\n"}},
        {"thought": "Summarize findings", "tool": "finish", "args": {"answer": "CRM features analyzed successfully."}},
    ]
    
    tmp = Path(tempfile.mkdtemp(prefix="jarvis_test_"))
    agent = Agent(llm_call=_ScriptedLLM(script), runs_dir=tmp)
    
    # Part A: Run but forcefully limit max_steps to 2. It should fail to finish.
    print("\n--- Part A: Running difficult task (Interrupted) ---")
    run1 = agent.run("Analyze top CRM competitors", max_steps=2)
    print(f"Status after 2 steps: {run1.status}")
    if run1.status == "done":
        print("ERROR: Should not be done yet!")
        return False
        
    print(f"Steps taken so far: {len(run1.steps)}")
    for s in run1.steps:
        print(f" - {s.tool}: ok={s.ok}")

    # Part B: Resume the interrupted run
    print("\n--- Part B: Resuming the task from checkpoint ---")
    run2 = agent.resume(run1.id, max_steps=10)
    print(f"Status after resume: {run2.status}")
    print(f"Total steps taken: {len(run2.steps)}")
    for s in run2.steps:
        print(f" - {s.tool}: ok={s.ok}")
        if s.tool == "extract_data":
            print(f"   observation: {s.observation}")

    # Assertions
    if run2.status == "done" and len(run2.steps) == 4:
        print("\nSUCCESS: Agent successfully resumed the workflow and finished the difficult task!")
        return True
    else:
        print("\nFAILURE: Agent did not resume correctly.")
        return False

if __name__ == "__main__":
    success = test_resume_and_extraction()
    sys.exit(0 if success else 1)
