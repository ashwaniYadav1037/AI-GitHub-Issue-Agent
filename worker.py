"""Run separately from the authenticated web server. One job is atomically claimed at a time."""
import time, argparse
from app import create_app, process_one
p=argparse.ArgumentParser();p.add_argument("--once",action="store_true");args=p.parse_args()
app=create_app()
if args.once:process_one(app.config)
else:
    while True:
        if not process_one(app.config):time.sleep(2)
