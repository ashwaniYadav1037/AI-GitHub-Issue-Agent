"""Render single-web-service trial entry point; use Docker Compose for durable production."""
import os
from gunicorn.app.base import BaseApplication
class Service(BaseApplication):
    def load_config(self):
        opts={"bind":"0.0.0.0:"+os.getenv("PORT","8000"),"workers":1,"threads":4,"timeout":120,"accesslog":"-","errorlog":"-"}
        for key,value in opts.items():self.cfg.set(key,value)
    def load(self):
        from hosted import app
        return app
if __name__=="__main__":Service().run()
