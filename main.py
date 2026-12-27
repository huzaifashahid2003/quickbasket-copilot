import os

from copilot.api import create_app

app = create_app(log_path=os.getenv("LOG_PATH", "logs/copilot.jsonl"))
