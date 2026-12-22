import argparse
from datetime import datetime,timedelta,timezone
from app import create_app,db,audit
p=argparse.ArgumentParser();p.add_argument("command",choices=["purge","recover"]);p.add_argument("--days",type=int,default=30);p.add_argument("--run-id");p.add_argument("--confirm",action="store_true");args=p.parse_args()
app=create_app()
with db(app.config["DATABASE"]) as c:
    if args.command=="purge":
        if args.days<1:raise SystemExit("Retention must be at least 1 day.")
        cutoff=(datetime.now(timezone.utc)-timedelta(days=args.days)).isoformat(timespec="seconds")
        rows=c.execute("SELECT id FROM runs WHERE updated<? AND state IN ('review','needs_investigation','declined','draft_opened','failed')",(cutoff,)).fetchall()
        if not args.confirm:print(f"Would purge {len(rows)} inactive runs. Repeat with --confirm.")
        else:
            for r in rows:c.execute("DELETE FROM events WHERE run_id=?",(r["id"],));c.execute("DELETE FROM runs WHERE id=?",(r["id"],))
            print(f"Purged {len(rows)} inactive runs.")
    else:
        if not args.run_id or not args.confirm:raise SystemExit("Stop the worker first, inspect GitHub for partial writes, then supply --run-id and --confirm.")
        r=c.execute("SELECT state FROM runs WHERE id=?",(args.run_id,)).fetchone()
        if not r or r["state"] not in ("analyzing","publishing"):raise SystemExit("Run is not interrupted.")
        c.execute("UPDATE runs SET state='failed',error='Operator marked interrupted run; inspect remote branch before retrying.' WHERE id=?",(args.run_id,));audit(c,args.run_id,"operator","Interrupted run marked failed; no auto-retry.")
        print("Marked interrupted run failed.")
