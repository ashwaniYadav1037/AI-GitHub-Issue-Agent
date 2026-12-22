"""One-container free-host evaluation profile. Production Docker Compose has a separate worker."""
import os,threading,time
from app import create_app,process_one
app=create_app()
def work():
    while True:
        try:
            if not process_one(app.config):time.sleep(2)
        except Exception:time.sleep(5)
if not app.config["DEMO_MODE"]:
    threading.Thread(target=work,name="issue-agent-worker",daemon=True).start()
